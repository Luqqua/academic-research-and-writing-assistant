"""Read BibTeX and RIS, write BibTeX.

Shared format for citation data ("meta", a dict) in all scripts:
  type       article | book | book_chapter | working_paper | report | data | law | other
  authors    [{"family": "Müller", "given": "Anna"}, ...]
  editors    like authors
  title, subtitle, year (int), journal, volume, issue, pages ("345-367"), booktitle, publisher, place,
  edition, series, number, institution, doi, isbn, url, abstract, note
"""

from __future__ import annotations

import html

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .common import PaperError, read_text
from .i18n import t
from .textnorm import article_pages, ascii_key, normalize_doi, normalize_loose, to_int


@dataclass
class Entry:
    kind: str                     # BibTeX entry type, lowercase (article, book, ...)
    key: str
    fields: Dict[str, str] = field(default_factory=dict)


# ---------------------------------------------------------------- read BibTeX

_LATEX_ACCENTS = {
    r'\"a': "ä", r'\"o': "ö", r'\"u': "ü", r'\"A': "Ä", r'\"O': "Ö", r'\"U': "Ü", r"\ss": "ß",
    r"\'e": "é", r"\`e": "è", r"\'a": "á", r"\`a": "à", r"\^o": "ô", r"\c c": "ç", r"\~n": "ñ",
}


def _delatex(value: str) -> str:
    value = re.sub(r"\{\\(.)\{?(\w)\}?\}", r"\\\1\2", value)        # {\"a} / {\"{a}} -> \"a
    for k, v in _LATEX_ACCENTS.items():
        value = value.replace(k + "{}", v).replace("{" + k + "}", v).replace(k, v)
    value = value.replace("\\&", "&").replace("--", "–").replace("~", " ")
    value = re.sub(r"\\textit\{([^}]*)\}|\\emph\{([^}]*)\}", lambda m: m.group(1) or m.group(2), value)
    value = value.replace("{", "").replace("}", "")
    return " ".join(value.split())


def _read_value(text: str, i: int):
    """Reads a field value from position i: {...}, "..." or a number/macro. Returns (value, new position)."""
    while i < len(text) and text[i].isspace():
        i += 1
    if i >= len(text):
        return "", i
    if text[i] == "{":
        depth, j = 0, i
        while j < len(text):
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    return text[i + 1:j], j + 1
            elif text[j] == "\\":
                j += 1
            j += 1
        raise PaperError(t("err.bibtex_brace"))
    if text[i] == '"':
        j, depth = i + 1, 0
        while j < len(text):
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
            elif text[j] == '"' and depth == 0:
                return text[i + 1:j], j + 1
            j += 1
        raise PaperError(t("err.bibtex_quote"))
    m = re.match(r"[^,}\s#]+", text[i:])
    return (m.group(0), i + m.end()) if m else ("", i)


def _closes_at_end(value: str) -> bool:
    """{...} whose first brace closes only at the very end ({Rights and Resources Initiative}, not {A}rt {B})."""
    depth = 0
    for i, ch in enumerate(value):
        depth += {"{": 1, "}": -1}.get(ch, 0)
        if depth == 0:
            return i == len(value) - 1
    return False


def parse_bibtex(text: str) -> List[Entry]:
    entries: List[Entry] = []
    text = re.sub(r"(?m)^[ \t]*%.*$", "", text)          # comment lines (also commented-out entries)
    for m in re.finditer(r"@(\w+)\s*([{(])", text):
        kind = m.group(1).lower()
        if kind in ("comment", "preamble", "string"):
            continue
        i = m.end()
        km = re.match(r"\s*([^,\s]+)\s*,", text[i:])
        if not km:
            continue
        key = km.group(1)
        i += km.end()
        fields: Dict[str, str] = {}
        while i < len(text):
            fm = re.match(r"\s*([A-Za-z][\w-]*)\s*=", text[i:])
            if not fm:
                break
            name = fm.group(1).lower()
            i += fm.end()
            parts = []
            while True:
                value, i = _read_value(text, i)
                parts.append(value)
                hm = re.match(r"\s*#", text[i:])
                if not hm:
                    break
                i += hm.end()
            raw = "".join(parts)
            if name in ("author", "editor"):
                # a name in braces is one name (an organisation): it keeps its braces for split_names
                names = [n.strip() for n in _split_and(raw)]
                fields[name] = " and ".join(
                    "{" + _delatex(n) + "}" if n.startswith("{") and n.endswith("}") and _closes_at_end(n) else _delatex(n)
                    for n in names if n)
            else:
                fields[name] = _delatex(raw)
            cm = re.match(r"\s*,", text[i:])
            if not cm:
                break
            i += cm.end()
        entries.append(Entry(kind, key, fields))
    return entries


