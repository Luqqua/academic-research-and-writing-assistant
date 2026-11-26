"""A signal for the quality of journals, from OpenAlex (earlier: the chapter on South Sudan rested only on
articles with no citations from questionable journals, and nothing said so).

The signal is a note, never a verdict: an open-access journal that is not in the Directory of Open Access Journals
(DOAJ), or a journal outside the core list of the Leiden Ranking (CWTS) with an h-index under 10. Shown in the
selection list, the literature list and the panel; in step 3 a chapter whose sources all carry it is named.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from . import candidates as cand, csvio
from .common import Project
from .i18n import t

LOW_H = 10


def of_candidate(project: Project, kid: str) -> Optional[dict]:
    if not kid:
        return None
    return ((cand.detail_load(project, kid).get("openalex") or {}).get("venue")) or None


def doubts(venue: Optional[dict]) -> List[str]:
    """The weak signals of a journal, in words; empty if none (or nothing known)."""
    if not venue:
        return []
    out = []
    if venue.get("is_oa") and not venue.get("is_in_doaj"):
        out.append(t("venue.not_in_doaj"))
    h = venue.get("h_index")
    if not venue.get("is_core") and isinstance(h, (int, float)) and h < LOW_H:
        out.append(t("venue.low_h", h=int(h)))
    return out


def note(project: Project, kid: str) -> str:
    """"Weak quality signals for <journal> (OpenAlex): ..." or empty."""
    venue = of_candidate(project, kid)
    reasons = doubts(venue)
    return t("venue.weak", name=venue.get("name") or "?", reasons="; ".join(reasons)) if reasons else ""


def weak_sources(project: Project) -> Dict[str, str]:
    """{key: note} of the sources taken over whose journal carries weak signals."""
    out = {}
    for r in csvio.read_rows(project.sources_csv):
        if r.get("key") and r.get("type") == "article":
            text = note(project, r.get("kid", ""))
            if text:
                out[r["key"]] = text
    return out


def chapters_on_weak_sources(project: Project) -> Dict[str, List[str]]:
    """{chapter ID: its sources} for every chapter whose assigned sources all come from journals with weak signals."""
    weak = weak_sources(project)
    if not weak:
        return {}
    known = {r["key"] for r in csvio.read_rows(project.sources_csv) if r.get("key")}
    per: Dict[str, List[str]] = {}
    for row in csvio.read_rows(project.assignment_csv):
        if row.get("chapter_id") and row.get("key") in known:
            per.setdefault(row["chapter_id"], []).append(row["key"])
    return {cid: keys for cid, keys in per.items() if keys and all(k in weak for k in keys)}
