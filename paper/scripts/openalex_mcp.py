#!/usr/bin/env python3
"""Small MCP server (stdio) for searching OpenAlex as a search source of its own. Python standard library only.

Tool: search_openalex (hits as OpenAlex returns them, limited to the fields a hit needs). By default only works with a
free PDF ("full text first"). The key from the plugin settings comes in as PAPER_OPENALEX_KEY; without it OpenAlex
answers on a small free daily budget. The hook capture_mcp stores every answer; profiles/openalex.json maps the fields.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, Dict

sys.path.insert(0, str(Path(__file__).resolve().parent))

from paper_lib import mcp_stdio, registry  # noqa: E402

TOOLS = [
    {
        "name": "search_openalex",
        "description": (
            "Search OpenAlex (all disciplines, about 250 million works). By default only works with a free PDF. "
            "Relevance ranking is loose: use precise words, rate every hit yourself."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search words."},
                "year_from": {"type": "integer", "description": "Earliest year (optional)."},
                "year_to": {"type": "integer", "description": "Latest year (optional)."},
                "languages": {"type": "array", "items": {"type": "string"},
                              "description": "Two-letter codes, e.g. [\"en\", \"de\"] (optional)."},
                "only_fulltext": {"type": "boolean", "description": "Only works with a free PDF (default true)."},
                "only_published": {"type": "boolean",
                                   "description": "Only works whose free copy is the published version (default false)."},
                "per_page": {"type": "integer", "minimum": 1, "maximum": 25, "description": "Number of hits (default 10)."},
            },
            "required": ["query"],
        },
    },
]


def _location(loc: Any) -> Dict[str, Any]:
    loc = loc if isinstance(loc, dict) else {}
    source = loc.get("source") if isinstance(loc.get("source"), dict) else {}
    return {"pdf_url": loc.get("pdf_url"), "landing_page_url": loc.get("landing_page_url"), "is_oa": loc.get("is_oa"),
            "version": loc.get("version"), "is_published": loc.get("is_published"),
            "source": {"display_name": source.get("display_name"),
                       "host_organization_name": source.get("host_organization_name")}}


def compact(work: Dict[str, Any]) -> Dict[str, Any]:
    """A hit with only what profiles/openalex.json reads. OpenAlex sends about 5,000 characters per hit (source
    records, licences, institutions of every author); 20 hits were 85,000 to 140,000 characters and the answer
    exceeded the limit for tool results (earlier: five of six searches failed)."""
    biblio = work.get("biblio") if isinstance(work.get("biblio"), dict) else {}
    authors = [{"author": {"display_name": ((a or {}).get("author") or {}).get("display_name")}}
               for a in (work.get("authorships") or [])[:12]]
    return {"id": work.get("id"), "doi": work.get("doi"), "title": work.get("title") or work.get("display_name"),
            "publication_year": work.get("publication_year"), "type": work.get("type"),
            "language": work.get("language"), "cited_by_count": work.get("cited_by_count"), "authorships": authors,
            "primary_location": _location(work.get("primary_location")),
            "best_oa_location": _location(work.get("best_oa_location")),
            "biblio": {k: biblio.get(k) for k in ("volume", "issue", "first_page", "last_page")}}


def search(args: Dict[str, Any]) -> Dict[str, Any]:
    query = str(args.get("query") or "").strip()
    if not query:
        raise ValueError("query is empty")
    langs = [str(c).lower() for c in args.get("languages") or [] if re.fullmatch(r"[A-Za-z]{2}", str(c))]
    per_page = max(1, min(25, int(args.get("per_page") or 10)))
    only_fulltext = args.get("only_fulltext") is not False
    resp, data, _ = registry.openalex_search(query, args.get("year_from") or None, args.get("year_to") or None,
                                             langs, per_page, only_fulltext=only_fulltext,
                                             only_published=bool(args.get("only_published")), select=True)
    if not resp.ok or not isinstance(data, dict):
        if resp.code == 429:
            raise mcp_stdio.ServiceError("OpenAlexBudgetExhausted", resp.message)
        if resp.code in (401, 403):
            raise mcp_stdio.ServiceError("OpenAlexKeyRefused", resp.message)
        raise RuntimeError(f"OpenAlex not reachable or error ({resp.message or resp.status})")
    return {"query": query, "only_fulltext": only_fulltext, "api_key_sent": bool(registry.openalex_key()), "total": (data.get("meta") or {}).get("count"),
            "results": [compact(w) for w in data.get("results") or [] if isinstance(w, dict)]}


HANDLERS = {"search_openalex": search}
handle = mcp_stdio.handler("openalex", TOOLS, HANDLERS, "OpenAlexError")


def main() -> int:
    return mcp_stdio.serve(handle)


if __name__ == "__main__":
    sys.exit(main())
