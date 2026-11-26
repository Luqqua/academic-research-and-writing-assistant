"""Check chain for candidates (paper check-candidates) and the shared "complete" verdict (section 6.2).

Order per candidate: citation data (register) -> retraction and locations (Crossref, OpenAlex) ->
fetch full text (published version preferred) -> convert, readability -> version -> page mapping -> verdict.

complete: yes | no | pending. "pending" means: cannot be decided yet (network error, a decision of the user,
or the reading sample is still open). A network error never makes anything valid or invalid.
"""

from __future__ import annotations

import random
from collections import Counter
from typing import Dict, List, Optional, Tuple

from . import bib, candidates as cand, net, pdftext, profiles, registry, settings as cfg, version
from .common import Project, log_crash, now_iso
from .fetch import fetch_pdf
from .i18n import t
from .textnorm import family_from_display, normalize_url

READABILITY_RANK = {"good": 3, "medium": 2, "poor": 1, "scan": 0, "": -1}
VERSION_RANK = {"published": 4, "working_paper": 3, "manuscript": 2, "unclear": 1}
MAX_DOWNLOADS = 3
SAMPLE_PAGES = 3
UNREACHABLE_RUNS = 2


def version_allowed(found: str, values: dict, decision: str = "", pages_match: str = "") -> Tuple[bool, str]:
    rule = values.get("allowed_versions", "working_papers")
    if found == "published":
        return True, ""
    if found == "working_paper":
        if rule == "published_only":
            return False, t("verdict.wp_not_allowed")
        return True, ""
    if found == "manuscript":
        if rule != "manuscripts":
            # say "pages differ" only when they were compared (earlier: said so for papers without published pages)
            return False, t("verdict.manuscript_only") if pages_match == "no" else t("verdict.manuscript_only_note")
        if decision != "manuscript":
            return False, t("verdict.manuscript_confirm")
        return True, ""
    return False, t("verdict.version_unclear_short")


def _rank_result(res: dict) -> Tuple[int, int]:
    return VERSION_RANK.get(res.get("version", ""), 0), READABILITY_RANK.get(res.get("readability", ""), -1)


