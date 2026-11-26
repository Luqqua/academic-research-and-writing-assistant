"""The literature list (report of step 2): every hit of the search in exactly one of three parts.

  A  usable for the AI: full text and citation checked by the script; taken over, chosen, or ready for the selection
  B  get it yourself: rated important (relevance >= the minimum, or a key source), but the plugin may not load or use
     it by itself; per entry why it matters, why it is not automatic and how to get it
  -  sorted out: only counted, with the reason (the search log has the details)

The parts add up to the number of hits, so nothing disappears unseen (earlier: the user should be able
to use the plugin for the research alone, and the old not_usable.md listed hits by reason, not by importance).
Written by a script from candidates.csv and sources.csv; no LLM writes into it.
"""

from __future__ import annotations

from typing import Dict, List
from urllib.parse import quote_plus

from . import candidates as cand, csvio, pipeline, reports, selffetch, settings as cfg, venue
from .common import STATE_FILE, Project, load_json, now_iso, read_text, write_text_atomic
from .i18n import t

MAX_B_PANEL = 8
FILE = "reports/2_literature.md"


def citation(row: Dict[str, str]) -> str:
    """A plain citation from the checked fields (the export sets it in the paper's citation style)."""
    where = ", ".join(x for x in (row.get("journal_or_publisher", ""), row.get("volume_issue", ""), row.get("pages", ""))
                      if x)
    text = f"{row.get('authors') or row.get('hit_authors', '')} ({row.get('year') or row.get('hit_year') or '?'}). " \
           f"{row.get('title') or row.get('hit_title', '')}."
    return text + (f" {where}." if where else "")


def _links(row: Dict[str, str]) -> List[dict]:
    out, seen = [], set()
    for label, url in ((t("lit.link_pdf"), row.get("pdf_source", "") if row.get("fulltext_status") == "blocked" else ""),
                       ("DOI", f"https://doi.org/{row['doi']}" if row.get("doi") else ""),
                       (t("lit.link_page"), row.get("hit_url", "")),
                       (t("lit.link_versions"), row.get("hit_versions_url", ""))):
        if url.startswith("https://") or url.startswith("http://"):
            if url not in seen:
                seen.add(url)
                out.append({"label": label, "url": url})
    return out


def _stars(row: Dict[str, str]) -> str:
    n = int(row["relevance"]) if str(row.get("relevance", "")).isdigit() else 0
    return "★" * min(n, 3) + "☆" * (3 - min(n, 3))


def _situation(project: Project, row: Dict[str, str], values: dict) -> str:
    """Why the plugin cannot use a B entry by itself, as one word (also the key of what the user can do)."""
    if not row["checked_at"]:
        return "lead_scholar" if pipeline.list_only(row) else "lead"
    if row["complete"] == "pending":
        return "decide"
    cat = reports.category(row, values)
    if cat == "browser_only":
        return "browser" if row["meta_status"] == "ok" and cand.detail_load(project, row["kid"]).get("meta") \
            else "browser_cite"
    return {"no_fulltext": "library", "version": "version", "no_citation_data": "citation",
            "readability": "better_pdf", "pages": "pages"}.get(cat, "own")


def _tags(row: Dict[str, str]) -> List[str]:
    tags = []
    if row.get("key_source") == "yes":
        tags.append(t("lit.tag_key"))
    if pipeline.list_only(row):
        tags.append(t("lit.tag_scholar"))
    if not row.get("checked_at"):
        tags.append(t("lit.tag_unchecked"))
    if row.get("version") in ("manuscript", "working_paper"):
        tags.append(t(f"value.version.{row['version']}"))
    return tags


