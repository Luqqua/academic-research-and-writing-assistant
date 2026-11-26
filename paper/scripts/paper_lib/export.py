"""Export into 06_export/ (/paper:export pdf|word|overleaf).

overleaf  a zip to upload to Overleaf ("New project" -> "Upload project"): main.tex, preamble.tex, refs.bib, the
          chapters, results.tex and tables/figures of approved analyses. Nothing else: no full texts (sources/),
          no raw data, no logs. Needs nothing installed (Markdown chapters: Pandoc, to turn them into LaTeX).
word      .docx through Pandoc with --citeproc and a CSL file (csl/, or an own .csl in 06_export/); formal
          requirements through 06_export/template.docx if present.
pdf       the same LaTeX tree as for Overleaf, compiled by an own TeX installation (latexmk + biber) or by
          Tectonic + Biber that 'paper setup pdf' installs into the plugin's data folder.

A final export needs every chapter approved (step 4) and checked (step 5) and no [MISSING SOURCE]; otherwise only
a draft, which the user asks for explicitly (--draft): its title and file name say so. [OWN: ...] markers are
always removed.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import cite, csvio, outline, settings as cfg, state as st, status, writing
from .common import PLUGIN_ROOT, PaperError, Project, append_log, now_iso, plugin_data_dir, read_text, sha256_file, \
    write_text_atomic
from .i18n import t, tl
from .snapshot import snapshot

FORMATS = ("pdf", "word", "overleaf")
CSL_DIR = PLUGIN_ROOT / "csl"
CSL = {"apa": "apa.csl", "harvard": "harvard-cite-them-right.csl", "notes": "chicago-shortened-notes-bibliography.csl",
       "numeric": "ieee.csl", "authoryear": "chicago-author-date.csl"}
LANG_TAG = {"de": "de-DE", "en": "en-US", "fr": "fr-FR", "es": "es-ES", "it": "it-IT", "nl": "nl-NL"}
QUOTES = writing.QUOTES
TEMPLATES = ("template.docx", "vorlage.docx")
COMPILE_TIMEOUT = 900

_OWN = re.compile(r"[ \t]*\[(?:OWN|EIGEN):[^\]]*\]")
_GRAPHICS = re.compile(r"(\\includegraphics(?:\[[^\]]*\])?\{)([^}]*)(\})")


# ---------------------------------------------------------------- checks

def preflight(project: Project) -> List[str]:
    """What stands against a final export (empty list: nothing)."""
    ev = st.check(project)
    values = cfg.load_settings(project.project_md)
    problems = []
    if ev.outline_error or not ev.chapter_list:
        return [t("export.no_outline")]
    retracted = {r["key"] for r in csvio.read_rows(project.sources_csv) if r.get("key") and csvio.is_retracted(r)}
    for step in ("1", "2", "3"):
        if ev.steps[step] != "done":
            problems.append(t("export.step_open", step=step, name=st.step_name(step), status=status.label(ev.steps[step])))
    for c in ev.chapter_list:
        v = ev.chapters[c.id]
        title = st.chapter_title(project, c.id, ev.chapter_list)        # earlier: the id is not for users
        path = st.chapter_file(project, c.id, values)
        if not path.is_file():
            problems.append(t("export.chapter_missing", chapter=title))
            continue
        if v["s4"] != "done":
            problems.append(t("export.chapter_not_approved", chapter=title, status=status.label(v["s4"])))
        elif "approved_text" not in (st.load(project).get("chapters", {}).get(c.id, {}).get("s4", {}).get("basis") or {}):
            problems.append(t("export.approval_before_e6", chapter=title))   # approved before 0.14: once again
        elif v["s5"] != "done":
            problems.append(t("export.chapter_not_checked", chapter=title, status=status.label(v["s5"])))
        missing = len(cite.MISSING_SOURCE.findall(read_text(path)))
        if missing:
            problems.append(t("export.missing_sources", chapter=title, n=missing))
        cited = {i.key for x in cite.parse(read_text(path), values["chapter_format"]).citations for i in x.items}
        bad = sorted(k for k in cited if k in retracted)
        if bad:
            problems.append(t("export.retracted", chapter=title, keys=", ".join(bad)))
        from . import datasources                  # earlier: the Land Matrix was not in the bibliography
        problems += [t("export.data_source_gap", chapter=title, problem=p)
                     for p in datasources.citation_gaps(project, read_text(path), values["chapter_format"])]
    problems += object_problems(project, values)
    return problems


# ---------------------------------------------------------------- texts of the chapters

def strip_own(text: str) -> str:
    return _OWN.sub("", text)


def quotes(text: str, language: str, depth: int = 0) -> str:
    """\\enquote{...} as typographic quotation marks of the language (Pandoc writes English ones)."""
    marks = QUOTES.get(language, QUOTES["en"])
    out, i = [], 0
    while True:
        j = text.find("\\enquote{", i)
        if j < 0:
            out.append(text[i:])
            return "".join(out)
        out.append(text[i:j])
        k = m = j + len("\\enquote{")
        level = 1
        while m < len(text) and level:
            if text[m] == "\\":
                m += 2
                continue
            level += {"{": 1, "}": -1}.get(text[m], 0)
            m += 1
        opening, closing = marks[2:] if depth % 2 else marks[:2]
        out.append(opening + quotes(text[k:m - 1], language, depth + 1) + closing)
        i = m


def page_suffixes(text: str) -> str:
    """\\psq / \\psqq as "f." / "ff.": Pandoc drops the biblatex commands and with them part of the page."""
    text = re.sub(r"\\psqq(?![A-Za-z])", r"\\,ff.", text)
    return re.sub(r"\\psq(?![A-Za-z])", r"\\,f.", text)


def _png_figures(text: str, project: Project) -> str:
    """Word cannot show PDF figures: take the PNG that paper_stats writes next to each one."""
    def repl(m):
        path = m.group(2)
        stem = path[:-4] if path.lower().endswith(".pdf") else path
        return m.group(1) + (stem + ".png" if (project.root / (stem + ".png")).is_file() else path) + m.group(3)
    return _GRAPHICS.sub(repl, text)


def _result_values(project: Project, language: str):
    from . import data
    approved = data.approved_results(project) if data.enabled(project) else {}

    def value(a_id: str, name: str) -> str:
        res = approved.get(a_id, {}).get(name)
        # format_value writes LaTeX (\\, before a unit); outside LaTeX a narrow no-break space
        return data.format_value(res, language).replace("\\,", "\u202f") if res else f"[{a_id}/{name}?]"
    return value


def _title(project: Project, draft: bool, language: str) -> str:
    name = writing.paper_title(project, language)
    return name + writing.draft_suffix(language) if draft else name


# ---------------------------------------------------------------- tables and figures of analyses

paper_lang = writing.paper_lang


def object_numbers(project: Project, values: Dict[str, str]) -> Dict[Tuple[str, str], Tuple[str, int]]:
    """{(a_id, name): (kind, number)}: tables and figures numbered in the order the chapters place them."""
    numbers: Dict[Tuple[str, str], Tuple[str, int]] = {}
    count = {"table": 0, "figure": 0}
    for h in writing.outline_heads(project):
        path = st.chapter_file(project, h["id"], values) if h["id"] else None
        if path is None or not path.is_file():
            continue
        for m in cite.parse(read_text(path), values["chapter_format"]).markers:
            if m.kind in count and (m.a_id, m.name) not in numbers:
                count[m.kind] += 1
                numbers[(m.a_id, m.name)] = (m.kind, count[m.kind])
    return numbers


def object_problems(project: Project, values: Dict[str, str]) -> List[str]:
    """Results, tables, figures and references that the export cannot set (for the check before a final export): of
    an analysis dropped after the chapter was written, not approved, or with own analyses switched off."""
    from . import data
    numbers = object_numbers(project, values)
    approved = data.approved_results(project) if data.enabled(project) else {}
    out = []
    try:
        chapters = outline.load(project.outline_md)
    except PaperError:
        chapters = []
    for h in writing.outline_heads(project):
        path = st.chapter_file(project, h["id"], values) if h["id"] else None
        if path is None or not path.is_file():
            continue
        for m in cite.parse(read_text(path), values["chapter_format"]).markers:
            if m.kind == "result":
                problem = data.marker_problem(project, m.a_id, m.name, approved)
                if problem:
                    out.append(t("export.object_problem", chapter=st.chapter_title(project, h["id"], chapters), problem=problem))
                continue
            if m.kind not in ("table", "figure", "ref"):
                continue
            problem = data.object_problem(project, m.kind, m.a_id, m.name, approved)
            if problem:
                out.append(t("export.object_problem", chapter=st.chapter_title(project, h["id"], chapters), problem=problem))
            elif m.kind == "ref" and (m.a_id, m.name) not in numbers:
                out.append(t("export.object_not_placed", chapter=st.chapter_title(project, h["id"], chapters), a_id=m.a_id, name=m.name))
    return list(dict.fromkeys(out))


_TEX_UNESCAPE = ((r"\textbackslash{}", "\\"), (r"\&", "&"), (r"\%", "%"), (r"\$", "$"), (r"\#", "#"), (r"\_", "_"),
                 (r"\{", "{"), (r"\}", "}"))


def table_rows(path: Path) -> List[List[str]]:
    """The cells of a table paper_stats wrote (tables/<name>.tex), as plain text."""
    rows = []
    inside = False
    for line in read_text(path).splitlines():
        line = line.strip()
        if line.startswith("\\begin{tabular}"):
            inside = True
            continue
        if line.startswith("\\end{tabular}"):
            break
        if not inside or not line or line == "\\hline" or line.startswith("%"):
            continue
        line = line[:-2].rstrip() if line.endswith("\\\\") else line
        cells = []
        for cell in re.split(r"(?<!\\)&", line):
            cell = cell.strip()
            for a, b in _TEX_UNESCAPE:
                cell = cell.replace(a, b)
            cells.append(cell)
        rows.append(cells)
    return rows


def _object_label(kind: str, number: int, caption: str, language: str) -> str:
    lang = paper_lang(language)
    word = tl(lang, "export.table_word") if kind == "table" else tl(lang, "export.figure_word")
    return f"{word} {number}: {caption}" if caption else f"{word} {number}"


def _md_objects(project: Project, text: str, numbers, language: str) -> str:
    """[TABLE|FIGURE|REF: a/n] in a Markdown chapter as a Pandoc table, figure or "Table 2" (Word export)."""
    from . import data

    def repl(m):
        kind, a_id, name = cite.object_kind(m.group(1)), m.group(2), m.group(3)
        info = data.object_info(project, a_id, kind, name)
        number = numbers.get((a_id, name))
        if info is None or number is None:
            return f"[{a_id}/{name}?]"
        if kind == "ref":
            return _object_label(info["kind"], number[1], "", language)
        label = _object_label(kind, number[1], info["caption"], language)
        note = datasources.source_line(project, a_id, "markdown", paper_lang(language))
        note = f"{note}\n\n" if note else ""
        if kind == "figure":
            return f"\n\n![{label}]({info['png']})\n\n{note}"
        rows = [[data.localize_number(c, language).replace("|", "\\|") for c in r]
                for r in table_rows(project.root / info["tex"])]
        if not rows:
            return f"[{a_id}/{name}?]"
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
        lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        return "\n\n" + "\n".join(lines) + f"\n\nTable: {label}\n\n{note}"
    from . import datasources
    return cite.OBJECT_MD.sub(repl, text)


def _tex_objects(project: Project, text: str, numbers, language: str) -> str:
    """\\resulttable / \\resultfigure / \\resultref in a LaTeX chapter, spelt out for Pandoc (Word export)."""
    from . import data

    def repl(m):
        kind, a_id, name = cite.object_kind(m.group(1)), m.group(2).strip(), m.group(3).strip()
        info = data.object_info(project, a_id, kind, name)
        number = numbers.get((a_id, name))
        if info is None or number is None:
            return writing.escape(f"[{a_id}/{name}?]")
        if kind == "ref":
            return writing.escape(_object_label(info["kind"], number[1], "", language))
        label = writing.escape(_object_label(kind, number[1], info["caption"], language))
        note = datasources.source_line(project, a_id, "latex", paper_lang(language))
        note = f"\n\n{note}\n\n" if note else ""
        if kind == "figure":
            return (f"\\begin{{figure}}\n\\includegraphics{{{info['png']}}}\n\\caption{{{label}}}\n\\end{{figure}}"
                    + note)
        rows = table_rows(project.root / info["tex"])
        width = max((len(r) for r in rows), default=1)
        body = "\n".join(" & ".join(writing.escape(data.localize_number(c, language)) for c in r) + " \\\\"
                         for r in rows)
        return (f"\\begin{{table}}\n\\caption{{{label}}}\n\\begin{{tabular}}{{{'l' * width}}}\n\\hline\n"
                f"{body}\n\\hline\n\\end{{tabular}}\n\\end{{table}}" + note)
    from . import datasources
    return cite.OBJECT_TEX.sub(repl, text)


def file_stem(project: Project, draft: bool) -> str:
    name = st.load(project).get("name", project.root.name)
    stem = re.sub(r"[^A-Za-z0-9]+", "_", name.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
                  .replace("Ä", "Ae").replace("Ö", "Oe").replace("Ü", "Ue").replace("ß", "ss")).strip("_") or "paper"
    return stem + ("_draft" if draft else "")


# ---------------------------------------------------------------- LaTeX tree (Overleaf, PDF)

def latex_tree(project: Project, target: Path, draft: bool, data_appendix: bool = True) -> List[str]:
    """Writes the files Overleaf or a TeX run needs into target/; returns their paths relative to target/."""
    values = cfg.load_settings(project.project_md)
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    files: List[str] = []

    def put(rel: str, text: Optional[str] = None, source: Optional[Path] = None) -> None:
        path = target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if source is not None:
            shutil.copyfile(source, path)
        else:
            path.write_text(text or "", encoding="utf-8")
        files.append(rel)

    put("main.tex", writing.main_text(project, values, writing.draft_suffix(values.get("thesis_language", "en"))
                                      if draft else "", data_appendix))
    preamble = project.root / "preamble.tex"
    if preamble.is_file():
        put("preamble.tex", source=preamble)
    else:
        put("preamble.tex", writing.PREAMBLE_START.format(note=t("latex.preamble")))
    if project.refs_bib.is_file():
        put("refs.bib", source=project.refs_bib)
    markdown = values["chapter_format"] == "markdown"
    language = values.get("thesis_language", "en")
    for h in writing.outline_heads(project):
        if not h["id"]:
            continue
        path = st.chapter_file(project, h["id"], values)
        if not path.is_file():
            continue
        text = strip_own(read_text(path))
        if markdown:
            # [RESULT: a/n] becomes \\result{a}{n} (value from results.tex); a token carries it through Pandoc
            refs = cite.RESULT_MD.findall(text)
            text = cite.RESULT_MD.sub(lambda m: f"PAPERRESULT{refs.index((m.group(1), m.group(2)))}X", text)
            # [TABLE|FIGURE|REF: a/n] becomes \\resulttable / \\resultfigure / \\resultref (defined in results.tex)
            objs = [(cite.object_kind(k), a, n) for k, a, n in cite.OBJECT_MD.findall(text)]
            text = cite.OBJECT_MD.sub(
                lambda m: f"PAPEROBJECT{objs.index((cite.object_kind(m.group(1)), m.group(2), m.group(3)))}X", text)
            text = _pandoc_text(text, "markdown", "latex", ["--biblatex"])
            text = re.sub(r"PAPERRESULT(\d+)X", lambda m: "\\result{%s}{%s}" % refs[int(m.group(1))], text)
            text = re.sub(r"PAPEROBJECT(\d+)X", lambda m: "\\result%s{%s}{%s}" % objs[int(m.group(1))], text)
        put(f"04_chapters/{h['id']}.tex", text)
    if values.get("data_module") == "on":
        from . import data
        data.write_results_tex(project)
        put("07_data/results.tex", source=project.root / data.RESULTS_TEX)
        if data_appendix:
            from . import datasources
            put("07_data/data_sources.tex", datasources.appendix(project, values, "latex") + "\n")
        for a_id in data.approved_results(project):
            folder = data.folder(project, a_id)
            for sub in ("tables", "figures"):
                for f in sorted((folder / sub).glob("*")) if (folder / sub).is_dir() else []:
                    if f.is_file() and f.suffix.lower() in (".tex", ".csv", ".pdf", ".png"):
                        put(f"07_data/analyses/{a_id}/{sub}/{f.name}", source=f)
    return files


def _pandoc_text(text: str, source: str, target: str, extra: List[str]) -> str:
    from .setup import pandoc_path
    pandoc = pandoc_path()
    if not pandoc:
        raise PaperError(t("err.export_needs_pandoc"))
    r = subprocess.run([pandoc, "-f", source, "-t", target, *extra], input=text, capture_output=True, text=True,
                       timeout=COMPILE_TIMEOUT)
    if r.returncode != 0:
        raise PaperError(t("err.pandoc", details=r.stderr.strip()[-800:]))
    return r.stdout


# ---------------------------------------------------------------- the three formats

def _output(project: Project, name: str) -> Path:
    project.export_dir.mkdir(exist_ok=True)
    path = project.export_dir / name
    if path.exists():
        snapshot(project, path)
    return path


def overleaf(project: Project, draft: bool, data_appendix: bool = True) -> Dict[str, object]:
    tree = project.work_dir / "export" / "overleaf"
    files = latex_tree(project, tree, draft, data_appendix)
    out = _output(project, file_stem(project, draft) + "_overleaf.zip")
    tmp = out.with_suffix(".part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in files:
            z.write(tree / rel, rel)
    os.replace(tmp, out)
    return {"file": project.rel(out), "files": files}


def csl_file(project: Project, values: Dict[str, str]) -> Path:
    own = sorted(project.export_dir.glob("*.csl")) if project.export_dir.is_dir() else []
    return own[0] if own else CSL_DIR / CSL[writing.citation_family(values.get("citation_style", ""))]


def word_source(project: Project, values: Dict[str, str], data_appendix: bool = True) -> Tuple[str, str]:
    """(Pandoc input format, the whole paper as one text) for the Word export; the appendix "Data sources" at the end
    (the Lua filter MOVE_BIBLIOGRAPHY puts the bibliography before it)."""
    language = values.get("thesis_language", "en")
    value = _result_values(project, language)
    numbers = object_numbers(project, values)
    markdown = values["chapter_format"] == "markdown"
    parts = []
    for h in writing.outline_heads(project):
        # the number of the outline stands in the heading, as the chapters refer to it ("Section 2.1"; earlier: the Word
        # headings had no numbers)
        title = f"{h['number']} {h['title']}" if h.get("number") else h["title"]
        if markdown:
            parts.append("#" * (h["depth"] + 1) + f" {title}" + (f" {{#{h['id']}}}" if h["id"] else ""))
        else:
            parts.append(f"\\{writing.latex_command(h['depth'])}*{{{writing.escape(title)}}}"
                         + (f"\\label{{{h['id']}}}" if h["id"] else ""))
        path = st.chapter_file(project, h["id"], values) if h["id"] else None
        if path is not None and path.is_file():
            text = strip_own(read_text(path))
            if markdown:
                text = cite.RESULT_MD.sub(lambda m: value(m.group(1), m.group(2)), text)
                text = _md_objects(project, text, numbers, language)
            else:
                text = cite.RESULT_TEX.sub(lambda m: writing.escape(value(m.group(1), m.group(2))), text)
                text = _tex_objects(project, text, numbers, language)
                text = _png_figures(quotes(page_suffixes(text), language), project)
            parts.append(text)
        elif path is not None:
            # a chapter not written yet stands in a draft as in main.tex (e.g. a bare heading in Word)
            lang = paper_lang(language)
            note = tl(lang, "latex.not_written")
            parts.append(f"*{note}*" if markdown else f"\\textit{{{writing.escape(note)}}}")
        parts.append("")
    if data_appendix and values.get("data_module") == "on":
        from . import datasources
        parts.append(datasources.appendix(project, values, "markdown" if markdown else "latex"))
    return ("markdown" if markdown else "latex"), "\n\n".join(parts)


# The appendix "Data sources" follows the bibliography, which Pandoc puts at the very end.
MOVE_BIBLIOGRAPHY = """-- paper plugin: the bibliography (with its heading) before the appendix "Data sources"
function Pandoc(doc)
  local blocks, refs_i, app_i = doc.blocks, nil, nil
  for i, b in ipairs(blocks) do
    if b.t == "Div" and b.identifier == "refs" then refs_i = i end
    if b.t == "Header" and b.identifier == "%s" then app_i = i end
  end
  if not (refs_i and app_i and app_i < refs_i) then return doc end
  local first = refs_i
  if refs_i > 1 and blocks[refs_i - 1].t == "Header" and blocks[refs_i - 1].classes:includes("unnumbered") then
    first = refs_i - 1
  end
  local moved = {}
  for i = first, refs_i do table.insert(moved, blocks[i]) end
  for i = refs_i, first, -1 do table.remove(blocks, i) end
  for j = #moved, 1, -1 do table.insert(blocks, app_i, moved[j]) end
  return doc
