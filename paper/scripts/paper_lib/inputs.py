"""The logged user inputs (logs/user_inputs.jsonl) and the rule every decision rests on.

A decision of the user is a command with --input <n>. The input must exist, come from the user (not from an agent),
say more than a bare slash command, and be newer than what it decides about (earlier: any old input,
e.g. a question asked an hour earlier, could carry any approval).
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from pathlib import Path
from typing import Dict, Iterable

from .common import PaperError, Project, read_text, sha256_file
from .i18n import t

# Messages that Claude Code delivers through the prompt but that no person wrote (earlier:
# six hand-backs of subagents were logged as user inputs and could have backed a decision).
AGENT_MARKERS = ("<agent-message", "<task-notification", "[subagent hand-back]", "<teammate-message")
AGENT_SOURCE = "agent"


def load_inputs(project: Project) -> Dict[int, dict]:
    out: Dict[int, dict] = {}
    if not project.user_inputs.is_file():
        return out
    for line in read_text(project.user_inputs).splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and str(item.get("n", "")).isdigit():
            out[int(item["n"])] = item
    return out


def is_agent_text(text: str) -> bool:
    low = (text or "").lstrip()[:400].lower()
    return any(m in low for m in AGENT_MARKERS)


def is_bare_command(text: str) -> bool:
    """Only a slash command with at most one argument, e.g. "/paper:check ch_conclusion": starts a step,
    decides nothing."""
    return bool(re.fullmatch(r"/[\w:.-]+(\s+\S+)?", (text or "").strip()))


def file_time(path: Path) -> str:
    """Time of the last change of a file in the format of the input log (local time, microseconds); "" if missing."""
    try:
        return _dt.datetime.fromtimestamp(Path(path).stat().st_mtime).strftime("%Y-%m-%dT%H:%M:%S.%f")
    except OSError:
        return ""


def content_time(project: Project, path: Path, seen: dict) -> str:
    """Time of the last change of the file's content. A copy of the project (cp -R, git clone, an unpacked archive)
    gives every file a new modification time, and the user's earlier inputs then counted as older than the texts
    they had approved. `seen` (kept in state.json) holds the hash and time of each file the
    plugin saw: while the content is the same, its time stays; a changed content takes the file's time."""
    mtime = file_time(path)
    if not mtime:
        return ""
    rel, sha = project.rel(path), sha256_file(path)
    old = seen.get(rel)
    if isinstance(old, list) and len(old) == 2 and old[0] == sha:
        return min(str(old[1]), mtime)
    seen[rel] = [sha, mtime]
    return mtime


def newest(times: Iterable[str]) -> str:
    return max((x for x in times if x), default="")


def require_input(project: Project, n, decision: bool = True, after: str = "", what: str = "") -> dict:
    """The logged input number n that a command rests on. It must exist and come from the user; for a decision
    it must say more than a bare slash command. With `after` (a time in the format of the log) it must be newer:
    the user cannot have approved what did not exist yet."""
    if n is None or str(n).strip() == "":
        raise PaperError(t("err.input_missing"))
    try:
        number = int(str(n).strip())
    except (TypeError, ValueError):
        raise PaperError(t("err.input_not_logged", n=n))
    item = load_inputs(project).get(number)
    if item is None:
        raise PaperError(t("err.input_not_logged", n=number))
    if item.get("source") == AGENT_SOURCE or is_agent_text(str(item.get("text", ""))):
        raise PaperError(t("err.input_from_agent", n=number))
    if decision and is_bare_command(str(item.get("text", ""))):
        raise PaperError(t("err.input_bare_command", n=number, text=str(item.get("text", "")).strip()))
    if after and str(item.get("time", "")) <= after:
        raise PaperError(t("err.input_before", n=number, what=what or "-", time=after[:19].replace("T", " ")))
    return item
