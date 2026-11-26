"""Hooks that observe and record: SessionStart, UserPromptSubmit, AskUserQuestion answers, MCP raw data,
checks after writing and FileChanged. Each function gets the hook input and returns the hook output (dict)
or None for "no output".
"""

from __future__ import annotations

import json
import os
import shlex
import time
from pathlib import Path
from typing import Any, List, Optional

from . import i18n, outline, permissions, profiles, settings as cfg, state as st, status, writing
from .common import (
    INTEGRITY_FILES, PaperError, Project, integrity_deviations, log_crash, note_write, now_iso, now_precise, save_json,
    save_secrets, stamp,
)
from .gates import _active_profile_of_tool, absolute, is_block_error, load_run, project_of, project_settings, save_run
from .i18n import t
from .protect import CHAPTERS
from .inputs import is_agent_text


def _cwd_project(payload: dict) -> Optional[Project]:
    return project_of(Path(os.path.realpath(payload.get("cwd") or os.getcwd())))


def option(name: str) -> str:
    """Value from the plugin settings (userConfig), as Claude Code hands it to hooks."""
    return os.environ.get("CLAUDE_PLUGIN_OPTION_" + name.upper()) or os.environ.get("CLAUDE_PLUGIN_OPTION_" + name) or ""


def _context(event: str, lines: List[str], **extra) -> Optional[dict]:
    if not lines and not extra:
        return None
    out = {"hookEventName": event, **extra}
    if lines:
        out["additionalContext"] = "\n".join(lines)
    return {"hookSpecificOutput": out}


# ---------------------------------------------------------------- SessionStart

def environment(project: Optional[Project]) -> List[str]:
    """export lines for CLAUDE_ENV_FILE. Keys and contact address only in projects."""
    values = {"PAPER_PLUGIN_DATA": os.environ.get("CLAUDE_PLUGIN_DATA", "")}
    lang = option("ui_language")
    if lang in i18n.supported():
        values["PAPER_UI_LANGUAGE"] = lang
    if option("results_per_query"):
        values["PAPER_RESULTS_PER_QUERY"] = option("results_per_query")
    if option("core_api_key"):
        values["PAPER_CORE_KEY_SET"] = "1"         # only the fact, never the key: new projects then search CORE too
    return [f"export {k}={shlex.quote(v)}" for k, v in values.items() if v]


def store_secrets(project: Optional[Project]) -> None:
    """OpenAlex key and contact address for the plugin's own commands: in a file of the plugin's data folder that
    the gates keep from Claude, not in the environment of every Bash command."""
    if project is None:
        return
    save_secrets({"openalex_api_key": option("openalex_api_key"), "crossref_mailto": option("crossref_mailto")})


def watched(project: Project) -> List[str]:
    """Files whose change outside the plugin is reported: the registered single files and the sources."""
    from .common import load_integrity
    rels = list(INTEGRITY_FILES) + sorted(r for r in load_integrity(project.root) if r.startswith("sources/"))
    return [str(project.root / rel) for rel in rels]


def summary(project: Project) -> List[str]:
    values = project_settings(project)
    ev = st.check(project)
    status.write(project, ev)
    lines = [t("hook.session_intro", name=st.load(project).get("name", project.root.name),
               language=t(f"hook.language.{values.get('ui_language', 'en')}"))]
    lines += [f"  {step} {st.step_name(step)}: {status.label(ev.steps[step])}" for step in st.STEPS]
    lines += status.next_lines(ev)
    lines += hints(project)
    return lines


def hints(project: Project) -> List[str]:
    """Notes on things changed outside the plugin and on outdated permission rules."""
    out = []
    changed = integrity_deviations(project.root)
    if changed:
        out.append(t("hook.integrity", files=", ".join(changed)))
    try:
        if permissions.missing(project):
            out.append(t("hook.permissions_missing"))
    except PaperError:
        pass
    if "openalex" in cfg.get_list(project_settings(project), "search_profiles") and not option("openalex_api_key"):
        out.append(t("hook.openalex_key_missing"))      # the free pool is shared with the whole network and often used up
    return out


