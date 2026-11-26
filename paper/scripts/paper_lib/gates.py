"""Decisions of the PreToolUse hooks: write, read, Bash, MCP and AskUserQuestion.

Every gate gets the hook input (dict) and returns a Decision. Outside a project every gate allows everything
without a note. The gates only use the standard library and no network.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from . import claims as claims_mod, csvio, cite, data, i18n, outline, pdftext, profiles, protect, settings as cfg, \
    state as st, status
from .common import (
    SECRETS_FILE, PaperError, Project, find_project, load_json, now_iso, read_text, save_json, source_changed, true_case,
)
from .i18n import t
from .protect import CHAPTERS, QUARANTINE, RAW, RAW_DATA, inside
from .snapshot import snapshot

READER = "paper:reader"
PRIVATE = "private"                                    # the user's raw data (07_data/raw_data): scripts only
SETTINGS = "settings"                                  # project.md: its settings change only through 'paper set'
SCOUT = "paper:scout"
SAMPLE_PAGE = re.compile(r"02_literature/inbox/sample/[co]\d+_p\d+\.md")
RUN_FILE = "logs/.search_run.json"
BLOCK_PATTERNS = ("unusual traffic", "not a robot", "sorry/index", "captcha")


@dataclass
class Decision:
    deny: Optional[str] = None                        # reason; None = allowed
    context: List[str] = field(default_factory=list)  # notes for Claude


def absolute(raw: str, cwd: Optional[str]) -> Path:
    path = Path(os.path.expanduser(raw))
    if not path.is_absolute():
        path = Path(cwd or os.getcwd()) / path
    return Path(true_case(os.path.realpath(path)))


def project_of(path: Path) -> Optional[Project]:
    root = find_project(path if path.is_dir() else path.parent)
    return Project(root) if root else None


def _session_project(payload: dict) -> Optional[Project]:
    return project_of(Path(true_case(os.path.realpath(payload.get("cwd") or os.getcwd()))))


def project_settings(project: Project) -> Dict[str, str]:
    """Settings of the project; also switches the language of the messages. An unreadable project.md gives the
    default settings, so that the file itself can still be repaired (earlier: every tool was blocked)."""
    try:
        values = cfg.load_settings(project.project_md)
    except PaperError:
        values = cfg.parse_settings("")
    i18n.set_language(values.get("ui_language"))
    return values


# ---------------------------------------------------------------- write

def resulting_content(tool: str, ti: dict, path: Path) -> Optional[str]:
    """Content of the file after the tool call; None if unknown (the tool would fail or is a notebook)."""
    if tool == "Write":
        return ti.get("content", "")
    old = read_text(path) if path.is_file() else ""
    edits = ti.get("edits") if tool == "MultiEdit" else [ti] if tool == "Edit" else None
    if edits is None:
        return None
    text = old
    for e in edits:
        before, after = e.get("old_string", ""), e.get("new_string", "")
        if before == "" and not text:
            text = after
            continue
        if before not in text:
            return None
        text = text.replace(before, after) if e.get("replace_all") else text.replace(before, after, 1)
    return text


def _blocked_labels(project: Project, row: Dict[str, str]) -> Set[str]:
    md = project.root / (row.get("md_file") or "")
    if not row.get("md_file") or not md.is_file():
        return set()
    listed = {int(x) for x in re.findall(r"\d+", row.get("blocked_pages", ""))}
    return {str(p["printed"]) for p in pdftext.split_pages(read_text(md)) if p["blocked"] or p["pdf"] in listed}


def citation_problems(project: Project, chapter: str, ctype: str, text: str, fmt: str, sources: Dict[str, dict],
                      assigned: Set[str]) -> Tuple[List[str], List[str]]:
    """(problems that block, warnings) of a chapter text."""
    from . import datasources, sources as src_mod
    parsed = cite.parse(text, fmt)
    problems: List[str] = []
    warnings = list(parsed.warnings)
    blocked: Dict[str, Set[str]] = {}
    data_keys = set(datasources.all_sources(project))
    volumes = set(src_mod.edited_volume_keys(project)) if parsed.citations else set()
    for c in parsed.citations:
        for item in c.items:
            if item.key in data_keys and item.key not in sources:
                continue                     # a data source: cited without a page, in any chapter
            if item.key not in sources:
                problems.append(t("gate.cite_unknown", key=item.key))
                continue
            if item.key in volumes:          # earlier: a handbook cited as a whole
                warnings.append(t("gate.cite_edited_volume", key=item.key))
            span = src_mod.chapter_pages(sources[item.key])
            if span and item.has_page:
                outside = [p for p in item.page_labels() if p.isdigit() and not span[0] <= int(p) <= span[1]]
                if outside:
                    problems.append(t("gate.cite_outside_chapter", key=item.key, pages=", ".join(outside),
                                      first=span[0], last=span[1]))
            if ctype == "content" and item.key not in assigned:
                problems.append(t("gate.cite_not_assigned", key=item.key, chapter=chapter))
            if csvio.is_retracted(sources[item.key]):
                problems.append(t("gate.cite_retracted", key=item.key))
            if not item.has_page:
                warnings.append(t("gate.cite_no_page", raw=c.raw))
                continue
            if item.key not in blocked:
                blocked[item.key] = _blocked_labels(project, sources[item.key])
            bad = [p for p in item.page_labels() if p in blocked[item.key]]
            if bad:
                problems.append(t("gate.cite_blocked_page", key=item.key, pages=", ".join(bad)))
    results = [m for m in parsed.markers if m.kind == "result"]
    if results:
        approved = data.approved_results(project) if data.enabled(project) else {}
        for m in results:
            problem = data.marker_problem(project, m.a_id, m.name, approved)
            if problem:
                problems.append(problem)
    objects = [m for m in parsed.markers if m.kind in ("table", "figure", "ref")]
    if objects or data.enabled(project):
        approved = data.approved_results(project) if data.enabled(project) else {}
        for m in objects:
            problem = data.object_problem(project, m.kind, m.a_id, m.name, approved)
            if problem:
                problems.append(problem)
        # a table named in plain words ("table tab_scope") stays so in the paper
        masked = text
        for m in parsed.markers:
            masked = masked[:m.start] + " " * (m.end - m.start) + masked[m.end:]
        for name, a_id in data.object_names(project, approved).items():
            # only names that cannot be ordinary words (fig_area, tab_scope), so plain prose raises no warning
            if "_" in name and re.search(rf"(?<![\w/]){re.escape(name)}(?![\w/])", masked):
                kind = data.object_info(project, a_id, "ref", name)["kind"]
                warnings.append(t("gate.object_as_text", name=name, a_id=a_id, kind=data.kind_word(kind)))
    if data.enabled(project):                    # the data a chapter uses: recorded and cited
        problems += datasources.citation_gaps(project, text, fmt)
        # an analysis belongs where step 3 put it, as a source does; a frame chapter may use all
        used = sorted({m.a_id for m in parsed.markers if m.kind in ("result", "table", "figure", "ref")})
        if used and ctype != "frame":
            where = {r["a_id"]: r for r in data.overview(project)}
            for a_id in used:
                r = where.get(a_id)
                if r is None or r["state"] == "dropped":
                    continue                     # unknown or dropped: marker_problem says so
                if r["chapters"] and chapter not in r["chapters"]:
                    problems.append(t("gate.analysis_not_assigned", a_id=a_id, chapter=chapter,
                                      chapters=", ".join(r["chapters"])))
                elif not r["chapters"]:
                    warnings.append(t("gate.analysis_not_judged", a_id=a_id))
    if ctype == "own_analysis":
        for sentence in claims_mod.unreferenced_numbers(text, fmt):
            warnings.append(t("gate.number_without_reference", sentence=sentence[:120]))
    return list(dict.fromkeys(problems)), list(dict.fromkeys(warnings))


def _gate_chapter(project: Project, rel: str, path: Path, tool: str, ti: dict, values: Dict[str, str]) -> Decision:
    fmt = values["chapter_format"]
    ext = project.chapter_ext(fmt)
    name = rel[len(CHAPTERS) + 1:]
    if "/" in name or not name.endswith(ext) or not outline.ID_RE.match(name[:-len(ext)]):
        return Decision(t("gate.chapter_name", ext=ext, format=fmt))
    cid = name[:-len(ext)]
    ev = st.evaluate(project, st.load(project))
    if ev.steps["3"] != "done":
        return Decision(t("gate.chapter_step3", status=status.label(ev.steps["3"])))
    chapters = outline.by_id(ev.chapter_list)
    if cid not in chapters:
        return Decision(t("gate.chapter_unknown", chapter=cid))
    sources = {r["key"]: r for r in csvio.read_rows(project.sources_csv) if r.get("key")}
    assigned = st.assignment_for(project, cid)
    unusable = [k for k in assigned if k not in sources or not sources[k].get("md_file")
                or not (project.root / sources[k]["md_file"]).is_file()]
    if unusable:
        return Decision(t("gate.chapter_sources_unusable", chapter=cid, keys=", ".join(unusable)))
    changed = [k for k in assigned if source_changed(project.root, sources[k]["md_file"])]
    if changed:
        return Decision(t("err.source_changed", file=", ".join(sources[k]["md_file"] for k in changed)))
    new = resulting_content(tool, ti, path)
    if new is None:
        return Decision()
    old = read_text(path) if path.is_file() else ""
    ctype = chapters[cid].type
    new_problems, new_warnings = citation_problems(project, cid, ctype, new, fmt, sources, set(assigned))
    old_problems, old_warnings = citation_problems(project, cid, ctype, old, fmt, sources, set(assigned)) if old else ([], [])
    added = [p for p in new_problems if p not in old_problems]
    if added:
        return Decision(t("gate.citations", chapter=cid, problems="; ".join(added[:6])))
    return Decision(context=[w for w in new_warnings if w not in old_warnings])


def _changed_settings(tool: str, ti: dict, path: Path) -> List[str]:
    """Settings a Write/Edit of project.md would change: they change only through 'paper set', which checks and logs
    (earlier: an Edit switched the data module on without a trace). The content part stays free."""
    try:
        old = path.read_bytes().decode("utf-8-sig", errors="replace") if path.is_file() else ""
    except OSError:
        old = ""
    if tool == "Write":
        new = ti.get("content", "")
    else:
        edits = ti.get("edits") if tool == "MultiEdit" else [ti] if tool == "Edit" else None
        if edits is None:
            return []
        new = old
        for e in edits:
            before, after = e.get("old_string", ""), e.get("new_string", "")
            if before and before not in new:
                return []                                  # the tool will fail anyway
            new = new.replace(before, after) if e.get("replace_all") else new.replace(before, after, 1)
    before, after = cfg.parse_settings(old), cfg.parse_settings(new)
    return [s.key for s in cfg.SPEC if before.get(s.key) != after.get(s.key)]


def gate_write(payload: dict) -> Decision:
    ti = payload.get("tool_input") or {}
    raw = ti.get("file_path") or ti.get("notebook_path")
    if not raw:
        return Decision()
    path = absolute(raw, payload.get("cwd"))
    project = project_of(path)
    if protect.is_plugin_code(path) and (project or _session_project(payload)):
        return Decision(t("gate.plugin_code", file=str(path)))
    if project is None:
        return Decision()
    rel = project.rel(path)
    values = project_settings(project)
    kind = protect.classify(rel, values.get("data_module", "off"))
    if kind == protect.PROTECTED:
        return Decision(t("gate.write_protected", file=rel, how=protect.write_hint(rel)))
    if kind == protect.QUARANTINED:
        return Decision(t("gate.write_quarantine", file=rel, how=protect.write_hint(rel)))
    if kind == protect.DATA_OFF:
        return Decision(t("gate.data_off", file=rel))
    if rel == protect.SETTINGS_FILE:
        changed = _changed_settings(payload.get("tool_name", ""), ti, path)
        if changed:
            return Decision(t("gate.settings_by_set", keys=", ".join(changed)))
    decision = Decision()
    if inside(rel, CHAPTERS) and rel != CHAPTERS:
        decision = _gate_chapter(project, rel, path, payload.get("tool_name", ""), ti, values)
        if decision.deny:
            return decision
    snapshot(project, path)
    return decision


# ---------------------------------------------------------------- read

def _reaches_secrets(path: Path, tool: str) -> bool:
    """The file with the OpenAlex key and the contact address, or (Grep, Glob) a folder that contains it."""
    from .common import secrets_path
    secret = secrets_path()
    if secret is None:
        return path.name == SECRETS_FILE
    secret = Path(true_case(os.path.realpath(secret)))
    return path == secret or (tool != "Read" and secret.is_relative_to(path))


def _grep_limited(ti: dict) -> bool:
    """True if a Grep is limited to file types that never lie in the quarantine or the raw data."""
    kind = ti.get("type") or ""
    if kind and kind not in ("md", "markdown", "json", "txt", "pdf"):
        return True
    glob = ti.get("glob") or ""
    if not glob or "{" in glob:
        return False
    return not any(fnmatch.fnmatch(name, glob) for name in ("x.md", "x.json", "x.txt", "x.pdf", "a/b/x.md"))


def gate_read(payload: dict) -> Decision:
    tool = payload.get("tool_name", "")
    ti = payload.get("tool_input") or {}
    raw = ti.get("file_path") if tool == "Read" else (ti.get("path") or payload.get("cwd"))
    if not raw:
        return Decision()
    path = absolute(raw, payload.get("cwd"))
    project = project_of(path)
    if _reaches_secrets(path, tool) and (project or _session_project(payload)):
        return Decision(t("gate.secrets"))
    if project is None:
        return Decision()
    project_settings(project)
    rel = project.rel(path)
    agent = payload.get("agent_type") or ""
    if tool in ("Read", "Grep") and (path.name == ".env" or path.name.startswith(".env.")):
        return Decision(t("gate.read_env"))
    # backups keep the place of the file: _versions/02_literature/inbox/… is still the quarantine
    rel = rel[len("_versions/"):] if rel.startswith("_versions/") else rel
    if inside(rel, QUARANTINE):
        if tool == "Read" and agent == READER and SAMPLE_PAGE.fullmatch(rel):
            return Decision()
        return Decision(t("gate.read_quarantine", file=rel))
    if inside(rel, RAW) and agent != SCOUT and tool != "Glob":
        return Decision(t("gate.read_raw", file=rel))
    if inside(rel, RAW_DATA) and tool != "Glob":
        return Decision(t("gate.read_raw_data", file=rel))
    if tool == "Grep" and protect.covers(rel, RAW_DATA) and (project.root / RAW_DATA).is_dir() \
            and ti.get("output_mode") == "content" and not ti.get("glob"):
        return Decision(t("gate.grep_wide", path=rel or "."))
    if tool == "Grep" and ti.get("output_mode") == "content" and not _grep_limited(ti) and (
            protect.covers(rel, QUARANTINE) or (protect.covers(rel, RAW) and agent != SCOUT)):
        return Decision(t("gate.grep_wide", path=rel or "."))
    return Decision()


# ---------------------------------------------------------------- Bash

_SPLIT = re.compile(r"\|\||&&|[;\n|]|(?<![>&\d])&(?![>&])")
_RUN_SH_CLI = re.compile(r"""\b(?:sh|bash)\s+(?:"[^"]*/scripts/run\.sh"|'[^']*/scripts/run\.sh'|[^\s"']*/scripts/run\.sh)"""
                         r"""\s+cli\b""")