def evaluate(meta: dict, info: dict, vers: dict, values: dict, decisions: dict, retracted: str,
             reading: Optional[dict], kid: str) -> Dict[str, str]:
    """Shared verdict for candidates and own sources. Returns column values."""
    reasons: List[str] = []
    pending: List[str] = []
    decided = decisions.get("version", "")
    if vers.get("version", "unclear") not in ("unclear", decided):
        # an answer counts only while the plugin cannot tell the version: once it recognises a working paper or an
        # earlier version, an old "cite as the final version" does not make it the published one (earlier: two AGDI working
        # papers, one cited as the book chapter with the working paper's pages)
        decided = ""
    found = decided or vers.get("version", "unclear")
    allowed, why = version_allowed(found, values, decided, vers.get("pages_match", ""))
    if not allowed:
        if found == "unclear" and vers.get("not_published") and values.get("allowed_versions") == "published_only":
            reasons.append(t("verdict.wp_not_allowed"))      # a working paper by register and PDF: no question
        elif found == "unclear":
            pending.append(t("verdict.version_unclear", signals="; ".join(vers.get("signals", [])[:4]), kid=kid))
        else:
            reasons.append(why)
    missing = bib.missing_fields(meta)
    if found == "published" and meta.get("type") == "article" and vers.get("pages_match") == "unknown" \
            and vers.get("doi_in_pdf") and vers.get("journal_in_pdf"):
        missing = [m for m in missing if m != t("field.pages")]   # online journal without page numbers
    if missing:
        reasons.append(t("verdict.citation_incomplete", fields=", ".join(missing)))
    readability = info.get("readability", "")
    if readability == "medium" and decisions.get("blocked_pages"):
        readability = "good"                    # the user blocked the hard pages (review, kind pages)
    if decisions.get("review_reject"):
        reasons.append(t("review.rejected"))
    if READABILITY_RANK.get(readability, -1) < READABILITY_RANK[values.get("min_readability", "good")]:
        label = {"scan": t("verdict.scan"), "poor": t("verdict.unreadable")}.get(readability, t("verdict.limited"))
        reasons.append(f"{label}: {info.get('readability_reason', '')}".rstrip(": "))
    pages_ok = info.get("page_mapping_ok", False) or decisions.get("page_offset") is not None
    if found == "published" and vers.get("pages_match") == "no" and decisions.get("page_offset") is None:
        pages_ok = False
    if not pages_ok:
        reasons.append(t("verdict.pages_unsure", kid=kid))
    if retracted == "yes":
        reasons.append(t("verdict.retracted"))
    elif retracted == "unknown":
        pending.append(t("verdict.retraction_unknown"))
    if not reasons and not pending:
        rc = reading or {}
        if rc.get("status") != "done":
            pending.append(t("verdict.sample_open"))
        elif rc.get("result") == "unreadable":
            reasons.append(t("verdict.sample_unreadable", reason=rc.get("reason", "")))
        elif rc.get("poor") and not decisions.get("reading_accept"):
            poor = t("verdict.sample_poor", bad=len(rc.get("blocked", [])), total=len(rc.get("verdicts", {})))
            (reasons if values.get("source_review", "on") == "off" else pending).append(poor)
    offset = decisions.get("page_offset") if decisions.get("page_offset") is not None else info.get("page_offset")
    return {
        "version": found,
        "version_signals": "; ".join(vers.get("signals", [])),
        "pages_citable": "yes" if pages_ok and allowed else "no",
        # damaged sample, not yet accepted: "medium". Once the user takes it without the blocked pages, only those
        # pages are out; the others are checked as usual (earlier: "medium" made every statement of
        # the source a manual check, 24 of 24, though the answer's card promised only the damaged pages)
        "readability": "medium" if (reading or {}).get("poor") and readability == "good"
        and not decisions.get("reading_accept") else readability,
        "readability_reason": info.get("readability_reason", ""),
        "blocked_pages": ",".join(str(p) for p in sorted(set(info.get("blocked_pages", []))
                                                        | set((reading or {}).get("blocked", []))
                                                        | set(decisions.get("blocked_pages") or []))),
        "page_offset": "" if offset is None else str(offset),
        "complete": "no" if reasons else ("pending" if pending else "yes"),
        "reason": "; ".join(reasons or pending),
    }


# ---------------------------------------------------------------- candidate

def _pdf_urls(detail: dict, oa: Optional[dict]) -> List[Tuple[str, str]]:
    """(url, origin) in order of preference: published version from OpenAlex, hit PDFs, other locations."""
    urls: List[Tuple[str, str]] = []
    locs = (oa or {}).get("locations", [])
    for loc in locs:
        if loc["version"] == "publishedVersion" and loc["pdf_url"]:
            urls.append((loc["pdf_url"], f"OpenAlex ({loc['source'] or 'publishedVersion'})"))
    for hit in detail.get("hits", []):
        link = profiles.web_link(hit.get("pdf_url")) or (hit.get("url", "") if profiles.looks_like_pdf(hit.get("url", ""))
                                                          else "")
        if link:
            urls.append((link, f"hit {hit.get('profile')}"))
    for loc in locs:
        if loc["version"] != "publishedVersion" and loc["pdf_url"]:
            urls.append((loc["pdf_url"], f"OpenAlex ({loc['version'] or 'location'})"))
    seen, out = set(), []
    for url, origin in urls:
        key = normalize_url(url)
        if key not in seen:
            seen.add(key)
            out.append((url, origin))
    return out


def _from_published_location(url: str, oa: Optional[dict]) -> bool:
    key = normalize_url(url or "")
    return bool(key) and any(loc.get("version") == "publishedVersion" and normalize_url(loc.get("pdf_url") or "") == key
                             for loc in (oa or {}).get("locations", []))


def _retracted(reg: dict, oa_status: str, oa: Optional[dict]) -> str:
    if reg.get("retracted") or (oa or {}).get("retracted"):
        return "yes"
    if reg.get("register") in ("econbiz", "user") and not (reg.get("meta") or {}).get("doi"):
        return "not_checkable"                 # without DOI there is no retraction register
    if reg.get("register") and oa_status in (net.OK, net.NOT_FOUND):
        return "no"
    return "unknown"


