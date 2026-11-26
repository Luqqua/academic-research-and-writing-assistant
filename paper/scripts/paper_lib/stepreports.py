"""The reports of steps 1, 3, 4 and 5 in reports/ (step 2: litlist.py): what the step produced, readable on its own.

Every step ends with a result the user can keep and use without going on (earlier: "each step like a
closed module"). The reports are written by a script from the project files with every STATUS.md update, so they
always show the current files; no LLM writes into them. A report is only written once its step has something to show.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from . import cite, claims, csvio, outline, settings as cfg, state as st, status
from .common import PaperError, Project, now_iso, read_text, write_text_atomic
from .i18n import t

FILES = {"1": "reports/1_topic.md", "3": "reports/3_outline.md", "4": "reports/4_chapters.md",
         "5": "reports/5_check.md", "2": "reports/2_literature.md", "2b": "reports/2b_data.md"}
NEXT = {"1": "/paper:literature", "2": "/paper:outline", "3": "/paper:write", "4": "/paper:check", "5": "/paper:export",
        "2b": "/paper:outline"}
_ID_TAG = re.compile(r"\s*\{#[^}]*\}")


def _chapter_label(c: outline.Chapter) -> str:
    return (c.number + " " if c.number else "") + c.title


def _short(row: Dict[str, str]) -> str:
    """Author (year): title – enough to recognise a source in a list."""
    first = (row.get("authors") or "").split(";")[0].strip()
    if " and " in first and "," in first:                 # "Müller, A. and Schmidt, B." – not an organisation
        first = first.split(" and ")[0].strip()            # (e.g. "Rights (2017)")
    return f"{first or '?'} ({row.get('year') or '?'}): {row.get('title', '')}"


def _body(path, levels: int = 1) -> List[str]:
    """A project file without its top heading, headings one level lower (so it fits under the report's headings)."""
    if not path.is_file():
        return []
    lines = read_text(path).strip().splitlines()
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
    while lines and not lines[0].strip():
        lines = lines[1:]
    return [("#" * levels + line) if line.startswith("#") else line for line in lines]


def _head(project: Project, step: str, ev: st.Evaluation) -> List[str]:
    name = st.load(project).get("name") or project.root.name
    return [t(f"steprep.title{step}", name=name), "", t("steprep.generated"), "",
            t("steprep.state", state=_state(project, step, ev)), ""]


def _state(project: Project, step: str, ev: st.Evaluation) -> str:
    """The step's status in plain words; for steps 1-3 with the approval (when, which input)."""
    value = ev.steps[step]
    if step in ("1", "2", "3") and value == "done":
        entry = st.load(project).get("steps", {}).get(step, {})
        when = str(entry.get("changed") or "")[:16].replace("T", " ")
        ref = t("steprep.by_input", n=entry["input"]) if entry.get("input") else ""
        return t("steprep.done_on", time=when, ref=ref).rstrip()
    return status.label(value)


def _foot(step: str, ev: st.Evaluation) -> List[str]:
    if ev.steps[step] == "done":
        return ["", t("steprep.foot_done", step=step, cmd=NEXT[step]), "", t("steprep.updated", time=now_iso()), ""]
    return ["", t("steprep.foot_open", step=step), "", t("steprep.updated", time=now_iso()), ""]


def _join(lines: List[str], step: str, ev: st.Evaluation) -> str:
    while lines and not lines[-1].strip():
        lines = lines[:-1]
    return "\n".join(lines + _foot(step, ev))


def _value(values: Dict[str, str], key: str) -> str:
    v = values.get(key, "")
    label = t(f"choice.{key}.{v}") if v and key in ("work_type", "approach", "guiding_question") else v
    return label or t("steprep.open")


# ---------------------------------------------------------------- step 1

def topic(project: Project, ev: st.Evaluation) -> Optional[str]:
    if not project.topic_md.is_file():
        return None
    values = cfg.load_settings(project.project_md)
    lines = _head(project, "1", ev) + [t("steprep.frame"), ""]
    for key in ("work_type", "approach", "target_words", "thesis_language", "citation_style"):
        lines.append(f"- {cfg.label(key)}: {_value(values, key)}")
    lines += ["", t("steprep.topic_heading"), ""] + _body(project.topic_md)
    draft = [h for h in _body(project.outline_draft, 0) if h.startswith("#")]
    if draft:
        top = min(len(h) - len(h.lstrip("#")) for h in draft)
        lines += ["", t("steprep.draft_heading"), ""]
        lines += [f"{'  ' * (len(h) - len(h.lstrip('#')) - top)}- {_ID_TAG.sub('', h.lstrip('#')).strip()}"
                  for h in draft]
    return _join(lines, "1", ev)


# ---------------------------------------------------------------- step 3

def _assignment(project: Project) -> Dict[str, List[str]]:
    out: Dict[str, List[str]] = {}
    for row in csvio.read_rows(project.assignment_csv):
        if row.get("chapter_id") and row.get("key") and row["key"] not in out.setdefault(row["chapter_id"], []):
            out[row["chapter_id"]].append(row["key"])
    return out


def _sources(project: Project) -> Dict[str, Dict[str, str]]:
    return {r["key"]: r for r in csvio.read_rows(project.sources_csv) if r.get("key")}


def _chapters(project: Project) -> List[outline.Chapter]:
    try:
        return outline.load(project.outline_md)
    except PaperError:
        return []


def outline_report(project: Project, ev: st.Evaluation) -> Optional[str]:
    chapters = _chapters(project)
    if not chapters:
        return None
    assigned, known = _assignment(project), _sources(project)
    gaps = [c for c in chapters if c.type == "content" and not assigned.get(c.id)]
    used = {k for keys in assigned.values() for k in keys}
    lines = _head(project, "3", ev)
    lines += [t("steprep.outline_summary", chapters=len(chapters), sources=len(known), used=len(used & set(known)),
                gaps=len(gaps)), ""]
    question = _body(project.research_question_md)
    if question:
        lines += [t("steprep.question_heading"), ""] + question + [""]
    lines += [t("steprep.chapters_heading"), ""]
    from . import venue
    weak, weak_chapters = venue.weak_sources(project), venue.chapters_on_weak_sources(project)
    for c in chapters:
        lines += [f"### {_chapter_label(c)}", "",
                  t("steprep.chapter_type", type=t(f"steprep.type_{c.type}"), id=c.id), ""]
        keys = assigned.get(c.id, [])
        if c.id in weak_chapters:
            lines += [t("steprep.weak_chapter"), ""]
        if keys:
            lines += [(f"- {_short(known[k])} `{k}`" + (f" – ⚠ {weak[k]}" if k in weak else "")) if k in known
                      else f"- `{k}` {t('steprep.unknown_key')}" for k in keys]
        else:
            lines.append(t("steprep.gap") if c.type == "content" else t("steprep.no_sources_needed"))
        lines.append("")
    unused = [k for k in known if k not in used]
    lines += [t("steprep.unused_heading"), ""]
    lines += [f"- {_short(known[k])} `{k}`" for k in unused] or [t("steprep.unused_none")]
    if ev.data_step is not None:                   # each analysis judged like a source
        from . import data
        rows = data.overview(project)
        lines += ["", t("steprep.analyses_step3_heading"), ""]
        lines += [_analysis_line(r) for r in rows] or [t("steprep.analyses_none")]
    return _join(lines, "3", ev)


def _analysis_where(r: dict) -> str:
    """Where step 3 put an analysis: its chapters (judged by results or by plan), dropped with the reason, or not
    judged yet."""
    if r["state"] == "dropped":
        return t("steprep.analysis_dropped", reason=r["dropped"])
    if r["chapters"]:
        on = r["judged"] if r["judged"] in ("plan", "results") else "results"
        return t("steprep.analysis_chapters", chapters=", ".join(r["chapters"]), on=t(f"data.judged.{on}"))
    return t("steprep.analysis_not_judged")


def _analysis_line(r: dict) -> str:
    return f"- **{r['title']}** (`{r['a_id']}`): {_analysis_where(r)}"


# ---------------------------------------------------------------- step 4

def _chapter_texts(project: Project, values: Dict[str, str]) -> Dict[str, str]:
    return {cid: read_text(p) for cid, p in claims.chapter_files(project, values).items()}


def chapters_report(project: Project, ev: st.Evaluation) -> Optional[str]:
    chapters, values = _chapters(project), cfg.load_settings(project.project_md)
    texts = _chapter_texts(project, values)
    if not chapters or not any(texts.get(c.id, "").strip() for c in chapters):
        return None
    from .panel import _stage
    assigned, known = _assignment(project), _sources(project)
    fmt = values["chapter_format"]
    words = {c.id: status.word_count(st.chapter_file(project, c.id, values)) for c in chapters}
    approved = sum(1 for c in chapters if ev.chapters[c.id]["s4"] == "done")
    lines = _head(project, "4", ev)
    target = values.get("target_words")
    summary = t("steprep.writing_summary", done=approved, total=len(chapters), words=sum(words.values()),
                target=target) if target else \
        t("steprep.writing_summary_no_target", done=approved, total=len(chapters), words=sum(words.values()))
    lines += [summary, "",
              t("steprep.writing_table_head"), "|---|---|---:|---:|---:|"]
    details: List[str] = []
    for c in chapters:
        text = texts.get(c.id, "")
        parsed = cite.parse(text, fmt)
        cited = parsed.keys()
        own = sum(1 for m in parsed.markers if m.kind == "own")
        missing = sum(1 for m in parsed.markers if m.kind == "missing_source")
        stage = _stage(ev.chapters[c.id]["s4"], ev.chapters[c.id]["s5"])
        stage = "writing" if stage == "write" and text.strip() else stage      # a draft exists, not approved yet
        lines.append(f"| {_chapter_label(c)} | {t(f'panel.stage_{stage}')} | {words[c.id]} | {len(cited)} | {own} |")
        if not text.strip():
            continue
        details += [f"### {_chapter_label(c)}", ""]
        details.append(t("steprep.cited", n=len(cited)))
        details += [f"  - {_short(known[k])} `{k}`" if k in known else f"  - `{k}` {t('steprep.unknown_key')}"
                    for k in cited]
        not_cited = [k for k in assigned.get(c.id, []) if k not in cited]
        if not_cited:
            details.append(t("steprep.not_cited", keys=", ".join(f"`{k}`" for k in not_cited)))
        extra = [k for k in cited if k not in assigned.get(c.id, [])]
        if extra and c.type == "content":
            details.append(t("steprep.not_assigned", keys=", ".join(f"`{k}`" for k in extra)))
        if missing:
            details.append(t("steprep.missing", n=missing))
        details.append("")
    lines += ["", t("steprep.own_note"), "", t("steprep.sources_heading"), ""] + details
    return _join(lines, "4", ev)


# ---------------------------------------------------------------- step 5

CHECK_COLUMNS = ("verified", "own", "waiting", "unsupported", "unchecked")


def check_report(project: Project, ev: st.Evaluation) -> Optional[str]:
    chapters = _chapters(project)
    rows = csvio.read_rows(project.claims_csv)
    if not chapters or (not rows and not any(ev.chapters[c.id]["s5"] == "done" for c in chapters)):
        return None
    from .checking import USER_DECIDES
    from .panel import _stage
    values = cfg.load_settings(project.project_md)
    texts = _chapter_texts(project, values)
    total: Dict[str, int] = {k: 0 for k in CHECK_COLUMNS}
    table = []
    for c in chapters:
        n: Dict[str, int] = {k: 0 for k in CHECK_COLUMNS}
        for r in rows:
            if r.get("chapter_id") == c.id:
                s = r.get("status") or "unchecked"
                n["waiting" if s in USER_DECIDES else s if s in n else "unchecked"] += 1
        loose = len(claims.unbacked(texts[c.id], values["chapter_format"])) if c.id in texts else 0
        stage = t(f"panel.stage_{_stage(ev.chapters[c.id]['s4'], ev.chapters[c.id]['s5'])}")
        table.append(f"| {_chapter_label(c)} | {stage} | " + " | ".join(str(n[k]) for k in CHECK_COLUMNS)
                     + f" | {loose} |")
        for k in CHECK_COLUMNS:
            total[k] += n[k]
    checked = sum(1 for c in chapters if ev.chapters[c.id]["s5"] == "done")
    lines = _head(project, "5", ev)
    lines += [t("steprep.check_summary", done=checked, total=len(chapters), verified=total["verified"],
                own=total["own"], open=total["waiting"] + total["unsupported"] + total["unchecked"]), "",
              t("steprep.check_table_head"), "|---|---|---:|---:|---:|---:|---:|---:|"] + table
    lines += ["", t("steprep.check_columns"), "", t("steprep.check_details")]
    return _join(lines, "5", ev)


# ---------------------------------------------------------------- all

# ---------------------------------------------------------------- step 2b: data (own analyses on)

def data_report(project: Project, ev: st.Evaluation) -> Optional[str]:
    """Where every data file comes from (source, download date, selection, files with SHA-256, persons or not) and
    where each analysis stands: the provenance in full."""
    from . import data, datasources
    if ev.data_step is None:
        return None
    recs = datasources.all_sources(project)
    rows = data.overview(project)
    if not recs and not rows:
        return None
    name = st.load(project).get("name") or project.root.name
    lines = [t("steprep.title2b", name=name), "", t("steprep.generated"), "",
             t("steprep.state", state=status.label(ev.data_step)), "", t("steprep.data_sources_heading"), ""]
    for key, rec in sorted(recs.items()):
        lines += [f"### {rec.get('title', key)} (`{key}`)", ""]
        lines += [f"- {t(f'steprep.ds_{field}')}: {rec[field]}" for field in
                  ("author", "url", "retrieved", "filters", "version", "license") if rec.get(field)]
        personal = rec.get("personal") or "yes"
        lines.append(f"- {t('steprep.ds_personal')}: {t(f'data.personal.{personal}')}")
        lines.append(f"- {t('steprep.ds_files')}:")
        lines += [f"  - `{f}` SHA-256 `{sha}`" for f, sha in sorted(rec.get("files", {}).items())]
        lines.append("")
    unrecorded = sorted(set(data.data_files(project)) - set(datasources.source_of_file(project)))
    if unrecorded:
        lines += [t("steprep.ds_unrecorded", files=", ".join(f"`{f}`" for f in unrecorded)), ""]
    if not recs:
        lines += [t("steprep.ds_none"), ""]
    lines += [t("steprep.analyses_heading"), ""]
    for r in rows:
        keys = datasources.analysis_keys(project, r["a_id"])
        state = r["state"]
        lines.append(f"- **{r['title']}** (`{r['a_id']}`): {t(f'data.state.{state}')}"
                     + (f"; {t('steprep.analysis_data', keys=', '.join(keys))}" if keys else "")
                     + (f"; {_analysis_where(r)}" if r["chapters"] or r["dropped"] else ""))
    if not rows:
        lines.append(t("steprep.analyses_none"))
    foot = t("steprep.foot_done", step="2b", cmd=NEXT["2b"]) if ev.data_step == "done" else \
        t("steprep.foot_open", step="2b")
    return "\n".join(lines + ["", foot, "", t("steprep.updated", time=now_iso()), ""])


BUILDERS = (("1", topic), ("2b", data_report), ("3", outline_report), ("4", chapters_report), ("5", check_report))


def write_all(project: Project, ev: st.Evaluation) -> List[str]:
    """Writes every report whose step has something to show; returns their paths. Never stops the status update."""
    written = []
    for step, build in BUILDERS:
        try:
            text = build(project, ev)
        except (PaperError, OSError, ValueError, KeyError):
            continue                                   # a broken file shows up in STATUS.md; the report waits for it
        if text is None:
            continue
        target = project.root / FILES[step]
        if not target.is_file() or _without_time(read_text(target)) != _without_time(text):
            write_text_atomic(target, text)
        written.append(FILES[step])
    return written


def _without_time(text: str) -> str:
    """Compared without the 'updated' line: a report is only rewritten when its content changed."""
    return "\n".join(line for line in text.splitlines() if not line.startswith(t("steprep.updated", time="")))


def step_complete_note(step: str) -> str:
    """The line after a step is approved: done, where the result is, stop here or go on."""
    return t("steprep.complete_note", step=step, name=st.step_name(step), file=FILES[step], cmd=NEXT[step])
