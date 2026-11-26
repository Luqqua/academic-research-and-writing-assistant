#!/usr/bin/env python3
"""Small MCP server (stdio) for the CORE search API (core.ac.uk, full texts of open repositories). Standard library.

Tools: search_core (hits without the full text CORE sends along, by default only hits with a download link) and
get_core_work (one entry). The key from the plugin settings comes in as PAPER_CORE_KEY and goes only to CORE, in the
Authorization header; without a key CORE answers with a small rate limit. A rate limit is an error of its own kind
(CoreRateLimit), which the search profile treats as a block for the rest of the search run.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict

sys.path.insert(0, str(Path(__file__).resolve().parent))

from paper_lib import mcp_stdio, net  # noqa: E402

API = "https://api.core.ac.uk/v3"
DELAY = 1.0                    # seconds between two requests
MAX_BYTES = 40 * 1024 * 1024   # answers carry whole full texts, which the server removes
DROPPED = ("fullText", "references", "outputs", "magId", "oaiIds", "pubmedId", "fieldOfStudy")

TOOLS = [
    {
        "name": "search_core",
        "description": (
            "Search CORE (core.ac.uk): open access papers from university and subject repositories, often working "
            "papers and accepted manuscripts with a free PDF. Metadata are often thin (year or DOI may be missing)."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search words (no quotation marks)."},
                "year_from": {"type": "integer", "description": "Earliest year (optional)."},
                "year_to": {"type": "integer", "description": "Latest year (optional)."},
                "only_fulltext": {"type": "boolean", "description": "Only hits with a download link (default true)."},
                "size": {"type": "integer", "minimum": 1, "maximum": 20, "description": "Number of hits (default 10)."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_core_work",
        "description": "One CORE entry (without its full text).",
        "inputSchema": {"type": "object", "properties": {"id": {"type": "string", "description": "CORE ID."}},
                        "required": ["id"]},
    },
]

_last_request = 0.0


def build_query(args: Dict[str, Any]) -> str:
    query = re.sub(r"[\"“”„]", " ", str(args.get("query") or "")).strip()   # quotation marks: CORE answers 500
    if not query:
        raise ValueError("query is empty")
    parts = [query]
    if args.get("year_from"):
        parts.append(f"yearPublished>={int(args['year_from'])}")
    if args.get("year_to"):
        parts.append(f"yearPublished<={int(args['year_to'])}")
    return " AND ".join(parts)


def slim(work: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: v for k, v in work.items() if k not in DROPPED}
    out["dataProviders"] = [{"name": p.get("name", "")} for p in work.get("dataProviders") or [] if isinstance(p, dict)]
    if isinstance(out.get("abstract"), str):
        out["abstract"] = out["abstract"][:1500]
    return out


def _get(url: str) -> Any:
    global _last_request
    wait = DELAY - (time.monotonic() - _last_request)
    if wait > 0:
        time.sleep(wait)
    _last_request = time.monotonic()
    headers = {"Accept": "application/json"}
    key = os.environ.get("PAPER_CORE_KEY", "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    resp = net.request(url, headers=headers, max_bytes=MAX_BYTES)
    if resp.code == 429:
        retry = resp.headers.get("x-ratelimit-retry-after", "")
        raise mcp_stdio.ServiceError("CoreRateLimit", "CORE limits the number of searches for now"
                                     + (f" (again after {retry})" if retry else "")
                                     + ("" if key else "; a free key from core.ac.uk in the plugin settings helps"))
    if resp.code in (401, 403):
        raise mcp_stdio.ServiceError("CoreKeyRejected", "CORE refused the key in the plugin settings")
    if not resp.ok:
        raise RuntimeError(f"CORE not reachable or error ({resp.message or resp.status})")
    try:
        return json.loads(resp.body.decode("utf-8"))
    except ValueError:
        raise RuntimeError("CORE answered with something other than JSON")


def search(args: Dict[str, Any]) -> Dict[str, Any]:
    q = build_query(args)
    size = max(1, min(20, int(args.get("size") or 10)))
    only_fulltext = args.get("only_fulltext") is not False
    # CORE has no filter for a download link: ask for more and keep those that have one
    limit = min(50, size * 2) if only_fulltext else size
    data = _get(f"{API}/search/works/?" + urllib.parse.urlencode({"q": q, "limit": limit}))
    works = [w for w in (data.get("results") or []) if isinstance(w, dict)]
    if only_fulltext:
        works = [w for w in works if w.get("downloadUrl")]
    return {"query": q, "only_fulltext": only_fulltext, "total": data.get("totalHits"),
            "results": [slim(w) for w in works[:size]]}


def work(args: Dict[str, Any]) -> Dict[str, Any]:
    wid = str(args.get("id") or "").strip()
    if not re.fullmatch(r"\d{1,12}", wid):
        raise ValueError("id is missing or invalid")
    return {"id": wid, "record": slim(_get(f"{API}/works/{wid}"))}


HANDLERS = {"search_core": search, "get_core_work": work}
handle = mcp_stdio.handler("core", TOOLS, HANDLERS, "CoreError")


def main() -> int:
    return mcp_stdio.serve(handle)


if __name__ == "__main__":
    sys.exit(main())