RUNTIME_FILE = "logs/runtime.json"


def record_runtime() -> None:
    """Remembers how the hooks ran at the last session start (PATH, Python), for 'paper doctor'. Local only."""
    data = os.environ.get("CLAUDE_PLUGIN_DATA")
    if not data:
        return
    try:
        import sys
        save_json(Path(data) / RUNTIME_FILE, {"time": now_iso(), "path": os.environ.get("PATH", ""),
                                              "python": sys.executable, "python_version": sys.version.split()[0]})
    except OSError:
        pass


def session_start(payload: dict) -> Optional[dict]:
    record_runtime()
    project = _cwd_project(payload)
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    lines = environment(project)
    if env_file and lines:
        with open(env_file, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    if project is None:
        return None
    try:
        store_secrets(project)
    except OSError:
        pass
    try:
        from .init_project import refresh_project_files
        refresh_project_files(project)                    # after a plugin update; the session starts in any case
    except (OSError, ValueError, PaperError):
        pass
    try:
        from .common import register_sources
        register_sources(project.root)                    # projects from before the register knew the sources
        lines = summary(project)
    except PaperError as exc:                             # e.g. a damaged state.json: say it, the gates block
        lines = [str(exc)]
    return _context("SessionStart", lines, watchPaths=watched(project))


# ---------------------------------------------------------------- user inputs

def append_input(project: Project, text: str, source: str) -> int:
    """Appends an input to logs/user_inputs.jsonl and returns its number."""
    path = project.user_inputs
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+", encoding="utf-8") as fh:
        try:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX)
        except (ImportError, OSError):
            pass
        fh.seek(0)
        last = 0
        for line in fh:
            try:
                last = max(last, int(json.loads(line)["n"]))
            except (ValueError, KeyError, TypeError):
                continue
        n = last + 1
        fh.write(json.dumps({"n": n, "time": now_precise(), "text": text, "source": source}, ensure_ascii=False) + "\n")
    note_write(path)
    return n


def log_prompt(payload: dict) -> Optional[dict]:
    project = _cwd_project(payload)
    if project is None:
        return None
    project_settings(project)
    text = str(payload.get("prompt") or "")
    if is_agent_text(text):
        return None                    # hand-back of a subagent or a task notice: nobody typed it, no input number
    n = append_input(project, text, "prompt")
    return _context("UserPromptSubmit", [t("hook.input_logged", n=n)])


def _answer_text(value: Any) -> str:
    if isinstance(value, dict):
        answers = value.get("answers")
        if isinstance(answers, dict) and answers:
            return "\n".join(f"{q} -> {a}" for q, a in answers.items())
        return ""
    if isinstance(value, list):
        return "\n".join(b.get("text", "") for b in value if isinstance(b, dict) and b.get("type") == "text").strip()
    return value.strip() if isinstance(value, str) else ""


def log_answers(payload: dict) -> Optional[dict]:
    """AskUserQuestion: the answers from the dialog count as a user input (prefilled answers are blocked)."""
    project = _cwd_project(payload)
    if project is None:
        return None
    project_settings(project)
    response = payload.get("tool_response")
    text = _answer_text(response) or _answer_text(payload.get("tool_input") or {})
    if not text and isinstance(response, dict):
        text = _answer_text(response.get("content"))
    if not text:
        return None
    n = append_input(project, text, "ask")
    return _context("PostToolUse", [t("hook.answer_logged", n=n)])


# ---------------------------------------------------------------- MCP raw data