def parts(project: Project) -> dict:
    values = cfg.load_settings(project.project_md)
    rows = [r for r in cand.load_rows(project) if r["kid"].startswith("c")]
    waiting = {e["kid"]: e["state"] for e in selffetch.entries(project)}
    minimum = int(values.get("min_relevance") or 2)
    ready, chosen, b, out = [], [], [], {}
    is_taken = reports.taken_matcher(project)
    taken_hits = 0

    def drop(reason: str) -> None:
        out[reason] = out.get(reason, 0) + 1

    for r in rows:
        if is_taken(r):
            taken_hits += 1                           # in sources.csv (also when the user got it via own_sources/)
            continue
        if r["selection"] == "chosen":
            chosen.append(r)
        elif r["selection"] == "no" or (cand.detail_load(project, r["kid"]).get("decisions") or {}).get("review_reject"):
            drop("rejected")                           # in the selection list or as a borderline case
        elif cand.is_filtered(r):
            drop("relevance" if r["relevance"] != "" and int(r["relevance"] or 0) < minimum else "settings")
        elif r["retracted"] == "yes":
            drop("retracted")
        elif r["complete"] == "yes" or pipeline.awaits_reading(project, r, values):
            ready.append(r)
        elif r["relevance"] != "" and (int(r["relevance"]) >= minimum or r["key_source"] == "yes"):
            situation = _situation(project, r, values)
            b.append({"kid": r["kid"], "title": r["title"] or r["hit_title"],
                      "authors": r["authors"] or r["hit_authors"].split(" - ")[0],   # Scholar: "A Müller - Journal, 2021"
                      "year": r["year"] or r["hit_year"], "stars": _stars(r), "relevance": r["relevance"],
                      "key_source": r["key_source"] == "yes", "cited_by": r["cited_by"], "tags": _tags(r),
                      "why": "; ".join(x for x in (r["key_source_reason"], r["relevance_reason"]) if x)
                             or t("lit.why_rated", n=r["relevance"]),
                      "why_not": t(f"lit.why_not_{situation}"), "how": t(f"lit.how_{situation}", kid=r["kid"]),
                      "state": t(f"lit.state_{waiting[r['kid']]}") if r["kid"] in waiting else "",
                      "fill": f"/paper:import {r['kid']}" if situation == "browser" else None,
                      "links": _links(r)})
        else:
            drop("unrated" if r["relevance"] == "" else "relevance")
    b.sort(key=lambda e: (not e["key_source"], -int(e["relevance"] or 0), -int(e["cited_by"] or 0)))
    ready.sort(key=lambda r: (r["selection_no"] == "", int(r["selection_no"] or 0)))
    taken = [s for s in csvio.read_rows(project.sources_csv) if s.get("key")]
    found = len(rows)
    return {"taken": taken, "chosen": chosen, "ready": ready, "b": b, "out": out, "found": found,
            "taken_hits": taken_hits, "own": sum(1 for s in taken if (s.get("origin") or "") == "own_sources"),
            "scholar_on": "scholarmcp" in cfg.get_list(values, "search_profiles")}


