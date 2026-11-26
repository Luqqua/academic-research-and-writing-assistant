"""Step 5: check every supported statement of a chapter.

Order of trust: a script decides what it can decide (verbatim quotes, pages). The checker agent only proposes an
evidence passage for paraphrases and numbers; the script then searches that passage on the cited page. An LLM
verdict alone never gives "verified": a paraphrase becomes "verified" only by the user (accept-claims).

Statuses in claims.csv:
  verified       quote found by the script on the cited page, or confirmed by the user
  passage_found  evidence found by the script on the cited page and judged fitting by the checker; waits for the user
  unclear        evidence partly fitting, or the checker's passage is not in the full text
  unsupported    no evidence, wrong page, unknown source, [MISSING SOURCE]
  manual_check   tables, figures, formulas, medium readability, blocked page, tolerance hit: the user reads it
  unchecked      not checked yet (new or changed sentence)
  own            own analysis ([OWN: ...])
"""

from __future__ import annotations

import json
from typing import Dict, List, Optional

from . import cite, claims, csvio, data, net, registry, settings as cfg, sources as src
from .common import PaperError, Project, append_log, load_json, now_iso, now_precise, read_text, write_text_atomic
from .i18n import t
from .quotes import find_quote

DONE = ("verified", "own")
USER_DECIDES = ("passage_found", "manual_check", "unclear")
VERDICTS = ("fits", "partly", "does_not_fit", "not_found")
TO_CHECKER = ("paraphrase", "number")


def _labels(row: Dict[str, str]) -> List[str]:
    raw, start, end, following, valid = cite.parse_page(row.get("page", ""))
    return cite.CiteItem(row.get("key", ""), raw, start, end, following).page_labels() if raw and valid else []


def _sources(project: Project) -> Dict[str, Dict[str, str]]:
    return {r["key"]: r for r in csvio.read_rows(project.sources_csv) if r.get("key")}


def _set(row: Dict[str, str], status: str, by: str, note: str = "", evidence: str = "", page: str = "") -> None:
    row.update(status=status, checked_by=by, checked_at=now_precise(), note=note)
    if evidence or status in ("unsupported", "unchecked"):
        row.update(evidence=evidence, evidence_page=page)


def _rows(project: Project, chapter: Optional[str]) -> List[Dict[str, str]]:
    return [r for r in csvio.read_rows(project.claims_csv) if not chapter or r.get("chapter_id") == chapter]


# ---------------------------------------------------------------- machine check

def machine_check(project: Project, chapter: Optional[str] = None) -> dict:
    """claims sync, then everything a script can decide. Returns counts and the list for the checker."""
    sync = claims.sync(project, chapter)
    values = cfg.load_settings(project.project_md)
    known = _sources(project)
    from . import datasources
    dsources = {k: v for k, v in datasources.all_sources(project).items() if k not in known}
    rows = csvio.read_rows(project.claims_csv)
    for r in rows:
        # a source found retracted after the check: what rests on it is open again
        if (not chapter or r.get("chapter_id") == chapter) and r.get("key") in known and r.get("status") != "unsupported" \
                and r.get("kind") not in ("result", "own") and csvio.is_retracted(known[r["key"]]):
            r["status"] = "unchecked"
        if (chapter and r.get("chapter_id") != chapter) or r.get("status") != "unchecked":
            continue
        if r["kind"] == "result":
            a_id, _, name = r["key"].partition("/")
            problem = data.marker_problem(project, a_id, name)
            if problem:
                _set(r, "unsupported", "script", problem)
            else:
                res = data.approved_results(project)[a_id][name]
                _set(r, "verified", "script", "", data.format_value(res, values.get("thesis_language", "en")), "")
            continue
        if r["key"] in dsources:
            _check_data_citation(project, r, rows, dsources[r["key"]])
            continue
        if r["key"] not in known:
            _set(r, "unsupported", "script", t("check.unknown_key", key=r["key"]))
            continue
        if csvio.is_retracted(known[r["key"]]):
            _set(r, "unsupported", "script", t("check.retracted", key=r["key"]))
            continue
        if not _labels(r):
            _set(r, "unsupported", "script", t("check.no_page"))
            continue
        if r["kind"] != "quote":
            continue                                               # paraphrase/number: the checker proposes evidence
        res = find_quote(project, r["key"], r["quote_text"], _labels(r))
        on_page = [h for h in res["hits"] if h["printed"] in _labels(r)] or res["hits"]
        page = on_page[0]["printed"] if on_page else ""
        if res["status"] == "verified":
            _set(r, "verified", "script", "", r["quote_text"], page)
        elif res["status"] == "manual_check":
            _set(r, "manual_check", "script", res["hint"], r["quote_text"] if res["hits"] else "", page)
        else:
            _set(r, "unsupported", "script", res["hint"], r["quote_text"] if res["hits"] else "", page)
    csvio.write_schema(project.claims_csv, "claims", rows)
    write_report(project)
    threshold = int(values.get("reapproval_threshold_percent") or 30)
    return {
        "sync": sync,
        "counts": counts(project, chapter),
        "to_checker": to_checker(project, chapter),
        "reapproval": sorted(cid for cid, r in sync.items() if r["share_changed_sentences"] * 100 > threshold),
        "closed": _close_if_nothing_to_check(project, chapter),
    }


