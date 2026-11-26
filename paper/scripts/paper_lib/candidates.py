"""Build candidates from raw data (paper add-candidates).

The scout only names title, URL, relevance and a reason. Every named hit must be in a raw file; otherwise it
is rejected and reported (protection against invented hits). All fields of a candidate come from the raw
file, never from the scout's list.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import csvio, profiles, settings as cfg
from .common import PaperError, Project, load_json, now_iso, save_json
from .i18n import t
from .textnorm import TITLE_SCOUT_MATCH, normalize_title, normalize_url, similar_at_least, titles_match

FILTER_MARK = "[filter] "          # language-neutral start of a reason set by a search setting


def is_filtered(row: Dict[str, str]) -> bool:
    return row.get("reason", "").startswith(FILTER_MARK)


# ---------------------------------------------------------------- files

def load_rows(project: Project) -> List[Dict[str, str]]:
    cols = csvio.SCHEMAS["candidates"]
    return [{c: r.get(c, "") for c in cols} for r in csvio.read_rows(project.candidates_csv)]


def save_rows(project: Project, rows: List[Dict[str, str]]) -> None:
    csvio.write_schema(project.candidates_csv, "candidates", rows)


def detail_path(project: Project, kid: str) -> Path:
    return project.inbox_dir / f"{kid}.json"


def detail_load(project: Project, kid: str) -> dict:
    path = detail_path(project, kid)
    return load_json(path) if path.is_file() else {"kid": kid, "hits": []}


def detail_save(project: Project, kid: str, data: dict) -> None:
    save_json(detail_path(project, kid), data)


def next_id(rows: List[Dict[str, str]], prefix: str) -> str:
    nums = [int(r["kid"][1:]) for r in rows if re.fullmatch(prefix + r"\d+", r.get("kid", ""))]
    return f"{prefix}{(max(nums) + 1 if nums else 1):04d}"


# ---------------------------------------------------------------- the scout's rating

def parse_rating(text: str) -> List[dict]:
    """JSON list [{title, url, relevance, reason}] (also {"hits": [...]})."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise PaperError(t("err.rating_json", error=exc))
    if isinstance(data, dict):
        data = data.get("hits") or data.get("rating") or []
    if not isinstance(data, list):
        raise PaperError(t("err.rating_list"))
    out = []
    for i, item in enumerate(data, start=1):
        if not isinstance(item, dict) or not (item.get("title") or item.get("url") or item.get("kid")):
            raise PaperError(t("err.rating_entry", n=i))
        try:
            relevance = int(item.get("relevance", 0))
        except (TypeError, ValueError):
            raise PaperError(t("err.rating_relevance", n=i))
        if not 0 <= relevance <= 3:
            raise PaperError(t("err.rating_relevance", n=i))
        out.append({"title": str(item.get("title", "")), "url": str(item.get("url", "")), "relevance": relevance,
                    "reason": str(item.get("reason", "")), "kid": str(item.get("kid", ""))})
    return out


def unrated_ratings(project: Project, active: List[str]) -> List[dict]:
    """One entry per raw hit without a relevance (paper add-candidates --all): the script takes every hit in, the
    relevance is rated later, only for the hits that pass the check (earlier: 59 of 93 hits were
    rated by the scout only to be dropped)."""
    hits, _ = all_hits(project, active)
    return [{"title": h["title"], "url": h["url"], "relevance": None, "reason": "", "kid": "", "raw_ref": h["raw_ref"]}
            for h in hits if h["title"]]


def _matches(rating: dict, hit: dict) -> bool:
    if rating["url"] and hit["url"] and normalize_url(rating["url"]) == normalize_url(hit["url"]):
        return True
    if rating["title"]:
        return similar_at_least(normalize_title(rating["title"]), normalize_title(hit["title"]), TITLE_SCOUT_MATCH)
    return False


