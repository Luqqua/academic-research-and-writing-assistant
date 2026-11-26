"""Citation data from registers: Crossref (title search, DOI), OpenAlex (locations, versions, retractions,
citations), DNB SRU and Open Library (ISBN), EconBiz catalogue (grey literature without DOI).

Metadata only comes from here or from the user's citation file, never from a model's memory.
Results always carry a status: ok | mismatch | not_found | network_error (unique | ambiguous for the title
search). network_error is never the same as not_found.
"""

from __future__ import annotations

import html

import re
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional, Tuple

from . import net
from .common import load_secret
from .i18n import t
from .textnorm import (
    TITLE_MATCH, article_pages, family_from_display, family_key, normalize_doi, normalize_loose, same_family,
    title_similarity,
    to_int, year_matches, year_of,
)

CROSSREF = "https://api.crossref.org"
OPENALEX = "https://api.openalex.org"
DNB_SRU = "https://services.dnb.de/sru/dnb"
ECONBIZ = "https://api.econbiz.de/v1"
OPENLIBRARY = "https://openlibrary.org"
SEARCH_ROWS = 5

MISMATCH, UNIQUE, AMBIGUOUS = "mismatch", "unique", "ambiguous"

_CROSSREF_TYPES = {
    "journal-article": "article", "book": "book", "monograph": "book", "edited-book": "book", "reference-book": "book",
    "book-chapter": "book_chapter", "book-section": "book_chapter", "book-part": "book_chapter",
    "proceedings-article": "book_chapter", "proceedings": "book",          # a paper in conference proceedings
    "posted-content": "working_paper", "report": "report", "report-series": "report", "dataset": "data",
}
OPENALEX_TYPES = {"article": "article", "book": "book", "book-chapter": "book_chapter", "preprint": "working_paper",
                  "report": "report", "dataset": "data"}


def mailto_default() -> str:
    return load_secret("crossref_mailto", "PAPER_CROSSREF_MAILTO")


def openalex_key() -> str:
    return load_secret("openalex_api_key", "PAPER_OPENALEX_KEY")


_TEXT_FIELDS = ("title", "subtitle", "journal", "booktitle", "publisher", "place", "series", "institution")


def empty_meta(**values) -> dict:
    meta = {"type": "other", "authors": [], "editors": [], "title": "", "subtitle": "", "year": None, "years": [],
            "journal": "", "volume": "", "issue": "", "pages": "", "booktitle": "", "publisher": "", "place": "",
            "edition": "", "series": "", "number": "", "institution": "", "doi": "", "isbn": "", "url": "",
            "abstract": "", "note": ""}
    meta.update(values)
    # registers deliver HTML entities ("Finance &amp; Banking"; e.g. "&amp;amp;" in the paper)
    for name in _TEXT_FIELDS:
        if isinstance(meta.get(name), str) and "&" in meta[name]:
            meta[name] = html.unescape(html.unescape(meta[name]))
    for person in (meta.get("authors") or []) + (meta.get("editors") or []):
        for part in ("family", "given"):
            if isinstance(person.get(part), str) and "&" in person[part]:
                person[part] = html.unescape(person[part])
    return meta


def _years(*date_objs) -> List[int]:
    years = []
    for obj in date_objs:
        try:
            y = obj["date-parts"][0][0]
        except (TypeError, KeyError, IndexError):
            continue
        if y and int(y) not in years:
            years.append(int(y))
    return years


# ---------------------------------------------------------------- Crossref

# Series that registers list as journal articles, books or reports, but that publish working papers (IMF; World Bank
# Policy Research Working Papers, ISSN 1813-9450).
WORKING_PAPER_DOI = ("10.5089/", "10.1596/1813-9450")
WORKING_PAPER_SERIES = {"10.1596/1813-9450": ("Policy Research Working Paper", "World Bank")}
_LABELLED_TYPES = ("article", "book", "book_chapter", "working_paper", "report")


def candidate_label(c: dict) -> str:
    """One entry of a choice between register entries, with what tells them apart (e.g. two DOIs
    with the same title and year, and the user could not choose without looking them up)."""
    where = c.get("journal") or ""
    if c.get("volume"):
        where += f" {c['volume']}" + (f"({c['issue']})" if c.get("issue") else "")
    details = [t(f"source_type.{c['type']}") if c.get("type") in _LABELLED_TYPES else "", where.strip(),
               t("selection.pages", pages=c["pages"]) if c.get("pages") else "", str(c.get("year") or "")]
    # what it is first, the DOI last: the user tells the entries apart by kind, place and year, not by a DOI
    # (e.g. "10.2139/ssrn.2586628 (Working Paper, 2015)" was not understood)
    shown = ", ".join(d for d in details if d)
    return f"{shown} · DOI {c['doi']}" if shown else f"DOI {c['doi']}"