def _check_data_citation(project: Project, r: Dict[str, str], rows: List[Dict[str, str]], rec: dict) -> None:
    """A sentence that cites a data source. Its figures come only as references to results; with a result of an
    analysis of this very data source the citation is right by construction; anything else (what the data set
    covers, who keeps it) the user checks against the data source's documentation."""
    from . import datasources
    if r["kind"] == "number":
        _set(r, "unsupported", "script", t("check.data_number"))
        return
    a_ids = {x["key"].partition("/")[0] for x in rows if x.get("kind") == "result"
             and x.get("chapter_id") == r["chapter_id"] and x.get("sentence_hash") == r["sentence_hash"]}
    for a_id in a_ids:
        run_file = data.folder(project, a_id) / "run.json" if data.A_ID.match(a_id) else None
        files = (load_json(run_file).get("data") or {}) if run_file and run_file.is_file() else {}
        if r["key"] in datasources.keys_for_files(project, files):
            _set(r, "verified", "script", "", t("check.data_evidence", a_id=a_id, title=rec.get("title", ""),
                                                 retrieved=rec.get("retrieved", "")), "")
            return
    _set(r, "manual_check", "script", t("check.data_manual", title=rec.get("title", ""), url=rec.get("url", "")))


NOTHING_TO_CHECK = "nothing_to_check"   # same value as state.NOTHING_TO_CHECK


def _close_if_nothing_to_check(project: Project, chapter: Optional[str]) -> List[str]:
    """A chapter without any cited statement and without [MISSING SOURCE] has nothing to check: step 5 is closed
    by the script, without a user input (earlier: it was closed with the bare command as 'input')."""
    from . import state as st
    if not chapter or _rows(project, chapter) or open_claims(project, chapter):
        return []
    target = st.parse_target(f"{chapter}:5")
    if st.check(project).status_of(target) not in ("open", "running", "waiting_for_user"):
        return []
    st.mark_done(project, target, None, info=NOTHING_TO_CHECK)
    return [chapter]


def to_checker(project: Project, chapter: Optional[str] = None) -> List[dict]:
    known = _sources(project)
    return [{"id": r["id"], "chapter": r["chapter_id"], "sentence": r["sentence"], "key": r["key"], "page": r["page"],
             "kind": r["kind"], "fulltext": known[r["key"]].get("md_file", "")}
            for r in _rows(project, chapter)
            if r["status"] == "unchecked" and r["kind"] in TO_CHECKER and r["key"] in known and _labels(r)]


def counts(project: Project, chapter: Optional[str] = None) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for r in _rows(project, chapter):
        out[r["status"] or "unchecked"] = out.get(r["status"] or "unchecked", 0) + 1
    return out


# ---------------------------------------------------------------- checker results

