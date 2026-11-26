"""Shared helpers: project detection, paths, JSON, hashes, timestamps."""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .i18n import t

PLUGIN_ID = "paper"
STATE_FILE = "state.json"
SCHEMA_VERSION = 1

PLUGIN_ROOT = Path(__file__).resolve().parents[2]


class PaperError(Exception):
    """Error with a message that can be shown to the user as is (already translated)."""


def now_iso() -> str:
    return _dt.datetime.now().replace(microsecond=0).isoformat()


def now_precise() -> str:
    """Timestamp with microseconds, for ordering events within one second (user inputs, selection list)."""
    return _dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f")


def stamp() -> str:
    """Sortable timestamp for file names."""
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: Path) -> str:
    """Hash of a file; "missing" if it does not exist."""
    if not path.is_file():
        return "missing"
    return sha256_bytes(path.read_bytes())


def true_case(path: str) -> str:
    """An absolute path as the file system spells it. On a Mac (and Windows) SOURCES.CSV opens sources.csv; the gates
    compare paths as text, so they must see the real spelling (earlier: Write on SOURCES.CSV passed every
    gate). Parts that do not exist yet stay as given."""
    parts = Path(path).parts
    if not parts:
        return path
    out = parts[0]
    for i, name in enumerate(parts[1:], start=1):
        candidate = os.path.join(out, name)
        try:
            entries = os.listdir(out)
        except OSError:
            return os.path.join(out, *parts[i:])
        if name not in entries:
            if not os.path.lexists(candidate):
                return os.path.join(out, *parts[i:])          # a new file or folder: nothing to look up
            # it exists under another spelling: the file system ignores case (or unicode normal form)
            for entry in entries:
                if entry.casefold() == name.casefold() or _same(os.path.join(out, entry), candidate):
                    name = entry
                    break
        out = os.path.join(out, name)
    return out


