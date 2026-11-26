"""Decisions of the user about a candidate (paper decide ...). Each one is logged in logs/decisions.md.

meta <kid> <doi>        ambiguous register hit: choose one of the offered entries
version <kid> <value>   unclear version or manuscript: published | working_paper | manuscript
pages <kid> [value]     confirm the page mapping: printed page = PDF page + offset. Without a value: what the user is
                        to look at. The value is the offset the plugin proposed from the page numbers it read, or two
                        samples the user read in the PDF ("12:3,60:51" = PDF page 12 shows printed 3, page 60 shows 51);
                        every other number is refused (earlier: any number was accepted)
"""

from __future__ import annotations

import re
from typing import List, Optional

from . import candidates as cand, pipeline, settings as cfg, sources
from .common import PaperError, Project, append_log, now_iso
from .i18n import t
from .textnorm import normalize_doi

VERSIONS = ("published", "working_paper", "manuscript")
MIN_EVIDENCE = 2            # printed numbers that agree before the plugin proposes a mapping
SAMPLE = re.compile(r"^\s*(\d+)\s*[:=]\s*(\d+)\s*$")


def _info(project: Project, kid: str) -> dict:
    info = (cand.detail_load(project, kid).get("fulltext") or {}).get("info") or {}
    if not info:
        raise PaperError(t("err.decide_no_fulltext", kid=kid))
    return info


def _proposal(info: dict) -> Optional[dict]:
    auto = info.get("page_auto") or {}
    evidence = auto.get("evidence") or []
    if auto.get("offset") is not None and len(evidence) >= MIN_EVIDENCE:
        return {"offset": auto["offset"], "evidence": evidence}
    return None