# ---------------------------------------------------------------- read RIS

_RIS_TYPES = {"JOUR": "article", "BOOK": "book", "CHAP": "incollection", "RPRT": "techreport", "UNPB": "unpublished",
              "THES": "phdthesis", "CONF": "inproceedings", "DATA": "misc", "STAT": "misc", "ELEC": "online",
              "GEN": "misc", "EJOUR": "article", "EBOOK": "book", "ECHAP": "incollection"}


def parse_ris(text: str) -> List[Entry]:
    entries: List[Entry] = []
    current: Optional[Dict[str, List[str]]] = None
    for line in text.splitlines():
        m = re.match(r"^([A-Z][A-Z0-9])  -\s?(.*)$", line.rstrip())
        if not m:
            continue
        tag, value = m.group(1), m.group(2).strip()
        if tag == "TY":
            current = {"TY": [value]}
        elif current is None:
            continue
        elif tag == "ER":
            entries.append(_ris_entry(current))
            current = None
        else:
            current.setdefault(tag, []).append(value)
    if current:
        entries.append(_ris_entry(current))
    return entries


def _ris_entry(tags: Dict[str, List[str]]) -> Entry:
    first = lambda *names: next((tags[n][0] for n in names if tags.get(n)), "")  # noqa: E731
    f: Dict[str, str] = {}
    authors = tags.get("AU", []) + tags.get("A1", [])
    if authors:
        f["author"] = " and ".join(authors)
    if tags.get("ED") or tags.get("A2"):
        f["editor"] = " and ".join(tags.get("ED", []) + tags.get("A2", []))
    f["title"] = first("TI", "T1")
    container = first("T2", "JO", "JF", "JA")
    kind = _RIS_TYPES.get(first("TY"), "misc")
    if container:
        f["booktitle" if kind == "incollection" else "journal"] = container
    year = re.search(r"\d{4}", first("PY", "Y1", "DA"))
    if year:
        f["year"] = year.group(0)
    for tag, name in (("VL", "volume"), ("IS", "number"), ("PB", "publisher"), ("CY", "address"), ("DO", "doi"),
                      ("SN", "isbn"), ("UR", "url"), ("AB", "abstract"), ("ET", "edition"), ("T3", "series")):
        if first(tag):
            f[name] = first(tag)
    if first("SP"):
        f["pages"] = first("SP") + (f"--{first('EP')}" if first("EP") else "")
    if kind == "techreport" and f.get("publisher"):
        f["institution"] = f.pop("publisher")
    sn = f.get("isbn", "")
    if sn and not re.search(r"\d{9}[\dXx]|\d{13}", sn.replace("-", "")):
        f.pop("isbn")                                 # ISSN, not ISBN
    key = ascii_key(authors[0].split(",")[0] if authors else "Source") + (f.get("year") or "")
    return Entry(kind, key, {k: v for k, v in f.items() if v})


def read_citation_file(path: Path) -> List[Entry]:
    text = read_text(path)
    return parse_ris(text) if path.suffix.lower() == ".ris" else parse_bibtex(text)


# ---------------------------------------------------------------- names

def _split_and(value: str) -> List[str]:
    """Split a BibTeX name list at "and" outside braces: {Rights and Resources Initiative} is one name."""
    parts, depth, start, i = [], 0, 0, 0
    while i < len(value):
        ch = value[i]
        depth += {"{": 1, "}": -1}.get(ch, 0)
        if depth == 0:
            m = re.match(r"\s+and\s+", value[i:])
            if m:
                parts.append(value[start:i])
                i += m.end()
                start = i
                continue
        i += 1
    parts.append(value[start:])
    return parts


