"""Version check (section 6.4): is the PDF the version the citation describes?

Result: published | manuscript | working_paper | unclear, with the signals that led to it.
Based only on the PDF (text, headers/footers, printed pages) and the citation data.
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from .i18n import t
from .pdftext import author_in_text, title_in_text
from .textnorm import normalize_loose

MANUSCRIPT_MARKERS = [
    (r"accepted\s+manuscript", "Accepted Manuscript"),
    (r"author'?s?\W+(accepted\s+)?(manuscript|version)", "Author's version"),
    (r"\bpre-?print\b", "Preprint"),
    (r"this\s+version\s*:", "This version:"),
    (r"\bdraft\b", "Draft"),
    (r"do\s+not\s+(cite|quote|circulate)", "Do not cite"),
    (r"not\s+for\s+(citation|quotation)", "Not for citation"),
    (r"submitted\s+to\b", "Submitted to"),
    (r"under\s+review", "Under review"),
    (r"manuskriptfassung|vorabfassung", "Manuskriptfassung"),
]
WP_MARKERS = [
    (r"working\s+paper(\s+series)?", "Working Paper"),
    (r"discussion\s+paper", "Discussion Paper"),
    (r"arbeitspapier|diskussionspapier", "Arbeitspapier"),
    (r"\bnber\b", "NBER"),
    (r"\biza\b", "IZA"),
    (r"\bssrn\b|ssrn\.com", "SSRN"),
    (r"\bcesifo\b", "CESifo"),
    (r"\bzew\b", "ZEW"),
]


# The cover sheet a repository puts in front of a file (EconStor: "Suggested Citation: Asongu, ... (2014) : <title>,
# AGDI Working Paper, No. WP/14/038, ..."). It says what the file is, whatever register entry the hit was matched to.
COVER_CITATION = re.compile(r"suggested\s+citation\s*:(.{0,700}?)(?:this\s+version\s+is\s+available|"
                            r"standard-nutzungsbedingungen|terms\s+of\s+use|$)", re.I | re.S)


def repository_cover(text: str) -> Optional[dict]:
    """{year, working_paper} from a repository's cover sheet, or None without one."""
    m = COVER_CITATION.search(text or "")
    if not m:
        return None
    cite = " ".join(m.group(1).split())
    year = re.search(r"\((\d{4})\)", cite)
    return {"year": int(year.group(1)) if year else None,
            "working_paper": any(re.search(pat, cite, re.I) for pat, _ in WP_MARKERS)}


def _find(patterns, text: str) -> List[str]:
    return [t("version.note", label=label) for pat, label in patterns if re.search(pat, text, re.I)]


def page_range(pages: str) -> Tuple[Optional[int], Optional[int]]:
    m = re.match(r"^\s*(\d+)\s*(?:-+|–)\s*(\d+)\s*$", pages or "")
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.match(r"^\s*(\d+)\s*$", pages or "")
    return (int(m.group(1)), None) if m else (None, None)


def cover_pages(info: dict, first: Optional[int], last: Optional[int]) -> int:
    """How many sheets stand in front of the article: the PDF starts one or two pages before the register's first
    page, these pages print no number of their own, and the rest is exactly the article (first to last page)."""
    found = info.get("first_page")
    if first is None or last is None or found is None or not info.get("page_mapping_ok"):
        return 0
    k = first - found
    numbered = set(info.get("numbered") or [])
    if k not in (1, 2) or not numbered or info.get("last_page") != last \
            or info.get("pdf_pages", 0) - k != last - first + 1 or numbered & set(range(1, k + 1)):
        return 0
    return k


