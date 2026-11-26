"""Key sources (22.6), reasons of unusable hits, search log (22.5), self-fetch and the OpenAlex fallback.

The literature list (report of step 2) is in litlist.py.

Everything here is computed by a script from raw data, registers and candidates.csv; no LLM writes into it.
"""

from __future__ import annotations

import datetime as _dt
from collections import Counter, defaultdict
from typing import Dict, List, Optional

from . import bib, candidates as cand, csvio, profiles, registry, settings as cfg
from .common import PaperError, Project, now_iso, save_json, stamp, write_text_atomic
from .i18n import t
from .textnorm import ascii_key, family_from_display

# citation thresholds for key sources
CITED_MIN = 50
CITED_MIN_RECENT = 15          # for works of the last RECENT_YEARS years
RECENT_YEARS = 3
CITED_BY_SOURCES_MIN = 2       # cited by at least this many usable sources


# ---------------------------------------------------------------- key sources

def mark_key_sources(project: Project) -> List[Dict[str, str]]:
    rows = cand.load_rows(project)
    this_year = _dt.date.today().year
    refs: Counter = Counter()
    for s in csvio.read_rows(project.sources_csv):
        detail = cand.detail_load(project, s.get("kid", "")) if s.get("kid") else {}
        for work in (detail.get("openalex") or {}).get("referenced_works", []):
            refs[work] += 1
    marked = []
    for r in rows:
        reasons = []
        if r["relevance"] == "3":
            cited = int(r["cited_by"] or 0)
            year_text = r["year"] or r["hit_year"]
            year = int(year_text) if year_text.isdigit() else 0
            threshold = CITED_MIN_RECENT if year and this_year - year <= RECENT_YEARS else CITED_MIN
            if cited >= threshold:
                reasons.append(t("key.cited", n=cited))
            if r["openalex_id"] and refs[r["openalex_id"]] >= CITED_BY_SOURCES_MIN:
                reasons.append(t("key.cited_by_sources", n=refs[r["openalex_id"]]))
        r["key_source"] = "yes" if reasons else "no"
        r["key_source_reason"] = "; ".join(reasons)
        if reasons:
            marked.append(r)
    cand.save_rows(project, rows)
    return marked


# ---------------------------------------------------------------- categories of "not usable"

def category(row: Dict[str, str], values: dict) -> str:
    """Language-neutral reason category from the status columns."""
    if cand.is_filtered(row):
        return "filtered"
    if row["meta_status"] in ("not_found", "mismatch"):
        return "no_citation_data"
    if row["retracted"] == "yes":
        return "retracted"
    if row["fulltext_status"] == "blocked":
        return "browser_only"
    if row["fulltext_status"] in ("no_pdf", "no_access", "broken"):
        return "no_fulltext"
    if row["readability"] in ("poor", "scan") or (row["readability"] == "medium" and values["min_readability"] == "good"):
        return "readability"
    if row["version"] in ("manuscript", "working_paper", "unclear") and row["pages_citable"] != "yes":
        return "version"
    if row["pages_citable"] == "no":
        return "pages"
    return "other"


# ---------------------------------------------------------------- own_sources/ names

def suggested_stem(r: Dict[str, str]) -> str:
    """File name for own_sources/: first author + year, e.g. Mueller2021."""
    if r["authors"]:
        family = r["authors"].split(";")[0].split(",")[0]
    else:
        family = family_from_display(r["hit_authors"].split(" - ")[0].split(",")[0])
    key = ascii_key(family) or "Source"
    return key[0].upper() + key[1:] + (r["year"] or r["hit_year"] or "")


def taken_dois(project: Project) -> set:
    """DOIs of the sources taken over: a hit the user got themselves (own_sources/) is no longer missing."""
    return {s["doi"].lower() for s in csvio.read_rows(project.sources_csv) if s.get("doi")}


def taken_matcher(project: Project):
    """Tells for a candidate row whether its work is in sources.csv already: marked as taken, the same DOI, or the
    same title (a report without DOI; e.g. Cotula). One rule for the literature list and the
    selection list, so that they cannot disagree (a hit of a work imported earlier was offered a second time)."""
    from .textnorm import TITLE_MATCH, title_similarity
    got = taken_dois(project)
    titles = [s.get("title", "") for s in csvio.read_rows(project.sources_csv) if s.get("key") and s.get("title")]

    def taken(row: Dict[str, str]) -> bool:
        return row["selection"] == "yes" or bool(row["doi"] and row["doi"].lower() in got) \
            or any(title_similarity(row["title"] or row["hit_title"], tt) >= TITLE_MATCH for tt in titles)
    return taken


# ---------------------------------------------------------------- search log