def same_work(a: dict, b: dict) -> bool:
    if a.get("doi") and b.get("doi"):
        return a["doi"] == b["doi"]
    if not a.get("title") or not b.get("title"):
        return False
    ya, yb = a.get("year"), b.get("year")
    if ya and yb and abs(int(ya) - int(yb)) > 1:
        return False                                  # the cheap test first
    return titles_match(a["title"], b["title"], TITLE_SCOUT_MATCH) or titles_match(b["title"], a["title"],
                                                                                    TITLE_SCOUT_MATCH)


# ---------------------------------------------------------------- filters

def filter_reason(hit: dict, relevance: Optional[int], values: dict) -> Optional[str]:
    """relevance None: not rated yet (the new order rates only after the check), so no relevance filter."""
    if relevance is not None and relevance < int(values["min_relevance"]):
        return t("filter.relevance", relevance=relevance, minimum=values["min_relevance"])
    year = hit.get("year")
    if year and values.get("year_from") and year < int(values["year_from"]):
        return t("filter.year_from", year=year, limit=values["year_from"])
    if year and values.get("year_to") and year > int(values["year_to"]):
        return t("filter.year_to", year=year, limit=values["year_to"])
    languages = cfg.get_list(values, "languages")
    if hit.get("language") and languages and hit["language"] not in languages:
        return t("filter.language", language=hit["language"], allowed=", ".join(languages))
    types = cfg.get_list(values, "source_types")
    if hit.get("type") and hit["type"] not in types:
        return t("filter.type", type=hit["type"])
    return None


# ---------------------------------------------------------------- merging

def _merge_into_row(row: Dict[str, str], hits: List[dict]) -> None:
    """Fields from all hits of the same work; existing values stay, gaps are filled."""
    found = [x for x in row.get("found_in", "").split(", ") if x]
    refs = [x for x in row.get("raw_ref", "").split(" | ") if x]
    tools = [x for x in row.get("tool", "").split(", ") if x]
    for hit in hits:
        for lst, value in ((found, hit["profile"]), (refs, hit["raw_ref"]), (tools, hit["tool"])):
            if value not in lst:
                lst.append(value)
        for col, value in (("hit_title", hit["title"]), ("hit_authors", hit["author_line"]),
                           ("hit_source", hit["source"]), ("hit_year", hit["year"] or ""), ("hit_url", hit["url"]),
                           ("hit_pdf_url", hit["pdf_url"]), ("hit_versions_url", hit["versions_url"]),
                           ("doi", hit["doi"]), ("type", hit["type"]), ("access_hint", hit["access"])):
            if value and not row.get(col):
                row[col] = str(value)
        if hit["cited_by"] is not None:
            row["cited_by"] = str(max(int(row.get("cited_by") or 0), hit["cited_by"]))
    row.update(found_in=", ".join(found), raw_ref=" | ".join(refs), tool=", ".join(tools))


def all_hits(project: Project, active: List[str]) -> Tuple[List[dict], List[dict]]:
    """All hits from all raw files and a list of raw files with errors."""
    hits, errors = [], []
    for path in profiles.raw_files(project):
        try:
            file_hits, error, head = profiles.hits_from_raw(project, path, active)
        except PaperError as exc:
            errors.append({"file": project.rel(path), "error": str(exc)})
            continue
        if error:
            errors.append({"file": project.rel(path), "error": error, **head})
        hits.extend(file_hits)
    return hits, errors


def _year(value: str) -> Optional[int]:
    return int(value) if str(value).isdigit() else None