_REDIRECT = re.compile(r"(?:\d*>>?|&>>?|>\|)\s*([^\s;&|<>()]+)")
_PREFIXES = {"sudo", "command", "exec", "nohup", "time", "env", "xargs", "nice", "builtin", "doas"}
_FUNCTION_HEAD = re.compile(r"^[\w.-]+\(\)\{?$|^\(\)\{?$")
WRITE_ALL_ARGS = {"tee", "mv", "rm", "touch", "truncate", "dd", "chmod", "chown", "unlink", "shred", "rmdir", "patch",
                  "ln"}                                # ln: a hard link to a protected file can be edited
WRITE_LAST_ARG = {"cp", "install", "rsync", "ditto"}
# commands whose target comes after an option (sort -o x, curl -o x, unzip -d dir, tar -C dir)
OPTION_TARGETS = {"sort": ("-o", "--output"), "curl": ("-o", "--output"), "wget": ("-O", "--output-document", "-P",
                  "--directory-prefix"), "unzip": ("-d",), "tar": ("-C", "--directory"), "bsdtar": ("-C", "--directory")}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
SCRIPTS = {"python", "python3", "node", "perl", "ruby", "sh", "bash", "zsh", "osascript", "awk", "php"}
SEARCHERS = {"grep", "egrep", "fgrep", "rg", "ag", "ack", "find"}
FIND_ACTIONS = ("-delete", "-exec", "-execdir", "-ok", "-okdir")
GIT_WRITE = {"checkout", "restore", "rm", "mv", "reset", "stash", "apply", "clean", "revert", "merge", "pull",
             "cherry-pick", "am", "switch"}