# A book series among the container titles of a chapter (IGI Global lists the series first: "Advances in Finance,
# Accounting, and Economics", then the book).
SERIES_TITLE = re.compile(r"^(advances\s+in|lecture\s+notes|studies\s+in|contributions\s+to|progress\s+in|"
                          r"(springer|palgrave|routledge|elgar)\b.*\b(series|studies)\b)|\bbook\s+series\b|"
                          r"\bseries$", re.I)
# A footnote mark after a title ("... smallholder livelihoods*")
FOOTNOTE_MARK = re.compile(r"\s*[*\u2020\u2021]+\s*$")


def _book_and_series(titles: List[str]) -> Tuple[str, str]:
    """(book title, series) from the container titles of a chapter."""
    titles = [x for x in titles if x]
    books = [x for x in titles if not SERIES_TITLE.search(x)]
    series = [x for x in titles if SERIES_TITLE.search(x)]
    if books:
        return books[0], (series[0] if series else "")
    return (titles[0] if titles else ""), ""


def _clean_title(value: str) -> str:
    return FOOTNOTE_MARK.sub("", re.sub(r"<[^>]+>", "", value or ""))


def crossref_to_meta(m: dict) -> dict:
    kind = _CROSSREF_TYPES.get(m.get("type", ""), "other")
    first = lambda key: (m.get(key) or [""])[0] if isinstance(m.get(key), list) else (m.get(key) or "")  # noqa: E731
    people = lambda key: [{"family": a.get("family") or a.get("name", ""), "given": a.get("given", "")}  # noqa: E731
                          for a in m.get(key, []) or []]
    years = _years(m.get("published-print"), m.get("issued"), m.get("published-online"), m.get("published"))
    print_year = _years(m.get("published-print"))
    # Journal articles are cited with the year of the printed issue.
    year = (print_year or years or [None])[0] if kind == "article" else (years or [None])[0]
    institution = ""
    if m.get("institution"):
        inst = m["institution"]
        institution = (inst[0] if isinstance(inst, list) else inst).get("name", "")
    containers = m.get("container-title") or []
    book, series = _book_and_series(containers if isinstance(containers, list) else [containers])
    return _working_paper_series(_ssrn(empty_meta(
        type=kind, authors=people("author"), editors=people("editor"),
        title=_clean_title(first("title")), subtitle=_clean_title(first("subtitle")),
        year=year, years=years, journal=first("container-title") if kind == "article" else "",
        volume=m.get("volume", ""), issue=m.get("issue", ""), pages=_pages(kind, (m.get("page") or "").replace("–", "-"), m.get("article-number") or ""),
        booktitle=book if kind == "book_chapter" else "", series=series if kind == "book_chapter" else "",
        publisher=m.get("publisher", ""),
        place=m.get("publisher-location", ""), edition=str(m.get("edition-number") or ""), institution=institution,
        doi=normalize_doi(m.get("DOI", "")), isbn=re.sub(r"[^0-9Xx]", "", first("ISBN")),
        abstract=re.sub(r"<[^>]+>", " ", m.get("abstract", "") or "").strip())))


SSRN_DOI = re.compile(r"^10\.2139/ssrn\.(\d+)$")


def _working_paper_series(meta: dict) -> dict:
    doi = meta.get("doi") or ""
    if not doi.startswith(WORKING_PAPER_DOI):
        return meta
    meta.update(type="working_paper", journal="", volume="", issue="")
    for prefix, (series, institution) in WORKING_PAPER_SERIES.items():
        if doi.startswith(prefix):
            m = re.search(r"-(\d+)$", doi)
            meta.update(series=series, number=m.group(1) if m else meta.get("number", ""),
                        institution=meta.get("institution") or institution)
    return meta


def _ssrn(meta: dict) -> dict:
    """Crossref and OpenAlex list SSRN papers as articles of the 'SSRN Electronic Journal'. SSRN is a preprint
    server: such a paper is a working paper with the SSRN number (earlier: Martens 2021 and
    Farrell & Klemperer 2006 were rejected as 'manuscripts of a published article')."""
    m = SSRN_DOI.match(meta.get("doi") or "")
    if m:
        meta.update(type="working_paper", journal="", volume="", issue="", series="SSRN Working Paper",
                    number=m.group(1), institution=meta.get("institution") or "SSRN")
    return meta


def crossref_retraction(m: dict) -> bool:
    """Retraction according to Crossref: 'updated-by' (or 'update-to' in the notice) of type retraction/withdrawal."""
    for upd in (m.get("updated-by") or []) + (m.get("relation", {}).get("is-retracted-by") or []):
        if str(upd.get("type", "")).lower() in ("retraction", "withdrawal", "removal") or "id" in upd:
            return True
    return False


def crossref_work(doi: str, mailto: str = "", cache: bool = True) -> Tuple[net.Response, Optional[dict]]:
    url = f"{CROSSREF}/works/{urllib.parse.quote(doi, safe='/')}"
    if mailto:
        url += "?" + urllib.parse.urlencode({"mailto": mailto})
    resp, data = net.get_json(url, mailto=mailto, cache=cache)
    message = data.get("message") if isinstance(data, dict) else None
    if resp.ok and not isinstance(message, dict):
        return net.Response(net.NETWORK_ERROR, resp.code, message=t("registry.unexpected", name="Crossref")), None
    return resp, message


