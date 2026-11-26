#!/usr/bin/env python3
"""Entry point of all hooks: hook.py <name>, hook input as JSON on stdin (see hooks/hooks.json).

Started by scripts/run.sh, which blocks on its own when Python is missing or this script fails (fail closed).
Outside a project every hook ends at once without output. An internal error in a gate (PreToolUse) blocks inside
a project; an observing hook never blocks. Errors are written to <plugin data>/logs/hooks.log. With
PAPER_HOOK_DEBUG=1 every input is stored in <plugin data>/logs/hook_inputs/.
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from paper_lib import gates, hook_events  # noqa: E402
from paper_lib.common import PaperError, find_project, now_iso, plugin_data_dir, stamp  # noqa: E402
from paper_lib.i18n import t  # noqa: E402

PRE = {
    "pre_write": gates.gate_write,
    "pre_read": gates.gate_read,
    "pre_bash": gates.gate_bash,
    "pre_mcp": gates.gate_mcp,
    "pre_ask": gates.gate_ask,
    "pre_web": gates.gate_web,
}
OTHER = {
    "session_start": hook_events.session_start,
    "log_prompt": hook_events.log_prompt,
    "log_answers": hook_events.log_answers,
    "capture_mcp": hook_events.capture_mcp,
    "post_check": hook_events.post_check,
    "file_changed": hook_events.file_changed,
}


def _log_dir():
    data = plugin_data_dir()
    return data / "logs" if data else None


def _debug(name: str, payload: dict) -> None:
    folder = _log_dir()
    if not os.environ.get("PAPER_HOOK_DEBUG") or folder is None:
        return
    folder = folder / "hook_inputs"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{stamp()}_{name}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


def _log_error(name: str) -> None:
    folder = _log_dir()
    if folder is None:
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / "hooks.log", "a", encoding="utf-8") as fh:
            fh.write(f"{now_iso()} {name}\n{traceback.format_exc()}\n")
    except OSError:
        pass


def _deny(reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def _in_project(payload: dict) -> bool:
    """True if the hook input concerns a paper project (its folder or the file the tool works on)."""
    ti = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    for raw in (payload.get("cwd"), ti.get("file_path"), ti.get("notebook_path"), ti.get("path"), os.getcwd()):
        if isinstance(raw, str) and raw:
            try:
                if find_project(gates.absolute(raw, payload.get("cwd"))) is not None:
                    return True
            except Exception:                      # noqa: BLE001
                continue
    return False


def run(name: str, payload: dict):
    """Hook output as dict or None."""
    if name in PRE:
        decision = PRE[name](payload)
        if decision.deny:
            return _deny(decision.deny)
        if decision.context:
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                           "additionalContext": "\n".join(decision.context)}}
        return None
    return OTHER[name](payload)


def main() -> int:
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    if name not in PRE and name not in OTHER:
        print(f"paper hook: unknown hook '{name}'", file=sys.stderr)
        return 0
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        if name in PRE and find_project() is not None:
            print(json.dumps(_deny(t("gate.internal_error", error="hook input")), ensure_ascii=False))
        return 0
    try:
        _debug(name, payload)
        out = run(name, payload)
    except PaperError as exc:                          # a known problem of the project (e.g. damaged state.json)
        out = _deny(str(exc)) if name in PRE and _in_project(payload) else None
    except Exception as exc:                           # noqa: BLE001 – gates fail closed, observers stay silent
        _log_error(name)
        out = None
        if name in PRE:
            try:
                if _in_project(payload):
                    out = _deny(t("gate.internal_error", error=type(exc).__name__))
            except Exception:                      # noqa: BLE001
                out = _deny("paper: internal error, blocked for safety (logs/hooks.log).")
    if out:
        print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
