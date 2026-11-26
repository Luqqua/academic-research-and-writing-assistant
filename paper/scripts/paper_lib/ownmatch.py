"""Own PDFs without a citation file: the plugin looks for the citation itself instead of asking the user for it.

Earlier: the user put PDFs of sources from the literature list into own_sources/ and had to type their
citations (abbreviated journal names, missing authors) although DOI and checked citation data were known already.

Order (the first sure hit counts, an unsure one is not taken):
  list   the first two pages name the DOI, or title and first author, of exactly one hit of the search whose
         citation was checked (candidates.csv / detail "meta")
  doi    a DOI, SSRN/arXiv number or ISBN on the first two pages leads to a register entry whose title and first
         author are on those pages too (a DOI cited in the text or a reference list is not the PDF's own)
Nothing else is guessed. If neither works, the user is asked for the missing details (own.no_citation).
The citation always comes from the register (Crossref, OpenAlex, the national library), never from the PDF text.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Dict, Optional

from . import candidates as cand, net, pdftext, registry
from .common import Project
from .textnorm import normalize_loose

LIST, DOI = "list", "doi"
CHECKED = ("ok", "unique")


def first_pages(pdf: Path) -> str:
    """Text of the first two pages and the running heads (what a title page and an imprint carry)."""
    with tempfile.TemporaryDirectory() as tmp:
        info = pdftext.convert(pdf, Path(tmp) / "x.md", "x")
    if not info.get("ok"):
        return ""
    return info.get("text_start", "") + "\n" + info.get("header_text", "")


def _phrase_in(phrase: str, text: str) -> bool:
    """The words of phrase, one after the other, as whole words in text (case, accents and punctuation ignored)."""
    p = normalize_loose(phrase)
    return bool(p) and f" {p} " in f" {normalize_loose(text)} "


def fits(meta: dict, text: str) -> bool:
    """The whole title and the whole family name of the first author stand on the first pages. Stricter than the
    version check (70 % of the title words anywhere, last word of the name): that let a PDF about land grabbing match
    "The Effects of Neocolonialism on Africa's Development" because the family name "John" occurs in any text (test on
    the real own sources). A source that is not recognised is only asked for, a wrong one would be cited."""
    if not meta.get("title") or not meta.get("authors"):
        return False
    return _phrase_in(meta["title"], text) and _phrase_in(meta["authors"][0]["family"], text)


def names_any(meta: dict, text: str) -> bool:
    """The title or the first author's family name stands on the first pages: a citation that has neither belongs to
    another work (earlier: a wrong citation file was taken for "another version" because its pages differed)."""
    author = meta["authors"][0]["family"] if meta.get("authors") else ""
    return _phrase_in(meta.get("title") or "", text) or _phrase_in(author, text)


def from_list(project: Project, text: str) -> Optional[dict]:
    """The one hit of the search (checked citation) that this PDF is. None if there is none or there are several."""
    found = []
    for row in cand.load_rows(project):
        if not row["kid"].startswith("c") or row["selection"] == "yes" or row["meta_status"] not in CHECKED:
            continue
        meta = cand.detail_load(project, row["kid"]).get("meta")
        if meta and fits(meta, text):
            found.append((row["kid"], meta))
    return {"meta": found[0][1], "how": LIST, "kid": found[0][0]} if len(found) == 1 else None


def from_identifiers(text: str, mailto: str = "") -> Optional[dict]:
    """A register entry found through an identifier on the first pages, only if title and first author fit them.
    If none was found and a register could not be reached, the answer is {"unreachable": True}: that is no "not found"
    (earlier: with the network down the user was told the citation had no DOI and was asked for details)."""
    ids = registry.identifiers_in_text(text)
    dois = ids["doi"] + [f"10.2139/ssrn.{n}" for n in ids["ssrn"]] + [f"10.48550/arxiv.{n}" for n in ids["arxiv"]]
    unreachable = False
    for doi in dois[:4]:
        res = registry.check_doi(doi, {}, mailto)
        if res["status"] == net.OK and res.get("meta") and fits(res["meta"], text):
            return {"meta": res["meta"], "how": DOI}
        unreachable = unreachable or res["status"] == net.NETWORK_ERROR
    for isbn in ids["isbn"][:2]:
        res = registry.check_isbn(isbn, {})
        if res["status"] == net.OK and res.get("meta") and fits(res["meta"], text):
            return {"meta": res["meta"], "how": DOI}
        unreachable = unreachable or res["status"] == net.NETWORK_ERROR
    return {"unreachable": True} if unreachable else None


def identify(project: Project, pdf: Path, mailto: str = "") -> Optional[Dict[str, object]]:
    text = first_pages(pdf)
    if not text.strip():
        return None
    listed = from_list(project, text)
    if listed:
        return _own_doi_instead(listed, text, mailto) or listed
    return from_identifiers(text, mailto)


def _own_doi_instead(listed: dict, text: str, mailto: str) -> Optional[dict]:
    """Earlier: a browser printout of Schoneveld 2017 ("Host country governance and the African land
    rush", DOI printed on its first page) was taken for the search hit "Land rush" by Borras and Franco 2025: the two
    words of that title stand inside the real title, and Borras is cited on the first pages. The DOI printed first on
    the pages is the PDF's own; if it belongs to another register entry that fits the pages (whole title, first
    author), that entry is the PDF, not the hit. Otherwise (no DOI, the hit's own DOI, a cited one) the hit stands."""
    first = registry.identifiers_in_text(text)["doi"][:1]
    if not first or first[0] == registry.normalize_doi((listed["meta"].get("doi") or "")):
        return None
    res = registry.check_doi(first[0], {}, mailto)
    if res["status"] == net.OK and res.get("meta") and fits(res["meta"], text):
        return {"meta": res["meta"], "how": DOI}
    return None