WRITE_HINTS = ("write", "'w", '"w', "'a", '"a', "unlink", "remove", "rename", "replace", "move", "copy", "rmtree",
               "truncate", "dump", ">", "touch")
_GENERIC_NAMES = {"settings.json", "settings.local.json"}      # found by their path in the project only
_PROTECTED_NAMES = {rel.rsplit("/", 1)[-1] for rel in protect.PROTECTED_FILES} - _GENERIC_NAMES
_PROTECTED_TEXT = tuple(_PROTECTED_NAMES) + tuple(d + "/" for d in protect.PROTECTED_DIRS) + ("_versions",)
# words that name a protected place: a writing command whose targets are computed ($VAR, $(...), xargs) must not
# mention any of them (e.g. F=sources; rm "$F/x.md")
_PROTECTED_WORDS = re.compile(r"(?<![\w.-])(?:" + "|".join(re.escape(w) for w in sorted(
    _PROTECTED_NAMES | {"sources", "_versions", "raw_data", "inbox", "reports", "02_literature", "project.md"}))
    + r")(?![\w-])", re.I)
_REDEFINES_PAPER = re.compile(r"(?:^|[;&|\s(])paper\s*\(\s*\)|\bfunction\s+paper\b|\balias\s+paper=")
_SETS_PATH = re.compile(r"(?:^|[;&|\s(])(?:export\s+)?PATH=")