def meta_columns(meta: dict) -> Dict[str, str]:
    where = meta.get("journal") or meta.get("booktitle") or meta.get("publisher") or meta.get("institution") or ""
    volume_issue = meta.get("volume", "") + (f"({meta['issue']})" if meta.get("issue") else "")
    if meta.get("type") == "working_paper":
        volume_issue = " ".join(x for x in (meta.get("series", ""), meta.get("number", "")) if x)
    return {"type": meta.get("type", ""), "doi": meta.get("doi", ""), "isbn": meta.get("isbn", ""),
            "title": meta.get("title", "") + (f": {meta['subtitle']}" if meta.get("subtitle") else ""),
            "authors": bib.display_names(meta.get("authors", [])), "year": str(meta.get("year") or ""),
            "journal_or_publisher": where, "volume_issue": volume_issue, "pages": meta.get("pages", "")}


def _resolve(row: Dict[str, str], detail: dict, mailto: str) -> dict:
    hits = detail.get("hits", [])
    decisions = detail.get("decisions", {})
    first_author = next((h["first_author"] for h in hits if h.get("first_author")), "") or family_from_display(
        (row.get("hit_authors") or "").split(",")[0])
    year = int(row["hit_year"]) if row.get("hit_year", "").isdigit() else None
    hint = {"title": row["hit_title"], "first_author": first_author, "year": year}
    if decisions.get("meta_user"):
        # citation data the user checked against the title page (review, kind meta)
        return registry._result(registry.UNIQUE, decisions["meta_user"], [], "user", None, found_by="user")
    if (decisions.get("cite_as") or {}).get("econbiz_id"):
        # the user chose to cite the free working paper (review, kind cite_as): its own catalogue record
        eb = registry.econbiz_record(decisions["cite_as"]["econbiz_id"])
        if eb["status"] == net.OK:
            eb.update(status=registry.UNIQUE, found_by="user_working_paper")
        return eb
    if decisions.get("meta_doi"):
        reg = registry.check_doi(decisions["meta_doi"], hint, mailto)
        if reg["status"] in (net.OK, registry.MISMATCH):
            reg["status"] = registry.UNIQUE            # chosen by the user
        return reg
    reg = registry.resolve_meta(row["hit_title"], first_author, year, row.get("doi", ""), mailto)
    econbiz_id = next((h.get("id") for h in hits if h.get("profile") == "econbiz" and h.get("id")), "")
    # An OpenAlex entry without DOI found by its title alone is weaker than the library's own record of the hit
    # (earlier: an AGDI working paper became a "report" of the Ludwig-Maximilians-Universität, the host of
    # the MPRA archive, and passed under "published only")
    weak = reg["status"] == registry.UNIQUE and reg.get("found_by") == "openalex_title" \
        and not (reg.get("meta") or {}).get("doi")
    if weak and econbiz_id:
        eb = registry.econbiz_record(econbiz_id)
        if eb["status"] == net.OK and not registry.compare(eb["meta"], hint):
            eb.update(status=registry.UNIQUE, differences=[])
            return eb
    if reg["status"] == net.NOT_FOUND and econbiz_id:
        # Grey literature without DOI: the ZBW library catalogue is the register.
        eb = registry.econbiz_record(econbiz_id)
        if eb["status"] == net.OK:
            diffs = registry.compare(eb["meta"], hint)
            eb.update(status=registry.UNIQUE if not diffs else registry.MISMATCH, differences=diffs)
        if eb["status"] != net.NOT_FOUND:
            reg = eb
    return reg


def _identify_by_pdf(project: Project, kid: str, detail: dict, row: Dict[str, str], mailto: str) -> Optional[dict]:
    """No register entry for the hit: load its free PDF and look for a DOI, SSRN or arXiv number or ISBN printed in
    it. Such an identifier counts only if its register entry fits the hit (title, first author, year). The loaded
    PDF is kept as the candidate's full text."""
    if not _pdf_urls(detail, None):
        return None
    best = _download(project, kid, detail, None, {}, detail.get("decisions", {}), row)
    if best is None:
        return None
    first_author = next((h["first_author"] for h in detail.get("hits", []) if h.get("first_author")), "")
    year = int(row["hit_year"]) if row.get("hit_year", "").isdigit() else None
    hint = {"title": row["hit_title"], "first_author": first_author, "year": year}
    reg = registry.resolve_by_identifiers(best.get("text_start", "") + "\n" + best.get("header_text", ""), hint, mailto)
    detail["fulltext"] = best          # also without identifier: the user can check the citation against it (review)
    return reg