def detect(info: dict, meta: dict, published_location: bool = False) -> dict:
    """info: result of pdftext.convert; meta: citation data (register or user file); published_location: OpenAlex
    lists the address the PDF came from as the published version.

    Result: {version, signals[], pages_match (yes/no/unknown), title_in_pdf, author_in_pdf, doi_in_pdf, journal_in_pdf}
    """
    text = info.get("text_start", "") + "\n" + info.get("header_text", "")
    signals: List[str] = []
    title_ok = title_in_text(meta.get("title", ""), text) if meta.get("title") else False
    author_ok = bool(meta.get("authors")) and author_in_text(meta["authors"][0]["family"], text)
    if not title_ok:
        signals.append(t("version.title_missing"))
    if not author_ok:
        signals.append(t("version.author_missing"))
    manuscript = _find(MANUSCRIPT_MARKERS, text)
    wp = _find(WP_MARKERS, text)
    if info.get("line_numbers"):
        manuscript.append(t("version.line_numbers"))
    doi = (meta.get("doi") or "").lower()
    doi_in_pdf = bool(doi) and doi in text.lower()
    journal = meta.get("journal", "")
    journal_in_pdf = bool(journal) and normalize_loose(journal) in normalize_loose(text)

    first, last = page_range(meta.get("pages", ""))
    article_number = bool(re.match(r"^Article\s", meta.get("pages", "") or ""))
    if first is not None and last is None and meta.get("type") == "article" and first != info.get("first_page") \
            and info.get("first_page") == 1 and info.get("page_mapping_ok") and (info.get("pdf_pages") or 0) >= 2 \
            and doi_in_pdf and journal_in_pdf and title_ok and author_ok and not manuscript and not wp:
        # A single number while the publisher's PDF counts from 1 is an article number (MDPI: registers list "12" for
        # Land 7(1), article 12, as the page). The citation says so from now on.
        meta["pages"] = f"Article {first}"
        first, article_number = None, True
    pages_match = "unknown"
    if first is not None and info.get("first_page") is not None:
        expected_len = (last - first + 1) if last else None
        same_start = info["first_page"] == first
        same_len = expected_len is None or abs(info["pdf_pages"] - expected_len) <= 2
        cover = cover_pages(info, first, last)
        if cover:
            # one or two sheets in front of the article (Taylor & Francis "To cite this article", a repository's
            # cover): the article itself starts and ends on the printed pages of the register (earlier: the publisher's
            # PDF of Journal of Peasant Studies articles counted as a manuscript)
            same_start = same_len = True
            signals.append(t("version.cover_pages", n=cover))
        pages_match = "yes" if same_start and same_len and info.get("page_mapping_ok") else "no"
        if pages_match == "yes":
            signals.append(t("version.pages_match", first=first, last=last or "?"))
        else:
            signals.append(t("version.pages_differ", found=f"{info['first_page']}–{info.get('last_page')}",
                             expected=meta.get("pages")))
    if doi_in_pdf:
        signals.append(t("version.doi_in_pdf"))
    if journal_in_pdf:
        signals.append(t("version.journal_in_pdf"))
    signals += manuscript + wp

    kind = meta.get("type")
    if not title_ok or not author_ok:
        version = "unclear"
    elif kind == "article":
        if manuscript and pages_match != "yes":
            version = "manuscript"
        elif pages_match == "yes" and not manuscript:
            version = "published"
        elif pages_match == "yes" and manuscript:
            version = "unclear"            # pages fit, but a manuscript note: the user decides
        elif wp or pages_match == "no":
            version = "manuscript"         # working paper version of a published article
        elif pages_match == "unknown" and doi_in_pdf and journal_in_pdf and published_location:
            # An online journal without page numbers (e.g. Internet Policy Review): the publisher's PDF
            # with DOI and journal name, no manuscript note, and OpenAlex names this file as the published version.
            version = "published"
            signals.append(t("version.published_location"))
        elif pages_match == "unknown" and doi_in_pdf and journal_in_pdf and first is None and article_number \
                and info.get("page_mapping_ok") and info.get("first_page") == 1:
            # Article number instead of pages (Elsevier, PLOS): there is no page range to compare; the DOI and the
            # journal name in the PDF, no manuscript note and pages that count from 1 are the signs of the publisher's PDF
            version = "published"
            signals.append(t("version.article_number"))
        else:
            version = "unclear"
    elif kind == "working_paper":
        version = "working_paper" if (wp or not manuscript) and info.get("page_mapping_ok") else "unclear"
    elif kind in ("book", "book_chapter", "report"):
        if manuscript:
            version = "manuscript"
        elif wp:
            cover = repository_cover(text)
            year = meta.get("year")
            if cover and cover["working_paper"] and (kind == "book_chapter" or (
                    cover["year"] and str(year or "").isdigit() and cover["year"] != int(year))):
                # The repository's cover sheet names a working paper, but the citation is a chapter in an edited book
                # or a book of another year: the file is an earlier version, its text and pages may differ (earlier:
                # AGDI Working Paper of 2014 offered as the IGI book chapter of 2015, and the user
                # was asked whether to cite it as the final version)
                version = "manuscript"
                signals.append(t("version.cover_working_paper", year=cover["year"] or "?"))
            else:
                # a series of working papers, registered as a book or report (earlier: World Bank
                # Policy Research Working Paper 10389 passed as a published book under "published only"): the user
                # decides
                version = "unclear"
        elif kind == "book_chapter" and first is not None:
            version = "published" if pages_match == "yes" else "unclear"
        else:
            version = "published" if info.get("page_mapping_ok") else "unclear"
    else:
        version = "unclear"
    # Not a published version, whatever else stays unclear: the register files it as a working paper (or in a series
    # of working papers) and the PDF says so itself. Under "published only" this is enough to leave it out without a
    # question (earlier: FAO "WORKING PAPER No. 52" was asked, with "cite as the final version" as one
    # of the answers).
    series = " ".join(str(meta.get(f) or "") for f in ("series", "journal", "volume"))
    not_published = bool(wp) and title_ok and (kind == "working_paper" or _find(WP_MARKERS, series) != [])
    return {"version": version, "signals": signals, "pages_match": pages_match, "title_in_pdf": title_ok,
            "author_in_pdf": author_ok, "doi_in_pdf": doi_in_pdf, "journal_in_pdf": journal_in_pdf,
            "not_published": not_published and version != "published"}