def _usable(project: Project, row: Dict[str, str], values: dict) -> bool:
    """Usable as in every other count: complete, or waiting only for the choice and the reading sample."""
    from . import pipeline
    return row["complete"] == "yes" or (row["complete"] == "pending" and pipeline.awaits_reading(project, row, values))


def write_search_log(project: Project) -> dict:
    values = cfg.load_settings(project.project_md)
    active = cfg.get_list(values, "search_profiles")
    rows = cand.load_rows(project)
    by_ref: Dict[str, List[Dict[str, str]]] = defaultdict(list)
    for r in rows:
        for ref in r["raw_ref"].split(" | "):
            if ref:
                by_ref[ref.split("#")[0]].append(r)
    runs: Dict[str, List[dict]] = defaultdict(list)
    for path in profiles.raw_files(project):
        try:
            hits, error, head = profiles.hits_from_raw(project, path, active)
        except PaperError as exc:
            hits, error, head = [], str(exc), {"time": "", "profile": "", "tool": "", "input": {}, "run": ""}
        kands = {r["kid"]: r for r in by_ref.get(project.rel(path), [])}
        runs[_run_key(head)].append({
            "time": head.get("time", ""), "profile": head.get("profile", ""), "tool": head.get("tool", ""),
            "input": head.get("input", {}), "hits": len(hits), "error": error,
            "candidates": sum(1 for r in kands.values() if not cand.is_filtered(r)),
            "complete": sum(1 for r in kands.values() if _usable(project, r, values)),
            "selected": sum(1 for r in kands.values() if r["selection"] == "yes"),
        })
    lines = [t("report.log_title"), "", t("report.log_note"), ""]
    # Runs in the order they happened; the number is only a position, the time says when.
    ordered = sorted(runs.values(), key=lambda entries: min(e["time"] for e in entries))
    for number, entries in enumerate(ordered, start=1):
        first = min(e["time"] for e in entries)
        lines += [t("report.run", n=number, time=_short_time(first)), "", t("report.log_table_head"),
                  "|---|---|---|---|---|---|---|---|"]
        for e in sorted(entries, key=lambda x: x["time"]):
            query = "; ".join(f"{k}={v}" for k, v in (e["input"] or {}).items() if v not in (None, "", [], False))
            hits = t("report.error", error=e["error"]) if e["error"] else str(e["hits"])
            lines.append(f"| {e['time'][11:19] or e['time']} | {e['profile']} | {e['tool']} | {query.replace('|', '/')} | "
                         f"{hits} | {e['candidates']} | {e['complete']} | {e['selected']} |")
        lines.append("")
    lines += funnel(rows, project, values)
    reasons = Counter(category(r, values) for r in rows if r["complete"] == "no")
    lines += [t("report.exclusions_heading"), ""]
    lines += [f"- {t(f'category.{k}')}: {v}" for k, v in reasons.most_common()] or [f"- {t('report.none')}"]
    own = sum(1 for r in rows if r["found_in"] == "own_sources")
    lines += ["", t("report.totals", own=own, total=len(rows), complete=sum(1 for r in rows if _usable(project, r, values)),
                    selected=sum(1 for r in rows if r["selection"] == "yes")), ""]
    write_text_atomic(project.search_log, "\n".join(lines))
    return {"runs": len(runs), "queries": sum(len(v) for v in runs.values())}


SERVICE_NAMES = {"scholarmcp": "Google Scholar", "openalex": "OpenAlex", "econbiz": "EconBiz", "core": "CORE"}


def funnel(rows: List[Dict[str, str]], project: Optional[Project] = None, values: Optional[dict] = None) -> List[str]:
    """Per search service what became of its hits; a hit two services found counts for both (e.g. which
    service brings usable full texts was only visible by analysing candidates.csv)."""
    from . import pipeline
    counts: Dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        if not r["kid"].startswith("c"):
            continue
        for svc in pipeline.services(r):
            c = counts[svc]
            c["found"] += 1
            if cand.is_filtered(r):
                c["filtered"] += 1
            elif not r["checked_at"]:
                c["lead" if pipeline.list_only(r) else "unchecked"] += 1
            else:
                c["checked"] += 1
                if project is not None and values is not None and _usable(project, r, values):
                    c["usable"] += 1          # waiting only for the choice and the sample: usable, as in every count
                else:
                    c[{"yes": "usable", "pending": "pending"}.get(r["complete"], "not_usable")] += 1
    if not counts:
        return []
    out = [t("report.funnel_heading"), "", t("report.funnel_note"), "", t("report.funnel_head"), "|---|---|---|---|---|---|---|---|"]
    for svc in sorted(counts, key=lambda k: -counts[k]["found"]):
        c = counts[svc]
        out.append(f"| {SERVICE_NAMES.get(svc, svc)} | {c['found']} | {c['filtered']} | {c['checked']} | {c['usable']} | {c['pending']} | "
                   f"{c['not_usable']} | {c['unchecked'] + c['lead']} |")
    if any(counts[s]["lead"] for s in pipeline.LIST_ONLY if s in counts):
        out += ["", t("report.funnel_leads")]
    return out + [""]