def _words(segment: str) -> List[str]:
    try:
        return shlex.split(segment, comments=False, posix=True)
    except ValueError:
        return segment.split()


def _command(words: List[str]) -> Tuple[str, List[str]]:
    """(command name, arguments) without leading variable assignments, prefixes like sudo and a function head
    (`f(){ rm …`: the body is the command)."""
    i = 0
    while i < len(words) and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[i]) or words[i] in _PREFIXES
                              or words[i] in ("(", "{", "!", "}", ")") or _FUNCTION_HEAD.match(words[i])
                              or words[i] == "function"):
        if words[i] == "function" and i + 1 < len(words):
            i += 1                                   # `function name {`: skip the name too
        i += 1
    if i >= len(words):
        return "", []
    return os.path.basename(words[i].lstrip("({`$")), words[i + 1:]


def _prefix_words(words: List[str]) -> List[str]:
    out = []
    for w in words:
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w) or w in _PREFIXES or w in ("(", "{", "!"):
            out.append(w)
        else:
            break
    return out


def _plugin_file(token: str, cwd: str, name: str) -> bool:
    """True if the word names this file of the plugin itself (not a copy elsewhere, earlier:
    `python3 _work/paper_cli.py` passed every check)."""
    token = token.strip("'\"")
    path = Path(os.path.expanduser(token))
    real = os.path.realpath(path if path.is_absolute() else Path(cwd) / path)
    return os.path.basename(real) == name and protect.is_plugin_code(real)


def _is_paper(name: str, args: List[str], cwd: str = "", first: str = "") -> bool:
    """A command of the plugin itself: `paper …` (bin/paper on the PATH), python3 <plugin>/scripts/paper_cli.py or
    sh <plugin>/scripts/run.sh cli. A word with a folder must point into the plugin."""
    cwd = cwd or os.getcwd()
    if name == "paper":
        return "/" not in first or _plugin_file(first, cwd, "paper")
    if name.startswith("python") and args[:1] and args[0].endswith("paper_cli.py"):
        return _plugin_file(args[0], cwd, "paper_cli.py")
    # sh <plugin>/scripts/run.sh cli ...  (the fallback named in the skills) or run.sh cli ... directly
    if name in ("sh", "bash") and args[:1] and args[0].endswith("run.sh"):
        return args[1:2] == ["cli"] and _plugin_file(args[0], cwd, "run.sh")
    return name == "run.sh" and args[:1] == ["cli"] and _plugin_file(first, cwd, "run.sh")


def _segment_is_paper(segment: str, cwd: str) -> bool:
    words = _words(segment)
    name, args = _command(words)
    first = next((w for w in words if os.path.basename(w.lstrip("({`$")) == name), name)
    return _is_paper(name, args, cwd, first)


def _rel_of(token: str, project: Project, cwd: str) -> Optional[str]:
    token = token.strip("'\"`()")
    if "=" in token and not token.startswith("/"):
        token = token.split("=", 1)[1]
    if not token or token.startswith("-") or token.startswith("$"):
        return None
    path = Path(os.path.expanduser(token))
    if not path.is_absolute():
        path = Path(cwd) / path
    real = true_case(os.path.realpath(path))
    root = str(project.root)
    if real == root:
        return "."
    if real.startswith(root + os.sep):
        return real[len(root) + 1:].replace(os.sep, "/")
    return None


def _in_chapters(token: str, project: Project, cwd: str) -> bool:
    rel = _rel_of(token, project, cwd)
    return rel is not None and (rel == CHAPTERS or inside(rel, CHAPTERS))


SCRIPT_READ_MAX = 1_000_000


