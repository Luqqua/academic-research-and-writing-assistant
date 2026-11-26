"""Minimal MCP client over stdio, for 'paper setup probe': start a bundled server, list and call tools.

Only for the servers that come with the plugin (.mcp.json); Claude Code itself talks to them in a session.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
from typing import Any, Dict, List, Optional

from .common import PLUGIN_ROOT, PaperError, read_text
from .i18n import t

PROTOCOL = "2025-06-18"
DEFAULTS = {"scholar_delay_ms": "1000"}


def server_config(server: str) -> Dict[str, Any]:
    """Command, arguments and environment of a server from the plugin's .mcp.json (placeholders filled)."""
    config = json.loads(read_text(PLUGIN_ROOT / ".mcp.json")).get("mcpServers", {})
    if server not in config:
        raise PaperError(t("err.server_unknown", server=server, known=", ".join(sorted(config))))

    def fill(value: str) -> str:
        value = value.replace("${CLAUDE_PLUGIN_ROOT}", str(PLUGIN_ROOT))
        while "${user_config." in value:
            start = value.index("${user_config.")
            end = value.index("}", start)
            key = value[start + len("${user_config."):end]
            value = value[:start] + DEFAULTS.get(key, "") + value[end + 1:]
        return value

    spec = config[server]
    return {"command": fill(spec["command"]), "args": [fill(a) for a in spec.get("args", [])],
            "env": {k: fill(v) for k, v in spec.get("env", {}).items()}}


class Client:
    def __init__(self, command: str, args: List[str], env: Dict[str, str], timeout: float = 60):
        full_env = dict(os.environ)
        full_env.update({k: v for k, v in env.items() if v})
        self.timeout = timeout
        self.proc = subprocess.Popen([command, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, env=full_env, bufsize=1)
        self.lines: "queue.Queue[Optional[str]]" = queue.Queue()
        self.stderr: List[str] = []
        threading.Thread(target=self._read, args=(self.proc.stdout, self.lines), daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()
        self.next_id = 1

    @staticmethod
    def _read(stream, out) -> None:
        for line in stream:
            out.put(line)
        out.put(None)

    def _read_err(self) -> None:
        for line in self.proc.stderr:
            self.stderr.append(line.rstrip())

    def _send(self, message: dict) -> None:
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()

    def request(self, method: str, params: Optional[dict] = None) -> Any:
        mid = self.next_id
        self.next_id += 1
        self._send({"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}})
        while True:
            try:
                line = self.lines.get(timeout=self.timeout)
            except queue.Empty:
                raise PaperError(t("err.server_timeout", method=method))
            if line is None:
                raise PaperError(t("err.server_ended", details=" ".join(self.stderr[-3:]) or "-"))
            try:
                reply = json.loads(line)
            except ValueError:
                continue                            # log lines of the server
            if reply.get("id") != mid:
                continue
            if "error" in reply:
                raise PaperError(t("err.server_error", error=reply["error"].get("message", reply["error"])))
            return reply.get("result")

    def initialize(self) -> dict:
        info = self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                           "clientInfo": {"name": "paper-setup", "version": "1"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return info or {}

    def tools(self) -> List[dict]:
        return (self.request("tools/list") or {}).get("tools", [])

    def call(self, name: str, arguments: dict) -> Any:
        return self.request("tools/call", {"name": name, "arguments": arguments})

    def close(self) -> None:
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            self.proc.kill()
            self.proc.wait()
        for stream in (self.proc.stdout, self.proc.stderr):
            try:
                stream.close()
            except OSError:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