def crossref_search(title: str, author: str = "", year: Optional[int] = None,
                    mailto: str = "") -> Tuple[net.Response, List[dict]]:
    query = " ".join(x for x in (title, author, str(year or "")) if x)
    params = {"query.bibliographic": query, "rows": SEARCH_ROWS}
    if mailto:
        params["mailto"] = mailto
    resp, data = net.get_json(f"{CROSSREF}/works?" + urllib.parse.urlencode(params), mailto=mailto)
    items = data.get("message", {}).get("items", []) if isinstance(data, dict) else []
    return resp, items


def with_book_editors(meta: dict, mailto: str = "") -> dict:
    """A chapter whose register entry names no editors gets those of its book: Crossref keeps them on the book's own
    record, found by the chapter's ISBN (e.g. Nolte et al. 2022 in "Land Tenure Security and
    Sustainable Development" stood in the bibliography without its editors, which APA 7 requires). Only a book whose
    title is the chapter's book title; on any failure the entry stays as it was."""
    if meta.get("type") != "book_chapter" or meta.get("editors") or not meta.get("isbn") or not meta.get("booktitle"):
        return meta
    for kind in ("book", "edited-book"):
        params = {"filter": f"isbn:{meta['isbn']},type:{kind}", "rows": 3}
        if mailto:
            params["mailto"] = mailto
        resp, data = net.get_json(f"{CROSSREF}/works?" + urllib.parse.urlencode(params), mailto=mailto)
        items = data.get("message", {}).get("items", []) if resp.ok and isinstance(data, dict) else []
        for item in items:
            book = crossref_to_meta(item)
            if book["editors"] and title_similarity(meta["booktitle"], book["title"], book["subtitle"]) >= TITLE_MATCH:
                meta["editors"] = book["editors"]
                return meta
    return meta


# ---------------------------------------------------------------- OpenAlex

def _with_key(url: str, params: dict) -> str:
    if openalex_key():
        params["api_key"] = openalex_key()
    return url + ("?" + urllib.parse.urlencode(params) if params else "")


def _masked(url: str) -> str:
    return url.replace(openalex_key(), "***") if openalex_key() else url


def _wait_text(seconds: float) -> str:
    if seconds <= 0:
        return t("registry.wait_unknown")
    if seconds >= 5400:
        return t("registry.wait_hours", n=round(seconds / 3600))
    if seconds >= 90:
        return t("registry.wait_minutes", n=round(seconds / 60))
    return t("registry.wait_seconds", n=max(1, round(seconds)))


def _key_note(resp: net.Response) -> None:
    """Says what OpenAlex said: with a key the key's own budget or limit, without a key the small free pool shared by
    everyone on the network (earlier: the key never reached the server, the plugin called it a used-up
    daily limit and the user's own budget was untouched)."""
    if resp.code not in (401, 403, 429):
        return
    wait = _wait_text(net.retry_after(resp.headers))
    try:
        detail = str(resp.json().get("message") or "")[:300]
    except (ValueError, AttributeError, UnicodeDecodeError):
        detail = ""
    if openalex_key():
        resp.message = t("registry.openalex_key_refused", code=resp.code, wait=wait, detail=detail)
    else:
        resp.message = t("registry.openalex_no_key", wait=wait)


def openalex_work(doi: str, cache: bool = True) -> Tuple[net.Response, Optional[dict]]:
    resp, data = net.get_json(_with_key(f"{OPENALEX}/works/doi:{urllib.parse.quote(doi, safe='/')}", {}), cache=cache)
    _key_note(resp)
    return resp, data if isinstance(data, dict) else None


def openalex_summary(work: dict) -> dict:
    """What the version check and key sources need."""
    locations = []
    for loc in work.get("locations") or []:
        locations.append({
            "version": loc.get("version") or "",
            "pdf_url": loc.get("pdf_url") or "",
            "landing_page_url": loc.get("landing_page_url") or "",
            "is_oa": bool(loc.get("is_oa")),
            "license": loc.get("license") or "",
            "source": (loc.get("source") or {}).get("display_name", "") if loc.get("source") else "",
        })
    return {
        "openalex_id": (work.get("id") or "").rsplit("/", 1)[-1],
        "retracted": bool(work.get("is_retracted")),
        "cited_by": int(work.get("cited_by_count") or 0),
        "referenced_works": [w.rsplit("/", 1)[-1] for w in work.get("referenced_works") or []],
        "locations": locations,
        "biblio": work.get("biblio") or {},
        "abstract": abstract_from_index(work.get("abstract_inverted_index")),
    }


VENUE_FIELDS = "display_name,type,is_in_doaj,is_core,is_oa,summary_stats,works_count,host_organization_name"