def _script_files(args: List[str], cwd: str) -> List[str]:
    """The text of the script files a python/node/sh … call runs: a check of the command line alone missed
    `python3 -I <scratchpad>/fix.py`, whose file wrote the chapters."""
    for arg in args:
        if arg.startswith("-"):
            if arg in ("-c", "-m", "-e", "-E", "--eval"):     # the code stands in the command itself
                return []
            continue
        if arg.startswith("$"):
            return []
        path = Path(os.path.expanduser(arg.strip("'\"")))
        path = path if path.is_absolute() else Path(cwd) / path
        try:
            if path.is_file() and path.stat().st_size <= SCRIPT_READ_MAX:
                return [path.read_text(encoding="utf-8", errors="replace")]
        except OSError:
            pass
        return []                                     # only the first word after the options is the script
    return []


def _is_plugin_token(token: str, cwd: str) -> bool:
    token = token.strip("'\"`()")
    if not token or token.startswith("-") or token.startswith("$"):
        return False
    path = Path(os.path.expanduser(token))
    return protect.is_plugin_code(path if path.is_absolute() else Path(cwd) / path)


def _holds_plugin_code(token: str, cwd: str) -> bool:
    """True if the folder is plugin code or contains the plugin (a repository with the plugin in it)."""
    path = Path(os.path.expanduser(token.strip("'\"")))
    real = os.path.realpath(path if path.is_absolute() else Path(cwd) / path)
    plugin = os.path.realpath(protect.PLUGIN_ROOT)
    return protect.is_plugin_code(real) or plugin == real or plugin.startswith(real.rstrip(os.sep) + os.sep)


def _matches(rel: str, folder: str) -> bool:
    """Whether a path or a pattern of the shell can name something inside the folder. A pattern is compared part by
    part, as the shell expands it: `*.pdf` in the project folder never reaches 02_literature/inbox/ (earlier: deleting a
    PDF in the project folder was blocked as a read from the quarantine)."""
    if not any(ch in rel for ch in "*?["):
        return inside(rel, folder)
    if "**" in rel:                                  # any depth (zsh): compare as one string, the cautious way
        base = rel.rsplit("/", 1)[-1]
        names = ["x.md", "x.pdf", "x.json", "sample/x.md"] if any(ch in base for ch in "*?[") else [base]
        return inside(rel, folder) or any(fnmatch.fnmatch(f"{folder}/{n}", rel) for n in names)
    parts, wanted = rel.split("/"), folder.split("/")
    return len(parts) >= len(wanted) and all(fnmatch.fnmatch(w, p) for w, p in zip(wanted, parts))


def _token_kind(token: str, project: Project, cwd: str, data_module: str) -> Optional[str]:
    """protected | quarantine | data_off for a word of the command, else None."""
    bare = token.strip("'\"`()")
    rel = _rel_of(bare, project, cwd)
    if rel is not None:
        inner = rel[len("_versions/"):] if rel.startswith("_versions/") else rel
        if _matches(inner, QUARANTINE):
            return protect.QUARANTINED
        if _matches(inner, RAW_DATA):
            return PRIVATE
        kind = protect.classify(rel, data_module)
        if kind:
            return kind
        if any(_matches(rel, d) for d in protect.PROTECTED_DIRS) or rel in protect.PROTECTED_FILES:
            return protect.PROTECTED
        if rel == protect.SETTINGS_FILE:
            return SETTINGS
    parts = bare.replace("\\", "/").split("/")
    folded = [x.casefold() for x in parts]
    if folded[-1] in {n.casefold() for n in _PROTECTED_NAMES}:
        return protect.PROTECTED
    if "inbox" in folded[:-1] or folded[-1] == "inbox":
        return protect.QUARANTINED
    if "raw_data" in folded:
        return PRIVATE
    return None


def _is_env_file(token: str) -> bool:
    name = os.path.basename(token.strip("'\"`()"))
    return name == ".env" or name.startswith(".env.")


def _names_secrets(command: str) -> bool:
    return SECRETS_FILE in command


_FIND_PATH_TESTS = ("-path", "-ipath", "-wholename", "-iwholename")


def _find_excluded(args: List[str]) -> Set[int]:
    """Positions of the patterns a find command leaves out: `-not -path P`, `! -path P` or `-path P -prune`."""
    out: Set[int] = set()
    for i, a in enumerate(args[:-1]):
        if a in _FIND_PATH_TESTS and ((i > 0 and args[i - 1] in ("-not", "!")) or args[i + 2:i + 3] == ["-prune"]):
            out.add(i + 1)
    return out


def _find_starts(args: List[str]) -> List[str]:
    first = next((i for i, a in enumerate(args) if a.startswith(("-", "!", "("))), len(args))
    return args[:first] or ["."]


def _searches_quarantine(name: str, args: List[str], project: Project, cwd: str) -> bool:
    """A recursive search (grep -r, rg, find) whose start folder contains the quarantine or the raw data."""
    if name in ("grep", "egrep", "fgrep") and not any(re.match(r"^-[a-zA-Z]*[rR]", a) or a == "--recursive"
                                                      for a in args):
        return False
    options = " ".join(a for a in args if a.startswith("-"))
    paths = [a for a in args if not a.startswith("-")]
    if name in ("grep", "egrep", "fgrep", "rg", "ag", "ack"):
        paths = paths[1:]                          # the first word is the pattern
    if name == "find":
        # `find . -maxdepth 1` only lists the start folder and goes into no sub-folder
        depths = [args[i + 1] for i, a in enumerate(args[:-1]) if a == "-maxdepth"]
        if depths and all(d in ("0", "1") for d in depths):
            return False
        # start folders are the words before the first test; left-out patterns count like --exclude-dir
        paths = _find_starts(args)
        options += " " + " ".join(args[i] for i in _find_excluded(args))
    rels = [r for r in ([_rel_of(a, project, cwd) for a in paths] or [_rel_of(".", project, cwd)]) if r is not None]
    # Excluded on purpose, e.g. --exclude-dir=inbox or -g '!**/raw_data/**'
    folders = [f for f, word in ((QUARANTINE, "inbox"), (RAW_DATA, "raw_data"))
               if word not in options and (f == QUARANTINE or (project.root / f).is_dir())]
    return any(protect.covers(r, f) for r in rels for f in folders)


