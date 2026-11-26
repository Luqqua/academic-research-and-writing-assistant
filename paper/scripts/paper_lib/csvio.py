"""CSV in the project format: semicolon, UTF-8 with BOM, every field quoted.

German Excel and Numbers open these files correctly. Reading is tolerant (with/without BOM, ; or ,).
"""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Dict, Iterable, List, Sequence

from .common import PaperError, write_text_atomic
from .i18n import t

DELIMITER = ";"

# Columns of all project CSVs. Single source for the headers.
SCHEMAS: Dict[str, List[str]] = {
    "candidates": [
        "kid", "raw_ref", "found_in", "tool", "hit_title", "hit_authors", "hit_source", "hit_year", "hit_url",
        "hit_pdf_url", "hit_versions_url", "cited_by", "access_hint", "type", "doi", "isbn", "title", "authors",
        "year", "journal_or_publisher", "volume_issue", "pages", "meta_status", "retracted", "fulltext_status",
        "pdf_source", "readability", "readability_reason", "blocked_pages", "page_offset", "version",
        "version_signals", "pages_citable", "complete", "reason", "relevance", "relevance_reason", "key_source",
        "key_source_reason", "openalex_id", "selection_no", "selection", "key", "checked_at",
    ],
    "sources": [
        "key", "kid", "type", "doi", "isbn", "title", "authors", "year", "journal_or_publisher", "volume_issue",
        "pages", "version", "page_offset", "blocked_pages", "origin", "pdf_file", "md_file", "bib_file",
        "readability", "pdf_hash", "openalex_id", "selected_at", "selected_by", "note",
    ],
    "assignment": ["chapter_id", "key"],
    "claims": [
        "id", "chapter_id", "sentence", "sentence_hash", "key", "page", "kind", "quote_text", "status", "evidence",
        "evidence_page", "checked_by", "checked_at", "input_ref", "note",
    ],
}


def _clean(value: object) -> str:
    if value is None:
        return ""
    text = str(value)
    return " ".join(text.replace("\r", " ").replace("\n", " ").split()) if ("\n" in text or "\r" in text) else text


def _delimiter(first_line: str) -> str:
    return DELIMITER if first_line.count(DELIMITER) >= first_line.count(",") else ","


def read_rows(path: Path) -> List[Dict[str, str]]:
    """Reads a CSV as a list of dicts. Missing file = empty list."""
    if not path.is_file():
        return []
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise PaperError(t("err.csv_not_utf8", name=path.name))
    if not text.strip():
        return []
    reader = csv.DictReader(io.StringIO(text), delimiter=_delimiter(text.splitlines()[0]))
    return [{(k or "").strip(): (v if v is not None else "") for k, v in row.items() if k is not None} for row in reader]


def header(path: Path) -> List[str]:
    if not path.is_file():
        return []
    text = path.read_bytes().decode("utf-8-sig", errors="replace")
    if not text.strip():
        return []
    first_line = text.splitlines()[0]
    return [h.strip() for h in next(csv.reader([first_line], delimiter=_delimiter(first_line)))]


def render(fieldnames: Sequence[str], rows: Iterable[Dict[str, object]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(fieldnames), delimiter=DELIMITER, quoting=csv.QUOTE_ALL,
                            extrasaction="ignore", lineterminator="\r\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: _clean(row.get(k, "")) for k in fieldnames})
    return buf.getvalue()


def write_rows(path: Path, fieldnames: Sequence[str], rows: Iterable[Dict[str, object]]) -> None:
    write_text_atomic(path, render(fieldnames, rows), encoding="utf-8-sig")


def write_schema(path: Path, schema: str, rows: Iterable[Dict[str, object]] = ()) -> None:
    write_rows(path, SCHEMAS[schema], rows)


def missing_columns(path: Path, schema: str) -> List[str]:
    present = set(header(path))
    return [c for c in SCHEMAS[schema] if c not in present]


RETRACTED_MARK = "RETRACTED"          # written into the note of sources.csv by 'paper recheck-sources'


def is_retracted(row: Dict[str, str]) -> bool:
    """A source taken over and found retracted later: it must not be cited."""
    return RETRACTED_MARK in (row.get("note") or "")
