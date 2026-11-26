"""project.md: content (topic etc.) and settings.

Values are lines "- key: value" in three sections (headings recognised in every supported language):
- "## Type of work": work_type, approach, guiding_question. Part of the content, hashed for step 1.
- "## Settings" and "## Search": settings. They never make a step outdated.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .common import PaperError, read_text, write_text_atomic
from .i18n import language, t

CONTENT, SETTINGS, SEARCH = "content", "settings", "search"
HEADINGS: Dict[str, Tuple[str, ...]] = {
    CONTENT: ("## Type of work", "## Art der Arbeit"),
    SETTINGS: ("## Settings", "## Einstellungen"),
    SEARCH: ("## Search", "## Suche"),
}
HEADING_FOR_LANGUAGE = {"en": 0, "de": 1}

SOURCE_TYPES = ("article", "book", "book_chapter", "working_paper", "report", "data", "law", "other")


@dataclass(frozen=True)
class Setting:
    key: str
    section: str
    default: str
    allowed: Tuple[str, ...] = ()       # allowed values (for lists: per item); empty = free
    is_list: bool = False               # comma separated list
    number: Optional[Tuple[int, int]] = None
    empty_ok: bool = False
    pattern: Optional[str] = None       # for free list items (e.g. profile names)


SPEC: Tuple[Setting, ...] = (
    Setting("work_type", CONTENT, "open", ("open", "term_paper", "seminar_paper", "bachelor_thesis", "master_thesis")),
    Setting("approach", CONTENT, "open", ("open", "literature_review", "empirical_quantitative", "empirical_qualitative",
                                          "theoretical", "case_study", "conceptual")),
    Setting("guiding_question", CONTENT, "research_question",
            ("research_question", "guiding_question", "hypotheses", "objective")),

    # the title of the exported paper; empty = the topic (e.g. the assignment's whole sentence
    # with "e.g. South Sudan vs. Kenya" stood above a paper on Zambia and Kenya)
    Setting("title", SETTINGS, "", empty_ok=True),
    Setting("ui_language", SETTINGS, "en", ("en", "de")),
    Setting("thesis_language", SETTINGS, "en", pattern=r"[a-z]{2}"),
    Setting("chapter_format", SETTINGS, "latex", ("latex", "markdown")),
    Setting("citation_style", SETTINGS, "open"),
    Setting("target_words", SETTINGS, "", number=(1, 1_000_000), empty_ok=True),
    Setting("writing_mode", SETTINGS, "draft", ("draft", "outline_and_evidence")),
    Setting("reapproval_threshold_percent", SETTINGS, "30", number=(1, 100)),
    Setting("data_module", SETTINGS, "off", ("off", "on")),

    # Google Scholar is off by default: no official interface, it blocks automated searches, and its hits only feed
    # the list "get it yourself". It can be switched on in the panel.
    Setting("search_profiles", SEARCH, "econbiz, openalex", is_list=True, pattern=r"[a-z0-9][a-z0-9_-]*"),
    Setting("without_fulltext", SEARCH, "list", ("list", "count_only")),
    Setting("min_readability", SEARCH, "good", ("good", "medium")),
    Setting("allowed_versions", SEARCH, "working_papers", ("published_only", "working_papers", "manuscripts")),
    Setting("source_review", SEARCH, "on", ("on", "off")),
    Setting("source_types", SEARCH, "article, working_paper, book, book_chapter, report", SOURCE_TYPES, is_list=True),
    Setting("year_from", SEARCH, "", number=(1800, 2100), empty_ok=True),
    Setting("year_to", SEARCH, "", number=(1800, 2100), empty_ok=True),
    Setting("languages", SEARCH, "en, de", is_list=True, pattern=r"[a-z]{2}"),
    Setting("min_relevance", SEARCH, "2", number=(0, 3)),
    Setting("max_queries_per_run", SEARCH, "15", number=(1, 50)),
    # Empty: the plugin setting results_per_query (default 20, the most EconBiz and CORE return per search).
    Setting("results_per_query", SEARCH, "", number=(1, 20), empty_ok=True),
)

PLUGIN_RESULTS_PER_QUERY = 20

SPEC_BY_KEY: Dict[str, Setting] = {s.key: s for s in SPEC}
DEFAULTS: Dict[str, str] = {s.key: s.default for s in SPEC}

_LINE = re.compile(r"^\s*[-*]\s*([a-z_]+)\s*:\s*(.*?)\s*$")
_COMMENT = re.compile(r"<!--.*?-->")


def _bounds(lines: List[str], section: str) -> Optional[Tuple[int, int]]:
    """(start, end) of a section, end exclusive."""
    for i, line in enumerate(lines):
        if line.strip() in HEADINGS[section]:
            for j in range(i + 1, len(lines)):
                if lines[j].startswith("## "):
                    return i, j
            return i, len(lines)
    return None


def split_sections(text: str) -> Tuple[str, str]:
    """Splits project.md into (content without settings, settings sections)."""
    lines = text.splitlines(keepends=True)
    taken = set()
    parts = []
    for section in (SETTINGS, SEARCH):
        b = _bounds(lines, section)
        if b:
            taken.update(range(*b))
            parts.append("".join(lines[b[0]:b[1]]))
    return "".join(line for i, line in enumerate(lines) if i not in taken), "".join(parts)


def _values_in(text: str, section: str) -> Dict[str, str]:
    lines = text.splitlines(keepends=True)
    b = _bounds(lines, section)
    values: Dict[str, str] = {}
    if b:
        for line in lines[b[0] + 1:b[1]]:
            m = _LINE.match(_COMMENT.sub("", line))
            if m:
                values[m.group(1)] = m.group(2).strip()
    return values


def parse_settings(text: str) -> Dict[str, str]:
    """All values (content fields and settings); missing ones get their default."""
    values = dict(DEFAULTS)
    for section in (CONTENT, SETTINGS, SEARCH):
        values.update(_values_in(text, section))
    if not values.get("results_per_query"):
        values["results_per_query"] = str(plugin_results_per_query())
    return values


def plugin_results_per_query() -> int:
    """Hits per search from the plugin settings (exported at session start), else 20 (e.g. with
    10 hits per search, 155 hits gave only 7 usable full texts)."""
    for name in ("PAPER_RESULTS_PER_QUERY", "CLAUDE_PLUGIN_OPTION_RESULTS_PER_QUERY"):
        raw = (os.environ.get(name) or "").strip()
        if raw.isdigit() and 1 <= int(raw) <= 20:
            return int(raw)
    return PLUGIN_RESULTS_PER_QUERY


def load_settings(path: Path) -> Dict[str, str]:
    return parse_settings(_read_project_md(path) if path.is_file() else "")


def _read_project_md(path: Path) -> str:
    try:
        return read_text(path)
    except UnicodeDecodeError as exc:
        # a clear message instead of a traceback (earlier: every tool was blocked with "internal error")
        raise PaperError(t("err.project_md_unreadable", error=f"{exc.reason}, byte {exc.start}"))


def content_text(path: Path) -> str:
    """Content part of project.md without settings, for the hash of step 1."""
    if not path.is_file():
        return ""
    return split_sections(_read_project_md(path))[0]


def split_list(value: str) -> List[str]:
    return [v for v in re.split(r"[,\s]+", value.strip()) if v]


def get_list(values: Dict[str, str], key: str) -> List[str]:
    return split_list(values.get(key, DEFAULTS[key]))


def normalize(key: str, value: str) -> str:
    return ", ".join(split_list(value)) if SPEC_BY_KEY[key].is_list else value.strip()


def check_value(key: str, value: str) -> Optional[str]:
    """Message if the value is not allowed for this key, otherwise None."""
    spec = SPEC_BY_KEY[key]
    value = value.strip()
    if not value:
        if spec.empty_ok or (not spec.allowed and spec.number is None and not spec.is_list and not spec.pattern):
            return None
        return t("settings.empty")
    if spec.number is not None:
        lo, hi = spec.number
        if not value.isdigit() or not lo <= int(value) <= hi:
            if spec.empty_ok:
                return t("settings.number_or_empty", lo=lo, hi=hi)
            return t("settings.number", lo=lo, hi=hi)
        return None
    items = split_list(value) if spec.is_list else [value]
    if spec.is_list and len(set(items)) != len(items):
        return t("settings.duplicate")
    for item in items:
        if spec.allowed and item not in spec.allowed:
            return t("settings.not_allowed", item=item, allowed=", ".join(spec.allowed))
        if spec.pattern and not re.fullmatch(spec.pattern, item):
            return t("settings.bad_form", item=item)
    return None


def validate(values: Dict[str, str]) -> Dict[str, str]:
    """Problems as {key: message}."""
    problems = {}
    for key, value in values.items():
        if key in SPEC_BY_KEY:
            msg = check_value(key, value)
            if msg:
                problems[key] = msg
        else:
            problems[key] = t("settings.unknown")
    lo, hi = values.get("year_from", ""), values.get("year_to", "")
    if lo.isdigit() and hi.isdigit() and int(lo) > int(hi) and "year_from" not in problems:
        problems["year_from"] = t("settings.year_order", year_to=hi)
    return problems


def describe(key: str) -> str:
    """Short description of the allowed values, for messages and the panel."""
    spec = SPEC_BY_KEY[key]
    if spec.number is not None:
        lo, hi = spec.number
        text = t("settings.describe_number_empty", lo=lo, hi=hi) if spec.empty_ok else t("settings.describe_number", lo=lo, hi=hi)
    elif spec.allowed:
        text = (t("settings.describe_list_of") if spec.is_list else "") + " | ".join(spec.allowed)
    elif spec.is_list:
        text = t("settings.describe_list")
    else:
        text = t("settings.describe_free")
    hint = t(f"setting.{key}")
    return f"{text} – {hint}" if hint != f"setting.{key}" else text


def label(key: str) -> str:
    """The setting's name in plain words (as the panel shows it); the key itself if there is none."""
    text = t(f"setting_label.{key}")
    return key if text == f"setting_label.{key}" else text