def record_check(project: Project, text: str) -> dict:
    """Store the checker's proposals; the script verifies every evidence passage on the cited page."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise PaperError(t("err.check_json", error=exc))
    entries = data.get("claims", data) if isinstance(data, dict) else data
    if not isinstance(entries, list):
        raise PaperError(t("err.check_format"))
    rows = csvio.read_rows(project.claims_csv)
    by_id = {r["id"]: r for r in rows}
    known = _sources(project)
    report = {"recorded": 0, "skipped": []}
    for e in entries:
        if not isinstance(e, dict) or e.get("verdict") not in VERDICTS:
            raise PaperError(t("err.check_entry", entry=str(e)[:80]))
        r = by_id.get(str(e.get("id", "")))
        if r is None or r["status"] != "unchecked" or r["kind"] not in TO_CHECKER:
            report["skipped"].append(str(e.get("id", "")))
            continue
        reason = str(e.get("reason", "")).strip()
        evidence = str(e.get("evidence", "")).strip()
        if e["verdict"] == "not_found" or not evidence:
            _set(r, "unsupported", "llm", t("check.no_evidence", reason=reason))
        else:
            res = find_quote(project, r["key"], evidence, _labels(r))
            hits = [h for h in res["hits"] if h["printed"] in _labels(r)] or res["hits"]
            page = hits[0]["printed"] if hits else ""
            if res["status"] == "verified":           # find_quote gives "verified" only for good readability
                status = {"fits": "passage_found", "partly": "unclear", "does_not_fit": "unsupported"}[e["verdict"]]
                _set(r, status, "llm", reason, evidence, page)
            elif res["status"] == "wrong_page":
                _set(r, "unsupported", "llm", res["hint"], evidence, page)
            elif res["status"] == "manual_check":
                _set(r, "manual_check", "llm", res["hint"] or reason, evidence, page)
            else:
                _set(r, "unclear", "llm", t("check.evidence_not_in_text", reason=reason))
        report["recorded"] += 1
    csvio.write_schema(project.claims_csv, "claims", rows)
    write_report(project)
    return report


# ---------------------------------------------------------------- decisions of the user

def accept(project: Project, user_input: int, chapter: Optional[str], ids: List[str], all_status: str = "",
           reject: Optional[List[str]] = None) -> dict:
    """The user confirms (verified) or rejects (unsupported) statements; rests on a logged, newer input."""
    item = src.require_input(project, user_input)
    rows = csvio.read_rows(project.claims_csv)
    scope = [r for r in rows if not chapter or r["chapter_id"] == chapter]
    if all_status:
        if all_status not in USER_DECIDES:
            raise PaperError(t("err.accept_status", status=all_status, allowed=", ".join(USER_DECIDES)))
        chosen = [r for r in scope if r["status"] == all_status]
    else:
        by_id = {r["id"]: r for r in scope}
        unknown = [i for i in ids if i not in by_id]
        if unknown:
            raise PaperError(t("err.claim_unknown", ids=", ".join(unknown)))
        chosen = [by_id[i] for i in ids]
    unknown = [i for i in (reject or []) if i not in {r["id"] for r in scope}]
    if unknown:                                     # a typing error in a rejection must not pass unnoticed
        raise PaperError(t("err.claim_unknown", ids=", ".join(unknown)))
    rejected = [r for r in scope if r["id"] in (reject or [])]
    # the same answer a second time (earlier: it said "confirmed: 0" without saying why)
    again = [r for r in chosen + rejected if r.get("input_ref") == str(user_input)]
    chosen, rejected = [r for r in chosen if r not in again], [r for r in rejected if r not in again]
    if not chosen and not rejected:
        before = again or ([r for r in scope if r.get("input_ref") == str(user_input)] if all_status else [])
        if before:
            return {"accepted": [], "rejected": [], "already": len(before)}
        if all_status:
            return {"accepted": [], "rejected": [], "none": all_status}
    wrong = [r["id"] for r in chosen if r["status"] not in USER_DECIDES]
    if wrong:
        raise PaperError(t("err.accept_wrong_status", ids=", ".join(wrong)))
    newest = max((r["checked_at"] for r in chosen + rejected), default="")
    if str(item.get("time", "")) <= newest:
        raise PaperError(t("err.input_older_than_check", n=user_input))
    # "user_all": confirmed in one go, which the statement of own contribution names as such (earlier:
    # it said "110 evidence passages read and confirmed myself" after one "accept all")
    by = "user_all" if all_status else "user"
    for r in chosen:
        r.update(status="verified", checked_by=by, checked_at=now_precise(), input_ref=str(user_input))
    for r in rejected:
        r.update(status="unsupported", checked_by="user", checked_at=now_precise(), input_ref=str(user_input),
                 note=t("check.rejected_by_user"))
    csvio.write_schema(project.claims_csv, "claims", rows)
    # without --chapter the decided statements name their chapters (e.g. "statements in -")
    chapters = chapter or ", ".join(dict.fromkeys(r["chapter_id"] for r in chosen + rejected)) or "-"
    append_log(project.decisions_md, t("log.claims_decided", time=now_iso(), n=user_input,
                                       text=str(item.get("text", ""))[:160], accepted=len(chosen),
                                       rejected=len(rejected), chapter=chapters))
    write_report(project)
    return {"accepted": [r["id"] for r in chosen], "rejected": [r["id"] for r in rejected]}


def open_claims(project: Project, chapter: str) -> List[str]:
    """Reasons why step 5 of a chapter cannot be completed yet (empty = complete)."""
    values = cfg.load_settings(project.project_md)
    files = claims.chapter_files(project, values)
    if chapter not in files:
        return [t("state.file_missing", file=f"04_chapters/{chapter}")]
    current = {r["id"] for r in claims.chapter_claims(chapter, read_text(files[chapter]), values["chapter_format"])}
    stored = {r["id"]: r for r in _rows(project, chapter)}
    if current != set(stored):
        return [t("check.not_synced", chapter=chapter)]
    problems = []
    missing = [r for r in stored.values() if r["note"] == "MISSING SOURCE"]
    if missing:
        problems.append(t("check.missing_sources", n=len(missing)))
    open_ = [r for r in stored.values() if r["status"] not in DONE and r["note"] != "MISSING SOURCE"]
    if open_:
        by: Dict[str, int] = {}
        for r in open_:
            by[r["status"]] = by.get(r["status"], 0) + 1
        problems.append(t("check.open_claims", details=", ".join(f"{t(f'claim.{k}')}: {n}" for k, n in sorted(by.items()))))
    return problems


# ---------------------------------------------------------------- report

def write_report(project: Project) -> None:
    rows = csvio.read_rows(project.claims_csv)
    chapters: Dict[str, List[Dict[str, str]]] = {}
    for r in rows:
        chapters.setdefault(r["chapter_id"], []).append(r)
    lines = [t("report.check_title"), "", t("report.check_note"), ""]
    values = cfg.load_settings(project.project_md)
    files = claims.chapter_files(project, values)
    for cid in files:
        chapters.setdefault(cid, [])
    if not rows and not files:
        lines.append(t("report.none"))
    for cid, items in chapters.items():
        loose = claims.unbacked(read_text(files[cid]), values["chapter_format"]) if cid in files else []
        if loose:
            lines += [f"## {cid}", ""] if not items else []
            note = [t("report.unbacked", n=len(loose)), ""] + [f"- {s_}" for s_ in loose[:12]] + [""]
        else:
            note = []
        if not items:
            lines += note
            continue
        c: Dict[str, int] = {}
        for r in items:
            c[r["status"]] = c.get(r["status"], 0) + 1
        lines += [f"## {cid}", "", ", ".join(f"{t(f'claim.{k}')}: {n}" for k, n in sorted(c.items())), ""]
        todo = [r for r in items if r["status"] not in DONE]
        if not todo:
            lines += [t("report.check_all_done"), ""] + note
            continue
        lines += note
        lines += [t("report.check_table_head"), "|---|---|---|---|---|"]
        cell = lambda s: s.replace("|", "/").replace("\n", " ")  # noqa: E731
        # one line per sentence: a sentence with two citations is two statements, but the user reads it once and
        # sees both passages side by side (earlier: the same sentence stood twice in the report)
        by_sentence: Dict[str, List[Dict[str, str]]] = {}
        for r in todo:
            by_sentence.setdefault(r["sentence"], []).append(r)
        for sentence, group in by_sentence.items():
            ids = " ".join(f"`{r['id']}` " + t(f"claim.{r['status']}") for r in group)
            cites = "; ".join(f"{r['key'] or '–'} {r['page']}".strip() for r in group)
            evidence = " · ".join(
                (t("text.quoted", text=r["evidence"]) + f" ({t('extract.page', page=r['evidence_page'])})"
                 if r["evidence"] else "–") for r in group)
            notes = " · ".join(dict.fromkeys(r["note"] for r in group if r["note"]))
            lines.append(f"| {ids} | {cell(sentence)} | {cites} | {cell(evidence)} | {cell(notes)} |")
        lines.append("")
    write_text_atomic(project.check_report, "\n".join(lines))


# ---------------------------------------------------------------- sources again

def recheck_sources(project: Project, mailto: str = "") -> List[dict]:
    """Retraction check again for every source with a DOI. A network error is 'unknown', never a verdict."""
    rows = csvio.read_rows(project.sources_csv)
    out = []
    changed = False
    for r in rows:
        if not r.get("doi"):
            out.append({"key": r["key"], "retracted": "not_checkable"})
            continue
        reg = registry.check_doi(r["doi"], None, mailto, cache=False)
        flag = reg.get("retracted")
        if flag is None and reg.get("status") == net.OK:
            resp, work = registry.openalex_work(r["doi"], cache=False)
            flag = bool(work.get("is_retracted")) if resp.ok and work else None
        state = "unknown" if flag is None else ("yes" if flag else "no")
        out.append({"key": r["key"], "retracted": state})
        if state == "yes" and not csvio.is_retracted(r):
            r["note"] = (r.get("note", "") + f" {csvio.RETRACTED_MARK} ({now_iso()[:10]})").strip()
            changed = True
    if changed:
        csvio.write_schema(project.sources_csv, "sources", rows)
    return out