def split_names(value: str) -> List[Dict[str, str]]:
    names = []
    for part in _split_and(value or ""):
        part = part.strip()
        if not part or part.lower() == "others":
            continue
        if part.startswith("{") and part.endswith("}") and part.count("{") == 1:
            names.append({"family": part[1:-1].strip(), "given": ""})        # a corporate author
            continue
        if "," in part:
            family, given = part.split(",", 1)
        else:
            tokens = part.split()
            family, given = tokens[-1], " ".join(tokens[:-1])
        names.append({"family": family.strip(), "given": given.strip()})
    return names


def join_names(names: List[Dict[str, str]]) -> str:
    """A name without given name and with several words is an organisation: in braces, so that BibTeX neither splits
    it at "and" nor takes its last word for the family name (e.g. "Rights and Initiative, R.")."""
    def one(n):
        if n.get("given"):
            return f"{n['family']}, {n['given']}"
        family = n["family"]
        return f"{{{family}}}" if " " in family.strip() and not family.startswith("{") else family
    return " and ".join(one(n) for n in names)


def _list_field(value: str) -> str:
    """publisher, institution and address are lists in biblatex: "and" inside one of them must not split it."""
    return f"{{{value}}}" if re.search(r"\s+and\s+", value or "") else value


def display_names(names: List[Dict[str, str]], limit: int = 3) -> str:
    shown = [f"{n['family']}, {n['given']}" if n.get("given") else n["family"] for n in names[:limit]]
    return "; ".join(shown) + (" " + t("bib.et_al") if len(names) > limit else "")


# ---------------------------------------------------------------- Entry <-> meta

_TYPE_FROM_BIB = {
    "article": "article", "book": "book", "mvbook": "book", "collection": "book", "inbook": "book_chapter",
    "incollection": "book_chapter", "techreport": "working_paper", "report": "report", "unpublished": "working_paper",
    "dataset": "data", "legislation": "law", "legal": "law", "online": "other", "misc": "other",
}


def _entry_pages(kind: str, pages: str, eid: str) -> str:
    return article_pages(pages, eid) if kind == "article" else pages


def entry_to_meta(entry: Entry) -> dict:
    f = entry.fields
    kind = _TYPE_FROM_BIB.get(entry.kind, "other")
    if entry.kind in ("techreport", "report") and not (f.get("number") or f.get("series")):
        kind = "report"
    return {
        "type": kind,
        "authors": split_names(f.get("author", "")),
        "editors": split_names(f.get("editor", "")),
        "title": f.get("title", ""),
        "subtitle": f.get("subtitle", ""),
        "year": to_int(f.get("year") or f.get("date")),
        "journal": f.get("journal") or f.get("journaltitle") or "",
        "volume": f.get("volume", ""),
        "issue": f.get("number", "") if kind == "article" else f.get("issue", ""),
        "pages": _entry_pages(kind, (f.get("pages") or "").replace("–", "-").replace("--", "-"), f.get("eid") or ""),
        "booktitle": f.get("booktitle", ""),
        "publisher": f.get("publisher", ""),
        "place": f.get("address") or f.get("location") or "",
        "edition": f.get("edition", ""),
        "series": f.get("series") or (f.get("type", "") if kind == "working_paper" else ""),
        "number": f.get("number", "") if kind != "article" else "",
        "institution": f.get("institution", "") or f.get("school", ""),
        "doi": normalize_doi(f.get("doi", "")),
        "isbn": re.sub(r"[^0-9Xx]", "", f.get("isbn", "")),
        "url": f.get("url", ""),
        "abstract": f.get("abstract", ""),
        "note": f.get("note", "") or f.get("howpublished", ""),
    }


