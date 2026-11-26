"""The small MCP servers of the plugin (EconBiz, OpenAlex, CORE): JSON-RPC over stdio, standard library only.

Each server lists its tools and a function per tool. A ValueError means wrong arguments, a RuntimeError or OSError a
failing service; both come back as an error result (isError), never as "no hits".
"""

from __future__ import annotations

import json
import sys
from typing import Any, Callable, Dict, List, Optional

from . import __version__

PROTOCOL = "2025-06-18"
Handler = Callable[[Dict[str, Any]], Dict[str, Any]]


def error_result(kind: str, message: str) -> Dict[str, Any]:
    return {"isError": True, "content": [{"type": "text", "text": f"{kind}: {message}"}],
            "structuredContent": {"error": kind, "message": message}}


def ok_result(result: Dict[str, Any]) -> Dict[str, Any]:
    return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}], "structuredContent": result}


def call_tool(handlers: Dict[str, Handler], service_error: str, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    if name not in handlers:
        return error_result("UnknownTool", f"unknown tool {name}")
    try:
        result = handlers[name](args or {})
    except ValueError as exc:
        return error_result("InvalidArguments", str(exc))
    except RuntimeError as exc:
        kind = getattr(exc, "kind", "") or service_error
        return error_result(kind, str(exc))
    except OSError as exc:
        return error_result(service_error, str(exc))
    return ok_result(result)


class ServiceError(RuntimeError):
    """A failing service with an own error kind, e.g. a rate limit the search profile treats as a block."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def handler(name: str, tools: List[dict], handlers: Dict[str, Handler], service_error: str
            ) -> Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """One JSON-RPC message -> answer (None for notifications)."""
    def handle(message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        method = message.get("method")
        mid = message.get("id")
        if mid is None:
            return None
        if method == "initialize":
            requested = (message.get("params") or {}).get("protocolVersion") or PROTOCOL
            result: Any = {"protocolVersion": requested, "capabilities": {"tools": {}},
                           "serverInfo": {"name": name, "version": __version__}}
        elif method == "tools/list":
            result = {"tools": tools}
        elif method == "tools/call":
            params = message.get("params") or {}
            result = call_tool(handlers, service_error, params.get("name", ""), params.get("arguments") or {})
        elif method == "ping":
            result = {}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}
    return handle


def serve(handle: Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]) -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            reply: Any = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            batch: List[Any] = message if isinstance(message, list) else [message]
            replies = [r for r in (handle(m) for m in batch if isinstance(m, dict)) if r]
            reply = replies if isinstance(message, list) else (replies[0] if replies else None)
        if reply:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0