def openalex_venue(work: dict) -> Optional[dict]:
    """The journal of a work's primary location with what OpenAlex knows of it: in the DOAJ, in the core list of the
    Leiden Ranking (CWTS), open access, h-index, mean citations of its last two years (one request per journal,
    cached). None for anything but a journal. Earlier: a chapter rested only on articles from
    questionable journals, and nothing said so."""
    src = (work.get("primary_location") or {}).get("source") or {}
    sid = (src.get("id") or "").rsplit("/", 1)[-1]
    if not sid or (src.get("type") or "journal") != "journal":
        return None
    venue = {"id": sid, "name": src.get("display_name") or "", "is_in_doaj": bool(src.get("is_in_doaj")),
             "is_core": bool(src.get("is_core")), "is_oa": bool(src.get("is_oa")), "h_index": None,
             "mean_citedness_2yr": None, "works_count": None}
    resp, data = net.get_json(_with_key(f"{OPENALEX}/sources/{sid}", {"select": VENUE_FIELDS}))
    _key_note(resp)
    if resp.ok and isinstance(data, dict):
        stats = data.get("summary_stats") or {}
        venue.update(name=data.get("display_name") or venue["name"], is_in_doaj=bool(data.get("is_in_doaj")),
                     is_core=bool(data.get("is_core")), is_oa=bool(data.get("is_oa")), h_index=stats.get("h_index"),
                     mean_citedness_2yr=stats.get("2yr_mean_citedness"), works_count=data.get("works_count"))
    return venue


def abstract_from_index(index) -> str:
    """OpenAlex stores abstracts as {word: [positions]}; this restores the text."""
    if not isinstance(index, dict):
        return ""
    words = {}
    for word, positions in index.items():
        for pos in positions or []:
            if isinstance(pos, int):
                words[pos] = word
    return " ".join(words[i] for i in sorted(words))


def _pages(kind: str, pages: str, article_number: str = "") -> str:
    return article_pages(pages, article_number) if kind == "article" else pages


def openalex_to_meta(w: dict) -> dict:
    src = ((w.get("primary_location") or {}).get("source") or {})
    biblio = w.get("biblio") or {}
    first, last = biblio.get("first_page") or "", biblio.get("last_page") or ""
    kind = OPENALEX_TYPES.get(w.get("type", ""), "other")
    authors = [a.get("author", {}).get("display_name", "") for a in w.get("authorships") or []]
    return _working_paper_series(_ssrn(empty_meta(
        type=kind, authors=[{"family": family_from_display(a), "given": " ".join(a.split()[:-1])} for a in authors],
        title=w.get("title") or w.get("display_name") or "", year=w.get("publication_year"),
        years=[w["publication_year"]] if w.get("publication_year") else [],
        journal=src.get("display_name", "") if kind == "article" else "", volume=biblio.get("volume") or "",
        issue=biblio.get("issue") or "", pages=_pages(kind, f"{first}-{last}" if first and last else first),
        publisher=src.get("host_organization_name", "") or "", doi=normalize_doi(w.get("doi", "")))))


# fields a search hit needs (keeps answers small: no abstract index, no reference lists)
OPENALEX_SELECT = ("id,doi,title,display_name,publication_year,type,language,authorships,primary_location,"
                   "best_oa_location,open_access,cited_by_count,biblio")


def openalex_search(query: str, year_from=None, year_to=None, languages=None, per_page: int = 10,
                    only_fulltext: bool = False, only_published: bool = False, select: bool = False
                    ) -> Tuple[net.Response, Optional[dict], str]:
    """Search via OpenAlex. Works without a key (shared free daily budget); a free key gives more.
    only_fulltext: only works with a free PDF link; only_published: whose best free copy is the published version."""
    filters = []
    if year_from or year_to:
        filters.append(f"publication_year:{year_from or ''}-{year_to or ''}")
    if languages:
        filters.append("language:" + "|".join(languages))
    if only_fulltext:
        filters += ["open_access.is_oa:true", "has_pdf_url:true"]   # filter names checked on 26.10.2026
    if only_published:
        filters.append("best_oa_location.is_published:true")
    params = {"search": query, "per_page": per_page}
    if filters:
        params["filter"] = ",".join(filters)
    if select:
        params["select"] = OPENALEX_SELECT
    url = _with_key(f"{OPENALEX}/works", params)
    resp, data = net.get_json(url, cache=False)
    _key_note(resp)
    return resp, data if isinstance(data, dict) else None, _masked(url)


def openalex_list(filter_expr: str, per_page: int = 25) -> Tuple[net.Response, Optional[dict], str]:
    url = _with_key(f"{OPENALEX}/works", {"filter": filter_expr, "per_page": per_page})
    resp, data = net.get_json(url, cache=False)
    _key_note(resp)
    return resp, data if isinstance(data, dict) else None, _masked(url)


# ---------------------------------------------------------------- comparison