def _search_reaches_env(name: str, args: List[str], cwd: str) -> bool:
    """grep -r and find also read hidden files: a recursive search through a folder with a .env file."""
    if name not in SEARCHERS or name in ("rg", "ag", "ack"):          # those skip hidden files themselves
        return False
    if name in ("grep", "egrep", "fgrep") and not any(re.match(r"^-[a-zA-Z]*[rR]", a) or a == "--recursive"
                                                      for a in args):
        return False
    if name == "find" and not any(a in ("-exec", "-execdir") for a in args):
        return False                                                  # find only lists names
    paths = _find_starts(args) if name == "find" else [a for a in args if not a.startswith("-")][1:] or ["."]
    for a in paths:
        path = Path(os.path.expanduser(a.strip("'\"")))
        folder = path if path.is_absolute() else Path(cwd) / path
        if folder.is_dir() and any((folder / n).is_file() for n in (".env", ".env.local")):
            return True
    return False


def _covers_protected(rel: str) -> bool:
    """A folder that is or contains a protected path, the quarantine or the raw data."""
    places = list(protect.PROTECTED_DIRS) + list(protect.PROTECTED_FILES) + [QUARANTINE, RAW_DATA]
    return protect.covers(rel, "x") or any(protect.covers(rel, place) or inside(rel, place) for place in places)


def _option_targets(name: str, args: List[str], cwd: str) -> List[str]:
    """Targets given after an option (sort -o x, curl -o x, unzip -d dir, tar -C dir); for an archive unpacked
    without a folder, and for curl -O, the current folder."""
    out = []
    flags = OPTION_TARGETS.get(name, ())
    for i, a in enumerate(args):
        for f in flags:
            if a == f and i + 1 < len(args):
                out.append(args[i + 1])
            elif a.startswith(f + "=") and f.startswith("--"):
                out.append(a.split("=", 1)[1])
            elif not f.startswith("--") and a.startswith(f) and len(a) > len(f) and f != "-O":
                out.append(a[len(f):])
    unpacking = (name in ("tar", "bsdtar") and args and ("x" in args[0].lstrip("-") or "--extract" in args)) \
        or name == "unzip" or (name == "curl" and any(a in ("-O", "--remote-name", "--remote-name-all") for a in args))
    if unpacking and not out:
        out.append(cwd)
    return out


def _dynamic(args: List[str]) -> bool:
    return any("$" in a or "`" in a for a in args)