def _shown(evidence: List[dict], n: int = 4) -> str:
    step = max(1, len(evidence) // n)
    return "; ".join(t("decide.evidence", pdf=e["pdf"], printed=e["printed"]) for e in evidence[::step][:n])


def sample_pages(info: dict) -> List[int]:
    """Two PDF pages far apart: the first and last of a short document, otherwise two with good text from the second
    and the second-last quarter."""
    n = int(info.get("pdf_pages") or 0)
    if n <= 6:
        return sorted({1, n}) if n else []
    good = [q["pdf"] for q in info.get("page_quality", []) if q.get("quality") == "good" and 2 <= q["pdf"] <= n - 1] \
        or list(range(2, n))
    first = min(good, key=lambda p: abs(p - round(n * 0.25)))
    second = min((p for p in good if abs(p - first) >= 3), key=lambda p: abs(p - round(n * 0.75)), default=None)
    return sorted({first, second}) if second else sorted({first, min(n - 1, first + 3)})


def pages_help(project: Project, kid: str) -> dict:
    """What the user has to look at to confirm the page mapping of a source (shown by `paper decide pages <kid>`)."""
    info = _info(project, kid)
    proposal = _proposal(info)
    if proposal:
        return {"kid": kid, "mode": "confirm", "offset": proposal["offset"], "evidence": proposal["evidence"],
                "text": t("decide.help_confirm", kid=kid, evidence=_shown(proposal["evidence"]),
                          offset=proposal["offset"])}
    pages = sample_pages(info)
    a, b = pages[0], pages[-1]
    return {"kid": kid, "mode": "samples", "sample_pages": pages,
            "text": t("decide.help_samples", kid=kid, a=a, b=b, n=info.get("pdf_pages"))}


def _confirmed_offset(info: dict, value: str, said: str) -> int:
    """The offset the user confirmed, checked against what the plugin read from the PDF."""
    proposal = _proposal(info)
    value = (value or "").strip()
    if re.fullmatch(r"-?\d+", value):
        if proposal is None:
            raise PaperError(t("err.decide_pages_samples"))
        if int(value) != proposal["offset"]:
            raise PaperError(t("err.decide_offset_contradicts", offset=proposal["offset"],
                               evidence=_shown(proposal["evidence"])))
        return int(value)
    samples = [SAMPLE.match(x) for x in re.split(r"\s*[,;]\s*", value) if x]
    if len(samples) < 2 or not all(samples):
        raise PaperError(t("err.decide_offset"))
    pairs = [(int(m.group(1)), int(m.group(2))) for m in samples]
    n = int(info.get("pdf_pages") or 0)
    spread = min(3, max(1, n - 1))
    if any(not 1 <= pdf <= n or printed < 1 for pdf, printed in pairs) \
            or max(p for p, _ in pairs) - min(p for p, _ in pairs) < spread:
        raise PaperError(t("err.decide_pages_sample_range", n=n, spread=spread))
    said_numbers = set(re.findall(r"\d+", said))
    if any(str(x) not in said_numbers for pair in pairs for x in pair):
        raise PaperError(t("err.decide_pages_not_said"))
    offsets = {printed - pdf for pdf, printed in pairs}
    if len(offsets) != 1:
        raise PaperError(t("err.decide_pages_samples_differ"))
    offset = offsets.pop()
    if proposal is not None and offset != proposal["offset"]:
        raise PaperError(t("err.decide_offset_contradicts", offset=proposal["offset"],
                           evidence=_shown(proposal["evidence"])))
    return offset


def decide(project: Project, kind: str, kid: str, value: str, user_input: Optional[str] = None, mailto: str = "") -> dict:
    """Every kind rests on a logged input that is newer than the check that raised the question (earlier: meta and
    version were taken without any input, unlike the same decision in `paper review decide`)."""
    from .inputs import require_input
    if kind == "pages" and not user_input:
        raise PaperError(t("err.decide_pages_input"))
    rows = cand.load_rows(project)
    row = next((r for r in rows if r["kid"] == kid), None)
    if row is None:
        raise PaperError(t("err.candidate_unknown", kid=kid))
    item = require_input(project, user_input, after=row.get("checked_at", ""), what=kid)
    if row["selection"] == "yes":
        raise PaperError(t("err.decide_taken", kid=kid, key=row["key"]))
    detail = cand.detail_load(project, kid)
    decisions = detail.setdefault("decisions", {})
    values = cfg.load_settings(project.project_md)
    if kind == "meta":
        if value == "none":                               # none of the entries: the user does not want this hit
            sources.skip(project, [kid], int(user_input))
            return {"kid": kid, "decision": t("decide.meta_none"), "complete": row["complete"], "reason": row["reason"]}
        doi = normalize_doi(value)
        offered = {c["doi"] for c in (detail.get("register") or {}).get("candidates", [])}
        if doi not in offered:
            raise PaperError(t("err.decide_meta_offered", offered=", ".join(sorted(offered)) or "-"))
        decisions["meta_doi"] = doi
        text = t("decide.meta", doi=doi)
    elif kind == "version":
        if value not in VERSIONS:
            raise PaperError(t("err.decide_version_value", allowed=", ".join(VERSIONS)))
        found = (detail.get("version") or {}).get("version", "")
        if found not in ("unclear", "manuscript") and not decisions.get("version"):     # an earlier answer can be corrected
            raise PaperError(t("err.decide_version_found", found=found or "-"))
        if found == "manuscript" and value != "manuscript":
            raise PaperError(t("err.decide_version_manuscript"))
        if value == "manuscript" and values["allowed_versions"] != "manuscripts":
            raise PaperError(t("err.decide_version_setting"))
        decisions["version"] = value
        text = t("decide.version", value=value)
    elif kind == "pages":
        if not (project.inbox_dir / f"{kid}.md").is_file() and not kid.startswith("o"):
            raise PaperError(t("err.decide_no_fulltext", kid=kid))
        offset = _confirmed_offset(_info(project, kid), value, str(item.get("text", "")))
        decisions["page_offset"] = offset
        text = t("decide.pages", offset=offset, first=1 + offset)
    else:
        raise PaperError(t("err.decide_kind"))
    decisions["time"] = now_iso()
    cand.detail_save(project, kid, detail)
    append_log(project.decisions_md, t("log.decision", time=now_iso(), kid=kid, text=text,
                                       input=t("log.input_ref", n=user_input)))
    if kid.startswith("o"):
        report = sources.import_own(project, mailto=mailto)
        result = next((r for r in report if r.get("kid") == kid), {})
        return {"kid": kid, "decision": text, "result": result.get("result", "")}
    pipeline.check_candidate(project, row, values, mailto)
    cand.save_rows(project, rows)
    return {"kid": kid, "decision": text, "complete": row["complete"], "reason": row["reason"]}
