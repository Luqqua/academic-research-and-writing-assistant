"""Create a new project. Never overwrites existing files."""

from __future__ import annotations

import json
import os

import re
import sys
from pathlib import Path
from typing import List, Optional

from . import csvio, i18n, permissions, settings as cfg, state as st, status
from .common import (
    INTEGRITY_FILES, PLUGIN_ROOT, PaperError, Project, append_log, find_project, is_project_root, now_iso, read_text,
    record_integrity, sha256_text,
    save_json, write_text_atomic,
)
from .i18n import t
from .snapshot import snapshot

TEMPLATES = PLUGIN_ROOT / "templates"
MIN_PYTHON = (3, 9)
HARMLESS = {".git", ".gitignore", ".vscode", ".DS_Store", "CLAUDE.md", ".claude", ".idea"}
DIRS = (
    "own_sources", "01_topic", "02_literature/raw", "02_literature/inbox", "sources", "03_outline", "04_chapters",
    "05_check", "06_export", "logs", "_versions", "_work",
)
MARK_START = "<!-- paper:start -->"
MARK_END = "<!-- paper:end -->"


def template(name: str, lang: Optional[str] = None) -> str:
    """Language template (templates/<lang>/), falling back to English, or a shared one (templates/shared/)."""
    for folder in (lang or i18n.language(), i18n.DEFAULT, "shared"):
        path = TEMPLATES / folder / name
        if path.is_file():
            return read_text(path)
    raise PaperError(t("err.template_missing", name=name))


def check_python() -> None:
    if sys.version_info < MIN_PYTHON:
        raise PaperError(t("err.python_too_old", found=f"{sys.version_info.major}.{sys.version_info.minor}",
                           needed=f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]}"))


def foreign_entries(target: Path) -> List[str]:
    if not target.exists():
        return []
    return sorted(p.name for p in target.iterdir() if p.name not in HARMLESS)


def _write_new(path: Path, text: str, created: List[str], project: Project, encoding: str = "utf-8") -> None:
    if path.exists():
        return
    write_text_atomic(path, text, encoding=encoding)
    created.append(project.rel(path))


def merge_claude_md(project: Project, created: List[str], changed: List[str]) -> None:
    block = template("CLAUDE.project.md").strip() + "\n"
    path = project.claude_md
    if not path.exists():
        write_text_atomic(path, block)
        created.append("CLAUDE.md")
        return
    text = read_text(path)
    if MARK_START in text and MARK_END in text:
        new = re.sub(re.escape(MARK_START) + r".*?" + re.escape(MARK_END) + r"\n?", lambda _m: block, text, flags=re.S)
    else:
        new = text.rstrip("\n") + "\n\n" + block
    if new != text:
        snapshot(project, path)
        write_text_atomic(path, new)
        changed.append(t("init.claude_md_merged"))


KNOWN_VERSIONS = "known_versions.json"


def _known(name: str) -> set:
    path = TEMPLATES / "shared" / KNOWN_VERSIONS
    return set(json.loads(read_text(path)).get(name, [])) if path.is_file() else set()


def _digest(text: str) -> str:
    return sha256_text(text.strip())


def refresh_project_files(project: Project) -> List[str]:
    """Brings the plugin's instructions in an older project up to date (e.g. after an update the
    project still told Claude to ask for the citation). Only texts the plugin wrote itself, recognised by the hash of
    every version it ever had; what the user changed stays and is named. Returns the changed files."""
    lang = cfg.load_settings(project.project_md).get("ui_language") or i18n.language()
    changed: List[str] = []
    readme = project.own_sources / "README.md"
    wanted = template("own_sources_README.md", lang)
    if readme.is_file() and read_text(readme) != wanted \
            and _digest(read_text(readme)) in _known("own_sources_README.md"):
        snapshot(project, readme)
        write_text_atomic(readme, wanted)
        changed.append(project.rel(readme))
    path = project.claude_md
    block = template("CLAUDE.project.md", lang).strip() + "\n"
    if path.is_file():
        text = read_text(path)
        m = re.search(re.escape(MARK_START) + r".*?" + re.escape(MARK_END) + r"\n?", text, re.S)
        if m and m.group(0) != block and _digest(m.group(0)) in _known("CLAUDE.project.md"):
            snapshot(project, path)
            write_text_atomic(path, text[:m.start()] + block + text[m.end():])
            changed.append("CLAUDE.md")
    if changed:
        append_log(project.decisions_md, t("log.files_refreshed", time=now_iso(), files=", ".join(changed)))
    return changed


def customised_files(project: Project) -> List[str]:
    """The plugin's texts that differ from every version it wrote: the user changed them, they stay."""
    out = []
    readme = project.own_sources / "README.md"
    if readme.is_file() and _digest(read_text(readme)) not in _known("own_sources_README.md"):
        out.append(project.rel(readme))
    if project.claude_md.is_file():
        m = re.search(re.escape(MARK_START) + r".*?" + re.escape(MARK_END), read_text(project.claude_md), re.S)
        if m and _digest(m.group(0)) not in _known("CLAUDE.project.md"):
            out.append("CLAUDE.md")
    return out