end
"""


_NAME_FIELD = re.compile(r"(?im)^(\s*(?:author|editor)\s*=\s*\{)(.*)(\},?\s*)$")
_PARTICLE = re.compile(r"^((?:(?:van|von|de|der|den|del|della|di|da|du|des|la|le|ten|ter|zu|dos|das)\s+)+)(\S.*)$")


def _keep_particles(names: str) -> str:
    """"van Dijk, Michiel" as "{van Dijk}, Michiel": pandoc reads a lowercase "van" as a particle that APA puts after
    the given name ("Dijk, M. van"). APA keeps it in front: "van Dijk, M."."""
    out = []
    for name in re.split(r"\s+and\s+", names):
        family, sep, given = name.partition(",")
        bare = family.strip()
        if sep and not bare.startswith("{") and _PARTICLE.match(bare):
            name = "{" + bare + "}" + sep + given
        out.append(name)
    return " and ".join(out)


def word_bibliography(project: Project, csl: Path, work: Path) -> Path:
    """refs.bib as the CSL file of the Word export needs it, in the work folder (refs.bib itself stays):
    - an article number ("pages = {Article 28}") stays only for APA, which prints it as "Article 28"; the other styles
      put "pp." before it (e.g. "pp. Article 28"). With a DOI the article is found all the same.
    - "&amp;" from a register written before 4.11.2026 is "&".
    - for APA a name particle stays in front of the family name ("van Dijk, M.")."""
    text = read_text(project.refs_bib)
    text = text.replace("\\&amp;amp;", "\\&").replace("\\&amp;", "\\&")
    if csl.name == "apa.csl":
        text = _NAME_FIELD.sub(lambda m: m.group(1) + _keep_particles(m.group(2)) + m.group(3), text)
    if csl.name != "apa.csl":
        def entry(m):
            body = m.group(0)
            if re.search(r"(?im)^\s*doi\s*=", body):
                body = re.sub(r"(?im)^\s*pages\s*=\s*\{Article[ ~][^}]*\},?[ \t]*\n", "", body)
            return body
        text = re.sub(r"(?s)@article\{.*?\n\}", entry, text)
    path = work / "refs.bib"
    write_text_atomic(path, text)
    return path


def strip_docx_paths(path: Path) -> None:
    """Pandoc keeps the options as document properties (docProps/custom.xml), among them the full path of refs.bib
    on this computer; a file to hand in carries no paths of the user's computer."""
    tmp = path.with_suffix(".part")
    changed = False
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "docProps/custom.xml":
                text = data.decode("utf-8")
                cleaned = re.sub(r'<property [^>]*name="(?:bibliography|csl|resource-path|reference-doc)"[^>]*>.*?</property>',
                                 "", text, flags=re.S)
                changed = cleaned != text
                data = cleaned.encode("utf-8")
            dst.writestr(item, data)
    if changed:
        os.replace(tmp, path)
    else:
        tmp.unlink()