def _bib_escape(value: str) -> str:
    """Characters with a meaning in LaTeX, as plain text (earlier: "The $100 Laptop" switched to maths
    mode and broke the PDF export). A backslash that starts a LaTeX command (\\"u, \\&) stays."""
    value = re.sub(r"\\(?![A-Za-z{}&%_#$^~\"'`])", r"\\textbackslash{}", str(value))
    value = re.sub(r"(?<!\\)([&%_#])", r"\\\1", value)
    value = re.sub(r"(?<!\\)\$", r"\\$", value)
    value = re.sub(r"(?<!\\)\^", r"\\^{}", value)
    value = re.sub(r"(?<!\\)~", r"\\textasciitilde{}", value)
    return value.replace("–", "--")


SMALL_WORDS = frozenset("""a about above after again against all also an and any are as at be because been before being
    between both but by can could did do does down during each few for from further had has have having here how if in
    into is it its just less may more most much must new no nor not now of off on once one only or other our out over
    own same should so some such than that the their them then there these they this those through to too under until
    up upon very was we were what when where which while who whom why will with within without would you always
    supposed""".split())
PLACES = frozenset("""Africa Asia Europe America Americas Oceania Australia Arctic Antarctica Sahara Sahel Algeria
    Angola Benin Botswana Burundi Cameroon Chad Comoros Congo Djibouti Egypt Eritrea Eswatini Ethiopia Gabon Gambia
    Ghana Guinea Kenya Lesotho Liberia Libya Madagascar Malawi Mali Mauritania Mauritius Morocco Mozambique Namibia
    Niger Nigeria Rwanda Senegal Seychelles Somalia Sudan Tanzania Togo Tunisia Uganda Zambia Zimbabwe China India
    Brazil Indonesia Germany France""".split())
_WORD_CHARS = r"[\w’'\-\u2010\u2011]+"
_POSSESSIVE = re.compile(r"[’']s$")


def _title_style(title: str) -> str:
    """How a title is written: "upper" (all capitals), "title" (most words capitalised) or "sentence"."""
    words = re.findall(r"[^\W\d_]+", title)
    if len(words) >= 2 and all(w.isupper() for w in words):
        return "upper"
    content = [w for w in words[1:] if w.lower() not in SMALL_WORDS and len(w) > 1]
    capital = sum(1 for w in content if w[0].isupper())
    return "title" if capital and capital / len(content) >= 0.6 else "sentence"


def _prose(fulltext: str) -> str:
    """The running text: no page markers and no lines mostly in capitals (headings and running heads repeat the title)."""
    lines = []
    for line in fulltext.splitlines():
        words = re.findall(r"[^\W\d_]{4,}", line)
        if not line.startswith("<!--") and not (words and sum(w[0].isupper() for w in words) / len(words) > 0.6):
            lines.append(line)
    return "\n".join(lines)


def _case_evidence(word: str, prose: str) -> Tuple[Counter, int]:
    """How the word is written inside sentences of the full text: (capitalised forms, number in lower case). Starts of
    lines and sentences say nothing."""
    pattern = "".join(r"[-\u2010\u2011]" if c in "-\u2010\u2011" else re.escape(c) for c in word)
    capital, lower = Counter(), 0
    for m in re.finditer(rf"(?<![\w\-\u2010\u2011]){pattern}(?![\w\-\u2010\u2011])", prose, re.I):
        i = m.start() - 1
        while i >= 0 and prose[i] == " ":
            i -= 1
        if i < 0 or prose[i] in "\n.?!:;“\"‘(":
            continue
        if m.group(0).islower():
            lower += 1
        elif any(c.isupper() for c in m.group(0)):
            capital[m.group(0)] += 1
    return capital, lower


def _name_form(word: str, style: str, prose: str) -> Optional[str]:
    """The word as a name (its spelling in the title or, for an all-capitals title, in the text), else None."""
    capital, lower = _case_evidence(word, prose)
    if style == "title" and (len(word) >= 2 and word.isupper() or word[0].islower()
                             or (any(c.isupper() for c in word[1:]) and not re.search(r"[-\u2010\u2011]", word))):
        return word                                       # EU, sub-Saharan, McDonald
    if sum(capital.values()) > lower:                     # a tie is no name ("Journal of Political Economy")
        return word if style == "title" else capital.most_common(1)[0][0]
    if word.capitalize() in PLACES:
        return word.capitalize()
    return None


