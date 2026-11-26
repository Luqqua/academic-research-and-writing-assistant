"""Load search profiles and turn raw answers (02_literature/raw/) into uniform hits.

Format of a raw file (written by capture_mcp or 'paper openalex'):
  {"format": 1, "time": ..., "profile": "scholarmcp", "tool": "search_google_scholar_key_words",
   "tool_full": "mcp__plugin_paper_scholar__search_...", "agent": "paper:scout" | null, "run": ...,
   "input": {...}, "response": <tool answer unchanged>}
"""

from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .common import PLUGIN_ROOT, PaperError, Project, load_json, plugin_data_dir
from .i18n import language, t
from .textnorm import family_from_display, normalize_doi, year_of

BUNDLED = PLUGIN_ROOT / "profiles"
RAW_FORMAT = 1
ROLES = ("search", "register", "author")

_LANG = {"deu": "de", "ger": "de", "eng": "en", "fra": "fr", "fre": "fr", "spa": "es", "ita": "it", "nld": "nl",
         "dut": "nl", "por": "pt", "pol": "pl", "rus": "ru", "zho": "zh", "chi": "zh", "jpn": "ja"}
_OPENALEX_TYPES = {"article": "article", "book": "book", "book-chapter": "book_chapter", "preprint": "working_paper",
                   "report": "report", "dataset": "data"}


def user_dir() -> Optional[Path]:
    data = plugin_data_dir()
    return data / "profiles" if data else None


def available() -> Dict[str, Path]:
    """Name -> file; own profiles in the data folder replace bundled ones of the same name."""
    found: Dict[str, Path] = {}
    for folder in (BUNDLED, user_dir()):
        if folder and folder.is_dir():
            for path in sorted(folder.glob("*.json")):
                found[path.stem] = path
    return found


def load(name: str) -> dict:
    path = available().get(name)
    if path is None:
        raise PaperError(t("err.profile_unknown", name=name, available=", ".join(sorted(available())) or "-"))
    try:
        profile = load_json(path)
    except ValueError as exc:
        raise PaperError(t("err.profile_json", path=path, error=exc))
    problems = validate(profile)
    if problems:
        raise PaperError(t("err.profile_invalid", name=name, problems="; ".join(problems)))
    return profile


def description(profile: dict) -> str:
    return profile.get(f"description_{language()}") or profile.get("description", "")


def validate(profile: dict) -> List[str]:
    problems = []
    for key in ("name", "tools", "results_path", "fields"):
        if key not in profile:
            problems.append(t("profile.field_missing", key=key))
    for tool, spec in (profile.get("tools") or {}).items():
        if (spec or {}).get("role") not in ROLES:
            problems.append(t("profile.bad_role", tool=tool, roles=", ".join(ROLES)))
    if "title" not in (profile.get("fields") or {}):
        problems.append(t("profile.title_missing"))
    return problems


def profile_for_tool(full_name: str, names: List[str]) -> Optional[Tuple[dict, str]]:
    """Which of the active profiles owns this tool name? -> (profile, short tool name)."""
    for name in names:
        prof = load(name)
        prefix = prof.get("tool_prefix", "")
        if prefix and full_name.startswith(prefix):
            short = full_name[len(prefix):]
            if short in prof.get("tools", {}) or short in prof.get("blocked", []):
                return prof, short
    return None


# ---------------------------------------------------------------- paths

_TOKEN = re.compile(r"([^.\[\]]+)|\[(\d*)\]")


def get_path(obj: Any, path: str) -> Any:
    """'a.b[0].c' or 'a[].b' (collects over a list)."""
    current: List[Any] = [obj]
    collect = False
    for m in _TOKEN.finditer(path):
        name, idx = m.group(1), m.group(2)
        nxt: List[Any] = []
        for item in current:
            if name is not None:
                if isinstance(item, dict) and name in item:
                    nxt.append(item[name])
            elif idx == "":
                collect = True
                if isinstance(item, list):
                    nxt.extend(item)
            elif isinstance(item, list) and int(idx) < len(item):
                nxt.append(item[int(idx)])
        current = nxt
    if collect:
        return [c for c in current if c not in (None, "")]
    return current[0] if current else None