def word(project: Project, draft: bool, data_appendix: bool = True) -> Dict[str, object]:
    from .setup import pandoc_path
    pandoc = pandoc_path()
    if not pandoc:
        raise PaperError(t("err.export_needs_pandoc"))
    values = cfg.load_settings(project.project_md)
    fmt, text = word_source(project, values, data_appendix)
    work = project.work_dir / "export" / "word"
    work.mkdir(parents=True, exist_ok=True)
    source = work / ("paper.md" if fmt == "markdown" else "paper.tex")
    write_text_atomic(source, text)
    out = _output(project, file_stem(project, draft) + ".docx")
    csl = csl_file(project, values)
    language = values.get("thesis_language", "en")
    lang = paper_lang(language)
    template = next((project.export_dir / n for n in TEMPLATES if (project.export_dir / n).is_file()), None)
    args = [pandoc, "-f", fmt, "-t", "docx", "--citeproc", "--csl", str(csl), "--toc",
            "-M", f"lang={LANG_TAG.get(language, language)}", "-M", f"title={_title(project, draft, language)}",
            "-M", f"toc-title={tl(lang, 'export.toc_title')}",
            "-M", f"reference-section-title={tl(lang, 'export.bibliography')}",
            f"--resource-path={project.root}"]
    if project.refs_bib.is_file():
        args += ["--bibliography", str(word_bibliography(project, csl, work))]
    from .datasources import APPENDIX_ID
    if APPENDIX_ID in text:
        lua = work / "move_bibliography.lua"
        write_text_atomic(lua, MOVE_BIBLIOGRAPHY % APPENDIX_ID)
        args += ["--lua-filter", str(lua)]
    if template is not None:
        args += ["--reference-doc", str(template)]
    args += ["-o", str(out), str(source)]
    r = subprocess.run(args, cwd=str(project.root), capture_output=True, text=True, timeout=COMPILE_TIMEOUT)
    if r.returncode != 0:
        raise PaperError(t("err.pandoc", details=r.stderr.strip()[-800:]))
    strip_docx_paths(out)
    warnings = [line for line in r.stderr.splitlines() if line.strip()][:20]
    return {"file": project.rel(out), "csl": csl.name, "template": template.name if template else None,
            "warnings": warnings}