def _download(project: Project, kid: str, detail: dict, oa: Optional[dict], meta: dict, decisions: dict,
              row: Dict[str, str]) -> Optional[dict]:
    """Tries the PDF locations; keeps the best (version, readability). None if no PDF could be used."""
    pdf_path = project.inbox_dir / f"{kid}.pdf"
    md_path = project.inbox_dir / f"{kid}.md"
    best, attempts = None, []
    for url, origin in _pdf_urls(detail, oa)[:MAX_DOWNLOADS]:
        tmp = project.inbox_dir / f"{kid}.download.pdf"
        res = fetch_pdf(url, tmp)
        attempt = {"url": url, "origin": origin, "status": res["status"], "reason": res.get("reason", ""),
                   "published": _from_published_location(url, oa), "code": res.get("code")}
        attempts.append(attempt)
        if res["status"] != "ok":
            if tmp.exists():
                tmp.unlink()
            continue
        tmp_md = project.inbox_dir / f"{kid}.download.md"
        info = pdftext.convert(tmp, tmp_md, kid, decisions.get("page_offset"))
        if not info.get("ok"):
            attempt.update(status="broken", reason=info.get("reason", ""))
        else:
            vers = version.detect(info, meta, _from_published_location(url, oa))
            attempt.update(version=vers["version"], readability=info["readability"], sha256=res["sha256"])
            if best is None or _rank_result(attempt) > _rank_result(best):
                tmp.replace(pdf_path)
                tmp_md.replace(md_path)
                best = dict(attempt, info={k: v for k, v in info.items() if k not in ("text_start", "header_text")},
                            text_start=info["text_start"], header_text=info["header_text"])
        for p in (tmp, tmp_md):
            if p.exists():
                p.unlink()
        if best and best["version"] in ("published", "working_paper") and best["readability"] == "good":
            break
    detail["downloads"] = attempts
    if best is not None:
        return best
    states = {a["status"] for a in attempts}
    # A publisher's free copy that answers 403 to the plugin (e.g. Edward Elgar) usually opens in the browser.
    blocked = [a for a in attempts if _browser_only(a)]
    if not attempts:
        row.update(fulltext_status="no_pdf", complete="no", reason=t("verdict.no_free_fulltext"))
    elif states == {"network_error"}:
        row.update(fulltext_status="network_error", complete="pending", reason=t("verdict.fulltext_network"))
    elif states == {"unreachable"}:
        # the address no longer exists. Only counted while the internet works: offline, every address looks like this
        runs = int(detail.get("unreachable_runs", 0)) + (1 if net.online() else 0)
        detail["unreachable_runs"] = runs
        gone = runs >= UNREACHABLE_RUNS
        row.update(fulltext_status="no_access" if gone else "network_error", complete="no" if gone else "pending",
                   reason=t("verdict.host_gone") if gone else t("verdict.host_unknown"))
    elif blocked:
        row.update(fulltext_status="blocked", complete="no", pdf_source=blocked[0]["url"],
                   reason=t("verdict.browser_only", why=blocked[0]["reason"], kid=kid))
    else:
        state = "no_access" if "no_access" in states else ("broken" if "broken" in states else "no_pdf")
        row.update(fulltext_status=state, complete="no",
                   reason=t("verdict.no_free_fulltext_why", why="; ".join(a["reason"] for a in attempts if a["reason"])))
    return None


