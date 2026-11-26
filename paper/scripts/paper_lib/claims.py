"""Generate and reconcile claims.csv from the chapters (paper claims sync).

One row per supported statement and source. Unchanged sentences keep their check status (same hash of the
normalised sentence including the citation); changed sentences become "unchecked".
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import cite, csvio, outline, settings as cfg
from .common import PaperError, Project, read_text, sha256_text
from .i18n import t
from .textnorm import normalize_text

ABBREVIATIONS = [
    "z. B.", "z.B.", "d. h.", "d.h.", "u. a.", "u.a.", "bzw.", "vgl.", "Vgl.", "S.", "s.", "ca.", "Nr.", "Bd.", "Hrsg.",
    "et al.", "Abb.", "Tab.", "Kap.", "Aufl.", "f.", "ff.", "i. e.", "e. g.", "i.e.", "e.g.", "etc.", "Dr.", "Prof.",
    "vs.", "insb.", "ggf.", "sog.", "usw.", "evtl.", "inkl.", "Jh.", "Mio.", "Mrd.", "Fig.", "Eq.", "No.", "Vol.", "pp.",
    "p.", "cf.", "Cf.", "ed.", "eds.", "Ch.", "Sec.", "approx.", "resp.",
]
_QUOTE = re.compile(r'„([^“”"]+)[“”"]|"([^"]+)"|“([^”]+)”|\\enquote\{([^}]*)\}|»([^«]+)«')
_NUMBER = re.compile(r"\d+[,.]\d+|\d+\s?(?:%|Prozent|percent|per cent|Prozentpunkte|percentage points)|"
                     r"\b(?!(?:19|20)\d{2}\b)\d{2,}\b")
STATUS_NEW = "unchecked"
_PH_C, _PH_M = "\u27e6C", "\u27e6M"


def _strip_latex(text: str) -> str:
    text = re.sub(r"(?<!\\)%[^\n]*", "", text)
    text = re.sub(r"\\(section|subsection|subsubsection|chapter|paragraph)\*?\{[^}]*\}", "\n\n", text)
    text = re.sub(r"\\(label|input|include|begin|end|ref|pageref|cref)\{[^}]*\}", " ", text)
    text = re.sub(r"\\(textit|textbf|emph|underline|textsc|mbox)\{([^}]*)\}", r"\2", text)
    text = re.sub(r"\\footnote\{", " ", text)
    return re.sub(r"\\item\b", "\n\n", text)


def _strip_markdown(text: str) -> str:
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = re.sub(r"(?m)^#{1,6} .*$", "\n\n", text)
    text = re.sub(r"(?m)^\s*([-*+]|\d+\.)\s+", "\n\n", text)
    return text.replace("**", "").replace("__", "")


def sentences(text: str, fmt: str) -> List[Tuple[str, cite.Parsed]]:
    """Sentences with their citations and markers. Citations after the full stop (footnotes) belong to the
    sentence before."""
    parsed = cite.parse(text, fmt)
    spans = sorted([(c.start, c.end, f"{_PH_C}{i}\u27e7") for i, c in enumerate(parsed.citations)] +
                   [(m.start, m.end, f"{_PH_M}{i}\u27e7") for i, m in enumerate(parsed.markers)])
    work, last = [], 0
    for start, end, ph in spans:
        work += [text[last:start], ph]
        last = end
    work.append(text[last:])
    plain = "".join(work)
    plain = _strip_latex(plain) if fmt == "latex" else _strip_markdown(plain)
    protected = plain
    for abbr in sorted(ABBREVIATIONS, key=len, reverse=True):
        protected = re.sub(r"(?<![\w\u2024])" + re.escape(abbr), abbr.replace(".", "\u2024"), protected)
    protected = re.sub(r"(\d)\.(\d)", "\\1\u2024\\2", protected)
    protected = re.sub(r"([.!?])(\u27e6C\d+\u27e7)", r"\1 \2", protected)      # footnote right after the full stop
    raw: List[str] = []
    for para in re.split(r"\n\s*\n", protected):
        para = " ".join(para.split())
        if not para:
            continue
        parts = re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ„\"“(\[\u27e6])|(?<=[.!?][“”\"])\s+(?=[A-ZÄÖÜ])", para)
        for part in parts:
            if raw and re.match(r"^(\u27e6[CM]\d+\u27e7\s*)+$", part):
                raw[-1] += " " + part                                 # only a citation after the full stop
            elif raw and part.startswith(_PH_C) and raw[-1].endswith((".", "!", "?")):
                m = re.match(r"^((?:\u27e6C\d+\u27e7\s*)+)(.*)$", part)
                raw[-1] += " " + m.group(1).strip()
                if m.group(2).strip():
                    raw.append(m.group(2).strip())
            else:
                raw.append(part)
    out = []
    for s in raw:
        s = s.replace("\u2024", ".")
        cits = [parsed.citations[int(i)] for i in re.findall(r"\u27e6C(\d+)\u27e7", s)]
        marks = [parsed.markers[int(i)] for i in re.findall(r"\u27e6M(\d+)\u27e7", s)]
        restored = re.sub(r"\u27e6C(\d+)\u27e7", lambda m: parsed.citations[int(m.group(1))].raw, s)
        restored = re.sub(r"\u27e6M(\d+)\u27e7", lambda m: parsed.markers[int(m.group(1))].raw, restored)
        out.append((restored, cite.Parsed(cits, marks, [])))
    return out


def unbacked(text: str, fmt: str) -> List[str]:
    """Sentences without a citation and without a marker ([OWN: …], [MISSING SOURCE]): either an own thought that
    should be marked, or a statement that needs a source (e.g. no [OWN] anywhere)."""
    out = []
    for sentence, parsed in sentences(text, fmt):
        if not parsed.citations and not parsed.markers and len(sentence.split()) >= 4:
            out.append(sentence)
    return out


def _kind(sentence: str, item: Optional[cite.CiteItem]) -> Tuple[str, str]:
    quotes = [next(g for g in m.groups() if g) for m in _QUOTE.finditer(sentence)]
    if quotes and item is not None:
        return "quote", max(quotes, key=len)
    without = re.sub(r"\\[a-z]*cites?\*?(\[[^\]]*\])*\{[^}]*\}|\[@[^\]]*\]|@\w+(\s*\[[^\]]*\])?", " ", sentence)
    if _NUMBER.search(without):
        return "number", ""
    return "paraphrase", ""


def unreferenced_numbers(text: str, fmt: str) -> List[str]:
    """Sentences with a figure but without any citation or marker (reported in own_analysis chapters)."""
    out = []
    for sentence, parsed in sentences(text, fmt):
        if not parsed.citations and not parsed.markers and _NUMBER.search(sentence):
            out.append(sentence)
    return out


def chapter_claims(chapter_id: str, text: str, fmt: str) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    seen: Dict[str, int] = {}
    for sentence, parsed in sentences(text, fmt):
        if not parsed.citations and not parsed.markers:
            continue
        s_hash = sha256_text(normalize_text(sentence))[:16]
        entries = []
        for c in parsed.citations:
            for item in c.items:
                entries.append((item.key, item.page_text(), *_kind(sentence, item), STATUS_NEW, ""))
        for m in parsed.markers:
            if m.kind == "missing_source":
                entries.append(("", "", "paraphrase", "", "unsupported", "MISSING SOURCE"))
            elif m.kind == "own":
                entries.append(("", "", "own", "", "own", m.text))
            elif m.kind == "result":
                entries.append((f"{m.a_id}/{m.name}", "", "result", "", STATUS_NEW, ""))
            # a table, figure or reference to one is no statement: the gate and the export check it
        for key, page, kind, quote, status, note in entries:
            base = f"{chapter_id}|{s_hash}|{key}|{page}"
            seen[base] = seen.get(base, 0) + 1
            rows.append({"id": "a" + sha256_text(f"{base}|{seen[base]}")[:10], "chapter_id": chapter_id,
                         "sentence": sentence, "sentence_hash": s_hash, "key": key, "page": page, "kind": kind,
                         "quote_text": quote, "status": status, "note": note})
    return rows


def status_words(path: Path) -> int:
    """The length as STATUS.md and the reports count it (without citations and markers), so that the chat names the
    same number (earlier: the chat said 4,020 words, STATUS.md 3,834)."""
    from .status import word_count
    return word_count(path)


def quote_notes(project: Project, rows: List[Dict[str, str]]) -> List[str]:
    """Text in quotation marks counts as a verbatim quote; say right after writing which ones are not on the cited
    page (earlier: terms set in quotation marks for emphasis came up only in the check, as 26
    corrections across all chapters)."""
    from .quotes import find_quote
    out, seen = [], set()
    for r in rows:
        if r["kind"] != "quote" or (r["key"], r["quote_text"]) in seen:
            continue
        seen.add((r["key"], r["quote_text"]))
        raw, start, end, following, valid = cite.parse_page(r["page"])
        labels = cite.CiteItem(r["key"], raw, start, end, following).page_labels() if raw and valid else []
        try:
            res = find_quote(project, r["key"], r["quote_text"], labels)
        except PaperError:
            continue                                     # unknown key or no full text: check_citations says so
        if res["status"] != "verified":
            out.append(t("claims.quote_not_verbatim", quote=r["quote_text"], key=r["key"], page=r["page"],
                         hint=res["hint"]))
    return out


def chapter_files(project: Project, values: dict) -> Dict[str, Path]:
    ext = project.chapter_ext(values["chapter_format"])
    if not project.chapters_dir.is_dir():
        return {}
    return {p.stem: p for p in sorted(project.chapters_dir.glob(f"*{ext}"))}


def check_citations(project: Project, chapter_id: str, text: str, fmt: str) -> List[str]:
    """Notes: unknown keys, unassigned sources (chapter type content), missing pages, other forms."""
    parsed = cite.parse(text, fmt)
    sources = {r["key"]: r for r in csvio.read_rows(project.sources_csv) if r.get("key")}
    try:
        chapter = outline.by_id(outline.load(project.outline_md)).get(chapter_id)
        ctype = chapter.type if chapter else "content"
    except PaperError:
        ctype = "content"
    assigned = {r["key"] for r in csvio.read_rows(project.assignment_csv) if r.get("chapter_id") == chapter_id}
    notes = list(parsed.warnings)
    if ctype == "own_analysis":
        notes += [t("gate.number_without_reference", sentence=s[:120]) for s in unreferenced_numbers(text, fmt)]
    from . import datasources
    data_keys = set(datasources.all_sources(project)) - set(sources)
    for c in parsed.citations:
        for item in c.items:
            if item.key in data_keys:
                continue                                 # a data source is cited without a page
            if item.key not in sources:
                notes.append(t("claims.unknown_key", key=item.key, raw=c.raw))
            elif ctype == "content" and item.key not in assigned:
                notes.append(t("claims.not_assigned", key=item.key, raw=c.raw))
            if not item.has_page:
                notes.append(t("claims.page_missing", raw=c.raw))
    return notes


def sync(project: Project, only: Optional[str] = None) -> dict:
    values = cfg.load_settings(project.project_md)
    fmt = values["chapter_format"]
    files = chapter_files(project, values)
    if only and only not in files:
        raise PaperError(t("err.chapter_file_missing", chapter=only))
    old = csvio.read_rows(project.claims_csv)
    old_by_id = {r["id"]: r for r in old}
    keep = [r for r in old if r.get("chapter_id") not in files or (only and r.get("chapter_id") != only)]
    report: Dict[str, dict] = {}
    new_rows: List[Dict[str, str]] = []
    for cid, path in files.items():
        if only and cid != only:
            continue
        text = read_text(path)
        rows = chapter_claims(cid, text, fmt)
        before = [r for r in old if r.get("chapter_id") == cid]
        unchanged = 0
        for r in rows:
            prev = old_by_id.get(r["id"])
            if prev:
                unchanged += 1
                for col in ("status", "evidence", "evidence_page", "checked_by", "checked_at", "input_ref", "note"):
                    r[col] = prev.get(col, "")
        new_sentences = {r["sentence_hash"] for r in rows}
        changed = len(new_sentences - {r["sentence_hash"] for r in before})
        report[cid] = {
            "claims": len(rows), "unchanged": unchanged, "new_or_changed": len(rows) - unchanged,
            "words": status_words(path),
            "removed": len({r["id"] for r in before} - {r["id"] for r in rows}),
            "share_changed_sentences": round(changed / len(new_sentences), 3) if before and new_sentences else 0.0,
            "notes": check_citations(project, cid, text, fmt) + quote_notes(project, rows),
        }
        new_rows += rows
    csvio.write_schema(project.claims_csv, "claims", keep + new_rows)
    return report


REPEAT_RATIO = 0.8
REPEAT_MIN_WORDS = 10


def _plain_parts(sentence: str) -> List[str]:
    """The sentence without citations and without the frame of an own-thought marker, split into its sentences (a
    marker [OWN: …] may hold several)."""
    text = re.sub(r"\[[^\]]*@[^\]]*\]|\\\w*cites?\*?(\[[^\]]*\])*\{[^}]*\}", " ", sentence)
    text = re.sub(r"\[(?:OWN|EIGEN):\s*|\]", " ", text)
    return [" ".join(part.split()) for part in re.split(r"(?<=[.!?])\s+(?=[A-Z“\"])", text) if part.strip()]


def repeats(project: Project, chapter_ids: List[str], values: Dict[str, str]) -> List[dict]:
    """Sentences of the given chapters that stand almost word for word in another chapter (earlier:
    the introduction repeated four sentences of 2.1, 2.2 and 3.1, the conclusion two of the discussion). Only a note:
    a frame chapter may name the same finding, in new words."""
    import difflib
    files = chapter_files(project, values)
    texts = {cid: [(part, part.lower()) for s, _ in sentences(read_text(path), values["chapter_format"])
                   for part in _plain_parts(s)]
             for cid, path in files.items()}
    found, pairs = [], set()
    for cid in chapter_ids:
        for sentence, plain in texts.get(cid, []):
            if len(plain.split()) < REPEAT_MIN_WORDS:
                continue
            for other, items in texts.items():
                if other == cid:
                    continue
                for other_sentence, other_plain in items:
                    if frozenset(((cid, plain), (other, other_plain))) in pairs:
                        continue                                  # named once, from the other chapter
                    m = difflib.SequenceMatcher(None, plain, other_plain)
                    if m.real_quick_ratio() >= REPEAT_RATIO and m.quick_ratio() >= REPEAT_RATIO \
                            and m.ratio() >= REPEAT_RATIO:
                        found.append({"chapter": cid, "sentence": sentence, "other": other,
                                      "other_sentence": other_sentence, "ratio": round(m.ratio(), 2)})
                        pairs.add(frozenset(((cid, plain), (other, other_plain))))
                        break
    return found