def compare(meta: dict, hint: dict) -> List[str]:
    """Differences between the register entry and the hint (title, first author, year)."""
    diffs = []
    if hint.get("title"):
        sim = title_similarity(hint["title"], meta.get("title", ""), meta.get("subtitle", ""))
        if sim < TITLE_MATCH:
            diffs.append(t("registry.title_differs", sim=f"{sim:.2f}", title=meta.get("title", "")))
    # A first author in another script (OpenAlex: "Оане Виссер" for Oane Visser) cannot be compared letter by letter:
    # title, year and the DOI decide then.
    if hint.get("first_author") and family_key(hint["first_author"]) and meta.get("authors"):
        if not same_family(hint["first_author"], meta["authors"][0]["family"]):
            diffs.append(t("registry.author_differs", found=meta["authors"][0]["family"], expected=hint["first_author"]))
    year = to_int(hint.get("year"))
    years = meta.get("years") or ([meta["year"]] if meta.get("year") else [])
    if year and years and not year_matches(year, years):
        diffs.append(t("registry.year_differs", found=", ".join(map(str, years)), expected=year))
    return diffs


def _result(status: str, meta=None, diffs=None, register: str = "", retracted=None, **extra) -> dict:
    out = {"status": status, "meta": meta, "differences": diffs or [], "register": register, "retracted": retracted}
    out.update(extra)
    return out


def check_doi(doi: str, hint: Optional[dict] = None, mailto: str = "", cache: bool = True) -> dict:
    """Look up a DOI and compare with title/first author/year. cache=False asks the registers afresh
    (retraction checks must never rest on a stored answer).

    Result: {status, meta, differences, register, retracted (True/False/None), crossref_raw}
    """
    hint = hint or {}
    doi = normalize_doi(doi)
    if not doi:
        return _result(net.NOT_FOUND, diffs=[t("registry.no_valid_doi")])
    resp, message = crossref_work(doi, mailto or mailto_default(), cache)
    if resp.ok and message:
        meta = with_book_editors(crossref_to_meta(message), mailto or mailto_default())
        diffs = compare(meta, hint)
        return _result(net.OK if not diffs else MISMATCH, meta, diffs, "crossref", crossref_retraction(message),
                       crossref_raw=message)
    # Crossref does not know every DOI (e.g. DataCite); then OpenAlex.
    oa_resp, work = openalex_work(doi, cache)
    if oa_resp.ok and work:
        meta = openalex_to_meta(work)
        diffs = compare(meta, hint)
        return _result(net.OK if not diffs else MISMATCH, meta, diffs, "openalex", bool(work.get("is_retracted")))
    if resp.status == net.NOT_FOUND and oa_resp.status == net.NOT_FOUND:
        return _result(net.NOT_FOUND, diffs=[t("registry.doi_not_found")])
    msg = resp.message if resp.status == net.NETWORK_ERROR else oa_resp.message
    return _result(net.NETWORK_ERROR, diffs=[t("registry.unreachable", msg=msg)])


def _only_author_order(meta: dict, hint: dict) -> bool:
    """The DOI of the hit leads to the same title and year, and the hit's first author is among the authors, only not
    first. CORE lists authors in another order (e.g. Bürgi & Mann, Hett et al. and Teklemariam et
    al. were lost with their DOI, although title and year fit exactly; Crossref splits "Bürgi Bonanomi" as given
    "Elisabeth Bürgi", family "Bonanomi")."""
    if compare(meta, dict(hint, first_author="")) or not hint.get("first_author"):
        return False
    key = normalize_loose(hint["first_author"]).split()
    return bool(key) and any(same_family(hint["first_author"], a.get("family", ""))
                             or key[-1] in normalize_loose(f"{a.get('given', '')} {a.get('family', '')}").split()
                             for a in meta.get("authors") or [])