def check_candidate(project: Project, row: Dict[str, str], values: dict, mailto: str = "",
                    refetch: bool = False) -> Dict[str, str]:
    kid = row["kid"]
    detail = cand.detail_load(project, kid)
    decisions = detail.get("decisions", {})
    row["checked_at"] = now_iso()

    # 1. citation data
    reg = _resolve(row, detail, mailto)
    if reg["status"] == net.NOT_FOUND:
        reg = _identify_by_pdf(project, kid, detail, row, mailto) or reg
    detail["register"] = {k: v for k, v in reg.items() if k != "crossref_raw"}
    if reg.get("crossref_raw"):
        detail["register_raw"] = reg["crossref_raw"]
    status = net.OK if reg["status"] == registry.UNIQUE else reg["status"]
    row["meta_status"] = status
    done = lambda: (cand.detail_save(project, kid, detail), row)[1]  # noqa: E731
    if decisions.get("review_reject") and status != net.OK:
        # "none of them" on a choice of register entries: decided, not open (earlier: the hit stayed
        # "not checked to the end" for good)
        row.update(complete="no", reason=t("review.rejected"))
        return done()
    if status == net.NETWORK_ERROR:
        row.update(complete="pending", reason="; ".join(reg.get("differences", [])))
        return done()
    if status == registry.AMBIGUOUS:
        choices = "; ".join(registry.candidate_label(c) for c in reg.get("candidates", []))
        row.update(complete="pending", reason=t("verdict.ambiguous", kid=kid, choices=choices))
        return done()
    if status == registry.MISMATCH:
        row.update(complete="no", reason=t("verdict.register_mismatch", diffs="; ".join(reg["differences"])))
        return done()
    if status != net.OK:
        row.update(complete="no", reason=t("verdict.no_register_entry"))
        return done()
    meta = reg["meta"]
    detail["meta"] = meta
    row.update(meta_columns(meta))
    if meta.get("type") not in cfg.get_list(values, "source_types"):
        row.update(complete="no", reason=cand.FILTER_MARK + t("filter.type", type=meta.get("type")))
        return done()

    # 2. retraction, locations, citation counts
    oa, oa_status = None, net.NOT_FOUND
    if meta.get("doi"):
        oa_resp, work = registry.openalex_work(meta["doi"])
        oa_status = oa_resp.status
        if oa_resp.ok and work:
            oa = registry.openalex_summary(work)
            if meta.get("type") == "article":
                oa["venue"] = registry.openalex_venue(work)        # a signal for the quality of the journal
            detail["openalex"] = oa
            row["openalex_id"] = oa["openalex_id"]
            row["cited_by"] = str(max(int(row.get("cited_by") or 0), oa["cited_by"]))
        elif oa_resp.status == net.NETWORK_ERROR:
            detail["openalex_error"] = oa_resp.message
    retracted = _retracted(reg, oa_status, oa)
    row["retracted"] = retracted
    if retracted == "yes":
        row.update(complete="no", reason=t("verdict.retracted"))
        return done()

    # 3. full text
    pdf_path = project.inbox_dir / f"{kid}.pdf"
    md_path = project.inbox_dir / f"{kid}.md"
    best = detail.get("fulltext") if (pdf_path.is_file() and not refetch) else None
    if best is None:
        best = _download(project, kid, detail, oa, meta, decisions, row)
        if best is None:
            return done()
        detail["fulltext"] = best
    from . import review
    if review.drop_outdated(detail):
        # a review decision made on another PDF counts no more; check again without it, the case is shown anew
        cand.detail_save(project, kid, detail)
        return check_candidate(project, row, values, mailto, False)
    info = dict(best["info"], text_start=best.get("text_start", ""), header_text=best.get("header_text", ""))
    if decisions.get("page_offset") is not None and (info.get("page_offset") != decisions["page_offset"]
                                                     or not info.get("page_mapping_ok")):
        # also when the offset is the one the plugin found itself but on too few pages (Springer: half of them)
        info = pdftext.convert(pdf_path, md_path, kid, decisions["page_offset"])
    vers = version.detect(info, meta, _from_published_location(best.get("url", ""), oa or detail.get("openalex")))
    detail["version"] = vers
    row.update(meta_columns(meta))                       # an article number found in the check
    row.update(fulltext_status="scan" if info["readability"] == "scan" else "ok", pdf_source=best["url"])
    row.update(evaluate(meta, info, vers, values, decisions, retracted, detail.get("reading_check"), kid))
    browser = published_in_browser(detail)
    if browser and row["complete"] == "no" and row["version"] in ("manuscript", "unclear"):
        # Only a manuscript could be loaded, but the published version is free in the browser (e.g. Wiley
        # with bot protection): point the user to it instead of only saying "manuscript".
        row.update(fulltext_status="blocked", pdf_source=browser,
                   reason=row["reason"] + "; " + t("verdict.published_in_browser"))
    return done()