def field_value(hit: dict, spec) -> Any:
    if spec is None:
        return None
    if isinstance(spec, list):
        values: List[Any] = []
        for path in spec:
            v = get_path(hit, path)
            if isinstance(v, list):
                values.extend(v)
            elif v not in (None, ""):
                values.append(v)
        return values
    return get_path(hit, spec)


# ---------------------------------------------------------------- answers

def response_payloads(response: Any) -> List[Any]:
    """Possible payloads of a tool answer (structuredContent, JSON in text blocks, the answer itself)."""
    payloads: List[Any] = []
    if isinstance(response, dict):
        if isinstance(response.get("structuredContent"), (dict, list)):
            payloads.append(response["structuredContent"])
        blocks = response.get("content")
        payloads.append(response)
    else:
        blocks = response
    if isinstance(blocks, list):
        for block in blocks:
            if isinstance(block, dict) and block.get("type") == "text":
                try:
                    payloads.append(json.loads(block.get("text", "")))
                except ValueError:
                    continue
    elif isinstance(response, str):
        try:
            payloads.append(json.loads(response))
        except ValueError:
            pass
    return payloads


def response_error(response: Any) -> Optional[str]:
    """Error class/message if the answer is an error (e.g. ScholarBlockedError)."""
    if isinstance(response, dict):
        sc = response.get("structuredContent") or {}
        if isinstance(sc, dict) and sc.get("error"):
            return f"{sc['error']}: {sc.get('message', '')}".strip(": ")
        if response.get("isError"):
            blocks = response.get("content") or []
            text = " ".join(b.get("text", "") for b in blocks if isinstance(b, dict))
            return text or t("profile.error_without_message")
    return None


def results(response: Any, path: str) -> Optional[List[dict]]:
    for payload in response_payloads(response):
        value = get_path(payload, path) if path else payload
        if isinstance(value, list):
            return [v for v in value if isinstance(v, dict)]
    return None


# ---------------------------------------------------------------- hits

def _lang(value: Any) -> str:
    v = str(value or "").lower().strip()
    return _LANG.get(v, v if len(v) == 2 else "")


def _econbiz_type(kind: str, genres: List[str]) -> str:
    g = " ".join(genres or []).lower()
    if "arbeitspapier" in g or "working paper" in g or "discussion paper" in g:
        return "working_paper"
    if "aufsatz im buch" in g or "article in book" in g or "sammelwerk" in g:
        return "book_chapter"
    return {"article": "article", "book": "book"}.get(kind, "")


def _scholar_line(line: str) -> Tuple[List[str], str, Optional[int]]:
    """'A Müller, B Schmidt - Journal, 2021 - publisher.org' -> (authors, source, year)."""
    parts = [p.strip() for p in re.split(r"\s+[-–]\s+", line or "")]
    authors = [a.strip(" …") for a in parts[0].split(",") if a.strip(" …")] if parts else []
    source, year = "", None
    if len(parts) > 1:
        ym = re.search(r"((?:19|20)\d{2})\s*$", parts[1])
        if ym:
            year = int(ym.group(1))
        source = re.sub(r",?\s*(?:19|20)\d{2}\s*$", "", parts[1]).strip(" ,…")
        if re.fullmatch(r"(?:19|20)\d{2}", parts[1]):
            source = ""
    return authors, source, year


def web_link(value) -> str:
    """The value if it is an http(s) address, else "". Google Scholar's parser delivered 'javascript:void(0)' as the
    PDF link of 25 of 34 hits in one search."""
    text = str(value or "").strip()
    return text if re.match(r"https?://", text, re.I) else ""


def looks_like_pdf(url: str) -> bool:
    return bool(web_link(url)) and urllib.parse.urlsplit(url).path.lower().endswith(".pdf")


def _pdf_from_links(links: List[str]) -> str:
    for link in links or []:
        low = str(link).lower()
        if web_link(link) and (low.endswith(".pdf") or "/pdf/" in low or "/bitstream/" in low or "download" in low):
            return str(link)
    return ""