def title_doubts(title: str, fulltext: str) -> List[str]:
    """Capitalised words of a title that become lower case although the full text does not show them at all: they may
    be names. Words the plugin sets by evidence need no second look."""
    style = _title_style(title) if fulltext else "sentence"
    if style == "sentence":
        return []
    prose = _prose(fulltext)
    doubts = []
    for raw in re.findall(_WORD_CHARS, title)[1:]:
        word = _POSSESSIVE.sub("", raw).strip("-'’")
        if len(word) < 4 or not any(c.isupper() for c in word) or word.lower() in SMALL_WORDS:
            continue
        capital, lower = _case_evidence(word, prose)
        if not capital and not lower and _name_form(word, style, prose) is None and not _ordinary_word(word, prose):
            doubts.append(word)
    return doubts


def _ordinary_word(word: str, prose: str) -> bool:
    """Another form of the word stands in lower case inside the text ("Lands": land, "Determining": determine): an
    ordinary word, no name (earlier: "Avoid", "Lands", "Determining" were reported as possible names)."""
    stem = word.lower()[:max(4, len(word) - 3)]
    return re.search(rf"(?<![\w-]){re.escape(stem)}[a-z]*(?![\w-])", prose) is not None


_SINGLE_QUOTED = re.compile(r"(?<![\w’'])'([^'\n]+?)'(?![\w])")
_LABEL_PREFIX = re.compile(r"^([A-Z]{2,6})\s*[-–—:]\s+(\S.*)$")


def _name_phrases(words: List[str], prose: str) -> set:
    """Positions of title words that belong to a name of several words: two or more capitalised words in a row that
    stand in the text just so, capitalised, more often than in any other case, and one of which is a name by itself
    ("Community Land Act", "Global South"; e.g. "The community land Act in Kenya", as "community"
    and "land" are ordinary words there; "Political Economy" or "Marginal People" alone are no name)."""
    def capitalised(w: str) -> str:
        core = w.strip("“”‘’\"'(),:;?!.")
        return core if re.fullmatch(_WORD_CHARS, core or "-") and core[:1].isupper() else ""
    names = [capitalised(w) for w in words]
    keep: set = set()
    i = 0
    while i < len(names):
        if not names[i]:
            i += 1
            continue
        j = i
        while j < len(names) and names[j] and (j == i or not re.search(r"[:?!.]$", words[j - 1])):
            j += 1
        for length in range(j - i, 1, -1):              # the longest phrase first
            for a in range(i, j - length + 1):
                text = r"\s+".join(re.escape(n) for n in names[a:a + length])
                exact = len(re.findall(rf"(?<![\w-]){text}(?![\w-])", prose))
                every = len(re.findall(rf"(?<![\w-]){text}(?![\w-])", prose, re.I))
                if exact >= 2 and exact > every - exact and any(_named(n, prose) for n in names[a:a + length]):
                    keep.update(range(a, a + length))
        i = j
    return keep


def _named(word: str, prose: str) -> bool:
    capital, lower = _case_evidence(word, prose)
    return word.capitalize() in PLACES or sum(capital.values()) > lower


def _alone(words: List[str], i: int) -> bool:
    """No capitalised word right beside it in the same part of the title: a capital next to another may be part of a
    name the text does not show ("The Community Land Act and the subdivision …")."""
    def capital(j: int) -> bool:
        return 0 <= j < len(words) and words[j].lstrip("“‘\"'(")[:1].isupper()
    before = i > 0 and not re.search(r"[:?!.]$", words[i - 1]) and capital(i - 1)
    after = not re.search(r"[:?!.]$", words[i]) and capital(i + 1)
    return not before and not after


def _mostly_lower(word: str, prose: str) -> bool:
    """A capital inside a title in sentence case that the text itself almost never writes: no name."""
    if word.capitalize() in PLACES or any(c.isupper() for c in word[1:]):
        return False
    capital, lower = _case_evidence(word, prose)
    return lower >= 5 and lower >= 4 * sum(capital.values())


