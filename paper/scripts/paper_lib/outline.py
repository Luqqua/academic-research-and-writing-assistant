"""Read the outline: chapters with a stable ID and a type.

Format of a chapter line (any heading level):
    ## 3.2 Market power in online retail {#ch_market_power type=content}
Every heading with an ID is a writing unit (one chapter file). Headings without ID only structure.
The number is for display only; the ID is what counts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

from .common import PaperError, read_text, sha256_text
from .i18n import t

TYPES = ("content", "frame", "own_analysis")
ID_RE = re.compile(r"^ch_[a-z0-9_]+$")
HEADING_RE = re.compile(
    r"^(?P<level>#{1,6})\s+(?:(?P<number>\d+(?:\.\d+)*)\.?\s+)?(?P<title>.*?)\s*"
    r"\{#(?P<id>[^\s}]+)(?:\s+type=(?P<type>[^\s}]+))?\s*\}\s*$"
)


@dataclass
class Chapter:
    id: str
    title: str
    type: str
    number: str
    level: int

    def fingerprint(self) -> str:
        """Hash without the number: renumbering does not make a chapter outdated."""
        return sha256_text(f"{self.id}|{self.title}|{self.type}")


def parse(text: str) -> List[Chapter]:
    chapters: List[Chapter] = []
    seen = set()
    for lineno, line in enumerate(text.splitlines(), start=1):
        m = HEADING_RE.match(line.strip())
        if not m:
            continue
        cid = m.group("id")
        ctype = m.group("type") or "content"
        if not ID_RE.match(cid):
            raise PaperError(t("err.outline_bad_id", line=lineno, id=cid))
        if ctype not in TYPES:
            raise PaperError(t("err.outline_bad_type", line=lineno, type=ctype, allowed=", ".join(TYPES)))
        if cid in seen:
            raise PaperError(t("err.outline_duplicate", line=lineno, id=cid))
        seen.add(cid)
        chapters.append(Chapter(cid, m.group("title").strip(), ctype, m.group("number") or "", len(m.group("level"))))
    return chapters


def load(path: Path) -> List[Chapter]:
    if not path.is_file():
        return []
    return parse(read_text(path))


def by_id(chapters: List[Chapter]) -> Dict[str, Chapter]:
    return {c.id: c for c in chapters}