def pdf(project: Project, draft: bool, data_appendix: bool = True) -> Dict[str, object]:
    from .setup import pdf_engine
    engine = pdf_engine()
    if engine is None:
        # a TeX installation without Biber (TinyTeX) is not "no TeX": say what is missing
        if shutil.which("latexmk"):
            raise PaperError(t("err.export_needs_biber"))
        raise PaperError(t("err.export_needs_tex"))
    tree = project.work_dir / "export" / "pdf"
    latex_tree(project, tree, draft, data_appendix)
    env = dict(os.environ)
    if engine == "latexmk":
        cmd = ["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", "main.tex"]
    else:
        tex = plugin_data_dir() / "tex"
        (tex / "cache").mkdir(parents=True, exist_ok=True)
        (tex / "par").mkdir(parents=True, exist_ok=True)
        env.update(PATH=str(tex / "bin") + os.pathsep + env.get("PATH", ""), TECTONIC_CACHE_DIR=str(tex / "cache"),
                   PAR_GLOBAL_TMPDIR=str(tex / "par"))
        cmd = [str(tex / "bin" / "tectonic"), "-X", "compile", "--keep-logs", "main.tex"]
    try:
        r = subprocess.run(cmd, cwd=str(tree), capture_output=True, text=True, timeout=COMPILE_TIMEOUT, env=env)
    except subprocess.TimeoutExpired:
        raise PaperError(t("err.pdf_timeout", seconds=COMPILE_TIMEOUT))
    if r.returncode != 0 or not (tree / "main.pdf").is_file():
        log = read_text(tree / "main.log") if (tree / "main.log").is_file() else ""
        errors = [line for line in (log or r.stderr + r.stdout).splitlines() if line.startswith("!") or "error" in line]
        raise PaperError(t("err.pdf_failed", engine=engine, details="\n".join(errors[-12:]) or r.stderr.strip()[-800:]))
    out = _output(project, file_stem(project, draft) + ".pdf")
    shutil.copyfile(tree / "main.pdf", out)
    return {"file": project.rel(out), "engine": engine}