def resolve_meta(title: str, first_author: str = "", year=None, doi_hint: str = "", mailto: str = "") -> dict:
    """Hit (title, first author, year) -> register entry.

    Result: {status: unique|ambiguous|not_found|network_error, meta, candidates, differences, ...}
    A candidate fits only with title similarity >= TITLE_MATCH, the same first author (if known) and year ±1.
    """
    hint = {"title": title, "first_author": first_author, "year": year}
    if normalize_doi(doi_hint):
        res = check_doi(doi_hint, hint, mailto)
        if res["status"] == net.OK:
            res.update(status=UNIQUE, candidates=[])
            return res
        if res["status"] == MISMATCH and _only_author_order(res["meta"], hint):
            res.update(status=UNIQUE, candidates=[], differences=[], found_by="doi_author_order")
            return res
        if res["status"] == net.NETWORK_ERROR:
            res["candidates"] = []
            return res
        # DOI hint does not fit: continue with the title search.
    resp, items = crossref_search(title, first_author, to_int(year), mailto or mailto_default())
    if resp.status == net.NETWORK_ERROR:
        return _result(net.NETWORK_ERROR, diffs=[t("registry.unreachable", msg=resp.message)], candidates=[])
    fitting, candidates = [], []
    later: List[str] = []

    def journal_version(meta: dict) -> bool:
        """The same work in a journal, perhaps years and another author order later (e.g. Arezki)."""
        family = normalize_loose(first_author).split()[-1] if normalize_loose(first_author) else ""
        return meta["type"] == "article" and not meta["doi"].startswith(WORKING_PAPER_DOI) and bool(family) \
            and title_similarity(title, meta["title"], meta["subtitle"]) >= TITLE_MATCH \
            and any(family in normalize_loose(a["family"]).split() for a in meta["authors"])

    def candidate(meta: dict) -> dict:
        return {"doi": meta["doi"], "title": meta["title"], "year": meta["year"], "journal": meta["journal"],
                "volume": meta["volume"], "issue": meta["issue"], "pages": meta["pages"],
                "first_author": meta["authors"][0]["family"] if meta["authors"] else "", "type": meta["type"],
                "similarity": round(title_similarity(title, meta["title"], meta["subtitle"]), 3)}

    for item in items:
        meta = crossref_to_meta(item)
        if meta["doi"].startswith(WORKING_PAPER_DOI):
            meta.update(type="working_paper")
        if journal_version(meta):
            later.append(meta["doi"])
        candidates.append(candidate(meta))
        if not compare(meta, hint):
            fitting.append((meta, item))
    if len(fitting) == 1:
        meta, item = fitting[0]
        with_book_editors(meta, mailto or mailto_default())
        return _result(UNIQUE, meta, [], "crossref", crossref_retraction(item), candidates=candidates, crossref_raw=item)
    if len(fitting) > 1:
        dois = {m["doi"] for m, _ in fitting}
        if not later and all(m["type"] == "working_paper" for m, _ in fitting):
            # only working papers fit: OpenAlex links versions of a work; a network error only means no second opinion
            found, data, _ = openalex_list(f"title.search:{re.sub(r'[,:|!]+', ' ', title).strip()}", per_page=5)
            for meta in (openalex_to_meta(w) for w in (data or {}).get("results", []) if found.ok):
                if journal_version(meta) and meta["doi"] and meta["doi"] not in dois:
                    later.append(meta["doi"])
                    candidates.append(candidate(meta))
        # a part of a publication under its own DOI (IMF: <doi>.a001) is no second candidate
        whole = {d for d in dois if not any(d.startswith(f"{o}.") for o in dois)}
        offer = whole | set(later)
        if len(offer) == 1:
            meta, item = next((m, i) for m, i in fitting if m["doi"] in offer)
            with_book_editors(meta, mailto or mailto_default())
            return _result(UNIQUE, meta, [], "crossref", crossref_retraction(item), candidates=candidates, crossref_raw=item)
        return _result(AMBIGUOUS, candidates=[c for c in candidates if c["doi"] in offer])
    found = openalex_title_match(title, hint)
    if found is not None:
        return found
    return _result(net.NOT_FOUND, diffs=[t("registry.no_fitting_entry")], candidates=candidates)


def openalex_title_match(title: str, hint: dict) -> Optional[dict]:
    """OpenAlex as second register for the title search: only an unambiguous fit (title, first author, year as with
    Crossref) counts. A network error here only means: no second opinion (Crossref already answered)."""
    clean = re.sub(r"[,:|!]+", " ", title or "").strip()
    if len(clean) < 10:
        return None
    resp, data, _ = openalex_list(f"title.search:{clean}", per_page=5)
    if not resp.ok or not data:
        return None
    fitting = [openalex_to_meta(w) for w in data.get("results", []) if not compare(openalex_to_meta(w), hint)]
    if len(fitting) != 1:
        return None
    return _result(UNIQUE, fitting[0], [], "openalex", None, candidates=[], found_by="openalex_title")


# ---------------------------------------------------------------- identifiers printed in a PDF

DOI_IN_TEXT = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.I)
SSRN_IN_TEXT = re.compile(r"ssrn\.com/abstract=(\d{5,8})|\bssrn\.(\d{5,8})\b", re.I)
ARXIV_IN_TEXT = re.compile(r"\barxiv:\s*(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
ISBN_IN_TEXT = re.compile(r"\bISBN(?:-1[03])?:?\s*((?:97[89][\s-]?)?\d[\d\s-]{8,15}[\dXx])")


def identifiers_in_text(text: str) -> Dict[str, List[str]]:
    """DOIs, SSRN numbers, arXiv numbers and ISBNs on the first pages of a PDF, in order of appearance."""
    def unique(items):
        out: List[str] = []
        for item in items:
            if item and item not in out:
                out.append(item)
        return out
    dois = [normalize_doi(m.group(1).rstrip(".,;:)]}'\"")) for m in DOI_IN_TEXT.finditer(text or "")]
    ssrn = [m.group(1) or m.group(2) for m in SSRN_IN_TEXT.finditer(text or "")]
    arxiv = [m.group(1) for m in ARXIV_IN_TEXT.finditer(text or "")]
    isbn = [re.sub(r"[^0-9Xx]", "", m.group(1)) for m in ISBN_IN_TEXT.finditer(text or "")]
    return {"doi": unique(dois), "ssrn": unique(ssrn), "arxiv": unique(arxiv),
            "isbn": unique(i for i in isbn if isbn_valid(i))}


def resolve_by_identifiers(text: str, hint: dict, mailto: str = "") -> Optional[dict]:
    """A register entry found through an identifier printed in the PDF, checked against the hit (title, first
    author, year) like any DOI. None if no identifier leads to a fitting entry."""
    ids = identifiers_in_text(text)
    dois = ids["doi"] + [f"10.2139/ssrn.{n}" for n in ids["ssrn"]] + [f"10.48550/arxiv.{n}" for n in ids["arxiv"]]
    for doi in dois[:4]:
        res = check_doi(doi, hint, mailto)
        if res["status"] == net.OK:
            res.update(status=UNIQUE, candidates=[], found_by="pdf_identifier")
            return res
    for isbn in ids["isbn"][:2]:
        res = check_isbn(isbn, hint)
        if res["status"] == net.OK:
            res.update(status=UNIQUE, candidates=[], found_by="pdf_identifier")
            return res
    return None


# ---------------------------------------------------------------- ISBN

def isbn_valid(isbn: str) -> bool:
    s = re.sub(r"[^0-9Xx]", "", isbn or "").upper()
    if len(s) == 10:
        total = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(s) if c.isdigit() or c == "X")
        return total % 11 == 0 and "X" not in s[:-1]
    if len(s) == 13 and s.isdigit():
        return sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(s)) % 10 == 0
    return False


