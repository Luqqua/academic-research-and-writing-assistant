"""Backup copies in _versions/: create, list, restore.

A backup keeps the place of its file: _versions/<path in the project>.<time>. Until 3.11.2026 the path was flattened
with "__" for "/", which could not be read back without doubt ("a_/b" and "a/_b"; earlier: a restore wrote
to another file, also outside the project). Such old backups lie directly in _versions/ and are still restored.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import List, Optional

from .common import PaperError, Project, note_write, stamp
from .i18n import t

LEGACY_SEP = "__"
_STAMP = re.compile(r"\.\d{8}-\d{6}-\d{6}$")
# The plugin's own records only grow; an older version of them would hide inputs and decisions.
NEVER_RESTORED = ("logs/",)


def _inside(project: Project, path: Path) -> bool:
    path = Path(path).resolve()
    return path == project.root or project.root in path.parents


def snapshot(project: Project, path: Path) -> Optional[Path]:
    """Copies the file to _versions/<path>.<time>. Returns None if there is nothing to back up."""
    path = Path(path)
    if not path.is_file():
        return None
    if not _inside(project, path):
        raise PaperError(t("err.snapshot_outside", file=str(path)))
    rel = project.rel(path)
    if rel.startswith("_versions/"):
        return None                                   # a backup of a backup helps nobody
    target = project.versions_dir / f"{rel}.{stamp()}"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, target)
    return target


def list_versions(project: Project, path: Optional[Path] = None) -> List[Path]:
    if not project.versions_dir.is_dir():
        return []
    files = sorted((p for p in project.versions_dir.rglob("*") if p.is_file() and _STAMP.search(p.name)),
                   key=lambda p: (str(original_path(project, p)), p.name[-22:]))
    if path is not None:
        wanted = Path(path).resolve()
        files = [p for p in files if original_path(project, p) == wanted]
    return files


def label(project: Project, version: Path) -> str:
    """The name to pass to 'paper restore': the path inside _versions/."""
    return Path(version).resolve().relative_to(project.versions_dir.resolve()).as_posix()


def original_path(project: Project, version: Path) -> Path:
    version = Path(version)
    rel = Path(version).resolve().relative_to(project.versions_dir.resolve()).as_posix()
    rel = _STAMP.sub("", rel)
    if "/" not in rel and LEGACY_SEP in rel:
        # a backup from before 3.11.2026, if its first part is a folder of the project ("04_chapters__ch_x.md")
        legacy = rel.replace(LEGACY_SEP, "/")
        if (project.root / legacy.split("/", 1)[0]).is_dir():
            rel = legacy
    return (project.root / rel).resolve()


def restore(project: Project, version: Path) -> Path:
    """Restores a backup. The current state is backed up first. Only into the project, never the plugin's logs."""
    version = Path(version)
    if not version.is_absolute():
        name = version.as_posix()
        name = name[len("_versions/"):] if name.startswith("_versions/") else name
        version = project.versions_dir / name
    versions = project.versions_dir.resolve()
    if not version.is_file() or versions not in version.resolve().parents:
        raise PaperError(t("err.backup_not_found", name=version.name))
    target = original_path(project, version)
    if not _inside(project, target) or target == project.root:
        raise PaperError(t("err.backup_not_found", name=version.name))
    rel = project.rel(target)
    if rel.startswith(NEVER_RESTORED) or rel.startswith("_versions/"):
        raise PaperError(t("err.restore_log", file=rel))
    snapshot(project, target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(version, target)
    note_write(target)
    return target