def export(project: Project, fmt: str, draft: bool = False, contribution: bool = False,
           data_appendix: bool = True) -> Dict[str, object]:
    """contribution: also write the statement of own contribution as a separate file beside the export.
    data_appendix: with own analyses, the appendix "Data sources" (the user can leave it out)."""
    if fmt not in FORMATS:
        raise PaperError(t("err.export_format", fmt=fmt))
    problems = preflight(project)
    if problems and not draft:
        raise PaperError(t("err.export_not_ready", problems="\n- " + "\n- ".join(problems)))
    result = {"pdf": pdf, "word": word, "overleaf": overleaf}[fmt](project, draft, data_appendix)
    result.update(format=fmt, draft=draft, problems=problems)
    if not contribution and cfg.ai_disclosure_required(project.project_md):
        result["ai_note"] = t("export.ai_disclosure_missing", rules=cfg.ai_rules(project.project_md)[:200].rstrip(". "))
    if contribution:
        from . import contribution as contrib
        contrib.write(project)
        target = project.root / str(result["file"])
        appendix = target.with_name(target.stem.replace("_overleaf", "") + "_contribution.md")
        snapshot(project, appendix)
        write_text_atomic(appendix, contrib.build(project))
        result["contribution"] = project.rel(appendix)
    append_log(project.decisions_md, t("log.export", time=now_iso(), fmt=fmt, file=result["file"],
                                       kind=t("export.kind_draft") if draft else t("export.kind_final")))
    record_export(project, result)
    return result