def drop_label(title: str, fulltext: Optional[str]) -> str:
    """A column label in front of the title that the article itself does not carry ("FFS - Finance and the global land
    rush"): the title without it."""
    m = _LABEL_PREFIX.match(title or "")
    if not m or not fulltext or re.search(rf"\b{m.group(1)}\b", fulltext):
        return title
    rest = m.group(2)
    wanted = [w for w in normalize_loose(rest).split() if len(w) >= 4]
    hay = normalize_loose(fulltext[:20000])
    return rest if wanted and sum(w in hay for w in wanted) / len(wanted) >= 0.7 else title


def protect_names(title: str, fulltext: Optional[str] = None) -> str:
    """Braces round every name of a title. APA sets titles in sentence case, and the citation processor lowercases
    everything it does not find in braces: "in africa", "south sudan" (e.g. 5 of 11 references).

    A title in sentence case: every capital that does not start a sentence is meant, it is protected as written.
    A title in title case or in capitals says nothing about names (e.g. "LAND GRABBING ...", "Land
    Policy in South Sudan"). With the full text, a word stays capitalised only if it is a name there; the rest goes
    to lower case. Without the full text no word is lowered, so that a name is never lost."""
    if "{" in title:
        return title                                      # protected by hand already
    title = _SINGLE_QUOTED.sub(r"‘\1’", title)
    style = _title_style(title) if fulltext else "sentence"
    prose = _prose(fulltext) if fulltext else ""
    words = title.split(" ")
    phrase = _name_phrases(words, prose) if prose else set()
    out, start = [], True
    for i, word in enumerate(words):
        core = word.lstrip("“‘\"'(")
        lead = word[:len(word) - len(core)]
        m = re.match(rf"^({_WORD_CHARS})(.*)$", core)
        if m and any(c.isupper() for c in m.group(1)):
            name, rest = m.group(1), m.group(2)
            if name.endswith(("’", "'")):                 # the closing mark of a quote, not part of the word
                name, rest = name[:-1], name[-1] + rest
            if i in phrase:
                word = f"{lead}{{{name}}}{rest}"           # part of a name of several words ("Community Land Act")
            elif style == "sentence":
                if prose and not start and _alone(words, i) and _mostly_lower(name, prose):
                    word = f"{lead}{name.lower()}{rest}"   # a slip of the publisher ("from theory to Practice")
                elif (core[:1].isupper() and not start) or core[:1].islower() or any(c.isupper() for c in name[1:]):
                    word = f"{lead}{{{name}}}{rest}"
            else:
                possessive = _POSSESSIVE.search(name)
                base = name[:possessive.start()] if possessive else name
                ending = possessive.group(0) if possessive else ""
                form = _name_form(base, style, prose)
                if form is None:
                    plain = base.lower()
                    word = f"{lead}{plain[:1].upper() + plain[1:] if start else plain}{ending.lower()}{rest}"
                elif start and not any(c.isupper() for c in form[1:]):
                    word = f"{lead}{form}{ending.lower()}{rest}"
                else:
                    word = f"{lead}{{{form}{ending.lower()}}}{rest}"
        start = word.rstrip("”’\"')}").endswith((":", "?", "!", ".")) or word in ("-", "–", "—")
        out.append(word)
    return " ".join(out)