def normalize_hit(profile: dict, raw_hit: dict) -> dict:
    f = profile.get("fields", {})
    val = lambda name: field_value(raw_hit, f.get(name))  # noqa: E731
    authors_raw = val("authors")
    source = val("source") or ""
    year = year_of(val("year"))
    if profile.get("author_line") == "scholar" and isinstance(authors_raw, str):
        authors, source_line, year_line = _scholar_line(authors_raw)
        source = source or source_line
        year = year or year_line
        author_line = authors_raw
    else:
        authors = [str(a) for a in authors_raw] if isinstance(authors_raw, list) else (
            [a.strip() for a in str(authors_raw).split(";")] if authors_raw else [])
        author_line = "; ".join(authors)
    links = val("links") or []
    links = links if isinstance(links, list) else [links]
    url = val("url") or ""
    if not url and profile.get("url_template") and val("id"):
        url = profile["url_template"].format(id=val("id"))
    if not url:
        url = next((str(link) for link in links if link), "")
    pdf_url = web_link(val("pdf_url")) or (_pdf_from_links(links) if profile.get("pdf_from_links") else "") \
        or (str(url) if looks_like_pdf(str(url)) else "")
    doi = normalize_doi(str(val("doi") or ""))
    if not doi:
        doi = next((normalize_doi(str(link)) for link in links if normalize_doi(str(link))), "")
    kind_raw = val("type") or ""
    kind = ""
    if profile.get("type_rules") == "econbiz":
        genres = val("type_genre") or []
        kind = _econbiz_type(str(kind_raw), genres if isinstance(genres, list) else [genres])
    elif profile.get("type_rules") == "openalex":
        kind = _OPENALEX_TYPES.get(str(kind_raw), "")
    cited = val("cited_by")
    return {
        "title": str(val("title") or "").strip(),
        "authors": authors,
        "author_line": author_line,
        "first_author": family_from_display(authors[0]) if authors else "",
        "year": year,
        "source": str(source or ""),
        "series": str(val("series") or ""),
        "publisher": str(val("publisher") or ""),
        "url": str(url),
        "pdf_url": str(pdf_url or ""),
        "versions_url": str(val("versions_url") or ""),
        "cited_by": int(cited) if str(cited or "").isdigit() else None,
        "doi": doi,
        "type": kind,
        "language": _lang(val("language")),
        "access": str(val("access") or ""),
        "snippet": str(val("snippet") or "")[:1000],
        "links": [str(link) for link in links],
        "id": str(val("id") or ""),
    }


def raw_files(project: Project) -> List[Path]:
    if not project.raw_dir.is_dir():
        return []
    return sorted(p for p in project.raw_dir.glob("*.json") if p.is_file())


def read_raw(path: Path) -> dict:
    try:
        data = load_json(path)
    except (ValueError, OSError) as exc:
        raise PaperError(t("err.raw_unreadable", name=path.name, error=exc))
    if not isinstance(data, dict) or "response" not in data:
        raise PaperError(t("err.raw_format", name=path.name))
    return data


def hits_from_raw(project: Project, path: Path, active: List[str]) -> Tuple[List[dict], Optional[str], dict]:
    """Hits of a raw file: (hits with raw_ref, error, header). Only tools with role 'search'."""
    data = read_raw(path)
    name = data.get("profile") or ""
    profile = None
    tool = data.get("tool") or ""
    if name and name in available():
        profile = load(name)
    elif data.get("tool_full"):
        found = profile_for_tool(data["tool_full"], active)
        if found:
            profile, tool = found
    head = {"profile": profile["name"] if profile else name, "tool": tool, "time": data.get("time", ""),
            "input": data.get("input") or {}, "run": data.get("run") or ""}
    if profile is None:
        return [], t("profile.no_profile_for", what=data.get("tool_full") or name or path.name), head
    error = response_error(data["response"])
    if error:
        return [], error, head
    spec = profile["tools"].get(tool)
    if not spec or spec.get("role") != "search":
        return [], None, head
    raw_hits = results(data["response"], profile.get("results_path", ""))
    if raw_hits is None:
        return [], t("profile.results_not_found"), head
    hits = []
    for i, raw in enumerate(raw_hits):
        hit = normalize_hit(profile, raw)
        if not hit["title"]:
            continue
        hit.update(profile=profile["name"], tool=tool, raw_ref=f"{project.rel(path)}#{i}")
        hits.append(hit)
    return hits, None, head
