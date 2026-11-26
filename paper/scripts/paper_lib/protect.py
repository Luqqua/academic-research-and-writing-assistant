"""Which project paths are protected, and which command changes them instead.

Used by the hooks (gate_write, gate_read, gate_bash) and by the permission rules in .claude/settings.json.
All paths are relative to the project root, separated by /.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import List, Optional

from .common import INTEGRITY_FILE, PLUGIN_ROOT, true_case
from .i18n import t

PROTECTED_FILES = {
    "state.json": "state",
    "STATUS.md": "status",
    "sources.csv": "sources",
    "refs.bib": "refs",
    "02_literature/candidates.csv": "candidates",
    "02_literature/selection.json": "selection",
    "02_literature/review.json": "selection",
    "05_check/claims.csv": "claims",
    "logs/user_inputs.jsonl": "automatic",
    "logs/decisions.md": "automatic",
    "logs/.search_run.json": "automatic",             # counter of searches and the block of a service
    "02_literature/self_fetch.json": "automatic",
    "03_outline/assignment.csv": "assignment",        # a decision of the user: 'paper assign --input <n>'
    ".claude/settings.json": "claude_settings",       # the permission rules: 'paper permissions'
    ".claude/settings.local.json": "claude_settings",
    INTEGRITY_FILE: "automatic",
    "main.tex": "latex",
}
SETTINGS_FILE = "project.md"                          # its settings change only through 'paper set' (gate_write)
PROTECTED_DIRS = {
    "02_literature/raw": "raw",
    "sources": "sources",
    "_versions": "versions",
    "07_data/raw_data": "raw_data",
    "reports": "reports",
}
QUARANTINE = "02_literature/inbox"
SAMPLE = "02_literature/inbox/sample"
RAW = "02_literature/raw"
CHAPTERS = "04_chapters"
DATA = "07_data"
RAW_DATA = "07_data/raw_data"
# Written only by 'paper data run' / 'paper data approve': Claude must never type a result.
DATA_OUTPUT = re.compile(r"^07_data/(results\.tex|data_sources\.tex|analyses/[^/]+/(results\.json|run\.json|\.used\.json"
                         r"|tables(/.*)?|figures(/.*)?))$")

PROTECTED = "protected"
QUARANTINED = "quarantine"
DATA_OFF = "data_off"


def inside(rel: str, folder: str) -> bool:
    return rel == folder or rel.startswith(folder + "/")


def covers(rel: str, folder: str) -> bool:
    """True if a search in rel would also go through folder (rel is the folder itself or above it)."""
    return rel in (".", "") or inside(folder, rel)


def classify(rel: str, data_module: str = "off") -> Optional[str]:
    """protected | quarantine | data_off | None for a path that may be written."""
    if rel in PROTECTED_FILES or any(inside(rel, d) for d in PROTECTED_DIRS):
        return PROTECTED
    if inside(rel, QUARANTINE):
        return QUARANTINED
    if inside(rel, DATA) and data_module != "on":
        return DATA_OFF
    if DATA_OUTPUT.match(rel):
        return PROTECTED
    return None


def write_hint(rel: str) -> str:
    """The right way to change a protected path."""
    if inside(rel, QUARANTINE):
        return t("protect.how.inbox")
    group = PROTECTED_FILES.get(rel) or next((g for d, g in PROTECTED_DIRS.items() if inside(rel, d)), "")
    if not group and DATA_OUTPUT.match(rel):
        group = "data"
    if not group and inside(rel, DATA):
        return t("protect.how.data_off")
    return t(f"protect.how.{group}") if group else ""


# ---------------------------------------------------------------- the plugin's own code

def plugin_code_roots() -> List[str]:
    """Folders with plugin code that Claude never changes while working on a paper: this copy of the plugin
    (repository or installed copy) and the installed copies and marketplaces of Claude Code."""
    roots = [PLUGIN_ROOT]
    if os.environ.get("CLAUDE_PLUGIN_ROOT"):
        roots.append(Path(os.environ["CLAUDE_PLUGIN_ROOT"]))
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "plugins"
    roots += [base / "cache", base / "marketplaces"]
    out: List[str] = []
    for root in roots:
        real = true_case(os.path.realpath(root))
        if real not in out:
            out.append(real)
    return out


def is_plugin_code(path) -> bool:
    real = true_case(os.path.realpath(os.path.expanduser(str(path))))
    return any(real == root or real.startswith(root + os.sep) for root in plugin_code_roots())
