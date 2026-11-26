"""Read citations and markers in chapters (LaTeX and Markdown, same internal representation).

LaTeX:    \\autocite[14]{Mueller2021}, \\autocite[14\\psq]{A}, \\textcite[see][14--16]{A}, \\footcite, \\parencite,
          \\cite, \\autocites[3]{A}[7]{B}, \\result{a_id}{name}   (also accepted: [S.~14], [p.~14], \\ergebnis)
          biblatex adds "p." / "S." itself according to the language of the paper.
Markdown: [@Mueller2021, p. 14], [see @A, p. 3; @B, p. 7 f.], @A [p. 14], [RESULT: a_id/name]
          (also accepted: S. 14, [ERG: a_id/name])
Both:     [MISSING SOURCE], [OWN: short description]   (also accepted: [BELEG FEHLT], [EIGEN: ...])

Page forms: 14 | 14 f. | 14 ff. | 14–16 (also -, --) | xii, with an optional prefix S./p./pp./Seite/page.
"ff." counts as the page and up to three following pages when checking.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .i18n import t

FF_SPAN = 3
PAGE_PREFIX = {"de": "S.", "en": "p."}


@dataclass
class CiteItem:
    key: str
    page_raw: str = ""              # as written, without "S."/"p."
    start: Optional[int] = None
    end: Optional[int] = None
    following: str = ""             # "", "f", "ff"
    prefix: str = ""

    @property
    def has_page(self) -> bool:
        return bool(self.page_raw)

    def page_labels(self) -> List[str]:
        """Printed pages on which the evidence may be."""
        if self.start is None:
            return [self.page_raw.strip()] if self.page_raw else []
        last = self.end if self.end is not None else self.start
        if self.following == "f":
            last = self.start + 1
        elif self.following == "ff":
            last = self.start + FF_SPAN
        return [str(n) for n in range(self.start, last + 1)]

    def page_text(self) -> str:
        if self.start is None:
            return self.page_raw
        if self.end is not None and self.end != self.start:
            return f"{self.start}–{self.end}"
        return f"{self.start}" + {"f": " f.", "ff": " ff."}.get(self.following, "")


@dataclass
class Citation:
    start: int
    end: int
    raw: str
    command: str                    # autocite, textcite, ..., "md"
    items: List[CiteItem] = field(default_factory=list)


@dataclass
class Marker:
    kind: str                       # missing_source, own, result; table, figure, ref (objects of analyses)
    start: int
    end: int
    raw: str
    text: str = ""                  # description for own
    a_id: str = ""                  # for result
    name: str = ""


@dataclass
class Parsed:
    citations: List[Citation] = field(default_factory=list)
    markers: List[Marker] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def keys(self) -> List[str]:
        return sorted({i.key for c in self.citations for i in c.items})


_PAGE = re.compile(
    r"^\s*(?:(?:S\.|s\.|p\.|pp\.|Seiten?|pages?)[\s~]*)?"
    r"(?P<start>\d+|[ivxlcdm]+)"
    r"(?:\s*(?:--|–|-|—)\s*(?P<end>\d+|[ivxlcdm]+))?"
    r"(?:[\s~]*(?:\\,|\\ )?[\s~]*(?P<f>ff?\.?|\\psqq|\\psq))?\s*$",
    re.I,
)


def parse_page(text: str) -> Tuple[str, Optional[int], Optional[int], str, bool]:
    """(raw text, start, end, following, valid)."""
    raw = (text or "").replace("~", " ").replace("\\,", " ").strip()
    raw = re.sub(r"\s+", " ", raw)
    if not raw:
        return "", None, None, "", True
    m = _PAGE.match(raw)
    if not m:
        return raw, None, None, "", False
    start, end = m.group("start"), m.group("end")
    f = (m.group("f") or "").lower().rstrip(".")
    f = {"\\psq": "f", "\\psqq": "ff"}.get(f, f)
    clean = re.sub(r"^(S\.|s\.|p\.|pp\.|Seiten?|pages?)\s*", "", raw, flags=re.I).strip()
    clean = clean.replace("\\psqq", " ff.").replace("\\psq", " f.").replace("  ", " ")
    if start.isdigit():
        end_i = int(end) if end and end.isdigit() else None
        if end_i is not None and end_i < int(start) and len(end) < len(start):
            # the short form "123-27" means 123 to 127 (earlier: step 5 read it as "no page")
            end_i = int(start[:len(start) - len(end)] + end)
        if end_i is not None and end_i < int(start):
            return clean, int(start), None, f, False
        return clean, int(start), end_i, f, True
    return clean, None, None, f, True


def _mask_latex_comments(text: str) -> str:
    """Replace comments (% to end of line, not \\%) with spaces of the same length."""
    return re.sub(r"(?<!\\)%[^\n]*", lambda m: " " * len(m.group(0)), text)


_LATEX_CMD = re.compile(r"\\(?P<name>(?:auto|text|paren|foot|smart|super)?cites?|citep|citet|footcitetext)\*?(?![A-Za-z])")


def _read_group(text: str, i: int, open_c: str, close_c: str) -> Tuple[Optional[str], int]:
    j = i
    while j < len(text) and text[j] in " \t":
        j += 1
    if j >= len(text) or text[j] != open_c:
        return None, i
    depth, k = 0, j
    while k < len(text):
        if text[k] == open_c:
            depth += 1
        elif text[k] == close_c:
            depth -= 1
            if depth == 0:
                return text[j + 1:k], k + 1
        k += 1
    return None, i


def _latex_citations(text: str, out: Parsed) -> None:
    for m in _LATEX_CMD.finditer(text):
        name = m.group("name")
        multi = name.endswith("cites")
        i = m.end()
        items: List[CiteItem] = []
        while multi:                                    # skip \autocites(pre)(post)
            grp, j = _read_group(text, i, "(", ")")
            if grp is None:
                break
            i = j
        while True:
            opts = []
            while True:
                grp, j = _read_group(text, i, "[", "]")
                if grp is None:
                    break
                opts.append(grp)
                i = j
            keys, j = _read_group(text, i, "{", "}")
            if keys is None:
                break
            i = j
            prenote, postnote = ("", opts[0]) if len(opts) == 1 else (opts[0], opts[1]) if len(opts) >= 2 else ("", "")
            key_list = [k.strip() for k in keys.split(",") if k.strip()]
            raw, start, end, following, valid = parse_page(postnote)
            if not valid:
                out.warnings.append(t("cite.page_not_recognised", page=postnote, where=text[m.start():i]))
            if len(key_list) > 1 and raw:
                out.warnings.append(t("cite.page_ambiguous", where=text[m.start():i]))
            for key in key_list:
                items.append(CiteItem(key, raw, start, end, following, prenote.strip()))
            if not multi:
                break
        if items:
            out.citations.append(Citation(m.start(), i, text[m.start():i], name, items))


_MD_KEY = r"[A-Za-z0-9_][\w:.#$%&+?<>~/-]*"
_MD_BRACKET = re.compile(r"\[(?P<body>[^\[\]]*?(?<![\w.])-?@" + _MD_KEY + r"[^\[\]]*)\]")
_MD_NARRATIVE = re.compile(r"(?<![\w@\[])@(?P<key>" + _MD_KEY + r")(?P<page>\s*\[[^\[\]@]*\])?")


def _md_citations(text: str, out: Parsed) -> None:
    taken: List[Tuple[int, int]] = []
    for m in _MD_BRACKET.finditer(text):
        items = []
        for part in m.group("body").split(";"):
            pm = re.match(r"^(?P<pre>.*?)-?@(?P<key>" + _MD_KEY + r")\s*(?:,\s*(?P<loc>.*))?$", part.strip())
            if not pm:
                continue
            raw, start, end, following, valid = parse_page(pm.group("loc") or "")
            if not valid:
                out.warnings.append(t("cite.page_not_recognised", page=pm.group("loc"), where=m.group(0)))
            items.append(CiteItem(pm.group("key").rstrip(".,"), raw, start, end, following, pm.group("pre").strip()))
        if items:
            out.citations.append(Citation(m.start(), m.end(), m.group(0), "md", items))
            taken.append((m.start(), m.end()))
    for m in _MD_NARRATIVE.finditer(text):
        if any(a <= m.start() < b for a, b in taken):
            continue
        loc = (m.group("page") or "").strip()[1:-1] if m.group("page") else ""
        raw, start, end, following, valid = parse_page(loc)
        if not valid:
            out.warnings.append(t("cite.page_not_recognised", page=loc, where=m.group(0)))
        out.citations.append(Citation(m.start(), m.end(), m.group(0), "md",
                                      [CiteItem(m.group("key").rstrip(".,"), raw, start, end, following)]))


_FOREIGN = re.compile(
    r"\((?:(?:vgl\.|see|cf\.)\s*)?[A-ZÄÖÜ][\w\-]+(?:\s+(?:et al\.|u\.\s?a\.|und|and|&)\s*(?:[A-ZÄÖÜ][\w\-]*)?)?,?\s+"
    r"(?:19|20)\d{2}[a-z]?(?:,\s*(?:S\.|p\.|pp\.)\s*[\dfF.\s–-]+)?\)"
)
MISSING_SOURCE = re.compile(r"\[(?:MISSING SOURCE|BELEG FEHLT)\]")
OWN = re.compile(r"\[(?:OWN|EIGEN):\s*([^\]]*)\]")
RESULT_MD = re.compile(r"\[(?:RESULT|ERG):\s*([^/\]\s]+)\s*/\s*([^\]\s]+)\s*\]")
RESULT_TEX = re.compile(r"\\(?:result|ergebnis)\{([^}]*)\}\{([^}]*)\}")
# Tables and figures of approved analyses: placed where the marker stands, numbered and captioned by the export;
# REF names one in the text ("Table 2"). Earlier: chapters could only name "table tab_scope", and the
# Word file had neither tables nor figures.
OBJECT_MD = re.compile(r"\[(TABLE|FIGURE|REF|TABELLE|ABBILDUNG|VERWEIS):\s*([^/\]\s]+)\s*/\s*([^\]\s]+)\s*\]")
OBJECT_TEX = re.compile(r"\\(resulttable|resultfigure|resultref)\{([^}]*)\}\{([^}]*)\}")
_OBJECT_KIND = {"table": "table", "tabelle": "table", "resulttable": "table", "figure": "figure",
                "abbildung": "figure", "resultfigure": "figure", "ref": "ref", "verweis": "ref", "resultref": "ref"}


def object_kind(word: str) -> str:
    return _OBJECT_KIND[word.lower()]


def parse(text: str, fmt: str) -> Parsed:
    """fmt: 'latex' or 'markdown'."""
    out = Parsed()
    work = _mask_latex_comments(text) if fmt == "latex" else re.sub(
        r"<!--.*?-->", lambda m: " " * len(m.group(0)), text, flags=re.S)
    for m in MISSING_SOURCE.finditer(work):
        out.markers.append(Marker("missing_source", m.start(), m.end(), m.group(0)))
    for m in OWN.finditer(work):
        out.markers.append(Marker("own", m.start(), m.end(), m.group(0), text=m.group(1).strip()))
    if fmt == "latex":
        for m in RESULT_TEX.finditer(work):
            out.markers.append(Marker("result", m.start(), m.end(), m.group(0), a_id=m.group(1).strip(),
                                      name=m.group(2).strip()))
        for m in OBJECT_TEX.finditer(work):
            out.markers.append(Marker(object_kind(m.group(1)), m.start(), m.end(), m.group(0),
                                      a_id=m.group(2).strip(), name=m.group(3).strip()))
        _latex_citations(work, out)
    else:
        for m in RESULT_MD.finditer(work):
            out.markers.append(Marker("result", m.start(), m.end(), m.group(0), a_id=m.group(1), name=m.group(2)))
        for m in OBJECT_MD.finditer(work):
            out.markers.append(Marker(object_kind(m.group(1)), m.start(), m.end(), m.group(0), a_id=m.group(2),
                                      name=m.group(3)))
        masked = work
        for mk in out.markers:
            masked = masked[:mk.start] + " " * (mk.end - mk.start) + masked[mk.end:]
        _md_citations(masked, out)
    wanted = "\\autocite[x]{Key}" if fmt == "latex" else "[@Key, p. x]"
    for m in _FOREIGN.finditer(work):
        out.warnings.append(t("cite.foreign_form", wanted=wanted, found=m.group(0)))
    out.citations.sort(key=lambda c: c.start)
    out.markers.sort(key=lambda mk: mk.start)
    return out


def rename_key(text: str, old: str, new: str, fmt: str) -> str:
    """The same text with another citation key; every other word stays, also an e-mail address or a longer key."""
    name = re.escape(old)
    if fmt == "latex":
        def group(m):
            return re.sub(r"\{([^{}]*)\}",
                          lambda g: "{" + ",".join(new if k.strip() == old else k for k in g.group(1).split(",")) + "}",
                          m.group(0))
        return re.sub(r"\\[A-Za-z]*cite[A-Za-z]*\*?(?:\s*(?:\[[^\]]*\]|\{[^{}]*\}))+", group, text)
    return re.sub(rf"(?<![\w@.])@{name}(?![\w:#$%&+?<>~/-])(?!\.\w)", lambda _: f"@{new}", text)


def format_citation(key: str, page: str, fmt: str, thesis_language: str = "en", command: str = "autocite") -> str:
    """Citation in the project form (for suggestions and conversions)."""
    if fmt == "latex":
        page_tex = page.replace("–", "--").replace(" ff.", "\\psqq").replace(" f.", "\\psq")
        return f"\\{command}[{page_tex}]{{{key}}}" if page else f"\\{command}{{{key}}}"
    prefix = PAGE_PREFIX.get(thesis_language, "p.")
    return f"[@{key}, {prefix} {page}]" if page else f"[@{key}]"