def add_candidates(project: Project, ratings: List[dict]) -> dict:
    values = cfg.load_settings(project.project_md)
    hits, errors = all_hits(project, cfg.get_list(values, "search_profiles"))
    rows = load_rows(project)
    report = {"new": [], "updated": [], "filtered": [], "rejected": [], "raw_errors": errors}
    by_ref = {h["raw_ref"]: h for h in hits}
    for rating in ratings:
        if rating.get("kid"):
            _rate_row(project, rows, rating, values, report)
            continue
        # --all names the raw hit itself: no search through all hits (e.g. quadratic, 900 hits ~10 min)
        matched = [by_ref[rating["raw_ref"]]] if rating.get("raw_ref") in by_ref else \
            [h for h in hits if _matches(rating, h)]
        if not matched:
            report["rejected"].append({**rating, "why": t("candidates.not_in_raw")})
            continue
        # Take along the same work from other sources (e.g. EconBiz and Scholar).
        group = list(matched)
        for h in hits:
            if h not in group and any(same_work(h, g) for g in matched):
                group.append(h)
        probe = {"doi": next((h["doi"] for h in group if h["doi"]), ""), "title": group[0]["title"],
                 "year": next((h["year"] for h in group if h["year"]), None)}
        # The same raw hit first: the check replaces the row's DOI by the register's, which may differ from the hit's
        # (earlier: `add-candidates --all` run again added every such hit a second time).
        group_refs = {h["raw_ref"] for h in group}
        row = next((r for r in rows if group_refs & set(r["raw_ref"].split(" | "))), None) or \
            next((r for r in rows if same_work(probe, {"doi": r["doi"], "title": r["hit_title"],
                                                        "year": _year(r["hit_year"])})), None)
        is_new = row is None
        before = dict(row or {})
        if is_new:
            row = {c: "" for c in csvio.SCHEMAS["candidates"]}
            row.update(kid=next_id(rows, "c"), selection="open")
            rows.append(row)
        _merge_into_row(row, group)
        if rating["relevance"] is not None:
            row["relevance"] = str(max(rating["relevance"], int(row["relevance"] or 0)))
        if rating["reason"]:
            row["relevance_reason"] = rating["reason"]
        merged = {"year": _year(row["hit_year"]), "language": next((h["language"] for h in group if h["language"]), ""),
                  "type": row["type"]}
        reason = filter_reason(merged, int(row["relevance"]) if row["relevance"] else None, values)
        if reason and row["complete"] != "yes" and row["selection"] != "yes":
            row.update(complete="no", reason=FILTER_MARK + reason)
            if before.get("reason") != row["reason"]:
                report["filtered"].append({"kid": row["kid"], "title": row["hit_title"], "why": reason})
        elif is_filtered(row):
            row.update(complete="", reason="")
        detail = detail_load(project, row["kid"])
        known = {h.get("raw_ref") for h in detail.get("hits", [])}
        fresh = [h for h in group if h["raw_ref"] not in known]
        detail["hits"] = detail.get("hits", []) + fresh
        detail.setdefault("created", now_iso())
        detail_save(project, row["kid"], detail)
        # only what changed counts as updated (earlier: a second run without new hits said "updated: 450")
        if is_new or fresh or row != before:
            (report["new"] if is_new else report["updated"]).append({"kid": row["kid"], "title": row["hit_title"]})
    save_rows(project, rows)
    return report


def _rate_row(project: Project, rows: List[Dict[str, str]], rating: dict, values: dict, report: dict) -> None:
    """A rating by candidate ID, after the check: sets the relevance; a candidate below the minimum leaves the
    selection list (only if it is not taken over yet)."""
    row = next((r for r in rows if r["kid"] == rating["kid"]), None)
    if row is None:
        report["rejected"].append({**rating, "why": t("err.candidate_unknown", kid=rating["kid"])})
        return
    row["relevance"] = str(rating["relevance"])
    if rating["reason"]:
        row["relevance_reason"] = rating["reason"]
    if row["selection"] != "yes" and rating["relevance"] < int(values["min_relevance"]):
        why = t("filter.relevance", relevance=rating["relevance"], minimum=values["min_relevance"])
        row.update(complete="no", reason=FILTER_MARK + why)
        report["filtered"].append({"kid": row["kid"], "title": row["hit_title"], "why": why})
    report["updated"].append({"kid": row["kid"], "title": row["hit_title"]})