# ---------------------------------------------------------------- what was exported when (panel, status)

MAX_EXPORTS = 20
FORMAT_NAMES = {"overleaf": "Overleaf", "word": "Word", "pdf": "PDF"}


def export_basis(project: Project) -> Dict[str, str]:
    """Hashes of what an export is made of: chapter files, refs.bib and the outline."""
    values = cfg.load_settings(project.project_md)
    ext = project.chapter_ext(values["chapter_format"])
    files = sorted(project.chapters_dir.glob("*" + ext)) if project.chapters_dir.is_dir() else []
    files += [project.refs_bib, project.outline_md]
    return {project.rel(p): sha256_file(p) for p in files if p.is_file()}


def record_export(project: Project, result: Dict[str, object]) -> None:
    state = st.load(project)
    entry = {"time": now_iso(), "format": result["format"], "draft": bool(result["draft"]), "file": result["file"],
             "basis": export_basis(project)}
    state["exports"] = (state.get("exports") or [])[-(MAX_EXPORTS - 1):] + [entry]
    st.save(project, state)


def last_export(project: Project) -> Optional[dict]:
    exports = st.load(project).get("exports") or []
    return exports[-1] if exports else None


def changed_since(project: Project, entry: dict) -> List[str]:
    """Files of the export basis that changed (or appeared, or went) after the export."""
    now, then = export_basis(project), entry.get("basis") or {}
    return sorted(rel for rel in set(now) | set(then) if now.get(rel) != then.get(rel))