def _browser_only(attempt: dict) -> bool:
    return attempt["status"] == "blocked" or (attempt["status"] == "no_access" and bool(attempt.get("published"))
                                              and attempt.get("code") in (403, 405, 406))


def published_in_browser(detail: dict) -> str:
    """Address of a free published version the plugin could not load itself (bot protection, 403), or ""."""
    for a in detail.get("downloads", []):
        if a.get("published") and _browser_only(a):
            return a["url"]
    return ""


# Found only there: a lead for the list "get it yourself", never checked by the plugin on its own (earlier: 26 Google
# Scholar hits, none usable; drafts and ResearchGate files made most borderline cases).
LIST_ONLY = ("scholarmcp",)


def services(row: Dict[str, str]) -> List[str]:
    """The search services that found a candidate, e.g. ["econbiz", "openalex"]."""
    return [p.strip() for p in row.get("found_in", "").replace("|", ",").split(",") if p.strip()]


def list_only(row: Dict[str, str]) -> bool:
    found = services(row)
    return bool(found) and all(p in LIST_ONLY for p in found)


def has_free_link(row: Dict[str, str]) -> bool:
    return bool(profiles.web_link(row.get("hit_pdf_url")) or profiles.looks_like_pdf(row.get("hit_url", "")))


def _order(row: Dict[str, str]) -> Tuple[int, int, int]:
    """Rated first by relevance, a known free link before none, then the most cited."""
    return (-int(row["relevance"] or 0), 0 if has_free_link(row) else 1, -int(row["cited_by"] or 0))