def to_rate(project: Project) -> List[dict]:
    """What Claude rates after the check, all in one list: complete candidates, those waiting only for a decision or
    the reading sample, those free only in the browser, then all others, the most cited first, checked or not
    (leads for part B of the literature list, also Google Scholar hits). Short: title, authors, year, source, excerpt.
    Earlier: only the ten most cited without a free full text came per call, the next ten after each
    rating; a single rating as the skill says left e.g. Cotula 2009 unrated and out of part B, and the count "10 still
    need a rating" never changed."""
    from . import review
    values = cfg.load_settings(project.project_md)
    rows = [r for r in load_rows(project) if r["kid"].startswith("c") and not r["relevance"] and not is_filtered(r)]
    usable = [r for r in rows if r["complete"] in ("yes", "pending") or r["fulltext_status"] == "blocked"
              or review.kind_of(project, r, values)]
    rest = sorted((r for r in rows if r not in usable), key=lambda r: -int(r["cited_by"] or 0))
    out = []
    for r in usable + rest:
        hits = detail_load(project, r["kid"]).get("hits", [])
        snippet = next((h.get("snippet", "") for h in hits if h.get("snippet")), "")
        out.append({"kid": r["kid"], "title": r["title"] or r["hit_title"], "authors": r["authors"] or r["hit_authors"],
                    "year": r["year"] or r["hit_year"], "source": r["journal_or_publisher"] or r["hit_source"],
                    "status": r["complete"] or "-", "excerpt": snippet[:300]})
    return out


def apply_settings(project: Project) -> int:
    """After a change of min_relevance, year_from, year_to, languages or source_types: candidates that the new values
    exclude leave the lists, those that the old values had excluded come back (e.g. the selection list
    kept offering ten sources of relevance 2 after `paper set min_relevance 3`). Candidates the user took, chose or
    holds in sources.csv stay as they are. Returns how many rows changed."""
    values = cfg.load_settings(project.project_md)
    rows = load_rows(project)
    changed = 0
    for r in rows:
        if not r["kid"].startswith("c") or r["selection"] in ("yes", "chosen") or r["complete"] == "yes":
            continue
        language = next((h.get("language") for h in detail_load(project, r["kid"]).get("hits", [])
                         if h.get("language")), "")
        reason = filter_reason({"year": _year(r["year"] or r["hit_year"]), "language": language, "type": r["type"]},
                               int(r["relevance"]) if r["relevance"] != "" else None, values)
        if reason and not (is_filtered(r) and r["reason"] == FILTER_MARK + reason):
            r.update(complete="no", reason=FILTER_MARK + reason)
            changed += 1
        elif not reason and is_filtered(r):
            r.update(complete="", reason="", checked_at="")
            changed += 1
    if changed:
        save_rows(project, rows)
    return changed


def reopen_version_exclusions(project: Project) -> int:
    """After allowed_versions allows more: hits that were left out only because of their version are open again,
    so that the next check (their files are kept, nothing is downloaded twice) decides anew."""
    from . import pipeline, reports
    values = cfg.load_settings(project.project_md)
    rows = load_rows(project)
    n = 0
    for r in rows:
        if r["kid"].startswith("c") and r["complete"] == "no" and r["selection"] != "yes" and not is_filtered(r) \
                and reports.category(r, values) == "version" and r["version"] in ("working_paper", "manuscript") \
                and (pipeline.version_allowed(r["version"], values)[0]
                     or (r["version"] == "manuscript" and values.get("allowed_versions") == "manuscripts")):
            r.update(complete="", reason="", checked_at="")
            n += 1
    if n:
        save_rows(project, rows)
    return n


def show_raw(project: Project, files: Optional[List[str]] = None) -> List[dict]:
    """Short list of raw hits (for the scout): title, authors, year, source, URL, excerpt."""
    values = cfg.load_settings(project.project_md)
    hits, errors = all_hits(project, cfg.get_list(values, "search_profiles"))
    if files:
        wanted = {Path(f).name for f in files}
        hits = [h for h in hits if Path(h["raw_ref"].split("#")[0]).name in wanted]
    return [{"title": h["title"], "authors": h["author_line"], "year": h["year"], "source": h["source"],
             "url": h["url"], "excerpt": h["snippet"][:300], "found_in": h["profile"]} for h in hits] + \
        [{"error": e["error"], "file": e["file"]} for e in errors]