def gate_bash(payload: dict) -> Decision:
    command = (payload.get("tool_input") or {}).get("command") or ""
    cwd = payload.get("cwd") or os.getcwd()
    project = project_of(Path(true_case(os.path.realpath(cwd))))
    if project is None or not command.strip():
        if command and _names_secrets(command) and project is None and _session_project(payload) is not None:
            return Decision(t("gate.secrets"))
        return Decision()
    values = project_settings(project)
    data_module = values.get("data_module", "off")
    deny_write = lambda what: Decision(t("gate.bash_write", file=what))   # noqa: E731
    deny_plugin = lambda what: Decision(t("gate.plugin_code", file=what))   # noqa: E731
    deny_chapter = lambda what: Decision(t("gate.bash_chapter", file=what))   # noqa: E731
    if _names_secrets(command):
        return Decision(t("gate.secrets"))
    segments = [s.strip() for s in _SPLIT.split(command) if s.strip()]
    if _REDEFINES_PAPER.search(command) or (_SETS_PATH.search(command)
                                            and any(_command(_words(x))[0] == "paper" for x in segments)):
        return Decision(t("gate.bash_redefines"))        # a function, alias or PATH would make "paper" anything

    scripted = "<<" in command and not _segment_is_paper(segments[0], cwd)
    script_texts: List[str] = []        # the contents of script files the command runs (python3 fix.py)
    # Every folder a `cd` in the command may lead to: a relative path is checked against each of them (earlier: `cd
    # sources && rm x.md` was checked against the project folder only)
    cwds = [cwd]
    for segment in segments:
        for target in _REDIRECT.findall(segment):
            if any(_is_plugin_token(target, c) for c in cwds):
                return deny_plugin(target)
            if any(_token_kind(target, project, c, data_module) for c in cwds):
                return deny_write(target)
            if any(_in_chapters(target, project, c) for c in cwds):
                return deny_chapter(target)
        words = _words(_REDIRECT.sub(" ", segment))
        name, args = _command(words)
        if name in ("cd", "pushd"):
            dest = next((a for a in args if not a.startswith("-")), "~")
            if _dynamic([dest]):
                cwds.append(str(project.root))                         # unknown: assume the project folder
            else:
                path = Path(os.path.expanduser(dest.strip("'\"")))
                cwds += [os.path.realpath(path if path.is_absolute() else Path(c) / path) for c in cwds]
            cwds = list(dict.fromkeys(cwds))
            continue
        first = next((w for w in words if os.path.basename(w.lstrip("({`$")) == name), name)
        if not name or any(_is_paper(name, args, c, first) for c in cwds):
            continue
        if name in SHELLS and "-c" in args and args.index("-c") + 1 < len(args):
            inner = gate_bash({**payload, "tool_input": {"command": args[args.index("-c") + 1]}, "cwd": cwds[-1]})
            if inner.deny:
                return inner
        if name == "eval":
            inner = gate_bash({**payload, "tool_input": {"command": " ".join(args)}, "cwd": cwds[-1]})
            if inner.deny:
                return inner
        if name in SCRIPTS:
            scripted = True
            if name != "awk":                                  # awk's first word is its program, not a file
                script_texts += _script_files(args, cwds[-1])
        if name != "ls" and any(_is_env_file(a) for a in args):
            return Decision(t("gate.read_env"))
        if _search_reaches_env(name, args, cwds[-1]):
            return Decision(t("gate.read_env"))
        left_out = _find_excluded(args) if name == "find" else set()

        def kind_of(arg: str) -> Optional[str]:
            for c in cwds:
                k = _token_kind(arg, project, c, data_module)
                if k:
                    return k
            return None

        kinds = [(a, None if i in left_out else kind_of(a)) for i, a in enumerate(args)]
        if name != "ls" and any(k == protect.QUARANTINED for _, k in kinds):
            return Decision(t("gate.bash_quarantine"))
        if name != "ls" and any(k == PRIVATE for _, k in kinds):
            return Decision(t("gate.bash_raw_data"))
        if name in SEARCHERS and any(_searches_quarantine(name, args, project, c) for c in cwds):
            return Decision(t("gate.bash_search_wide"))
        options = [a for a in args if a.startswith("-")]
        plain = [(a, k) for a, k in kinds if not a.startswith("-")]
        writes: List[Tuple[str, Optional[str]]] = []
        writer = True
        if name in WRITE_ALL_ARGS:
            writes = plain
        elif name in WRITE_LAST_ARG:
            writes = plain[-1:]
            if "-t" in args and args.index("-t") + 1 < len(args):
                target = args[args.index("-t") + 1]
                writes = [(target, kind_of(target))]
        elif name in ("sed", "perl") and any(o == "--in-place" or o.startswith("--in-place=")
                                              or (not o.startswith("--") and "i" in o[1:].split(".")[0])
                                              for o in options):
            # -i, -i.bak, -pi, -Ei: in place (earlier: `perl -pi -e …` passed as a read)
            writes = plain
        elif name == "git" and args and any(a in GIT_WRITE for a in args[:2]):
            writes = plain
        elif name in OPTION_TARGETS:
            writes = [(a, kind_of(a)) for a in _option_targets(name, args, cwds[-1])]
            for a, _ in list(writes):
                for c in cwds:
                    rel = _rel_of(a, project, c)
                    if rel is not None and rel != "." and _covers_protected(rel) and not inside(rel, "_work"):
                        return deny_write(a)
                    if rel == "." and name in ("tar", "bsdtar", "unzip"):
                        return deny_write(a)               # unpacking into the project folder can overwrite anything
        elif name == "find" and any(a in FIND_ACTIONS for a in args):
            # find … -delete / -exec rm {}: every start folder is a target
            for start in _find_starts(args):
                for c in cwds:
                    rel = _rel_of(start, project, c)
                    if rel is not None and _covers_protected(rel):
                        return deny_write(start)
            writer = False
        else:
            writer = False
        for arg, kind in writes:
            if _is_plugin_token(arg, cwds[-1]):
                return deny_plugin(arg)
            if kind:
                return deny_write(arg)
            if any(_in_chapters(arg, project, c) for c in cwds):
                return deny_chapter(arg)
        if writer and (_dynamic(args) or "xargs" in _prefix_words(words)) and _PROTECTED_WORDS.search(command):
            # the targets are computed when the command runs: refuse if it names any protected place at all
            return Decision(t("gate.bash_script"))
        if name == "git" and any(a in GIT_WRITE for a in args):
            # a writing git command in a repository that holds plugin code (e.g. git -C <repo> checkout)
            where = args[args.index("-C") + 1] if "-C" in args and args.index("-C") + 1 < len(args) else cwds[-1]
            if _holds_plugin_code(where, cwds[-1]):
                return deny_plugin(where)
    if scripted:
        low = "\n".join([command] + script_texts).lower()
        # The fallback call `sh "<plugin>/scripts/run.sh" cli …` names the plugin folder without touching its code
        # (earlier: every such command that also ran python or awk was blocked as a change to it).
        named = _RUN_SH_CLI.sub(" ", command)
        if (any(root in named for root in protect.plugin_code_roots()) or "paper_lib/" in named) \
                and any(h in low for h in WRITE_HINTS):
            return deny_plugin("paper_lib")
        all_paper = all(_segment_is_paper(s, cwd) for s in segments)
        mentions_inbox = "02_literature/inbox" in low or re.search(r"(^|[\s'\"/])inbox/", low)
        if mentions_inbox and not all_paper:
            return Decision(t("gate.bash_quarantine"))
        if "raw_data" in low and not all_paper:
            return Decision(t("gate.bash_raw_data"))
        if any(n.lower() in low for n in _PROTECTED_TEXT) and any(h in low for h in WRITE_HINTS) and not all_paper:
            return Decision(t("gate.bash_script"))
        # Claude changes a chapter only with Edit or Write: only they keep the old version in _versions/, check the
        # citations and keep the record (earlier: nine chapters revised by a python script from the
        # scratchpad after /paper:check, past every one of these)
        if CHAPTERS.lower() + "/" in low and any(h in low for h in WRITE_HINTS) and not all_paper:
            return deny_chapter(CHAPTERS + "/")
    if "--via" in command and any(_segment_is_paper(x, cwd) and any(w.startswith("--via") for w in _words(x))
                                  for x in segments):
        return Decision(t("gate.via_panel"))          # only the panel says "the user changed it in the panel"
    return Decision()


