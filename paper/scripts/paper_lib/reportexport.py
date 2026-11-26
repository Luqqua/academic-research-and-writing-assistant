"""Export of the step reports ('paper report export'): a report as Word, the literature list also as BibTeX.

Each step is a module whose result the user can take away. The exports are copies in
06_export/reports/; nothing in the project changes. Word needs Pandoc, which /paper:setup installs only after the
user's yes; BibTeX needs nothing.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Dict, List

from . import bib, candidates as cand, litlist, settings as cfg, sources as src, stepreports
from .common import PaperError, Project, read_text, write_text_atomic
from .export import COMPILE_TIMEOUT, LANG_TAG, TEMPLATES
from .i18n import t

FORMATS = ("word", "bib")
SUBDIR = "reports"


def target_dir(project: Project) -> Path:
    return project.export_dir / SUBDIR


def report_path(project: Project, step: str) -> Path:
    if step not in stepreports.FILES:
        raise PaperError(t("err.report_step", step=step))
    path = project.root / stepreports.FILES[step]
    if not path.is_file():
        raise PaperError(t("err.report_missing", step=step, file=stepreports.FILES[step]))
    return path


def word(project: Project, step: str) -> Path:
    from .setup import pandoc_path
    source = report_path(project, step)
    pandoc = pandoc_path()
    if not pandoc:
        raise PaperError(t("err.report_needs_pandoc"))
    values = cfg.load_settings(project.project_md)
    language = values.get("ui_language", "en")
    out = target_dir(project) / (source.stem + ".docx")
    out.parent.mkdir(parents=True, exist_ok=True)
    args = [pandoc, "-f", "markdown", "-t", "docx", "-M", f"lang={LANG_TAG.get(language, language)}"]
    template = next((project.export_dir / n for n in TEMPLATES if (project.export_dir / n).is_file()), None)
    if template is not None:
        args += ["--reference-doc", str(template)]
    r = subprocess.run(args + ["-o", str(out), str(source)], cwd=str(project.root), capture_output=True, text=True,
                       timeout=COMPILE_TIMEOUT)
    if r.returncode != 0:
        raise PaperError(t("err.pandoc", details=r.stderr.strip()[-800:]))
    return out


# ---------------------------------------------------------------- BibTeX of the literature list

def _with_keywords(entry: str, keywords: str) -> str:
    first, _, rest = entry.strip().partition("\n")
    return f"{first}\n  keywords = {{{keywords}}},\n{rest}\n"


def _meta_of(project: Project, row: Dict[str, str]) -> dict:
    """The checked citation where the plugin has one, else what the search service said (marked as unchecked)."""
    detail = cand.detail_load(project, row["kid"])
    if row.get("meta_status") == "ok" and detail.get("meta"):
        return dict(detail["meta"])
    authors = row.get("authors") or row.get("hit_authors", "").split(" - ")[0]
    return {"type": row.get("type") or "article", "title": row.get("title") or row.get("hit_title", ""),
            "authors": bib.split_names(" and ".join(a.strip() for a in authors.split(";") if a.strip())),
            "year": row.get("year") or row.get("hit_year", ""), "journal": row.get("journal_or_publisher", ""),
            "doi": row.get("doi", ""), "url": row.get("hit_url", ""), "note": t("lit.bib_unchecked")}


def literature_bib(project: Project) -> Path:
    """Part A (taken over: the checked entry from sources/; chosen or ready: the checked citation) and part B."""
    p = litlist.parts(project)
    taken_keys = set()
    out: List[str] = [t("lit.bib_header")]
    for row in p["taken"]:
        path = project.root / (row.get("bib_file") or f"sources/{row['key']}.bib")
        if path.is_file():
            out.append(_with_keywords(read_text(path), t("lit.bib_kw_a")))
            taken_keys.add(row["key"])
    by_kid = {r["kid"]: r for r in cand.load_rows(project)}
    rows = [(r, t("lit.bib_kw_a")) for r in p["chosen"] + p["ready"]] + \
        [(by_kid[e["kid"]], t("lit.bib_kw_b")) for e in p["b"]]
    for row, keywords in rows:
        meta = _meta_of(project, row)
        key = src.make_key(meta, taken_keys)
        taken_keys.add(key)
        out.append(_with_keywords(bib.meta_to_bibtex(meta, key, protect=False), keywords))
    target = target_dir(project) / "2_literature.bib"
    write_text_atomic(target, "\n".join(out))
    return target


def export(project: Project, step: str, fmt: str) -> Dict[str, str]:
    if fmt not in FORMATS:
        raise PaperError(t("err.report_format", fmt=fmt, allowed=", ".join(FORMATS)))
    if fmt == "bib":
        if step != "2":
            raise PaperError(t("err.report_bib_only_literature"))
        report_path(project, step)
        path = literature_bib(project)
    else:
        path = word(project, step)
    return {"file": project.rel(path), "format": fmt, "step": step}