_MARC = "{http://www.loc.gov/MARC21/slim}"


def _marc_fields(record: ET.Element) -> Dict[str, List[Dict[str, str]]]:
    fields: Dict[str, List[Dict[str, str]]] = {}
    for df in record.iter(_MARC + "datafield"):
        subs: Dict[str, str] = {}
        for sf in df.findall(_MARC + "subfield"):
            # The DNB delivers decomposed umlauts (NFD).
            subs.setdefault(sf.get("code", ""), unicodedata.normalize("NFC", (sf.text or "").strip()))
        fields.setdefault(df.get("tag", ""), []).append(subs)
    return fields


def dnb_to_meta(xml_text: str) -> Optional[dict]:
    root = ET.fromstring(xml_text)
    record = next(root.iter(_MARC + "record"), None)
    if record is None:
        return None
    f = _marc_fields(record)
    get = lambda tag, code: (f.get(tag, [{}])[0].get(code, "") if f.get(tag) else "")  # noqa: E731
    authors, editors = [], []
    for tag in ("100", "700"):
        for sub in f.get(tag, []):
            fam, _, given = sub.get("a", "").partition(",")
            if not sub.get("a"):
                continue
            if sub.get("4", "aut") in ("aut", ""):
                authors.append({"family": fam.strip(), "given": given.strip()})
            elif sub.get("4") in ("edt", "hrsg"):
                editors.append({"family": fam.strip(), "given": given.strip()})
    imprint = "264" if f.get("264") else "260"
    year_m = re.search(r"(1[5-9]|20)\d{2}", get(imprint, "c"))
    year = int(year_m.group(0)) if year_m else None
    return empty_meta(
        type="book", authors=authors, editors=editors, title=get("245", "a").rstrip(" /:;"),
        subtitle=get("245", "b").rstrip(" /:;"), year=year, years=[year] if year else [],
        publisher=get(imprint, "b").rstrip(" ,;:"), place=get(imprint, "a").rstrip(" ,;:"), edition=get("250", "a"),
        series=get("490", "a"), number=get("490", "v"), isbn=re.sub(r"[^0-9Xx]", "", get("020", "a")))


def check_isbn(isbn: str, hint: Optional[dict] = None) -> dict:
    """Look up an ISBN at the DNB (fallback Open Library) and compare."""
    hint = hint or {}
    clean = re.sub(r"[^0-9Xx]", "", isbn or "")
    if not isbn_valid(clean):
        return _result(net.NOT_FOUND, diffs=[t("registry.isbn_invalid", isbn=isbn)])
    params = {"version": "1.1", "operation": "searchRetrieve", "query": f"num={clean}",
              "recordSchema": "MARC21-xml", "maximumRecords": "1"}
    resp = net.request(f"{DNB_SRU}?" + urllib.parse.urlencode(params), cache=True)
    meta = None
    if resp.ok:
        try:
            meta = dnb_to_meta(resp.text())
        except ET.ParseError:
            resp = net.Response(net.NETWORK_ERROR, resp.code, message=t("registry.unexpected", name="DNB"))
    if meta:
        diffs = compare(meta, hint)
        return _result(net.OK if not diffs else MISMATCH, meta, diffs, "dnb")
    ol_resp, data = net.get_json(f"{OPENLIBRARY}/search.json?" + urllib.parse.urlencode({"isbn": clean}))
    docs = (data or {}).get("docs") if isinstance(data, dict) else None
    if ol_resp.ok and docs:
        d = docs[0]
        meta = empty_meta(
            type="book", authors=[{"family": family_from_display(a), "given": " ".join(a.split()[:-1])}
                                  for a in d.get("author_name", [])],
            title=d.get("title", ""), subtitle=d.get("subtitle", ""), year=d.get("first_publish_year"),
            years=sorted(set(d.get("publish_year", []))), publisher=(d.get("publisher") or [""])[0],
            place=(d.get("publish_place") or [""])[0], isbn=clean)
        diffs = compare(meta, hint)
        return _result(net.OK if not diffs else MISMATCH, meta, diffs, "openlibrary")
    if resp.status == net.NETWORK_ERROR or ol_resp.status == net.NETWORK_ERROR:
        return _result(net.NETWORK_ERROR, diffs=[t("registry.unreachable", msg=resp.message or ol_resp.message)])
    return _result(net.NOT_FOUND, diffs=[t("registry.isbn_not_found")])