# ---------------------------------------------------------------- MCP

def _run_file(project: Project) -> Path:
    return project.root / RUN_FILE


def current_run(project: Project) -> int:
    """A search run = everything after the last user input."""
    path = project.user_inputs
    if not path.is_file():
        return 0
    for line in reversed(read_text(path).splitlines()):
        try:
            return int(json.loads(line)["n"])
        except (ValueError, KeyError, TypeError):
            continue
    return 0


BLOCK_HOURS = 24          # a service that showed a bot check stays blocked this long, whatever the user writes


def _still_blocked(data: dict) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Blocks of the last run that are younger than BLOCK_HOURS (earlier: a "go on" of the user lifted the
    block at once, and the next Google Scholar search ran into the bot check again)."""
    import datetime as _dt
    blocked, since = {}, {}
    limit = (_dt.datetime.now() - _dt.timedelta(hours=BLOCK_HOURS)).isoformat(timespec="seconds")
    for name, error in (data.get("blocked") or {}).items():
        when = (data.get("blocked_at") or {}).get(name, "")
        if when and when >= limit:
            blocked[name], since[name] = error, when
    return blocked, since


def load_run(project: Project) -> dict:
    run = current_run(project)
    try:
        data = load_json(_run_file(project))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    if data.get("run") != run:
        blocked, since = _still_blocked(data)
        data = {"run": run, "counts": {}, "blocked": blocked, "blocked_at": since}
    data.setdefault("blocked_at", {})
    return data


def save_run(project: Project, data: dict) -> None:
    data["time"] = now_iso()
    save_json(_run_file(project), data)


def _profile_among(tool: str, names) -> Optional[Tuple[dict, str]]:
    """The first of these profiles whose tool prefix matches -> (profile, short name)."""
    for name in names:
        try:
            prof = profiles.load(name)
        except PaperError:
            continue
        prefix = prof.get("tool_prefix", "")
        if prefix and tool.startswith(prefix):
            return prof, tool[len(prefix):]
    return None


def profile_of_tool(tool: str) -> Optional[Tuple[dict, str]]:
    """Profile (any, active or not) whose tool prefix matches -> (profile, short name)."""
    return _profile_among(tool, sorted(profiles.available()))


def _active_profile_of_tool(tool: str, active: List[str]) -> Optional[Tuple[dict, str]]:
    return _profile_among(tool, active)


def gate_mcp(payload: dict) -> Decision:
    tool = payload.get("tool_name", "")
    if not tool.startswith("mcp__"):
        return Decision()
    project = project_of(Path(os.path.realpath(payload.get("cwd") or os.getcwd())))
    if project is None:
        return Decision()
    values = project_settings(project)
    active = cfg.get_list(values, "search_profiles")
    found = _active_profile_of_tool(tool, active)
    if found is None:
        other = profile_of_tool(tool)
        if other is None:
            return Decision()                     # a server that has nothing to do with the search
        return Decision(t("gate.mcp_inactive", profile=other[0]["name"], active=", ".join(active)))
    prof, short = found
    if short in prof.get("blocked", []):
        return Decision(t("gate.mcp_blocked", tool=short))
    spec = prof.get("tools", {}).get(short)
    if spec is None:
        return Decision(t("gate.mcp_unknown", tool=short, profile=prof["name"]))
    if spec.get("role") != "search":
        return Decision()
    refusal = count_search(project, prof["name"], values)
    return Decision(refusal) if refusal else Decision()


def count_search(project: Project, name: str, values: dict) -> str:
    """Counts one search of profile `name` in the current run. Returns the refusal text, or "" if allowed.

    Used by the MCP gate and by searches the plugin runs itself (paper openalex search)."""
    run = load_run(project)
    if name in run["blocked"]:
        return t("gate.mcp_service_blocked", profile=name, error=run["blocked"][name])
    limit = int(values.get("max_queries_per_run") or cfg.DEFAULTS["max_queries_per_run"])
    used = run["counts"].get(name, 0)
    if used >= limit:
        return t("gate.mcp_limit", profile=name, n=limit)
    run["counts"][name] = used + 1
    save_run(project, run)
    return ""


def is_block_error(prof: dict, error: str) -> bool:
    low = error.lower()
    return any(b in error for b in prof.get("block_errors", [])) or any(p in low for p in BLOCK_PATTERNS)


# ---------------------------------------------------------------- web tools

def gate_web(payload: dict) -> Decision:
    """WebSearch and WebFetch are not used in a project: searches go through the search profiles (counted, raw answers
    kept, Google Scholar only if switched on), and a web page is no checked source."""
    if _session_project(payload) is None:
        return Decision()
    project_settings(_session_project(payload))
    return Decision(t("gate.web", tool=payload.get("tool_name", "")))


# ---------------------------------------------------------------- AskUserQuestion

def gate_ask(payload: dict) -> Decision:
    """Answers come from the user's dialog only, never prefilled by Claude."""
    project = project_of(Path(os.path.realpath(payload.get("cwd") or os.getcwd())))
    if project is None:
        return Decision()
    project_settings(project)
    if (payload.get("tool_input") or {}).get("answers"):
        return Decision(t("gate.ask_prefilled"))
    return Decision()