def write(project: Project) -> dict:
    p = parts(project)
    values = cfg.load_settings(project.project_md)
    usable = p["taken_hits"] + len(p["chosen"]) + len(p["ready"])
    lines = [t("lit.title", name=_name(project)), "", t("lit.generated"), "",
             t("lit.summary", found=p["found"], usable=usable, manual=len(p["b"]), out=sum(p["out"].values())), ""]
    if p["own"]:
        lines += [t("lit.own", n=p["own"]), ""]
    lines += [
             t("lit.services", services=", ".join(reports.SERVICE_NAMES.get(s, s) for s in
                                                  cfg.get_list(values, "search_profiles"))) + " "
             + (t("lit.scholar_on") if p["scholar_on"] else t("lit.scholar_off")), "",
             t("lit.a_heading"), "", t("lit.a_intro"), ""]
    if p["taken"]:
        lines += [t("lit.a_taken", n=len(p["taken"])), ""]
        weak = venue.weak_sources(project)
        for s in p["taken"]:
            lines.append(f"- {citation(s)} `{s['key']}`" + (f" https://doi.org/{s['doi']}" if s.get("doi") else ""))
            if s["key"] in weak:
                lines.append(f"  - ⚠ {weak[s['key']]}")
        lines.append("")
    if p["chosen"]:
        lines += [t("lit.a_chosen", n=len(p["chosen"])), ""]
        lines += [f"- {citation(r)}" + (f" https://doi.org/{r['doi']}" if r["doi"] else "") for r in p["chosen"]] + [""]
    if p["ready"]:
        lines += [t("lit.a_ready", n=len(p["ready"])), ""]
        for r in p["ready"]:
            no = t("lit.selection_no", no=r["selection_no"]) if r["selection_no"] else ""
            sample = " " + t("lit.sample_after") if r["complete"] == "pending" else ""
            lines += [f"- {no}{citation(r)}" + (f" https://doi.org/{r['doi']}" if r["doi"] else ""),
                      f"  - {_stars(r)} {r['relevance_reason'] or ''}{sample}".rstrip()]
            warning = venue.note(project, r["kid"])
            if warning:
                lines.append(f"  - ⚠ {warning}")
        lines.append("")
    if not usable:
        lines += [t("lit.a_empty"), ""]
    lines += [t("lit.b_heading"), "", t("lit.b_intro"), ""]
    for e in p["b"]:
        tags = f" · {', '.join(e['tags'])}" if e["tags"] else ""
        lines += [f"- **{e['title']}** – {e['authors']} ({e['year'] or '?'}) {e['stars']}{tags}",
                  f"  - {t('lit.why')}: {e['why']}" + (f" ({t('lit.cited', n=e['cited_by'])})"
                                                        if e["cited_by"] and not e["key_source"] else ""),
                  f"  - {t('lit.why_not')}: {e['why_not']}",
                  f"  - {t('lit.how')}: {e['how']}"]
        if e["state"]:
            lines.append(f"  - {t('lit.state')}: {e['state']}")
        if e["links"]:
            lines.append("  - " + " · ".join(f"[{link['label']}]({link['url']})" for link in e["links"]))
    if not p["b"]:
        lines.append(t("lit.b_empty"))
    lines += ["", t("lit.out_heading"), "", t("lit.out_intro"), ""]
    lines += [f"- {t(f'lit.out_{k}')}: {n}" for k, n in sorted(p["out"].items(), key=lambda kv: -kv[1])] \
        or [f"- {t('report.none')}"]
    lines += ["", t("lit.updated", time=now_iso()), ""]
    target = project.root / FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(target, "\n".join(lines))
    _drop_old_list(project)
    return {"usable": usable, "manual": len(p["b"]), "out": sum(p["out"].values()), "found": p["found"]}


def _name(project: Project) -> str:
    try:
        return load_json(project.root / STATE_FILE).get("name") or project.root.name
    except (OSError, ValueError):
        return project.root.name


def _drop_old_list(project: Project) -> None:
    """02_literature/not_usable.md (until 27.10.2026) is replaced by this list; removed only if it is the generated
    file, never one the user wrote."""
    old = project.literature_dir / "not_usable.md"
    if old.is_file() and any(mark in read_text(old)[:600] for mark in ("<!-- Generated automatically",
                                                                        "<!-- Automatisch erzeugt")):
        old.unlink()


def panel_entries(project: Project) -> List[dict]:
    return parts(project)["b"][:MAX_B_PANEL]


def top_links(entry: dict) -> List[dict]:
    """Links to click for one B entry: DOI and page as known; without any, a Google Scholar search for the title
    (only the title goes into the address)."""
    links = list(entry["links"])
    if not links and entry["title"]:
        links.append({"label": t("lit.link_search"), "url": "https://scholar.google.com/scholar?q=" + quote_plus(entry["title"])})
    return links


def top_sources(project: Project, n: int = 5) -> str:
    """The most important sources the user should get themselves (part B), with a link to click for each. Shown at
    the end of the literature search in the chat (earlier: the user had to ask for the links)."""
    entries = parts(project)["b"][:n]
    if not entries:
        return t("lit.top_none")
    lines = [t("lit.top_heading", n=len(entries)), ""]
    for i, e in enumerate(entries, start=1):
        tags = f" · {', '.join(e['tags'])}" if e["tags"] else ""
        lines += [f"{i}. **{e['title']}** – {e['authors']} ({e['year'] or '?'}) {e['stars']}{tags}",
                  f"   - {t('lit.why')}: {e['why']}",
                  f"   - {t('lit.how')}: {e['how']}"]
        links = top_links(e)
        if links:
            lines.append("   - " + " · ".join(f"[{link['label']}]({link['url']})" for link in links))
    lines += ["", t("lit.top_after")]
    return "\n".join(lines)
