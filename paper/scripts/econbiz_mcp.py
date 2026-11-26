#!/usr/bin/env python3
"""Small MCP server (stdio) for the public EconBiz search API of the ZBW. Python standard library only.

Tools: search_econbiz (search, hits unchanged as the API returns them) and get_econbiz_record (one entry).
The hook capture_mcp stores every answer; the search profile profiles/econbiz.json maps the API fields.
An HTTP error or an API status other than 200 is an error (isError), never "no hits".
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict

sys.path.insert(0, str(Path(__file__).resolve().parent))

from paper_lib import mcp_stdio, net  # noqa: E402

API = "https://api.econbiz.de/v1"
DELAY = 0.5                    # seconds between two requests
LANGUAGES = {"de": "deu", "en": "eng", "fr": "fre", "es": "spa", "it": "ita", "nl": "dut", "pt": "por", "pl": "pol"}
TYPES = ("article", "book")

TOOLS = [
    {
        "name": "search_econbiz",
        "description": (
            "Search EconBiz (ZBW, economics and business literature incl. German publications, working papers "
            "and grey literature). Returns the hits unchanged as the EconBiz API delivers them."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search words; AND, OR and quotes are allowed."},
                "year_from": {"type": "integer", "description": "Earliest year (optional)."},
                "year_to": {"type": "integer", "description": "Latest year (optional)."},
                "languages": {"type": "array", "items": {"type": "string"},
                              "description": "Two-letter codes, e.g. [\"de\", \"en\"] (optional)."},
                "type": {"type": "string", "enum": list(TYPES), "description": "article or book (optional)."},
                "size": {"type": "integer", "minimum": 1, "maximum": 20, "description": "Number of hits (default 10)."},
                "from": {"type": "integer", "minimum": 0, "description": "Offset for further pages (default 0)."},
                "only_free": {"type": "boolean", "description": (
                    "Only entries of EconStor, the ZBW's open repository: every hit has a free PDF. Use short "
                    "queries of two or three words with it, EconStor is small (default false).")},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_econbiz_record",
        "description": "One EconBiz entry with all fields (authors, series, publisher, links).",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string", "description": "EconBiz ID of the entry, e.g. 10016091948."}},
            "required": ["id"],
        },
    },
]

_last_request = 0.0


def build_query(args: Dict[str, Any]) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        raise ValueError("query is empty")
    parts = [f"({query})"]
    langs = [LANGUAGES.get(str(code).lower(), str(code).lower()) for code in args.get("languages") or []]
    langs = [code for code in langs if re.fullmatch(r"[a-z]{3}", code)]
    if langs:
        parts.append("language:(" + " OR ".join(langs) + ")")
    lo, hi = args.get("year_from"), args.get("year_to")
    if lo or hi:
        parts.append(f"date_sort:[{int(lo) if lo else '*'} TO {int(hi) if hi else '*'}]")
    if args.get("type"):
        if args["type"] not in TYPES:
            raise ValueError(f"type must be one of {', '.join(TYPES)}")
        parts.append(f"type:{args['type']}")
    return " AND ".join(parts)


def _get(url: str) -> Any:
    global _last_request
    wait = DELAY - (time.monotonic() - _last_request)
    if wait > 0:
        time.sleep(wait)
    _last_request = time.monotonic()
    resp, data = net.get_json(url, cache=False)
    if not resp.ok:
        raise RuntimeError(f"EconBiz not reachable or error ({resp.message or resp.status})")
    if not isinstance(data, dict) or data.get("status") not in (200, "200"):
        raise RuntimeError(f"EconBiz answered with status {data.get('status') if isinstance(data, dict) else '?'}")
    return data


def search(args: Dict[str, Any]) -> Dict[str, Any]:
    q = build_query(args)
    size = max(1, min(20, int(args.get("size") or 10)))
    offset = max(0, int(args.get("from") or 0))
    params = {"q": q, "size": size, "from": offset}
    if args.get("only_free"):
        params["filter"] = "source:econstor"   # checked against the API on 26.10.2026
    data = _get(f"{API}/search?" + urllib.parse.urlencode(params))
    hits = data.get("hits") or {}
    total = hits.get("total")
    if isinstance(total, dict):
        total = total.get("value")
    return {"query": q, "only_free": bool(args.get("only_free")), "total": total, "from": offset,
            "results": hits.get("hits") or []}


def record(args: Dict[str, Any]) -> Dict[str, Any]:
    rid = str(args.get("id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.:-]+", rid):
        raise ValueError("id is missing or invalid")
    data = _get(f"{API}/record/{urllib.parse.quote(rid)}")
    return {"id": rid, "record": data.get("record")}


HANDLERS = {"search_econbiz": search, "get_econbiz_record": record}
handle = mcp_stdio.handler("econbiz", TOOLS, HANDLERS, "EconBizError")


def call_tool(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    return mcp_stdio.call_tool(HANDLERS, "EconBizError", name, args)


def main() -> int:
    return mcp_stdio.serve(handle)


if __name__ == "__main__":
    sys.exit(main())