def _heading(section: str) -> str:
    return HEADINGS[section][HEADING_FOR_LANGUAGE.get(language(), 0)]


def _replace_in_section(text: str, section: str, key: str, value: str) -> str:
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    b = _bounds(lines, section)
    if b is None:
        while lines and not lines[-1].strip():
            lines.pop()
        return "".join(lines) + f"\n{_heading(section)}\n\n- {key}: {value}\n"
    start, end = b
    for i in range(start + 1, end):
        m = _LINE.match(_COMMENT.sub("", lines[i]))
        if m and m.group(1) == key:
            comment = " ".join(_COMMENT.findall(lines[i]))
            lines[i] = f"- {key}: {value}" + (f" {comment}" if comment else "") + "\n"
            return "".join(lines)
    last = start
    for i in range(start + 1, end):
        if lines[i].strip():
            last = i
    lines.insert(last + 1, f"- {key}: {value}\n")
    return "".join(lines)


def set_setting(path: Path, key: str, value: str) -> Tuple[str, str]:
    """Checks and writes a value. Returns (old value, new value)."""
    if key not in SPEC_BY_KEY:
        raise PaperError(t("err.setting_unknown", key=key))
    value = normalize(key, value)
    msg = check_value(key, value)
    if msg:
        raise PaperError(f"{label(key)}: {msg}.")
    text = _read_project_md(path)
    current = parse_settings(text)
    other = {"year_from": "year_to", "year_to": "year_from"}.get(key)
    if other:
        years = {key: value, other: current.get(other, "")}
        if years["year_from"].isdigit() and years["year_to"].isdigit() and int(years["year_from"]) > int(years["year_to"]):
            raise PaperError(t("err.year_order", year_from=years["year_from"], year_to=years["year_to"]))
    old = current.get(key, "")
    if old != value:
        write_text_atomic(path, _replace_in_section(text, SPEC_BY_KEY[key].section, key, value))
    return old, value