def merge_gitignore(project: Project, created: List[str], changed: List[str]) -> None:
    path = project.root / ".gitignore"
    wanted = template("gitignore")
    if not path.exists():
        write_text_atomic(path, wanted)
        created.append(".gitignore")
        return
    text = read_text(path)
    existing = {line.strip() for line in text.splitlines()}
    missing = [line for line in wanted.splitlines()
               if line.strip() and not line.startswith("#") and line.strip() not in existing]
    if missing:
        snapshot(project, path)
        write_text_atomic(path, text.rstrip("\n") + "\n\n# Plugin \"paper\"\n" + "\n".join(missing) + "\n")
        changed.append(t("init.gitignore_merged"))


def merge_settings(project: Project, created: List[str], changed: List[str]) -> None:
    existed = permissions.settings_path(project).is_file()
    result = permissions.apply(project)
    if not existed:
        created.append(".claude/settings.json")
    elif result["added"] or result["removed"]:
        changed.append(t("init.permissions_merged", n=result["added"]))


def default_profiles() -> str:
    """Search sources of a new project: the default list, plus CORE when a CORE key is in the plugin settings."""
    names = cfg.DEFAULTS["search_profiles"]
    if os.environ.get("PAPER_CORE_KEY_SET") == "1" and "core" not in names:
        names += ", core"
    return names


def not_a_paper_folder(folder: Path) -> bool:
    """The home folder, the file system root and the big standard folders are never the folder of one paper
    (earlier: /paper:init in a session without an opened folder ran in the home folder)."""
    real = Path(os.path.realpath(folder))
    home = Path(os.path.realpath(Path.home()))
    standard = {home} | {home / n for n in ("Desktop", "Documents", "Downloads", "Library", "Schreibtisch",
                                             "Dokumente", "iCloud Drive")}
    return real == Path(real.anchor) or real in standard


def init_project(target: Path, name: str, chapter_format: str = "latex", search_profiles: Optional[str] = None,
                 lang: Optional[str] = None, force: bool = False) -> dict:
    lang = lang or i18n.language()
    if lang not in i18n.supported():
        raise PaperError(t("err.language_unknown", lang=lang, allowed=", ".join(i18n.supported())))
    i18n.set_language(lang)
    check_python()
    target = Path(target).resolve()
    name = name.strip()
    if not name:
        raise PaperError(t("err.name_missing"))
    if chapter_format not in ("latex", "markdown"):
        raise PaperError(t("err.chapter_format"))
    search_profiles = cfg.normalize("search_profiles", search_profiles or default_profiles())
    problem = cfg.check_value("search_profiles", search_profiles)
    if problem:
        raise PaperError(f"search_profiles: {problem}.")
    if not_a_paper_folder(target):
        raise PaperError(t("err.init_not_own_folder", path=target))
    if is_project_root(target):
        raise PaperError(t("err.already_project"))
    outer = find_project(target.parent) if target.parent != target else None
    if outer is not None:
        raise PaperError(t("err.inside_other_project", path=outer))
    foreign = foreign_entries(target)
    if foreign and not force:
        raise PaperError(t("err.folder_not_empty", files=", ".join(foreign[:8]) + (" …" if len(foreign) > 8 else "")))

    target.mkdir(parents=True, exist_ok=True)
    project = Project(target)
    created: List[str] = []
    changed: List[str] = []
    for d in DIRS:
        (target / d).mkdir(parents=True, exist_ok=True)
    _write_new(project.project_md, template("project.md").format(
        name=name, chapter_format=chapter_format, search_profiles=search_profiles, ui_language=lang,
        thesis_language=lang), created, project)
    for path, schema in ((project.sources_csv, "sources"), (project.candidates_csv, "candidates"),
                         (project.assignment_csv, "assignment"), (project.claims_csv, "claims")):
        if not path.exists():
            csvio.write_schema(path, schema)
            created.append(project.rel(path))
    _write_new(project.own_sources / "README.md", template("own_sources_README.md"), created, project)
    _write_new(project.own_sources / "_template.bib", template("citation_template.bib"), created, project)
    _write_new(project.decisions_md, t("init.decisions_header"), created, project)
    _write_new(project.ai_log, t("init.ai_log_header"), created, project)
    _write_new(project.refs_bib, t("init.refs_header"), created, project)
    merge_claude_md(project, created, changed)
    merge_gitignore(project, created, changed)
    merge_settings(project, created, changed)

    # state.json last: only then the folder counts as a project.
    save_json(project.state_file, st.new_state(name))
    created.append("state.json")
    with open(project.ai_log, "a", encoding="utf-8") as fh:
        fh.write(t("log.project_created", time=now_iso(), name=name, format=chapter_format) + "\n")
    # The answers of /paper:init come before the project exists, so no hook logs them; note what they set.
    with open(project.decisions_md, "a", encoding="utf-8") as fh:
        fh.write(t("log.init_choices", time=now_iso(), lang=lang, format=chapter_format) + "\n")
    status.write(project)
    created.append("STATUS.md")
    record_integrity(project.root, [rel for rel in INTEGRITY_FILES if (project.root / rel).is_file()])
    return {"project": str(target), "created": created, "changed": changed}