def capture_mcp(payload: dict) -> Optional[dict]:
    tool = payload.get("tool_name", "")
    project = _cwd_project(payload) if tool.startswith("mcp__") else None
    if project is None:
        return None
    values = project_settings(project)
    found = _active_profile_of_tool(tool, cfg.get_list(values, "search_profiles"))
    if found is None or found[1] not in found[0].get("tools", {}):
        return None
    prof, short = found
    response = payload.get("tool_response")
    if response is None and payload.get("error"):
        response = {"isError": True, "content": [{"type": "text", "text": str(payload["error"])}]}
    run = load_run(project)
    path = project.raw_dir / f"{stamp()}_{short}.json"
    save_json(path, {"format": profiles.RAW_FORMAT, "time": now_iso(), "profile": prof["name"], "tool": short,
                     "tool_full": tool, "agent": payload.get("agent_type") or None, "run": run["run"],
                     "input": payload.get("tool_input") or {}, "response": response})
    rel = project.rel(path)
    error = profiles.response_error(response)
    if error and is_block_error(prof, error):
        run["blocked"][prof["name"]] = error[:300]
        run.setdefault("blocked_at", {})[prof["name"]] = now_iso()
        save_run(project, run)
        return _context("PostToolUse", [t("hook.capture_blocked", profile=prof["name"], file=rel, error=error[:300])])
    if error:
        return _context("PostToolUse", [t("hook.capture_error", file=rel, error=error[:300])])
    if prof["tools"][short].get("role") != "search":
        return _context("PostToolUse", [t("hook.capture_saved_other", file=rel)])
    hits = profiles.results(response, prof.get("results_path", ""))
    return _context("PostToolUse", [t("hook.capture_saved", file=rel, n=len(hits) if hits is not None else "?")])


# ---------------------------------------------------------------- after writing

def _chapter_of(project: Project, rel: str, values: dict) -> str:
    ext = project.chapter_ext(values.get("chapter_format", "markdown"))
    name = rel[len(CHAPTERS) + 1:] if rel.startswith(CHAPTERS + "/") else ""
    if not name or "/" in name or not name.endswith(ext) or not outline.ID_RE.match(name[:-len(ext)]):
        return ""
    return name[:-len(ext)]


def post_check(payload: dict) -> Optional[dict]:
    ti = payload.get("tool_input") or {}
    raw = ti.get("file_path") or ti.get("notebook_path")
    if not raw:
        return None
    path = absolute(raw, payload.get("cwd"))
    project = project_of(path)
    if project is None:
        return None
    values = project_settings(project)
    rel = project.rel(path)
    notes: List[str] = []
    if rel == "project.md":
        notes += [t("status.hint_setting", key=cfg.label(k), msg=m) for k, m in cfg.validate(values).items()]
    if path in (project.outline_md, project.outline_draft):
        try:
            outline.parse(path.read_text(encoding="utf-8-sig"))
        except PaperError as exc:
            notes.append(t("status.hint_outline_error", error=exc))
    chapter = _chapter_of(project, rel, values)
    if chapter:
        try:
            writing.note_ai_revision(project, chapter)
        except (PaperError, OSError, ValueError):      # the record must never stop the edit itself
            log_crash("note_ai_revision")
    ev = st.check(project)
    status.write(project, ev)
    for key, reasons in ev.reasons.items():
        target = st.parse_target(key)
        if ev.status_of(target) == "outdated":
            notes.append(t("status.hint_outdated", target=st.name(project, target, ev.chapter_list), reasons="; ".join(reasons)))
    return _context("PostToolUse", notes)


# ---------------------------------------------------------------- FileChanged

def file_changed(payload: dict) -> Optional[dict]:
    raw = payload.get("file_path")
    if not raw:
        return None
    path = absolute(raw, payload.get("cwd"))
    project = project_of(path)
    if project is None:
        return None
    rel = project.rel(path)
    if rel not in INTEGRITY_FILES and not rel.startswith("sources/"):
        return None
    project_settings(project)
    if rel not in integrity_deviations(project.root):
        return None
    time.sleep(0.3)                                # a command of the plugin may be writing the register right now
    if rel not in integrity_deviations(project.root):
        return None
    return {"systemMessage": t("hook.file_changed", file=rel)}
