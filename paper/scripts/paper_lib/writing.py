"""Step 4 helpers: extracts of sources, the LaTeX frame (main.tex, preamble.tex) and the AI log.

Extracts: the extractor agent returns short verbatim excerpts with printed pages. 'paper save-extract' searches
every excerpt in the full text (find_quote) and writes sources/<key>.extract.md. An excerpt that is not found is
marked and must not be used. The extract remembers the hash of the full text; if that changes, it is outdated.
"""

from __future__ import annotations

import json
import re
from typing import Dict, List, Optional

from . import cite, csvio, outline, quotes, settings as cfg, state as st
from .common import PaperError, Project, append_log, now_iso, read_text, sha256_file, write_text_atomic
from .i18n import supported, t, tl

SECTIONS = ("question", "data", "method", "results", "limits")
MAX_QUOTE_WORDS = 60
_HASH = re.compile(r"full text sha256 ([0-9a-f]{64})")


# ---------------------------------------------------------------- extracts

def extract_path(project: Project, key: str):
    return project.sources_dir / f"{key}.extract.md"


def extract_status(project: Project, key: str) -> str:
    """missing | current | outdated (the full text changed since the extract was made)."""
    path = extract_path(project, key)
    if not path.is_file():
        return "missing"
    m = _HASH.search(read_text(path)[:400])
    row = quotes.source_row(project, key)
    current = sha256_file(project.root / (row.get("md_file") or f"sources/{key}.md"))
    return "current" if m and m.group(1) == current else "outdated"


def parse_extract(text: str) -> Dict[str, List[dict]]:
    """JSON of the extractor -> {section: [{statement, quote, page}]}. Unknown keys are an error."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise PaperError(t("err.extract_json", error=exc))
    if not isinstance(data, dict):
        raise PaperError(t("err.extract_format"))
    data = data.get("sections", data)
    out: Dict[str, List[dict]] = {}
    for section in SECTIONS:
        items = data.get(section) or []
        if not isinstance(items, list):
            raise PaperError(t("err.extract_format"))
        out[section] = []
        for item in items:
            if not isinstance(item, dict) or not str(item.get("statement", "")).strip():
                raise PaperError(t("err.extract_item", section=section))
            out[section].append({"statement": str(item["statement"]).strip(), "quote": str(item.get("quote", "")).strip(),
                                 "page": str(item.get("page", "")).strip()})
    unknown = [k for k in data if k not in SECTIONS and k not in ("key", "title")]
    if unknown:
        raise PaperError(t("err.extract_unknown", keys=", ".join(unknown)))
    return out


def _check_item(project: Project, key: str, item: dict) -> dict:
    if not item["quote"]:
        return {"status": "no_quote", "hint": ""}
    if len(item["quote"].split()) > MAX_QUOTE_WORDS:
        return {"status": "too_long", "hint": ""}
    raw, start, end, following, valid = cite.parse_page(item["page"])
    if not item["page"] or not valid:
        return {"status": "no_page", "hint": ""}
    labels = cite.CiteItem(key, raw, start, end, following).page_labels()
    res = quotes.find_quote(project, key, item["quote"], labels)
    return {"status": res["status"], "hint": res.get("hint", "")}


def save_extract(project: Project, key: str, text: str) -> dict:
    row = quotes.source_row(project, key)
    md = project.root / (row.get("md_file") or f"sources/{key}.md")
    if not md.is_file():
        raise PaperError(t("err.fulltext_missing", file=project.rel(md)))
    sections = parse_extract(text)
    counts: Dict[str, int] = {}
    lines = [f"<!-- paper: extract of {key}, full text sha256 {sha256_file(md)}, created {now_iso()}. "
             f"Written by 'paper save-extract'; do not edit. -->", "",
             t("extract.title", title=row.get("title", ""), key=key), "", t("extract.note"), ""]
    for section in SECTIONS:
        lines += [f"## {t(f'extract.section.{section}')}", ""]
        if not sections[section]:
            lines += [t("extract.not_stated"), ""]
            continue
        for item in sections[section]:
            check = _check_item(project, key, item)
            counts[check["status"]] = counts.get(check["status"], 0) + 1
            label = t(f"extract.status.{check['status']}")
            quote = (f" – {t('text.quoted', text=item['quote'])} ({t('extract.page', page=item['page'])})"
                     if item["quote"] else "")
            lines.append(f"- {item['statement']}{quote} **[{label}]**" + (f" {check['hint']}" if check["hint"] else ""))
        lines.append("")
    write_text_atomic(extract_path(project, key), "\n".join(lines))
    return {"key": key, "file": project.rel(extract_path(project, key)), "checked": counts}


def extracts_for(project: Project, chapter: str) -> List[dict]:
    """The assigned sources with the state of their extract and the full text to read; a chapter of an edited volume
    shares the volume's full text and is read only on its pages."""
    from .sources import chapter_pages
    out = []
    for k in st.assignment_for(project, chapter):
        row = quotes.source_row(project, k)
        span = chapter_pages(row)
        out.append({"key": k, "status": extract_status(project, k), "file": project.rel(extract_path(project, k)),
                    "fulltext": row.get("md_file", ""), "pages": f"{span[0]}-{span[1]}" if span else ""})
    return out