def _fair(rows: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Takes turns between the search services, each in its own best order (earlier: sorted by
    citations, the 24 hits only CORE had came last and fell behind the limit of 30 without ever being checked)."""
    groups: Dict[str, List[Dict[str, str]]] = {}
    for r in sorted(rows, key=_order):
        groups.setdefault((services(r) or ["-"])[0], []).append(r)
    queues = sorted(groups.values(), key=lambda g: _order(g[0]))
    out: List[Dict[str, str]] = []
    while any(queues):
        for q in queues:
            if q:
                out.append(q.pop(0))
    return out


def usable_count(project: Project, rows: List[Dict[str, str]], values: dict) -> int:
    return sum(1 for r in rows if r["kid"].startswith("c") and not cand.is_filtered(r)
               and (r["complete"] == "yes" or awaits_reading(project, r, values)))


# What the user decides while a long check runs (paper skip, confirm, review decide, a rating): never overwritten by it.
USER_FIELDS = ("selection", "selection_no", "key", "relevance", "relevance_reason", "key_source")


def _save_merged(project: Project, row: Dict[str, str]) -> List[Dict[str, str]]:
    """Stores the result of one check into the current candidates.csv: the other rows and the user's fields stay as
    they are now (earlier: a run of several minutes wrote back the list as it was at its start, so a
    hit skipped meanwhile came back). Returns the rows as stored."""
    fresh = cand.load_rows(project)
    for r in fresh:
        if r["kid"] == row["kid"]:
            keep = {f: r[f] for f in USER_FIELDS}
            row.update(keep)
            r.update(row)
            break
    fresh = _fold_duplicate(fresh, row)
    cand.save_rows(project, fresh)
    return fresh


def _fold_duplicate(rows: List[Dict[str, str]], row: Dict[str, str]) -> List[Dict[str, str]]:
    """A hit that the check shows to be a work already in the list (the register gives it the same DOI, the titles
    match) is folded into that row instead of standing twice (earlier: EconBiz had Borras/Seufert 2016
    twice, once with a cut-off DOI; both became the same borderline case, two questions for one work). Only a hit
    the user has not chosen or taken; its raw hits and its rating go to the other row."""
    from .textnorm import TITLE_MATCH, title_similarity
    if not row.get("doi") or row["selection"] in ("yes", "chosen") or row["key"] or not row["kid"].startswith("c"):
        return rows
    title = row["title"] or row["hit_title"]
    other = next((r for r in rows if r["kid"] != row["kid"] and r["kid"].startswith("c") and r["checked_at"]
                  and r["doi"].lower() == row["doi"].lower()
                  and title_similarity(title, r["title"] or r["hit_title"]) >= TITLE_MATCH), None)
    if other is None:
        return rows
    refs = other["raw_ref"].split(" | ")
    other["raw_ref"] = " | ".join(refs + [x for x in row["raw_ref"].split(" | ") if x and x not in refs])
    services = [s.strip() for s in other["found_in"].split(",") if s.strip()]
    other["found_in"] = ", ".join(services + [s.strip() for s in row["found_in"].split(",")
                                              if s.strip() and s.strip() not in services])
    if row["relevance"] != "" and (other["relevance"] == "" or int(row["relevance"]) > int(other["relevance"])):
        other.update(relevance=row["relevance"], relevance_reason=row["relevance_reason"])
    return [r for r in rows if r["kid"] != row["kid"]]


def check_all(project: Project, kids: Optional[List[str]] = None, mailto: str = "", refetch: bool = False,
              progress=None, free_only: bool = False, limit: Optional[int] = None, until: Optional[int] = None,
              rated_only: bool = False) -> dict:
    """Checks the given candidates, or all open ones in a useful order, taking turns between the search services.
    free_only: only candidates with a known free link (the check before the rating); rated_only: only rated ones
    (after the rating: the relevant hits that were skipped before for lack of a free link, or are still open after
    a network error; earlier: five relevant hits stayed at 'network error' for good); limit: at most this many;
    until: stop once this many are usable (complete, or waiting only for the reading sample). One run instead of many
    small rounds (e.g. six). Hits only Google Scholar found are never checked unless named."""
    values = cfg.load_settings(project.project_md)
    rows = cand.load_rows(project)
    todo = [r for r in rows if (kids and r["kid"] in kids) or (
        not kids and r["complete"] in ("", "pending") and not cand.is_filtered(r) and r["selection"] != "yes"
        and r["kid"].startswith("c") and not list_only(r))]
    if not kids:
        if free_only:
            todo = [r for r in todo if has_free_link(r)]
        if rated_only:
            todo = [r for r in todo if r["relevance"] != ""]
        todo = _fair(todo)
        if limit:
            todo = todo[:limit]
    checked: List[Dict[str, str]] = []
    failed: List[str] = []
    for i, row in enumerate(todo, start=1):
        if until and usable_count(project, rows, values) >= until:
            break
        if progress:
            progress(i, len(todo), row)
        try:
            check_candidate(project, row, values, mailto, refetch)
        except Exception:                                  # noqa: BLE001 - one hit's error must not stop the rest
            log = log_crash(f"check of {row['kid']}")
            row.update(complete="pending", checked_at="", reason=t("verdict.check_failed", log=log or "-"))
            failed.append(row["kid"])
        checked.append(row)
        rows = _save_merged(project, row)      # save after every candidate (long runs)
    summary = {"checked": len(checked), "usable": usable_count(project, rows, values), "failed": failed}
    for key in ("yes", "no", "pending"):
        summary[key] = sum(1 for r in checked if r["complete"] == key)
    # "usable" in every count means the same: complete, or waiting only for the user's choice and the reading sample
    # (e.g. "complete: 0" next to "55 usable for the AI")
    waiting = sum(1 for r in checked if r["complete"] == "pending" and awaits_reading(project, r, values))
    summary.update(usable_checked=summary["yes"] + waiting, open_checked=summary["pending"] - waiting)
    from . import reports
    summary["reasons"] = dict(Counter(reports.category(r, values) for r in checked if r["complete"] == "no"))
    return summary


# ---------------------------------------------------------------- reading sample (stage 2)

def awaits_reading(project: Project, row: Dict[str, str], values: dict) -> bool:
    """True if only the reading sample is missing: with a readable sample the candidate would be complete."""
    if row.get("complete") != "pending":
        return False
    detail = cand.detail_load(project, row["kid"])
    if (detail.get("reading_check") or {}).get("status") == "done" or not detail.get("meta") \
            or not (detail.get("fulltext") or {}).get("info"):
        return False
    if not (project.inbox_dir / f"{row['kid']}.md").is_file():
        return False
    result = evaluate(detail["meta"], detail["fulltext"]["info"], detail.get("version") or {}, values,
                      detail.get("decisions", {}), row.get("retracted", ""), {"status": "done", "result": "readable"},
                      row["kid"])
    return result["complete"] == "yes"


def reading_pending(project: Project) -> List[str]:
    """Candidates for the reader agent: from the search only those the user chose (the sample follows the
    selection), own sources always (the user put them there)."""
    values = cfg.load_settings(project.project_md)
    return [r["kid"] for r in cand.load_rows(project) if (awaits_reading(project, r, values)
            and (r["kid"].startswith("o") or r["selection"] == "chosen")) or _own_waits_for_sample(project, r)]


def _own_waits_for_sample(project: Project, row: Dict[str, str]) -> bool:
    """An own source whose page numbering waits for the user: the sample comes first."""
    if not row["kid"].startswith("o") or row["complete"] != "pending":
        return False
    detail = cand.detail_load(project, row["kid"])
    return bool(detail.get("pages_wait_for_sample")) and (detail.get("reading_check") or {}).get("status") != "done" \
        and (project.inbox_dir / f"{row['kid']}.md").is_file()

def sample_pages(project: Project, kid: str) -> dict:
    """Page 1 and three more content pages (derived from the ID, so repeatable).

    Every page goes into its own file in 02_literature/inbox/sample/. Only these files may be read by the
    reader agent (gate_read).
    """
    md = project.inbox_dir / f"{kid}.md"
    if not md.is_file():
        return {"kid": kid, "pages": [], "files": []}
    pages = [p for p in pdftext.split_pages(md.read_text(encoding="utf-8")) if p["text"].strip()]
    if not pages:
        return {"kid": kid, "pages": [], "files": []}
    rest = pages[1:]
    chosen = [pages[0]] + sorted(random.Random(kid).sample(rest, min(SAMPLE_PAGES, len(rest))), key=lambda p: p["pdf"])
    folder = project.sample_dir
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob(f"{kid}_p*.md"):
        old.unlink()
    files = []
    for page in chosen:
        path = folder / f"{kid}_p{page['pdf']}.md"
        path.write_text(f"<!-- {kid}, PDF page {page['pdf']} -->\n\n{page['text']}\n", encoding="utf-8")
        files.append(project.rel(path))
    return {"kid": kid, "pages": [p["pdf"] for p in chosen], "files": files}


def record_reading(project: Project, kid: str, verdicts: Dict[int, Tuple[str, str]]) -> dict:
    """Store the reader's verdicts. Can only downgrade: a damaged page (partial or unreadable) is blocked; the source
    is unreadable only if every sample page is (README check 11; earlier: one rotated table among
    four sample pages threw out the whole source, though the other pages were fine). If more than half of the sample
    is damaged, the other pages are no better than a guess (e.g. 3 of 4, still "good"): the user
    is asked (review, kind reading)."""
    detail = cand.detail_load(project, kid)
    blocked = sorted(p for p, (v, _) in verdicts.items() if v in ("partial", "unreadable"))
    unreadable = [(p, r) for p, (v, r) in verdicts.items() if v == "unreadable"]
    detail["reading_check"] = {
        "status": "done", "time": now_iso(),
        "verdicts": {str(p): {"verdict": v, "reason": r} for p, (v, r) in verdicts.items()},
        "blocked": blocked,
        "result": "unreadable" if verdicts and len(unreadable) == len(verdicts) else ("partial" if blocked else "readable"),
        "poor": len(blocked) * 2 > len(verdicts),
        "reason": "; ".join(t("verdict.page_reason", page=p, reason=r) for p, r in unreadable),
    }
    cand.detail_save(project, kid, detail)
    return detail["reading_check"]