def _run_key(head: dict) -> str:
    """The run a raw file belongs to: the number of the user input before it (an int in files of the MCP hook,
    a string or empty in older files of 'paper openalex'). Without a number, the day."""
    run = head.get("run")
    if run not in (None, ""):
        return f"run:{run}"
    return "day:" + ((head.get("time") or "")[:10] or "-")


def _short_time(iso: str) -> str:
    try:
        return _dt.datetime.fromisoformat(iso).strftime("%d.%m. %H:%M")
    except ValueError:
        return iso or "-"


# ---------------------------------------------------------------- self-fetch

def prepare_self_fetch(project: Project, kid: str) -> dict:
    """Put the checked citation of a candidate into own_sources/<name>.bib; the user fetches the PDF."""
    row = next((r for r in cand.load_rows(project) if r["kid"] == kid), None)
    if row is None:
        raise PaperError(t("err.candidate_unknown", kid=kid))
    detail = cand.detail_load(project, kid)
    if row["meta_status"] != "ok" or not detail.get("meta"):
        raise PaperError(t("err.self_fetch_no_meta", kid=kid))
    stem = suggested_stem(row)
    path = project.own_sources / f"{stem}.bib"
    if path.exists() or (project.own_sources / f"{stem}.ris").exists():
        raise PaperError(t("err.self_fetch_exists", stem=stem))
    write_text_atomic(path, t("report.self_fetch_comment", kid=kid, stem=stem) + "\n" + bib.meta_to_bibtex(detail["meta"], stem, protect=False))
    return {"citation": project.rel(path), "save_pdf_as": f"own_sources/{stem}.pdf",
            "pdf_link": row["pdf_source"] or (f"https://doi.org/{row['doi']}" if row["doi"] else row["hit_url"])}


# ---------------------------------------------------------------- OpenAlex (fallback, snowball)

def _save_raw(project: Project, tool: str, user_input: dict, response: dict, run: int = 0) -> str:
    project.raw_dir.mkdir(parents=True, exist_ok=True)
    path = project.raw_dir / f"{stamp()}_openalex_{tool}.json"
    save_json(path, {"format": profiles.RAW_FORMAT, "time": now_iso(), "profile": "openalex", "tool": tool,
                     "tool_full": f"paper openalex {tool}", "agent": None, "run": run, "input": user_input,
                     "response": response})
    return project.rel(path)


def _error_response(resp) -> dict:
    return {"isError": True, "structuredContent": {"error": resp.status, "message": resp.message}}


def openalex_search(project: Project, query: str, per_page: int = 10) -> dict:
    from . import gates                         # late import: gates imports most of the library
    values = cfg.load_settings(project.project_md)
    refusal = gates.count_search(project, "openalex", values)
    if refusal:
        raise PaperError(refusal)
    run = gates.current_run(project)
    resp, data, _ = registry.openalex_search(query, values.get("year_from") or None, values.get("year_to") or None,
                                             cfg.get_list(values, "languages"), per_page)
    user_input = {"query": query, "year_from": values.get("year_from"), "year_to": values.get("year_to"),
                  "languages": values.get("languages"), "per_page": per_page}
    response = data if resp.ok and data else _error_response(resp)
    return {"file": _save_raw(project, "search_works", user_input, response, run),
            "hits": len((data or {}).get("results", [])), "error": None if resp.ok else resp.message}


def openalex_snowball(project: Project, kid_or_key: str, direction: str, per_page: int = 25) -> dict:
    from . import gates
    run = gates.current_run(project)
    if direction not in ("references", "cited_by"):
        raise PaperError(t("err.snowball_direction"))
    row = next((r for r in cand.load_rows(project) if kid_or_key in (r["kid"], r["key"])), None)
    if row is None or not row["openalex_id"]:
        raise PaperError(t("err.snowball_no_id", what=kid_or_key))
    if direction == "references":
        ids = (cand.detail_load(project, row["kid"]).get("openalex") or {}).get("referenced_works", [])[:per_page]
        if not ids:
            raise PaperError(t("err.snowball_no_references"))
        expr, tool = "openalex:" + "|".join(ids), "referenced_works"
    else:
        expr, tool = f"cites:{row['openalex_id']}", "cited_by"
    resp, data, _ = registry.openalex_list(expr, per_page)
    response = data if resp.ok and data else _error_response(resp)
    return {"file": _save_raw(project, tool, {"source": kid_or_key, "direction": direction}, response, run),
            "hits": len((data or {}).get("results", [])), "error": None if resp.ok else resp.message}
