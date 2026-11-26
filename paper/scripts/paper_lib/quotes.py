"""Quote search (find-quote) and closeness to the wording (similarity) in the full texts of sources/.

find-quote: exact search after normalisation (whitespace, dashes, quotation marks, ligatures, hyphenation,
NFKC), then with a small tolerance. A tolerance hit is never "verified" but "manual_check".
Matches across a page break are found too (then both pages count).
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Set, Tuple

from . import csvio, pdftext
from .common import PaperError, Project, read_text, source_changed
from .i18n import t
from .textnorm import normalize_loose, normalize_text, normalize_text_hyphen_kept

TOLERANCE = 0.92         # minimum similarity for a tolerance hit (on loose normalisation)
MIN_QUOTE_CHARS = 12
NGRAM = 8                 # word sequences of this length or longer count as "too close to the original"


def source_row(project: Project, key: str) -> dict:
    for row in csvio.read_rows(project.sources_csv):
        if row.get("key") == key:
            return row
    raise PaperError(t("err.key_not_in_sources", key=key))


def load_pages(project: Project, key: str) -> Tuple[List[dict], dict]:
    row = source_row(project, key)
    md = project.root / (row.get("md_file") or f"sources/{key}.md")
    if not md.is_file():
        raise PaperError(t("err.fulltext_missing", file=project.rel(md)))
    if source_changed(project.root, project.rel(md)):
        # nothing is checked against a full text changed outside the plugin
        raise PaperError(t("err.source_changed", file=project.rel(md)))
    pages = pdftext.split_pages(read_text(md))
    blocked = {int(x) for x in re.findall(r"\d+", row.get("blocked_pages", ""))}
    for p in pages:
        if p["pdf"] in blocked and not p["blocked"]:
            p["blocked"] = t("quotes.blocked_by_check")
    return pages, row


def _windows(words: List[str], n: int):
    for i in range(0, max(1, len(words) - n + 1)):
        yield i, " ".join(words[i:i + n])


def _fuzzy(needle: str, hay: str) -> float:
    """Best similarity of the quote with a word window of similar length (±2 words)."""
    nw, hw = needle.split(), hay.split()
    if not nw or not hw:
        return 0.0
    best = 0.0
    edges = {nw[0], nw[-1]}
    for n in range(max(1, len(nw) - 2), len(nw) + 3):
        for i, window in _windows(hw, n):
            if hw[i] not in edges and (i + n - 1 >= len(hw) or hw[i + n - 1] not in edges):
                continue
            sm = SequenceMatcher(None, needle, window, autojunk=False)
            if sm.real_quick_ratio() < TOLERANCE or sm.quick_ratio() < TOLERANCE:
                continue
            best = max(best, sm.ratio())
            if best >= 0.999:
                return best
    return best


def find_quote(project: Project, key: str, quote: str, pages_cited: Optional[List[str]] = None) -> dict:
    """Result: {status, hits: [{pdf, printed, kind: exact|tolerance, similarity}], hint}.

    status: verified | wrong_page | manual_check | not_found
    """
    pages, row = load_pages(project, key)
    needle = normalize_text(quote).strip(' "')
    if len(needle) < MIN_QUOTE_CHARS:
        return {"status": "manual_check", "hits": [], "hint": t("quotes.too_short")}
    hits: List[dict] = []
    norm_pages = [normalize_text(p["text"]) for p in pages]
    kept_pages = [normalize_text_hyphen_kept(p["text"]) for p in pages]     # the same text, line-end hyphens kept
    for i, page in enumerate(pages):
        if needle in norm_pages[i] or needle in kept_pages[i]:
            hits.append({"pdf": page["pdf"], "printed": page["printed"], "kind": "exact", "similarity": 1.0,
                         "blocked": page["blocked"]})
    if not hits:
        for i in range(len(pages) - 1):
            if needle in norm_pages[i] + " " + norm_pages[i + 1] or needle in kept_pages[i] + " " + kept_pages[i + 1]:
                for page in (pages[i], pages[i + 1]):
                    hits.append({"pdf": page["pdf"], "printed": page["printed"], "kind": "exact", "similarity": 1.0,
                                 "blocked": page["blocked"], "page_break": True})
    if not hits:
        loose = normalize_loose(needle)
        for page in pages:
            score = _fuzzy(loose, normalize_loose(page["text"]))
            if score >= TOLERANCE:
                hits.append({"pdf": page["pdf"], "printed": page["printed"], "kind": "tolerance",
                             "similarity": round(score, 3), "blocked": page["blocked"]})
    quality = row.get("readability", "")
    if not hits:
        if quality != "good":
            return {"status": "manual_check", "hits": [], "hint": t("quotes.not_found_quality", quality=quality)}
        return {"status": "not_found", "hits": [], "hint": t("quotes.not_found")}
    wanted = set(pages_cited or [])
    on_page = [h for h in hits if not wanted or h["printed"] in wanted]
    if any(h["blocked"] for h in on_page):
        return {"status": "manual_check", "hits": hits, "hint": t("quotes.page_blocked")}
    if on_page and all(h["kind"] == "exact" for h in on_page):
        if quality != "good":
            return {"status": "manual_check", "hits": hits, "hint": t("quotes.found_quality", quality=quality)}
        return {"status": "verified", "hits": hits, "hint": ""}
    if on_page:
        return {"status": "manual_check", "hits": hits, "hint": t("quotes.only_tolerance")}
    found = ", ".join(sorted({h["printed"] for h in hits}))
    return {"status": "wrong_page", "hits": hits, "hint": t("quotes.wrong_page", found=found, cited=", ".join(sorted(wanted)))}


# ---------------------------------------------------------------- closeness to the wording

_QUOTED = re.compile(r'„[^“”"]*[“”"]|"[^"]*"|“[^”]*”|\\enquote\{[^}]*\}|»[^«]*«')


def _ngrams(words: List[str], n: int = NGRAM) -> Set[str]:
    return {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}


def source_ngrams(project: Project, key: str) -> Dict[str, Set[str]]:
    """n-grams per printed page."""
    pages, _ = load_pages(project, key)
    return {p["printed"]: _ngrams(normalize_loose(p["text"]).split()) for p in pages}


_CAP = r"[A-ZÄÖÜ][\w'’\-]*"
_NAME_RUN = re.compile(rf"\b{_CAP}(?:\s+(?:(?:of|for|in|and|on|the|to|de|la|des|du|und|für|der|die|das|von)\s+)*{_CAP}){{2,}}")
_ITALIC = re.compile(r"(?<!\*)\*(?!\*)[^*\n]+\*|\\emph\{[^}]*\}|\\textit\{[^}]*\}")


def too_close(sentence: str, src: Dict[str, Set[str]]) -> List[dict]:
    """Word sequences of NGRAM words or more taken literally from the source without quotation marks."""
    unquoted = _QUOTED.sub(" ", sentence)
    unquoted = re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])*\{[^}]*\}|\[@[^\]]*\]|\[(MISSING SOURCE|BELEG FEHLT|OWN:[^\]]*|"
                      r"EIGEN:[^\]]*|RESULT:[^\]]*|ERG:[^\]]*)\]", " ", unquoted)
    # a proper name (several capitalised words, small words between them) or a term in italics is no copied
    # wording (e.g. "Principles for Responsible Investment in Agriculture and Food Systems")
    unquoted = _NAME_RUN.sub(" xnamex ", _ITALIC.sub(" xnamex ", unquoted))
    grams = _ngrams(normalize_loose(unquoted).split())
    hits = []
    for page, page_grams in src.items():
        common = grams & page_grams
        if common:
            hits.append({"page": page, "sequences": sorted(common)[:3], "count": len(common)})
    return hits
