"""Data for the panel beside the chat ('paper panel'): one call, everything the panel draws, already labelled.

The panel (hooks/panel.tsx) only draws what this returns and computes nothing itself: labels come in the language
of the project, the "now" card says what to do next in one sentence with one main action, colours are named by
meaning (done, attention, your turn, problem) and always come with a text. Buttons only put a text into the prompt
box (a command "/paper:…" or a fixed sentence); the other actions are a setting ('paper set --via panel'),
opening a project file ('paper open'), exporting a step's report as a copy into 06_export/reports/ ('paper report
export') and going to another page of the panel.
Outside a project the answer is {"project": null, "labels": ...} and the panel shows a welcome only on /paper-panel.

The answer stays small: no chapter texts (the user reads a chapter in its file, which the page links; earlier: the texts
flooded chat and panel), at most MAX_CLAIMS statements and MAX_SELECTION candidates; what was
cut is said.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from . import csvio, data, settings as cfg, state as st, status
from .common import Project, find_project, load_json, read_text
from . import i18n
from .i18n import t

MAX_CLAIMS = 150
MAX_SELECTION = 60
REPORT_CHARS = 8000


def LANGUAGES() -> List[str]:
    """The languages of the switch EN | DE: English first, then the others."""
    return sorted(i18n.supported(), key=lambda code: (code != "en", code))

# Meaning of a colour: the panel maps it to the surface's theme (success, warning, suggestion, error).
DONE, ATTENTION, YOUR_TURN, PROBLEM, NEUTRAL = "done", "attention", "your_turn", "problem", "neutral"
TONE = {"done": DONE, "approved": DONE, "verified": DONE, "own": DONE,
        "outdated": ATTENTION, "manual_check": ATTENTION, "unclear": ATTENTION, "running": NEUTRAL,
        "waiting_for_user": YOUR_TURN, "passage_found": YOUR_TURN, "run": YOUR_TURN, "plan_approved": NEUTRAL,
        "planned": NEUTRAL, "unsupported": PROBLEM, "error": PROBLEM, "unchecked": NEUTRAL,
        "open": NEUTRAL, "locked": NEUTRAL}

# Settings in plain words, grouped; the rest sits under "advanced", folded.
GROUPS = (
    ("paper", ("title", "work_type", "approach", "guiding_question", "target_words")),
    ("citation", ("citation_style",)),
    ("language", ("ui_language", "thesis_language")),
    ("search", ("search_profiles", "year_from", "year_to", "languages", "source_types", "allowed_versions",
                "source_review")),
    ("data", ("data_module",)),
    ("advanced", ("chapter_format", "writing_mode", "reapproval_threshold_percent", "without_fulltext",
                  "min_readability", "min_relevance", "max_queries_per_run", "results_per_query")),
)

LABELS = (
    "quote_open", "quote_close",                     # quotation marks of the language around evidence passages
    "tab_overview", "tab_sources", "tab_chapters", "tab_check", "tab_data", "tab_settings", "tab_report", "refresh", "back",
    "open_heading", "suggest_command", "suggest_message", "put_command", "put_message", "nothing_runs",
    "words_line", "words_line_plain", "sources_line", "verified_line", "open_badge", "pick_answer",
    "chapters", "hints", "none", "words", "selection_title", "selection_empty", "selection_note", "take", "reject",
    "taken_title", "taken_empty", "self_fetch_title", "self_fetch_note", "review_title", "review_note", "open_pdf",
    "key_source", "relevance", "chapter_pick", "chapter_empty", "text_cut", "open_file",
    "check_empty", "check_chapter", "evidence", "page", "check_summary", "verified", "open", "own",
    "data_empty", "data_off", "results", "tables", "figures", "report", "settings_note", "settings_saved",
    "advanced", "show_advanced", "hide_advanced", "fill_note", "fill_failed", "fill_take", "fill_reject", "no_project",
    "welcome_title", "welcome_text", "welcome_init", "welcome_setup", "claims_cut", "selection_cut", "opened",
    "check_alt", "setup_missing", "language", "recommended", "check_what", "chapter_flow", "ready_badge",
    "open_chapter", "open_check", "literature_note", "literature_open", "why", "why_not", "how", "state",
    "fetch_intro", "report_read", "word_missing", "exported_open", "modules_note", "own_title", "own_note",
    "own_empty", "own_fill_intro", "folder", "start_note", "model",
)

# The model recommended for each step, as Claude Code's model picker names it: Opus where the step drafts and weighs
# (question, outline, chapters), Sonnet where scripts and subagents do most of the work (search, check).
STEP_MODEL = {"1": "Opus", "2": "Sonnet", "2b": "Opus", "3": "Opus", "4": "Opus", "5": "Sonnet"}


def labels() -> Dict[str, str]:
    return {name: t(f"panel.{name}", items="{items}", n="{n}", chapter="{chapter}", total="{total}")
            for name in LABELS}   # placeholders the panel fills in itself stay as they are


def build(start=None) -> dict:
    root = find_project(start)
    if root is None:
        return {"project": None, "labels": labels(), "language": i18n.language(), "languages": LANGUAGES()}
    project = Project(root)
    ev = st.check(project)
    values = cfg.load_settings(project.project_md)
    cnt = status.counters(project)
    chapters = _chapters(project, ev, values)
    data_page = _data(project, values)
    current = next((s for s in st.STEPS if ev.steps[s] not in ("done", "locked")), None)
    if current == "3" and ev.steps["3"] == "open" and ev.data_step not in (None, "done"):
        current = "2b"                     # the step "Data" before the outline
    return {
        "project": st.load(project).get("name", project.root.name),
        "root": str(project.root),
        "labels": labels(),
        "language": i18n.language(),
        "languages": LANGUAGES(),
        "steps": [_step(project, ev, s, current, cnt, values) for s in _step_ids(ev)],
        "word_ready": _word_ready(),
        "now": now(project, ev, cnt, chapters),
        "counters": _counters(project, cnt, chapters, values),
        "hints": status.collect_hints(project, ev, values),
        "chapters": chapters,
        "selection": _selection(project),
        "taken": _taken(project),
        "self_fetch": _self_fetch(project),
        "own_sources": _own_sources(project),
        "review": _review(project),
        "check": _claims(project, ev),
        "check_summary": _check_summary(project, ev),
        "data": data_page,
        "settings": _settings(values),
        "paths": {"status": "STATUS.md", "check_report": "05_check/check_report.md",
                  "selection": "02_literature/selection.md", "literature": "reports/2_literature.md",
                  "own_sources": "own_sources", "export": "06_export", "chapters": "04_chapters"},
        "setup_missing": not status.setup_done(),
    }


def _step_ids(ev: st.Evaluation) -> List[str]:
    """The steps of the panel: with own analyses on, the step "Data" (2b) between literature and outline."""
    ids = list(st.STEPS)
    if ev.data_step is not None:
        ids.insert(ids.index("3"), data.STEP)
    return ids


def _step(project: Project, ev: st.Evaluation, s: str, current: Optional[str], cnt: dict,
          values: Dict[str, str]) -> dict:
    value = ev.data_step if s == data.STEP else ev.steps[s]
    return {"step": s, "name": st.step_name(s), "status": value, "tone": TONE.get(value, NEUTRAL),
            "current": s == current, "label": t("panel.step_now") if s == current else status.label(value),
            "reason": status._step_detail(s, ev, cnt, values, project) if value == "locked" else "",
            "what": t(f"step_what.{s}"), "start": t(f"step_start.{s}"), "model": STEP_MODEL.get(s, ""),
            **_module(project, s)}


# ---------------------------------------------------------------- each step a module

def _module(project: Project, step: str) -> dict:
    """The result of a step: its report (once there is one) and how to take it away."""
    from .stepreports import FILES
    rel = FILES[step]
    if not (project.root / rel).is_file():
        return {"report": None, "exports": []}
    exports = [{"format": "word", "label": t("panel.export_word")}]
    if step == "2":
        exports.append({"format": "bib", "label": t("panel.export_bib")})
    return {"report": rel, "exports": exports}


def _word_ready() -> bool:
    from .setup import pandoc_installed
    return pandoc_installed()


# ---------------------------------------------------------------- the "now" card

def _card(text: str, fill: str = "", go: Optional[dict] = None, links: Optional[List[dict]] = None,
          tone: str = YOUR_TURN, also: Optional[dict] = None) -> dict:
    """One sentence and at most one text for the prompt box: a command ("/paper:…", kind "command") or a fixed
    sentence (kind "message"). Other ways on: go (to a page of the panel), links (a project folder, named) and also
    (a second, equal suggestion shown beside the first)."""
    return {"text": text, "fill": fill or None,
            "kind": ("command" if fill.startswith("/") else "message") if fill else None,
            "go": go, "links": links or [], "tone": tone, "also": also}


def _go(label: str, tab: str, chapter: str = "") -> dict:
    return {"label": label, "tab": tab, "chapter": chapter or None}


def _export_card(project: Project, ev: st.Evaluation, titles: Dict[str, str]) -> dict:
    """The end of the work: not exported yet, exported (final or draft), or exported but changed since."""
    from . import export as exp
    last = exp.last_export(project)
    if last is None:
        return _card(t("now.export"), "/paper:export", tone=DONE)
    when = _short_time(last.get("time", ""))
    fmt = exp.FORMAT_NAMES.get(last.get("format", ""), last.get("format", ""))
    folder = [{"label": t("now.link_open_folder"), "open": "06_export"}]
    if last.get("draft"):
        return _card(t("now.exported_draft", time=when, fmt=fmt), "/paper:export", links=folder)
    changed = exp.changed_since(project, last)
    if changed:
        values = cfg.load_settings(project.project_md)
        names = [titles[c.id] for c in ev.chapter_list
                 if project.rel(st.chapter_file(project, c.id, values)) in changed]
        what = ", ".join(t("text.quoted", text=n) for n in names) if names else t("now.export_changed_other")
        return _card(t("now.export_outdated", time=when, what=what), "/paper:export", links=folder, tone=ATTENTION)
    return _card(t("now.exported", time=when, fmt=fmt), "/paper:export", links=folder, tone=DONE)


def _short_time(iso: str) -> str:
    m = re.match(r"\d{4}-(\d{2})-(\d{2})T(\d{2}:\d{2})", iso or "")
    return f"{m.group(2)}.{m.group(1)}. {m.group(3)}" if m else iso


def _has_self_fetch(project: Project) -> bool:
    from . import litlist
    try:
        return bool(litlist.parts(project)["b"])
    except (OSError, ValueError, KeyError):
        return False


def now(project: Project, ev: st.Evaluation, cnt: dict, chapters: List[dict]) -> dict:
    s = ev.steps
    for step, cmd in (("1", "/paper:topic"), ("2", "/paper:literature"), ("3", "/paper:outline")):
        if s[step] == "outdated":
            return _card(t("now.step_outdated", step=st.step_name(step)), cmd, tone=ATTENTION)
        if s[step] == "waiting_for_user":
            # the end of the search: the sources to get yourself, with links, are on the Sources page and can be asked for
            top = {"text": t("now.top_sources"), "fill": t("now.fill_top_sources")} \
                if step == "2" and _has_self_fetch(project) else None
            if step == "2" and cnt["candidates_to_select"]:
                return _card(t("now.select_sources", n=cnt["candidates_to_select"]),
                             go=_go(t("now.go_sources"), "sources"), also=top)
            if top:
                return _card(t("now.approve_step2"), t("now.fill_approve_step2"),
                             go=_go(t("now.go_selffetch"), "sources"), also=top)
            return _card(t(f"now.approve_step{step}"), t(f"now.fill_approve_step{step}"))
        if step == "3" and s["3"] == "open" and ev.data_step not in (None, "done"):
            # the step "Data" first; the outline beside it, as in status.next_steps
            return _card(t("now.do_data"), "/paper:data", also={"text": t("now.or_outline"), "fill": "/paper:outline"})
        if s[step] != "done":
            return _card(t(f"now.do_step{step}"), cmd)
    titles = {c["id"]: c["display"] for c in chapters}
    revised = [t("state.revised_after_approval")]
    for c in ev.chapter_list:
        if ev.chapters[c.id]["s4"] == "outdated" and ev.reasons.get(f"{c.id}:4") == revised:
            return _card(t("now.approve_revised", chapter=titles[c.id]),
                         go=_go(t("now.go_chapter"), "chapters", c.id))
        if ev.chapters[c.id]["s4"] == "outdated":
            return _card(t("now.chapter_outdated", chapter=titles[c.id]),
                         go=_go(t("now.go_chapter"), "chapters", c.id), tone=ATTENTION)
    for c in ev.chapter_list:
        if ev.chapters[c.id]["s4"] == "waiting_for_user":
            return _card(t("now.approve_chapter", chapter=titles[c.id]),
                         go=_go(t("now.go_chapter"), "chapters", c.id))
    # An approved chapter can be checked now, whatever its place in the outline (the user may have begun with
    # chapter 2.1); writing the next chapter first is just as good a way on, so both stand side by side (earlier: only
    # "check" was offered, and the user wrote all chapters first).
    # The two ways come from status.next_steps, the same source as STATUS.md and /paper:next.
    found = _found_per_chapter(project)
    _, alt = status.next_steps(ev)
    also = None
    if alt is not None:
        text = t("now.or_write_batch", n=alt["n"]) if alt["kind"] == "batch" \
            else t("now.or_write_chapter", chapter=titles[alt["chapter"]])
        also = {"text": text, "fill": alt["command"]}
    for c in ev.chapter_list:
        if ev.chapters[c.id]["s4"] == "done" and ev.chapters[c.id]["s5"] != "done":
            if found.get(c.id):
                return _card(t("now.confirm_passages", n=found[c.id], chapter=titles[c.id]),
                             go=_go(t("now.go_check"), "check", c.id), also=also)
            return _card(t("now.check_chapter", chapter=titles[c.id]), f"/paper:check {c.id}", also=also)
    to_write = st.next_to_write(ev)
    if to_write is not None:
        # the next chapter in the writing order; beside it, writing the whole batch at once (content chapters, or once
        # they are approved the conclusion and the introduction)
        return _card(t("now.write_chapter", chapter=titles[to_write.id]), f"/paper:write {to_write.id}", also=also)
    return _export_card(project, ev, titles)


def _found_per_chapter(project: Project) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for r in csvio.read_rows(project.claims_csv):
        if r.get("status") == "passage_found":
            out[r.get("chapter_id", "")] = out.get(r.get("chapter_id", ""), 0) + 1
    return out


# ---------------------------------------------------------------- chapters

def _chapters(project: Project, ev: st.Evaluation, values: Dict[str, str]) -> List[dict]:
    out = []
    passages = _found_per_chapter(project)
    to_write = st.next_to_write(ev)
    for c in ev.chapter_list:
        v = ev.chapters[c.id]
        path = st.chapter_file(project, c.id, values)
        tone = TONE.get(v["s5"] if v["s4"] == "done" else v["s4"], NEUTRAL)
        if v["s4"] == "done" and v["s5"] == "done":
            tone = DONE
        display = f"{c.number} {c.title}".strip()
        fill_approve = t("panel.fill_approve", chapter=display)
        if v["s4"] in ("waiting_for_user", "outdated"):
            nxt = {"text": t("panel.next_approve"), "fill": fill_approve}
        elif v["s4"] not in ("done", "locked"):
            nxt = {"text": t("panel.next_write"), "fill": f"/paper:write {c.id}"}
        elif v["s4"] == "done" and v["s5"] not in ("done", "locked"):
            nxt = {"text": t("panel.next_check"), "fill": f"/paper:check {c.id}"}
        else:
            nxt = None
        also = None
        if nxt and v["s4"] == "done" and to_write is not None:
            also = {"text": t("now.or_write_chapter", chapter=f"{to_write.number} {to_write.title}".strip()),
                    "fill": f"/paper:write {to_write.id}"}
        stage = _stage(v["s4"], v["s5"])
        out.append({"id": c.id, "number": c.number, "title": c.title, "display": display, "level": c.level,
                    "stage": t(f"panel.stage_{stage}"), "check_ready": stage in ("check", "confirm", "recheck"),
                    "check_hint": t(f"panel.check_hint_{CHECK_HINT[stage]}"),
                    "write": v["s4"], "write_label": status.label(v["s4"]),
                    "check": v["s5"], "check_label": status.label(v["s5"]), "tone": tone,
                    "words": status.word_count(path), "file": project.rel(path) if path.is_file() else None,
                    "passages_found": passages.get(c.id, 0),
                    "next": nxt, "next_also": also,
                    "fill_accept_all": t("panel.fill_accept_all", chapter=display) if passages.get(c.id) else None})
    return out


# A chapter can be checked as soon as it is approved, without waiting for the others (earlier: the
# check page listed only chapters with recorded statements, so an approved chapter that was never checked was missing).
CHECK_HINT = {"locked": "not_ready", "write": "not_ready", "writing": "not_ready", "approve": "not_ready",
              "revisit": "not_ready", "check": "ready", "confirm": "confirm", "recheck": "recheck", "checked": "checked"}


def _stage(s4: str, s5: str) -> str:
    """Where a chapter stands, as one word for the chapter lists: write, approve, check, done."""
    if s4 == "locked":
        return "locked"
    if s4 == "outdated":
        return "revisit"
    if s4 == "waiting_for_user":
        return "approve"
    if s4 != "done":
        return "writing" if s4 == "running" else "write"
    if s5 == "done":
        return "checked"
    if s5 == "outdated":
        return "recheck"
    return "confirm" if s5 == "waiting_for_user" else "check"


def _counters(project: Project, cnt: dict, chapters: List[dict], values: Dict[str, str]) -> dict:
    claims = cnt["claims"]
    verified = claims.get("verified", 0)                 # own thoughts need no evidence and are not counted as verified
    return {"sources": cnt["sources"], "claims_verified": verified,
            "chapters_to_check": sum(1 for c in chapters if c["check_ready"]),
            "claims_open": sum(claims.values()) - verified - claims.get("own", 0),
            "words": sum(c["words"] for c in chapters), "target_words": values.get("target_words") or ""}


# ---------------------------------------------------------------- sources

def _stars(relevance: str) -> str:
    n = int(relevance) if str(relevance).isdigit() else 0
    return "★" * min(n, 3) + "☆" * (3 - min(n, 3))


def _selection(project: Project) -> List[dict]:
    """The current selection list: the numbers the user names to take sources over ('paper confirm')."""
    rows = [r for r in csvio.read_rows(project.candidates_csv) if r.get("selection_no")]
    rows.sort(key=lambda r: int(r["selection_no"]))
    return [{"no": r["selection_no"], "kid": r["kid"], "title": r.get("title") or r.get("hit_title", ""),
             "authors": r.get("authors", ""), "year": r.get("year", ""), "relevance": r.get("relevance", ""),
             "stars": _stars(r.get("relevance", "")), "reason": r.get("relevance_reason", ""),
             "key_source": r.get("key_source") == "yes",
             "version": t(f"value.version.{r.get('version', '')}"),
             "readability": t(f"value.readability.{r.get('readability', '')}"),
             "note": _selection_note(project, r)} for r in rows[:MAX_SELECTION]]


def _selection_note(project: Project, r: Dict[str, str]) -> str:
    """Under a hit of the selection: the reading sample still to come, and weak signals of its journal."""
    from . import venue
    parts = [t("selection.sample_after") if r.get("complete") != "yes" else "", venue.note(project, r.get("kid", ""))]
    return " · ".join(f"⚠ {p}" if p and i else p for i, p in enumerate(parts) if p)


def _taken(project: Project) -> List[dict]:
    return [{"key": r["key"], "title": r.get("title", ""), "authors": r.get("authors", ""), "year": r.get("year", ""),
             "file": r.get("md_file") or None}
            for r in csvio.read_rows(project.sources_csv) if r.get("key")]


def _own_sources(project: Project) -> dict:
    """The folder own_sources/ by name (the panel cannot open folders reliably), what lies in
    it and how far each file got, and PDFs left in the project folder itself instead."""
    from . import candidates as cand, sources as src
    pairs, pdf_only, cit_only = src.own_pairs(project)
    rows = {r["hit_url"]: r for r in cand.load_rows(project) if r["kid"].startswith("o")}
    files = []
    for pdf, _ in pairs:
        row = rows.get(f"own_sources/{pdf.stem}")
        if row is None or not row.get("complete"):
            state, tone = t("own.new"), NEUTRAL
        elif row["complete"] == "yes":
            state, tone = t("own.taken_over", key=row.get("key") or pdf.stem), DONE
        else:
            state = row.get("reason") or t(f"value.complete.{row['complete']}")
            tone = ATTENTION if row["complete"] == "pending" else PROBLEM
        files.append({"name": pdf.name, "state": state, "tone": tone})
    files += [{"name": f"{s}.pdf", "state": t("panel.own_needs_citation"), "tone": YOUR_TURN} for s in pdf_only]
    files += [{"name": s, "state": t("own.no_pdf"), "tone": ATTENTION} for s in cit_only]
    loose = sorted(p.name for p in project.root.glob("*.pdf") if p.is_file())
    return {"folder": str(project.own_sources), "files": files,
            "loose": t("panel.own_loose", files=", ".join(loose)) if loose else "",
            "fill": t("panel.own_fill")}


def _https(url: str) -> Optional[str]:
    return url if url.startswith("https://") else None


MAX_REVIEW = 8


def _review(project: Project) -> List[dict]:
    """The borderline cases of 02_literature/review.json with question, passages from the PDF and the answers."""
    from . import review
    try:
        _, items = review._items(project)
        cases = [review.show(project, i["no"]) for i in items[:MAX_REVIEW]]
    except (OSError, ValueError, KeyError, StopIteration):
        return []
    return [{"no": c["no"], "kid": c["kid"], "kind": c["kind"], "title": c["title"], "question": c["question"],
             "evidence": [f"{e['text']} ({t('review.page', page=e['page'])})" for e in c["evidence"][:3]],
             "citation": c["citation"], "why": c["why"], "importance": c["importance"],
             "options": [{"label": o["label"], "fill": o["fill"], "then": o["then"],
                          "recommended": o["value"] == c["recommended"]} for o in c["options"]],
             "pdf": c["pdf"], "link": _https(c.get("link") or "")} for c in cases]


def _self_fetch(project: Project) -> List[dict]:
    """Part B of the literature list: worth getting yourself, by importance, with why, why not automatic, how to get
    it and, for a download in the browser, the command for it (litlist)."""
    from . import litlist
    try:
        entries = litlist.panel_entries(project)
    except (OSError, ValueError, KeyError):
        return []
    return [{"kid": e["kid"], "title": e["title"], "year": e["year"], "authors": e["authors"], "stars": e["stars"],
             "tags": e["tags"], "why": e["why"], "why_not": e["why_not"], "how": e["how"], "state": e["state"],
             "fill": e["fill"], "links": [link for link in e["links"] if _https(link["url"])]} for e in entries]


# ---------------------------------------------------------------- check

def _claims(project: Project, ev: st.Evaluation) -> dict:
    order = {c.id: i for i, c in enumerate(ev.chapter_list)}
    rows = [r for r in csvio.read_rows(project.claims_csv) if r.get("chapter_id") in order]
    rows.sort(key=lambda r: (order[r["chapter_id"]], r.get("id", "")))
    items = [{"id": r["id"], "chapter": r["chapter_id"], "sentence": r.get("sentence", ""), "key": r.get("key", ""),
              "page": r.get("page", ""), "status": r.get("status") or "unchecked",
              "tone": TONE.get(r.get("status") or "unchecked", NEUTRAL),
              "label": t(f"claim.{r.get('status') or 'unchecked'}"), "evidence": r.get("evidence", ""),
              "evidence_page": r.get("evidence_page", "")} for r in rows[:MAX_CLAIMS]]
    return {"items": items, "cut": max(0, len(rows) - MAX_CLAIMS)}


def _check_summary(project: Project, ev: st.Evaluation) -> List[dict]:
    """Per chapter: verified / open / own, for the bar chart in the check tab."""
    counts: Dict[str, Dict[str, int]] = {c.id: {"verified": 0, "open": 0, "own": 0} for c in ev.chapter_list}
    for r in csvio.read_rows(project.claims_csv):
        c = counts.get(r.get("chapter_id", ""))
        if c is None:
            continue
        s = r.get("status") or "unchecked"
        c["own" if s == "own" else "verified" if s == "verified" else "open"] += 1
    return [{"chapter": cid, **n} for cid, n in counts.items() if sum(n.values())]


# ---------------------------------------------------------------- own analyses

def _data(project: Project, values: Dict[str, str]) -> Optional[dict]:
    if values.get("data_module") != "on":
        return None
    from . import data
    out = []
    for r in data.overview(project):
        folder = data.folder(project, r["a_id"])
        results = []
        try:
            raw = load_json(folder / "results.json") if (folder / "results.json").is_file() else {}
        except (OSError, ValueError):
            raw = {}
        for name, res in sorted(raw.items()):
            if isinstance(res, dict) and "value" in res:
                results.append({"name": name, "label": res.get("label") or name,
                                "value": data.format_value(res, values.get("thesis_language", "en"))
                                .replace("\\,", " ")})
        report = read_text(folder / "report.md") if (folder / "report.md").is_file() else ""

        def files(sub: str, ext: str) -> List[str]:
            return sorted(project.rel(f) for f in (folder / sub).glob(f"*{ext}")) if (folder / sub).is_dir() else []
        out.append({"a_id": r["a_id"], "title": r["title"], "state": r["state"],
                    "label": t(f"data.state.{r['state']}"), "tone": TONE.get(r["state"], NEUTRAL),
                    "results": results[:40], "report": report[:REPORT_CHARS], "report_cut": len(report) > REPORT_CHARS,
                    "tables": files("tables", ".csv"), "figures": files("figures", ".png"),
                    "folder": project.rel(folder)})
    return {"analyses": out}


# ---------------------------------------------------------------- settings

def _choice_label(key: str, value: str) -> str:
    text = t(f"choice.{key}.{value}")
    return value if text == f"choice.{key}.{value}" else text


SOURCES = ("scholarmcp", "econbiz", "openalex", "core")


def _source_toggles(active: List[str]) -> List[dict]:
    """One switch per search source (bundled ones first, own profiles after them)."""
    from . import profiles
    names = list(SOURCES) + sorted(n for n in profiles.available() if n not in SOURCES)
    return [{"value": n, "label": t(f"source.{n}") if n in SOURCES else n, "on": n in active} for n in names]


def _settings(values: Dict[str, str]) -> List[dict]:
    problems = cfg.validate(values)
    out = []
    for group, keys in GROUPS:
        for key in keys:
            s = cfg.SPEC_BY_KEY[key]
            choices = [{"value": v, "label": _choice_label(key, v)} for v in s.allowed] \
                if s.allowed and not s.is_list else []
            value = values.get(key, "")
            item = {"key": key, "label": t(f"setting_label.{key}"), "group": group,
                    "group_label": t(f"setting_group.{group}"), "advanced": group == "advanced",
                    "value": value, "value_label": _choice_label(key, value) if choices else value,
                    "choices": choices, "hint": t(f"setting.{key}"), "problem": problems.get(key)}
            if key == "search_profiles":
                item["toggles"] = _source_toggles(cfg.get_list(values, key))
                item["hint"] = t("panel.search_hint")                      # the switches replace typing the names
                item["note"] = t("panel.search_keys_note")
            out.append(item)
    return out