# ---------------------------------------------------------------- EconBiz (library catalogue of the ZBW)

def _split_publisher(value: str) -> Tuple[str, str]:
    """'Bad Honnef : WIK-Consult GmbH' -> (place, publisher)."""
    if " : " in value:
        place, name = value.split(" : ", 1)
        return place.strip(" []"), name.strip()
    return "", value.strip()


def _split_series(value: str) -> Tuple[str, str]:
    """'WIK Diskussionsbeitrag ; 481' -> (series, number)."""
    if ";" in value:
        name, number = value.rsplit(";", 1)
        return name.strip(), re.sub(r"^(no|nr|vol)\.?\s*", "", number.strip(), flags=re.I)
    return value.strip(), ""


def econbiz_to_meta(r: dict) -> dict:
    genres = " ".join(r.get("type_genre") or []).lower()
    kind = {"article": "article"}.get(r.get("type", ""), "book")
    if "working paper" in genres or "arbeitspapier" in genres or "discussion paper" in genres:
        kind = "working_paper"
    elif "research report" in genres or "forschungsbericht" in genres or "bericht" in genres:
        kind = "report"
    elif "aufsatz im buch" in genres or "article in book" in genres:
        kind = "book_chapter"
    elif kind == "book" and not r.get("isn") and re.search(r"paper|report|brief|bericht|studie|study",
                                                           " ".join(r.get("series") or []), re.I):
        kind = "report"               # a numbered paper of an institute, e.g. "Occasional paper / ECIPE ; 2025, 07"
    people = [{"family": n.split(",", 1)[0].strip(), "given": (n.split(",", 1)[1].strip() if "," in n else "")}
              for n in (r.get("creator") or []) + (r.get("contributor") or [])]
    place, publisher = _split_publisher((r.get("publisher") or [""])[0])
    series, number = _split_series((r.get("series") or [""])[0])
    title = re.sub(r"\s+:\s+", ": ", r.get("title", "")).strip()
    title = re.sub(r"([?!]):\s+", r"\1 ", title)               # "widely? : optimal" -> "widely? optimal"
    year = year_of((r.get("date") or [""])[0])
    meta = empty_meta(type=kind, authors=people, title=title, year=year, years=[year] if year else [],
                      publisher=publisher, place=place, series=series, number=number,
                      institution=publisher if kind in ("working_paper", "report") else "",
                      abstract=r.get("abstract", "") if isinstance(r.get("abstract"), str) else "")
    for ident in r.get("identifier_number") or []:
        if ident.endswith("[DOI]"):
            meta["doi"] = normalize_doi(ident)
        elif ident.endswith("[Handle]") and not meta["url"]:
            meta["url"] = "https://hdl.handle.net/" + ident.replace("[Handle]", "").replace("hdl:", "").strip()
    isn = [re.sub(r"[^0-9Xx]", "", x) for x in (r.get("isn") or [])]
    meta["isbn"] = next((x for x in isn if len(x) in (10, 13)), "")
    part = (r.get("isPartOf") or [""])[0]
    if kind == "article" and part:
        meta["journal"] = re.split(r"\.\s+-\s+|\s+;\s+", part)[0].split(" : ")[0].strip()
        m = re.search(r"(?:Vol\.|Jg\.)?\s*(\d+)\.(\d{4}),\s*(\d+)?[^,]*,\s*(?:p\.|S\.)?\s*(\d+)\s*-\s*(\d+)", part)
        if m:
            meta.update(volume=m.group(1), issue=m.group(3) or "", pages=f"{m.group(4)}-{m.group(5)}",
                        year=int(m.group(2)))
    return _working_paper_series(meta)


def econbiz_record(record_id: str) -> dict:
    """EconBiz catalogue entry as a register entry (for hits without DOI, e.g. grey literature)."""
    resp, data = net.get_json(f"{ECONBIZ}/record/{urllib.parse.quote(str(record_id))}")
    record = data.get("record") if isinstance(data, dict) else None
    if resp.status == net.NETWORK_ERROR:
        return _result(net.NETWORK_ERROR, diffs=[t("registry.unreachable", msg=resp.message)])
    if not record:
        return _result(net.NOT_FOUND, diffs=[t("registry.econbiz_not_found")])
    return _result(net.OK, econbiz_to_meta(record), [], "econbiz")