def _same(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def _replace_atomic(path: Path, text: str, encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_text_atomic(path: Path, text: str, encoding: str = "utf-8") -> None:
    _replace_atomic(Path(path), text, encoding)
    note_write(Path(path))


def load_json(path: Path) -> Any:
    return json.loads(read_text(path))


def save_json(path: Path, data: Any) -> None:
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def append_log(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")
    note_write(Path(path))


# ---------------------------------------------------------------- integrity register
# Protected single files remember the hash of their last change by the plugin (logs/.integrity.json).
# A different hash means: changed another way (Bash, editor, Excel). Reported by state check and FileChanged.

INTEGRITY_FILE = "logs/.integrity.json"
INTEGRITY_FILES = (
    "state.json", "sources.csv", "refs.bib", "02_literature/candidates.csv", "02_literature/selection.json",
    "05_check/claims.csv", "logs/user_inputs.jsonl", "logs/decisions.md",
)
# Every file in sources/ (full text, PDF, citation, extract) is registered too: a full text changed before writing would
# otherwise be the text that step 5 checks against.
SOURCES_DIR = "sources"
_INTEGRITY_NAMES = {rel.rsplit("/", 1)[-1] for rel in INTEGRITY_FILES}


def _integrity_root(path: Path) -> Optional[Tuple[Path, str]]:
    """(project root, relative path) if the file is one of the registered files of a project."""
    if path.parent.name == SOURCES_DIR:
        parent = path.parent.resolve()
        if (parent.parent / STATE_FILE).is_file():
            return parent.parent, f"{SOURCES_DIR}/{path.name}"
        return None
    if path.name not in _INTEGRITY_NAMES:
        return None
    path = path.resolve()
    for rel in INTEGRITY_FILES:
        depth = rel.count("/") + 1
        if rel.rsplit("/", 1)[-1] == path.name and len(path.parents) >= depth:
            root = path.parents[depth - 1]
            if root / rel == path and (root / STATE_FILE).is_file():
                return root, rel
    return None


def load_integrity(root: Path) -> Dict[str, str]:
    try:
        data = json.loads((root / INTEGRITY_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def record_integrity(root: Path, rels) -> None:
    """Takes the current content of the files as the plugin's own. A source file that is gone leaves the register
    (the plugin removed or renamed it); a registered single file that is gone stays as "missing"."""
    data = load_integrity(root)
    for rel in rels:
        digest = sha256_file(root / rel)
        if digest == "missing" and rel.startswith(SOURCES_DIR + "/"):
            data.pop(rel, None)
        else:
            data[rel] = digest
    _replace_atomic(root / INTEGRITY_FILE, json.dumps(data, indent=1, sort_keys=True) + "\n")


def source_files(root: Path) -> List[str]:
    folder = root / SOURCES_DIR
    if not folder.is_dir():
        return []
    return sorted(f"{SOURCES_DIR}/{p.name}" for p in folder.iterdir() if p.is_file() and not p.name.startswith("."))


def register_sources(root: Path) -> List[str]:
    """Registers files in sources/ that the register does not know yet (projects from before 3.11.2026). Returns them."""
    known = load_integrity(root)
    new = [rel for rel in source_files(root) if rel not in known]
    if new:
        record_integrity(root, new)
    return new


def note_write(path: Path) -> None:
    found = _integrity_root(path)
    if found:
        record_integrity(found[0], [found[1]])


def integrity_deviations(root: Path) -> List[str]:
    """Registered files whose content differs from the last change by the plugin, and files in sources/ the plugin
    did not put there."""
    data = load_integrity(root)
    rels = list(INTEGRITY_FILES) + sorted(r for r in data if r.startswith(SOURCES_DIR + "/"))
    out = [rel for rel in rels if rel in data and sha256_file(root / rel) != data[rel]]
    if any(r.startswith(SOURCES_DIR + "/") for r in data):        # registered sources: a new file is a deviation too
        out += [rel for rel in source_files(root) if rel not in data]
    return out


def missing_sources(root: Path) -> List[str]:
    """Files the plugin put into sources/ that are gone (earlier: a deleted PDF was reported as
    "changed outside the plugin", which sent the user looking for a change)."""
    return sorted(rel for rel in load_integrity(root) if rel.startswith(SOURCES_DIR + "/") and not (root / rel).exists())


def source_changed(root: Path, rel: str) -> bool:
    """True if a file in sources/ is not as the plugin put it there (changed, replaced or new)."""
    data = load_integrity(root)
    if not any(r.startswith(SOURCES_DIR + "/") for r in data):
        return False                                   # a project from before the register knew the sources
    return data.get(rel) != sha256_file(root / rel)


def is_project_root(path: Path) -> bool:
    """A folder with a state.json of the plugin. A damaged state.json still makes a project if it names the plugin or
    lies next to a project.md: fail closed (earlier: an unreadable state.json switched every gate off, the
    same rule as in scripts/run.sh)."""
    state = path / STATE_FILE
    if not state.is_file():
        return False
    try:
        data = load_json(state)
    except (ValueError, OSError):
        try:
            raw = state.read_bytes()[:4096].decode("utf-8", errors="replace")
        except OSError:
            raw = ""
        return f'"{PLUGIN_ID}"' in raw or (path / "project.md").is_file()
    if not isinstance(data, dict):
        return (path / "project.md").is_file()
    return data.get("plugin") == PLUGIN_ID


def find_project(start: Optional[Path] = None) -> Optional[Path]:
    """Walks up from the start folder to a project (state.json with plugin=paper)."""
    current = Path(start or os.getcwd()).resolve()
    if current.is_file():
        current = current.parent
    home = Path.home().resolve()
    for candidate in [current, *current.parents]:
        if is_project_root(candidate):
            return candidate
        if candidate == home:
            break
    return None


def require_project(start: Optional[Path] = None) -> "Project":
    root = find_project(start)
    if root is None:
        raise PaperError(t("err.no_project"))
    return Project(root)


def log_crash(label: str) -> str:
    """Appends the traceback of the exception being handled to <plugin data>/logs/cli.log (local only). Returns the
    path or ""."""
    import traceback
    from . import __version__
    data = plugin_data_dir()
    if data is None:
        return ""
    try:
        path = data / "logs" / "cli.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"--- {now_iso()} paper {__version__}: {label}\n{traceback.format_exc()}\n")
        return str(path)
    except OSError:
        return ""


def plugin_data_dir() -> Optional[Path]:
    """Persistent data folder of the plugin.

    CLAUDE_PLUGIN_DATA is not available in Bash commands. Order: PAPER_PLUGIN_DATA (set by the SessionStart
    hook), CLAUDE_PLUGIN_DATA (in hooks), then the folder that belongs to this copy of the plugin (an installed copy
    lives in <base>/cache/<marketplace>/<plugin>/<version>, its data in <base>/data/<plugin>-<marketplace>; the
    same rule as in scripts/run.sh), otherwise the only folder ~/.claude/plugins/data/paper-* that holds a Python
    environment or the plugin's own Python.
    """
    for var in ("PAPER_PLUGIN_DATA", "CLAUDE_PLUGIN_DATA"):
        value = os.environ.get(var)
        if value:
            return Path(value)
    parts = PLUGIN_ROOT.parts
    if len(parts) >= 5 and parts[-5:-3] == ("plugins", "cache"):
        return Path(*parts[:-4]) / "data" / f"{parts[-2]}-{parts[-3]}"
    base = Path.home() / ".claude" / "plugins" / "data"
    if base.is_dir():
        matches = sorted(p for p in base.glob(PLUGIN_ID + "-*") if p.is_dir())
        if len(matches) > 1:
            matches = [p for p in matches if (p / ".venv").is_dir() or (p / "python").is_dir()]
        if len(matches) == 1:
            return matches[0]
    return None


SECRETS_FILE = ".paper_secrets.json"     # in the plugin's data folder: OpenAlex key and contact address


def secrets_path() -> Optional[Path]:
    data = plugin_data_dir()
    return data / SECRETS_FILE if data else None


def load_secret(name: str, env: str) -> str:
    """A key or the contact address: from the environment (MCP servers, tests), otherwise from the secrets file that
    the SessionStart hook writes. Not in the environment of Bash commands (earlier: `env` showed it)."""
    if os.environ.get(env):
        return os.environ[env]
    path = secrets_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path else {}
    except (OSError, ValueError):
        return ""
    return str(data.get(name) or "") if isinstance(data, dict) else ""


def save_secrets(values: Dict[str, str]) -> None:
    path = secrets_path()
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if not any(values.values()):
        path.unlink(missing_ok=True)
        return
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(values))
    os.chmod(str(path), 0o600)


class Project:
    """Paths of a project. All file names live here."""

    def __init__(self, root: Path):
        self.root = Path(root).resolve()

    def rel(self, path: Path) -> str:
        """Path relative to the project, separated by /."""
        try:
            return Path(path).resolve().relative_to(self.root).as_posix()
        except ValueError:
            return str(path)

    @staticmethod
    def chapter_ext(chapter_format: str) -> str:
        return ".tex" if chapter_format == "latex" else ".md"

    # root
    state_file = property(lambda self: self.root / STATE_FILE)
    status_md = property(lambda self: self.root / "STATUS.md")
    project_md = property(lambda self: self.root / "project.md")
    claude_md = property(lambda self: self.root / "CLAUDE.md")
    sources_csv = property(lambda self: self.root / "sources.csv")
    refs_bib = property(lambda self: self.root / "refs.bib")
    # folders
    own_sources = property(lambda self: self.root / "own_sources")
    topic_dir = property(lambda self: self.root / "01_topic")
    literature_dir = property(lambda self: self.root / "02_literature")
    raw_dir = property(lambda self: self.literature_dir / "raw")
    inbox_dir = property(lambda self: self.literature_dir / "inbox")
    sample_dir = property(lambda self: self.inbox_dir / "sample")
    sources_dir = property(lambda self: self.root / "sources")
    outline_dir = property(lambda self: self.root / "03_outline")
    chapters_dir = property(lambda self: self.root / "04_chapters")
    check_dir = property(lambda self: self.root / "05_check")
    export_dir = property(lambda self: self.root / "06_export")
    logs_dir = property(lambda self: self.root / "logs")
    versions_dir = property(lambda self: self.root / "_versions")
    work_dir = property(lambda self: self.root / "_work")          # files Claude hands to paper commands
    # files in folders
    topic_md = property(lambda self: self.topic_dir / "topic.md")
    outline_draft = property(lambda self: self.topic_dir / "outline_draft.md")
    candidates_csv = property(lambda self: self.literature_dir / "candidates.csv")
    selection_md = property(lambda self: self.literature_dir / "selection.md")
    selection_json = property(lambda self: self.literature_dir / "selection.json")
    review_short = property(lambda self: self.literature_dir / "review_short.md")
    not_usable = property(lambda self: self.literature_dir / "not_usable.md")
    search_log = property(lambda self: self.literature_dir / "search_log.md")
    outline_md = property(lambda self: self.outline_dir / "outline.md")
    research_question_md = property(lambda self: self.outline_dir / "research_question.md")
    assignment_csv = property(lambda self: self.outline_dir / "assignment.csv")
    claims_csv = property(lambda self: self.check_dir / "claims.csv")
    check_report = property(lambda self: self.check_dir / "check_report.md")
    decisions_md = property(lambda self: self.logs_dir / "decisions.md")
    ai_log = property(lambda self: self.logs_dir / "ai_log.md")
    followup_log = property(lambda self: self.logs_dir / "followup_log.md")
    user_inputs = property(lambda self: self.logs_dir / "user_inputs.jsonl")