def topic_line(path: Path) -> str:
    """The first line of the section "## Topic" / "## Thema" of project.md: the title of the paper ("" if empty).
    Earlier: the exported paper was titled with the project name "Seminararbeit"."""
    lines = _read_project_md(path).splitlines()
    for i, line in enumerate(lines):
        if line.strip() in ("## Topic", "## Thema"):
            for nxt in lines[i + 1:]:
                if nxt.startswith("## "):
                    return ""
                text = re.sub(r"<!--.*?-->", "", nxt).strip()
                if text and not text.startswith("<!--"):
                    return "" if text.startswith("(") and text.endswith(")") else text   # "(still open)"
    return ""


_AI_HEADINGS = ("## Rules on AI use", "## Regeln zum KI-Einsatz")
_AI_DUTY = re.compile(r"kennzeichn|kenntlich|offenleg|\bmark|offen\s*leg|angeb|angegeben|erklär|versicher|dokumentier|disclos|declar|"
                      r"label|acknowledg|state\b|statement|report", re.I)
_AI_NONE = re.compile(r"^\s*(keine|nichts|none|no\b|not\b)", re.I)


def ai_rules(path: Path) -> str:
    """The section "Rules on AI use" of project.md as one line ("" if empty or still the placeholder)."""
    lines = _read_project_md(path).splitlines()
    for i, line in enumerate(lines):
        if line.strip() in _AI_HEADINGS:
            body = []
            for nxt in lines[i + 1:]:
                if nxt.startswith("## "):
                    break
                body.append(nxt)
            text = " ".join(re.sub(r"<!--.*?-->", " ", "\n".join(body), flags=re.S).split())
            return "" if text.startswith("(") and text.endswith(")") else text
    return ""


def ai_disclosure_required(path: Path) -> bool:
    """The rules on AI use ask for the use to be marked or declared (earlier: "Der KI-Einsatz muss
    gekennzeichnet werden", and the paper was exported without any statement)."""
    rules = ai_rules(path)
    return bool(rules) and not _AI_NONE.match(rules) and bool(_AI_DUTY.search(rules))