def meta_to_bibtex(meta: dict, key: str, manuscript_note: str = "", protect: bool = True) -> str:
    """BibTeX entry that cites exactly the version described. protect=False leaves the titles as they are (lists the
    user takes away, e.g. into Zotero); the entries of refs.bib are protected (protect_names)."""
    kind = meta.get("type", "other")
    if manuscript_note:
        bibtype = "unpublished"
    else:
        bibtype = {"article": "article", "book": "book", "book_chapter": "incollection", "working_paper": "techreport",
                   "report": "report", "data": "dataset", "law": "legislation"}.get(kind, "misc")
    fields: List[tuple] = []
    add = lambda name, value: fields.append((name, value)) if value not in (None, "", []) else None  # noqa: E731
    add("author", join_names(meta.get("authors", [])))
    add("editor", join_names(meta.get("editors", [])))
    title = meta.get("title", "")
    if meta.get("subtitle"):
        title = f"{title}: {meta['subtitle']}"
    add("title", protect_names(title) if protect else title)
    if bibtype == "article":
        add("journal", meta.get("journal"))
        add("volume", meta.get("volume"))
        add("number", meta.get("issue"))
    if bibtype == "incollection":
        add("booktitle", protect_names(meta.get("booktitle") or "") if protect else meta.get("booktitle"))
    if bibtype in ("book", "incollection"):
        add("publisher", _list_field(meta.get("publisher") or ""))
        add("address", _list_field(meta.get("place") or ""))
        add("edition", meta.get("edition"))
        add("series", meta.get("series"))
        if bibtype == "book":
            add("number", meta.get("number"))        # number in the series
    if bibtype in ("techreport", "report"):
        add("institution", _list_field(meta.get("institution") or meta.get("publisher") or ""))
        add("address", _list_field(meta.get("place") or ""))
        add("type", meta.get("series") or ("Working Paper" if kind == "working_paper" else ""))
        add("number", meta.get("number"))
    add("year", meta.get("year"))
    if meta.get("pages"):
        add("pages", meta["pages"].replace("-", "--"))
    add("doi", meta.get("doi"))
    add("isbn", meta.get("isbn"))
    add("url", meta.get("url") if not meta.get("doi") else "")
    add("note", manuscript_note or meta.get("note"))
    lines = [f"@{bibtype}{{{key},"]
    for name, value in fields:
        if name not in ("doi", "url") and "&" in str(value):
            value = html.unescape(html.unescape(str(value)))      # "&amp;" from a register is "&"
        value = value if name in ("doi", "url") else _bib_escape(value)
        lines.append(f"  {name} = {{{value}}},")
    lines.append("}")
    return "\n".join(lines) + "\n"


REQUIRED = {
    "article": ["journal", "volume", "pages"],
    "book": ["publisher"],
    "book_chapter": ["booktitle", "publisher", "pages"],
    "working_paper": ["series", "number"],
    "report": ["institution"],
}


# An edited volume names its editors on the title pages ("Edited by ...", "Neef, Andreas (Ed.)", "(Hrsg.)"); the
# registers often list them as authors (earlier: Crossref and OpenAlex both gave the four editors of the
# Routledge Handbook of Global Land and Resource Grabbing as its authors, and it was cited as their book).
_EDITED_BY = re.compile(r"\b(?:edited\s+by|herausgegeben\s+von|hrsg\.\s+von)\b", re.I)
_ED_MARK = re.compile(r"\((?:eds?|hrsg|hg|editors?)\.?\)", re.I)
FRONT_PAGES = 8


def edited_volume(meta: dict, front_text: str) -> bool:
    """True if the title pages show the book's "authors" as its editors: "Edited by" (or "Herausgegeben von")
    followed by one of their family names, or a family name marked "(Ed.)", "(Eds.)", "(Hrsg.)"."""
    if meta.get("type") not in ("book", "other") or not meta.get("authors") or meta.get("editors"):
        return False
    families = [a.get("family", "").strip() for a in meta["authors"] if len(a.get("family", "").strip()) > 1]
    for m in _EDITED_BY.finditer(front_text):
        # the names right after it, up to the next blank line ("Series edited by Jane Smith" names someone else)
        window = re.split(r"\n\s*\n", front_text[m.end():m.end() + 250])[0]
        if any(re.search(rf"\b{re.escape(f)}\b", window, re.I) for f in families):
            return True
    text = " ".join(front_text.split())
    for m in _ED_MARK.finditer(text):
        before = text[max(0, m.start() - 60):m.start()]
        if any(re.search(rf"\b{re.escape(f)}\b", before, re.I) for f in families):
            return True
    return False


def as_edited_volume(meta: dict) -> dict:
    """The same book with its "authors" as editors: cited "Neef, A., Ngin, C. ... (Eds.)"."""
    return {**meta, "editors": meta.get("authors", []), "authors": []}


def missing_fields(meta: dict) -> List[str]:
    """Required fields (section 6.2 point 2) that are missing, as translated labels."""
    missing = []
    for name in ["authors", "year", "title"] + REQUIRED.get(meta.get("type", ""), []):
        value = meta.get(name)
        if name == "institution" and not value:
            value = meta.get("publisher")
        if not value:
            missing.append(t(f"field.{name}"))
    return missing