# ---------------------------------------------------------------- LaTeX frame

BABEL = {"de": "ngerman", "en": "english", "fr": "french", "es": "spanish", "it": "italian", "nl": "dutch"}
_HEADING = re.compile(r"^(?P<level>#{1,6})\s+(?:(?P<number>\d+(?:\.\d+)*)\.?\s+)?(?P<title>.*?)\s*(?:\{#(?P<id>[^\s}]+)[^}]*\})?\s*$")
_LEVELS = ("section", "subsection", "subsubsection", "paragraph", "subparagraph")
_SPECIAL = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{",
            "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}


BIBLATEX = {"apa": "style=apa", "notes": "style=verbose-ibid,autocite=footnote", "numeric": "style=numeric",
            "harvard": "style=authoryear", "authoryear": "style=authoryear"}


def citation_family(citation_style: str) -> str:
    """apa | notes | numeric | harvard | authoryear, from the citation style in project.md (free text, by words).
    The LaTeX frame (biblatex) and the Word export (CSL file, export.py) use the same family."""
    s = citation_style.lower()
    if "apa" in s:
        return "apa"
    if any(w in s for w in ("foot", "fußnote", "fussnote", "german", "deutsch")):
        return "notes"
    if any(w in s for w in ("numeric", "ieee", "vancouver", "nummer")):
        return "numeric"
    if "harvard" in s:
        return "harvard"
    return "authoryear"


def biblatex_options(citation_style: str) -> str:
    """biblatex options for the citation style in project.md."""
    return BIBLATEX[citation_family(citation_style)]


def escape(text: str) -> str:
    return "".join(_SPECIAL.get(c, c) for c in text)


def headings(text: str) -> List[dict]:
    out = []
    for line in text.splitlines():
        m = _HEADING.match(line.strip())
        if m and m.group("level") != "#":
            out.append({"level": len(m.group("level")), "title": m.group("title").strip(), "id": m.group("id") or "",
                        "number": m.group("number") or ""})
    return out


def outline_heads(project: Project) -> List[dict]:
    """Headings of the outline with their LaTeX level (0 = section), in order."""
    outline.load(project.outline_md)                        # raises on a broken outline
    heads = headings(read_text(project.outline_md))
    top = min((h["level"] for h in heads), default=2)
    return [{**h, "depth": h["level"] - top} for h in heads]


def latex_command(depth: int) -> str:
    return _LEVELS[min(depth, len(_LEVELS) - 1)]


QUOTES = {"de": ("„", "“", "‚", "‘"), "en": ("“", "”", "‘", "’")}
_STRAIGHT = re.compile(r'"([^"\n]*)"')


def paper_lang(language: str) -> str:
    """Words that stand in the paper itself come in its language, not in the language of the plugin (e.g.
    "Literaturverzeichnis" in an English paper)."""
    return language if language in supported() else "en"


def paper_title(project: Project, language: str = "") -> str:
    """The title of the paper: the setting `title`, else the topic in project.md, else the project name (earlier: the
    Word file was titled "Seminararbeit"; earlier: the topic was the assignment's whole
    sentence). With a language, straight double quotes become the typographic ones of that language (earlier: "land
    grabbing" in the title gave two closing marks in LaTeX)."""
    from .settings import topic_line
    title = cfg.load_settings(project.project_md).get("title", "").strip() or topic_line(project.project_md) \
        or st.load(project).get("name", project.root.name)
    if not language:
        return title
    opening, closing = QUOTES.get(paper_lang(language), QUOTES["en"])[:2]
    return _STRAIGHT.sub(lambda m: opening + m.group(1) + closing, title)


def draft_suffix(language: str) -> str:
    """" – Draft" in the language of the paper (e.g. the German word in an English paper)."""
    lang = paper_lang(language)
    return f" – {tl(lang, 'export.draft_title')}"


def main_text(project: Project, values: Dict[str, str], title_suffix: str = "", data_appendix: bool = True) -> str:
    """main.tex: chapters by \\InputIfFileExists in the order of the outline, biblatex after the citation style; with
    own analyses the appendix "Data sources" after the bibliography (07_data/data_sources.tex), unless left out."""
    lang = BABEL.get(values.get("thesis_language", "en"), "english")
    paper = paper_lang(values.get("thesis_language", "en"))
    body = []
    for h in outline_heads(project):
        body.append(f"\\{latex_command(h['depth'])}{{{escape(h['title'])}}}" + (f"\\label{{{h['id']}}}" if h["id"] else ""))
        if h["id"]:
            body.append(f"\\InputIfFileExists{{04_chapters/{h['id']}.tex}}{{}}{{\\textit{{{escape(tl(paper, 'latex.not_written'))}}}}}")
        body.append("")
    return "\n".join([
        f"% {t('latex.generated')}",
        "\\documentclass[12pt,a4paper]{scrartcl}",
        "\\usepackage[T1]{fontenc}",
        f"\\usepackage[{lang}]{{babel}}",
        "\\usepackage{csquotes}",
        f"\\usepackage[backend=biber,{biblatex_options(values.get('citation_style', ''))}]{{biblatex}}"
        f" % citation_style: {escape(values.get('citation_style', ''))}",
        "\\addbibresource{refs.bib}",
        "\\input{preamble}",
        *(["\\input{07_data/results}"] if values.get("data_module") == "on" else _results_off(project)),
        "",
        f"\\title{{{escape(paper_title(project, values.get('thesis_language', 'en')) + title_suffix)}}}",
        "\\begin{document}",
        "\\maketitle",
        "\\tableofcontents",
        "",
        *body,
        "\\printbibliography",
        *(["\\InputIfFileExists{07_data/data_sources.tex}{}{}"] if values.get("data_module") == "on" and data_appendix
          else []),
        "\\end{document}",
        "",
    ])


def _results_off(project: Project) -> List[str]:
    """Own analyses switched off after analyses were made: a reference left in a chapter shows ?? in a draft instead
    of breaking the compilation (the export check names it)."""
    if not st.load(project).get("analyses"):
        return []
    return ["\\providecommand{\\result}[2]{\\textbf{??}}", "\\providecommand{\\resulttable}[2]{\\textbf{??}}",
            "\\providecommand{\\resultfigure}[2]{\\textbf{??}}", "\\providecommand{\\resultref}[2]{\\textbf{??}}"]


PREAMBLE_START = "% {note}\n% \\usepackage[margin=2.5cm]{{geometry}}\n"


def build_latex(project: Project) -> dict:
    values = cfg.load_settings(project.project_md)
    if values["chapter_format"] != "latex":
        raise PaperError(t("err.latex_format"))
    if not project.outline_md.is_file():
        raise PaperError(t("err.latex_no_outline"))
    main = main_text(project, values)
    if values.get("data_module") == "on":
        from .data import write_results_tex
        from .datasources import appendix
        write_results_tex(project)
        write_text_atomic(project.root / "07_data" / "data_sources.tex", appendix(project, values, "latex") + "\n")
    write_text_atomic(project.root / "main.tex", main)
    preamble = project.root / "preamble.tex"
    created = False
    if not preamble.exists():
        write_text_atomic(preamble, PREAMBLE_START.format(note=t("latex.preamble")))
        created = True
    return {"main": "main.tex", "chapters": [h["id"] for h in outline_heads(project) if h["id"]],
            "preamble_created": created}


# ---------------------------------------------------------------- AI log

def note_ai_revision(project: Project, chapter: str) -> bool:
    """Claude changed an approved chapter with Edit or Write (the PostToolUse hook; a user's change in the editor
    never comes through it). The first change after each approval goes into logs/ai_log.md, every change is counted
    in state.json for the statement of own contribution (earlier: nine chapters revised after the
    check stood nowhere in the statement). True if a new revision round began."""
    state = st.load(project)
    approvals = [h for h in state.get("history", []) if h.get("action") == "done" and h.get("target") == f"{chapter}:4"]
    if not approvals:
        return False                                   # the first draft: recorded by `paper ai-log`
    revisions = state.setdefault("revisions", {})
    rev = revisions.get(chapter) or {}
    new_round = rev.get("approvals") != len(approvals)          # the n-th approval this round of changes follows
    rev.update(approvals=len(approvals), time=now_iso(), edits=int(rev.get("edits", 0)) + 1,
               rounds=int(rev.get("rounds", 0)) + (1 if new_round else 0))
    revisions[chapter] = rev
    st.save(project, state)
    if new_round:
        append_log(project.ai_log, t("log.ai_chapter_revised", time=now_iso(), chapter=chapter))
    return new_round


def ai_log_chapter(project: Project, chapter: str, user_input: Optional[str] = None) -> dict:
    """Entry in logs/ai_log.md: which chapter was drafted with which mode and which sources it cites."""
    values = cfg.load_settings(project.project_md)
    path = st.chapter_file(project, chapter, values)
    if not path.is_file():
        raise PaperError(t("err.chapter_file_missing", chapter=chapter))
    cited = cite.parse(read_text(path), values["chapter_format"]).keys()
    known = {r["key"] for r in csvio.read_rows(project.sources_csv)}
    entry = {"chapter": chapter, "mode": values["writing_mode"], "cited": [k for k in cited if k in known],
             "assigned": st.assignment_for(project, chapter)}
    line = t("log.ai_chapter", time=now_iso(), chapter=chapter, mode=entry["mode"],
             cited=", ".join(entry["cited"]) or "-", assigned=", ".join(entry["assigned"]) or "-",
             input=t("log.input_ref", n=user_input) if user_input else "")
    lines = read_text(project.ai_log).rstrip("\n").split("\n") if project.ai_log.is_file() else []
    same = lambda a, b: re.sub(r"^- \S+ – ", "", a) == re.sub(r"^- \S+ – ", "", b)   # noqa: E731
    if lines and same(lines[-1], line):
        lines[-1] = line              # the same chapter again right after a small fix: one entry, not two
        write_text_atomic(project.ai_log, "\n".join(lines) + "\n")
    else:
        append_log(project.ai_log, line)
    return entry
