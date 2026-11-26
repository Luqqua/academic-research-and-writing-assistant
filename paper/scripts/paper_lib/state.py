"""State model: steps 1–3, chapters (steps 4 and 5), hashes and "outdated".

Only what the user or a skill decided is stored (status, basis hashes at completion).
"locked" and "outdated" are computed fresh from files and dependencies on every query.
"""

from __future__ import annotations

import json

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from . import csvio, outline, settings as cfg
from .common import (
    PLUGIN_ID, SCHEMA_VERSION, PaperError, Project, append_log, load_json, now_iso, save_json, sha256_file, sha256_text,
)
from .i18n import t

STEPS = ("1", "2", "3", "4", "5")
SETTABLE = ("open", "running", "waiting_for_user")
SOURCE_CORE_FIELDS = (
    "key", "type", "doi", "isbn", "title", "authors", "year", "journal_or_publisher", "volume_issue", "pages",
    "version", "page_offset", "md_file",
)
MAX_HISTORY = 300
KEPT_ACTIONS = ("done", "accepted")       # approvals stay in the history for good (statement of own contribution)
NOTHING_TO_CHECK = "nothing_to_check"     # step 5 closed by the script: the only approval without a user input


def step_name(step: str) -> str:
    return t(f"step.{step}")


def _entry(status: str = "open") -> dict:
    return {"status": status, "changed": now_iso(), "basis": None, "input": None}


def new_state(name: str) -> dict:
    return {"plugin": PLUGIN_ID, "schema": SCHEMA_VERSION, "name": name, "created": now_iso(),
            "steps": {"1": _entry(), "2": _entry(), "3": _entry()}, "chapters": {}, "history": []}


def load(project: Project) -> dict:
    try:
        data = load_json(project.state_file)
    except (ValueError, OSError) as exc:
        # fail closed: a damaged state.json is still a project (earlier: it switched every gate off)
        raise PaperError(t("err.state_broken", error=str(exc)[:120]))
    if not isinstance(data, dict):
        raise PaperError(t("err.state_broken", error=type(data).__name__))
    if data.get("schema") != SCHEMA_VERSION:
        raise PaperError(t("err.state_schema", found=data.get("schema"), expected=SCHEMA_VERSION))
    return data


def save(project: Project, state: dict) -> None:
    """The history keeps every approval; only the other entries (status changes) are cut to the last MAX_HISTORY
    (e.g. with 12 chapters the approvals of steps 1-3 fell out of the statement of own contribution)."""
    history = state.get("history", [])
    if len(history) > MAX_HISTORY:
        cut = len(history) - MAX_HISTORY
        history = [h for i, h in enumerate(history) if i >= cut or h.get("action") in KEPT_ACTIONS]
    state["history"] = history
    save_json(project.state_file, state)


def _log(state: dict, action: str, target: str, user_input: Optional[str] = None, info: str = "") -> None:
    state.setdefault("history", []).append(
        {"time": now_iso(), "action": action, "target": target, "input": user_input, "info": info})


# ---------------------------------------------------------------- targets

@dataclass(frozen=True)
class Target:
    """A step (1–3) or a chapter in step 4 or 5."""
    step: str
    chapter: Optional[str] = None

    @property
    def label(self) -> str:
        if self.chapter:
            return t("state.chapter_label", chapter=self.chapter, step=self.step)
        return t("state.step_label", step=self.step, name=step_name(self.step))

    @property
    def key(self) -> str:
        return f"{self.chapter}:{self.step}" if self.chapter else self.step


def chapter_title(project: Project, chapter_id: str, chapters: Optional[List[outline.Chapter]] = None) -> str:
    """A chapter as the user knows it, with number and title (earlier: messages named the internal id)."""
    if chapters is None:
        try:
            chapters = outline.load(project.outline_md)
        except PaperError:
            chapters = []
    chapter = next((c for c in chapters if c.id == chapter_id), None)
    if chapter is None:
        return chapter_id
    return t("state.chapter_title", title=chapter.title, number=chapter.number + " " if chapter.number else "")


def name(project: Project, target: Target, chapters: Optional[List[outline.Chapter]] = None) -> str:
    """`target.label` with the chapter's number and title in place of its id."""
    if target.chapter is None:
        return target.label
    return t("state.chapter_label", chapter=chapter_title(project, target.chapter, chapters), step=target.step)


def parse_target(text: str) -> Target:
    """'1', '2', '3', 'ch_id:4', 'ch_id:5' or 'ch_id' (= step 4)."""
    text = text.strip()
    if text in ("1", "2", "3"):
        return Target(text)
    if text in ("4", "5"):
        raise PaperError(t("err.target_per_chapter", step=text))
    cid, step = text.rsplit(":", 1) if ":" in text else (text, "4")
    if step not in ("4", "5") or not outline.ID_RE.match(cid):
        raise PaperError(t("err.target_unknown", target=text))
    return Target(step, cid)


def _stored(state: dict, target: Target) -> dict:
    if target.chapter is None:
        return state["steps"][target.step]
    entry = state.setdefault("chapters", {}).setdefault(target.chapter, {"s4": _entry(), "s5": _entry()})
    return entry["s" + target.step]


# ---------------------------------------------------------------- basis hashes

def _sources_index(project: Project) -> Dict[str, dict]:
    return {r.get("key", ""): r for r in csvio.read_rows(project.sources_csv) if r.get("key")}


def _source_row_hash(row: dict) -> str:
    return sha256_text("|".join(row.get(f, "") for f in SOURCE_CORE_FIELDS))


def assignment_for(project: Project, chapter_id: str) -> List[str]:
    return sorted({r.get("key", "") for r in csvio.read_rows(project.assignment_csv)
                   if r.get("chapter_id") == chapter_id and r.get("key")})


def chapter_file(project: Project, chapter_id: str, values: Optional[dict] = None):
    values = values or cfg.load_settings(project.project_md)
    return project.chapters_dir / (chapter_id + project.chapter_ext(values["chapter_format"]))


def compute_basis(project: Project, target: Target) -> dict:
    if target.chapter is None:
        if target.step == "1":
            return {"project_content": sha256_text(cfg.content_text(project.project_md))}
        if target.step == "2":
            return {"topic": sha256_file(project.topic_md), "outline_draft": sha256_file(project.outline_draft)}
        return {"sources": {k: _source_row_hash(r) for k, r in _sources_index(project).items()}}
    if target.step == "4":
        chapter = outline.by_id(outline.load(project.outline_md)).get(target.chapter)
        sources = _sources_index(project)
        keys = assignment_for(project, target.chapter)
        return {
            "chapter": chapter.fingerprint() if chapter else "missing",
            "research_question": sha256_file(project.research_question_md),
            "assignment": sha256_text(",".join(keys)),
            # E6: the approval covers exactly this text; a revision afterwards needs a new approval
            "approved_text": sha256_file(chapter_file(project, target.chapter)),
            "fulltexts": {k: sha256_file(project.root / sources[k]["md_file"]) if k in sources and sources[k].get("md_file")
                          else "missing" for k in keys},
        }
    path = chapter_file(project, target.chapter)
    basis = {"chapter_file": sha256_file(path)}
    if path.is_file():
        from . import cite, data
        fmt = cfg.load_settings(project.project_md)["chapter_format"]
        a_ids = [m.a_id for m in cite.parse(path.read_text(encoding="utf-8-sig"), fmt).markers if m.kind == "result"]
        if a_ids:
            basis["results"] = data.fingerprint(project, a_ids)
    return basis


_BASIS_FILES = {
    "project_content": "project.md", "topic": "01_topic/topic.md", "outline_draft": "01_topic/outline_draft.md",
    "research_question": "03_outline/research_question.md",
}


def compare_basis(old: Optional[dict], new: dict) -> List[str]:
    """Reasons why the inputs changed since completion (empty = unchanged)."""
    if old is None:
        return []
    reasons: List[str] = []
    for key, new_value in new.items():
        if key in ("results", "approved_text") and key not in old:
            continue                          # completed before the chapter referred to analyses, or before E6
        if key == "approved_text":
            if old[key] != new_value:
                reasons.append(t("state.revised_after_approval"))
            continue
        old_value = old.get(key)
        if key == "sources":
            # New sources do not make step 3 outdated; changed or removed ones do.
            old_value = old_value or {}
            removed = sorted(k for k in old_value if k not in new_value)
            changed = sorted(k for k in old_value if k in new_value and old_value[k] != new_value[k])
            if removed:
                reasons.append(t("state.sources_removed", keys=", ".join(removed)))
            if changed:
                reasons.append(t("state.sources_changed", keys=", ".join(changed)))
        elif key == "fulltexts":
            # a source assigned anew is not a changed full text
            old_value = old_value or {}
            added = sorted(k for k in new_value if k not in old_value)
            changed = sorted(k for k in new_value if k in old_value and old_value[k] != new_value[k])
            dropped = sorted(k for k in old_value if k not in new_value)
            if added:
                reasons.append(t("state.fulltext_new", keys=", ".join(added)))
            if changed:
                reasons.append(t("state.fulltext_changed", keys=", ".join(changed)))
            if dropped:
                reasons.append(t("state.fulltext_dropped", keys=", ".join(dropped)))
        elif old_value != new_value:
            what = _BASIS_FILES.get(key) or t(f"state.basis.{key}")
            reasons.append(t("state.changed", what=what))
    return reasons


# ---------------------------------------------------------------- effective status

@dataclass
class Evaluation:
    steps: Dict[str, str] = field(default_factory=dict)
    chapters: Dict[str, Dict[str, str]] = field(default_factory=dict)
    reasons: Dict[str, List[str]] = field(default_factory=dict)
    chapter_list: List[outline.Chapter] = field(default_factory=list)
    removed_chapters: List[str] = field(default_factory=list)
    outline_error: Optional[str] = None
    stored_writing_order: List[str] = field(default_factory=list)      # as the user confirmed it (state.json)
    data_step: Optional[str] = None      # the step "Data" (2b) with own analyses on; None while they are off

    def status_of(self, target: Target) -> str:
        if target.chapter is None:
            return self.steps[target.step]
        return self.chapters.get(target.chapter, {}).get("s" + target.step, "locked")


def _eval_single(project: Project, state: dict, target: Target, prereq_ok: bool, prereq_label: str,
                 ev: Evaluation) -> str:
    stored = _stored(state, target)
    status = stored["status"]
    if status == "done":
        reasons = compare_basis(stored.get("basis"), compute_basis(project, target))
        if not prereq_ok:
            reasons.append(t("state.prereq_not_done", prereq=prereq_label))
        if reasons:
            ev.reasons[target.key] = reasons
            return "outdated"
        return "done"
    if not prereq_ok:
        ev.reasons[target.key] = [t("state.waiting_for", prereq=prereq_label)]
        return "locked"
    return status


def evaluate(project: Project, state: dict) -> Evaluation:
    ev = Evaluation()
    ev.steps["1"] = _eval_single(project, state, Target("1"), True, "", ev)
    ev.steps["2"] = _eval_single(project, state, Target("2"), ev.steps["1"] == "done", Target("1").label, ev)
    ev.steps["3"] = _eval_single(project, state, Target("3"), ev.steps["2"] == "done", Target("2").label, ev)
    try:
        ev.chapter_list = outline.load(project.outline_md)
    except PaperError as exc:
        ev.outline_error = str(exc)
        ev.chapter_list = []
    ids = [c.id for c in ev.chapter_list]
    ev.removed_chapters = [cid for cid in state.get("chapters", {}) if cid not in ids]
    ev.stored_writing_order = list((state.get("writing_order") or {}).get("order") or [])
    step3_ok = ev.steps["3"] == "done"
    for cid in ids:
        s4 = _eval_single(project, state, Target("4", cid), step3_ok, Target("3").label, ev)
        s5 = _eval_single(project, state, Target("5", cid), s4 == "done", name(project, Target("4", cid), ev.chapter_list), ev)
        ev.chapters[cid] = {"s4": s4, "s5": s5}
    ev.steps["4"] = _aggregate([v["s4"] for v in ev.chapters.values()], step3_ok)
    ev.steps["5"] = _aggregate([v["s5"] for v in ev.chapters.values()],
                               any(v["s4"] == "done" for v in ev.chapters.values()))
    if cfg.load_settings(project.project_md).get("data_module") == "on":
        from . import data
        ev.data_step = data.step_status(project)
    return ev


def _aggregate(values: List[str], unlocked: bool) -> str:
    if not values or (not unlocked and not any(v in ("done", "outdated") for v in values)):
        return "locked"
    if all(v == "done" for v in values):
        return "done"
    if any(v == "outdated" for v in values):
        return "outdated"
    if any(v == "waiting_for_user" for v in values):
        return "waiting_for_user"
    if any(v in ("running", "done") for v in values):
        return "running"
    return "open" if unlocked else "locked"


def sync_chapters(state: dict, ev: Evaluation) -> bool:
    """Creates entries for new chapters. Removed chapters stay stored (for restoring)."""
    changed = False
    for chapter in ev.chapter_list:
        if chapter.id not in state.setdefault("chapters", {}):
            state["chapters"][chapter.id] = {"s4": _entry(), "s5": _entry()}
            changed = True
    return changed


# ---------------------------------------------------------------- requirements for "done"

def _nonempty(path) -> bool:
    return path.is_file() and path.read_text(encoding="utf-8-sig").strip() != ""


def check_done_requirements(project: Project, target: Target) -> List[str]:
    problems: List[str] = []
    if target.chapter is None and target.step == "1":
        for p in (project.topic_md, project.outline_draft):
            if not _nonempty(p):
                problems.append(t("state.file_missing", file=project.rel(p)))
    elif target.chapter is None and target.step == "2":
        if not _sources_index(project):
            problems.append(t("state.no_sources"))
    elif target.chapter is None and target.step == "3":
        try:
            chapters = outline.load(project.outline_md)
        except PaperError as exc:
            chapters = []
            problems.append(str(exc))
        if not chapters:
            problems.append(t("state.outline_empty"))
        if not _nonempty(project.research_question_md):
            problems.append(t("state.file_missing", file=project.rel(project.research_question_md)))
        known = set(_sources_index(project))
        ids = {c.id for c in chapters}
        for row in csvio.read_rows(project.assignment_csv):
            if row.get("key") and row["key"] not in known:
                problems.append(t("state.assignment_unknown_key", key=row["key"]))
            if row.get("chapter_id") and row["chapter_id"] not in ids:
                problems.append(t("state.assignment_unknown_chapter", chapter=row["chapter_id"]))
        if cfg.load_settings(project.project_md).get("data_module") == "on":
            # each analysis judged like a source: assigned to a chapter or dropped
            from . import data
            open_ids = data.unjudged(project)
            if open_ids:
                problems.append(t("state.analyses_not_judged", ids=", ".join(open_ids)))
            for r in data.overview(project):
                gone = [c for c in r["chapters"] if c not in ids]
                if gone:
                    problems.append(t("state.analysis_unknown_chapter", a_id=r["a_id"], chapters=", ".join(gone)))
    else:
        path = chapter_file(project, target.chapter)
        if not _nonempty(path):
            problems.append(t("state.file_missing", file=project.rel(path)))
        elif target.step == "5":
            from .checking import open_claims
            problems += open_claims(project, target.chapter)
    return problems


# ---------------------------------------------------------------- changes

def _guard(project: Project, state: dict, target: Target) -> Evaluation:
    ev = evaluate(project, state)
    sync_chapters(state, ev)
    if target.chapter and target.chapter not in {c.id for c in ev.chapter_list}:
        raise PaperError(t("err.chapter_not_in_outline", chapter=target.chapter))
    if ev.status_of(target) == "locked":
        raise PaperError(t("err.target_locked", target=name(project, target), reasons="; ".join(ev.reasons.get(target.key, []))))
    return ev


def set_status(project: Project, target: Target, status: str, user_input: Optional[str] = None) -> dict:
    if status not in SETTABLE:
        raise PaperError(t("err.status_not_settable", status=status, allowed=", ".join(SETTABLE)))
    state = load(project)
    _guard(project, state, target)
    approval_needs(project, state, target)          # notes the content of the texts the user is about to approve
    _stored(state, target).update(status=status, changed=now_iso(), input=user_input)
    _log(state, "status", target.key, user_input, status)
    save(project, state)
    return state


def approval_needs(project: Project, state: dict, target: Target) -> str:
    """Time after which an approval of the target must have been given: its last status change (the skills set
    "waiting_for_user" before they ask) and the last change of the text the user approves."""
    from .inputs import content_time, newest
    entry = _stored(state, target)
    touched = entry.get("status") != "open" or entry.get("input") or entry.get("basis")
    files = []
    if target.chapter is None and target.step == "1":
        files = [project.topic_md, project.outline_draft]
    elif target.chapter is None and target.step == "3":
        files = [project.outline_md, project.research_question_md]
    elif target.chapter is not None:
        files = [chapter_file(project, target.chapter)]
    seen = state.setdefault("seen", {})
    return newest([str(entry.get("changed") or "") if touched else ""] + [content_time(project, p, seen) for p in files])


def note_contents(project: Project, ev: "Evaluation") -> None:
    """Notes the content of every approved text or one waiting for approval, so that a later copy of the project
    keeps its approvals. Projects approved before the plugin kept these notes get them here, at the
    next status, before anyone copies them."""
    state = load(project)
    before = json.dumps(state.get("seen") or {}, sort_keys=True)
    targets = [Target("1"), Target("3")] + [Target("4", c.id) for c in ev.chapter_list]
    for target in targets:
        if _stored(state, target).get("status") in ("done", "waiting_for_user"):
            approval_needs(project, state, target)
    if json.dumps(state.get("seen") or {}, sort_keys=True) != before:
        save(project, state)


def _require_approval(project: Project, state: dict, target: Target, user_input: Optional[str]) -> None:
    from .inputs import require_input
    require_input(project, user_input, after=approval_needs(project, state, target), what=name(project, target))


def already_done(project: Project, state: dict, target: Target, user_input: Optional[str]) -> bool:
    """The same approval a second time (earlier: a repeated `state done … --input n` was refused as "older
    than the present state", because the first call had changed that state)."""
    entry = _stored(state, target)
    return bool(user_input) and entry.get("status") == "done" and str(entry.get("input")) == str(user_input) \
        and entry.get("basis") == compute_basis(project, target)


def mark_done(project: Project, target: Target, user_input: Optional[str] = None, info: str = "") -> dict:
    state = load(project)
    _guard(project, state, target)
    if already_done(project, state, target, user_input):
        state["already_done"] = True
        return state
    problems = check_done_requirements(project, target)
    if problems:
        raise PaperError(t("err.cannot_complete", target=name(project, target), problems="; ".join(problems)))
    if not (user_input is None and info == NOTHING_TO_CHECK and target.step == "5"):
        _require_approval(project, state, target, user_input)
    _stored(state, target).update(status="done", changed=now_iso(), basis=compute_basis(project, target),
                                  input=user_input)
    _log(state, "done", target.key, user_input, info)
    save(project, state)
    append_log(project.decisions_md, _done_line(project, target, user_input, info))
    return state


def _done_line(project: Project, target: Target, user_input: Optional[str], info: str) -> str:
    """The approval in logs/decisions.md, with the user's words (earlier: approvals of steps 1, 3 and
    4 stood only in state.json, so the record the user can show did not say who approved what)."""
    from . import inputs
    what = t(f"log.done_step{target.step}") if target.chapter is None else \
        t(f"log.done_chapter{target.step}", chapter=_chapter_name(project, target.chapter))
    if user_input:
        text = str(inputs.load_inputs(project).get(int(user_input), {}).get("text", "")).strip().replace("\n", " ")
        how = t("log.done_by_user", n=user_input, text=text[:120] + ("…" if len(text) > 120 else ""))
    else:
        why = t("log.nothing_to_check") if info == NOTHING_TO_CHECK else info or t("log.no_reason")
        how = t("log.done_by_plugin", why=why)
    return t("log.done", time=now_iso(), what=what, how=how)


def _chapter_name(project: Project, chapter_id: str) -> str:
    try:
        chapter = outline.by_id(outline.load(project.outline_md)).get(chapter_id)
    except PaperError:
        chapter = None
    if chapter is None:
        return chapter_id
    return t("log.chapter_name", title=(chapter.number + " " if chapter.number else "") + chapter.title, id=chapter_id)


def accept(project: Project, target: Target, reason: str, user_input: Optional[str] = None) -> Tuple[dict, List[str]]:
    """The user declares a change irrelevant: new basis, status stays done."""
    state = load(project)
    ev = evaluate(project, state)
    entry = _stored(state, target)
    if entry["status"] != "done":
        raise PaperError(t("err.accept_not_done", target=name(project, target)))
    from .inputs import require_input
    require_input(project, user_input, after=str(entry.get("changed") or ""), what=name(project, target))
    reasons = compare_basis(entry.get("basis"), compute_basis(project, target))
    if not reasons:
        blocker = ev.reasons.get(target.key)
        if blocker:
            raise PaperError(t("err.accept_predecessor", target=name(project, target), reasons="; ".join(blocker)))
        raise PaperError(t("err.accept_not_outdated", target=name(project, target)))
    entry.update(basis=compute_basis(project, target), changed=now_iso())
    _log(state, "accepted", target.key, user_input, reason)
    save(project, state)
    append_log(project.decisions_md, t("log.accepted", time=now_iso(), target=name(project, target),
                                       input=t("log.input_ref", n=user_input) if user_input else "",
                                       reason=reason or t("log.no_reason"), changes="; ".join(reasons)))
    return state, reasons


def check(project: Project) -> Evaluation:
    """Evaluates the state and creates entries for new chapters."""
    state = load(project)
    ev = evaluate(project, state)
    if sync_chapters(state, ev):
        save(project, state)
    return ev


# ---------------------------------------------------------------- writing order (step 4)

def default_writing_order(chapters: List[outline.Chapter]) -> List[str]:
    """Content and own analyses in the order of the outline, then the frame chapters from the back: the conclusion
    before the introduction, which announces what the chapters found (earlier: the panel proposed to
    begin with the introduction)."""
    body = [c.id for c in chapters if c.type != "frame"]
    frame = [c.id for c in reversed(chapters) if c.type == "frame"]
    return body + frame


def writing_order_confirmed(ev: Evaluation) -> bool:
    """The user confirmed an order that names exactly the chapters of the outline as it is now."""
    stored = ev.stored_writing_order
    return bool(stored) and sorted(stored) == sorted(c.id for c in ev.chapter_list)


def writing_order(ev: Evaluation) -> List[str]:
    """The order in which the chapters are written: the confirmed one, otherwise the default."""
    return list(ev.stored_writing_order) if writing_order_confirmed(ev) else default_writing_order(ev.chapter_list)


def set_writing_order(project: Project, order: List[str], user_input) -> List[str]:
    """The user confirms (or changes) the writing order; it rests on a logged input."""
    from .inputs import require_input
    require_input(project, user_input)
    ids = [c.id for c in check(project).chapter_list]
    if sorted(order) != sorted(ids) or len(set(order)) != len(order):
        raise PaperError(t("err.writing_order", wanted=", ".join(ids)))
    state = load(project)
    state["writing_order"] = {"order": order, "input": str(user_input), "time": now_iso()}
    save(project, state)
    append_log(project.decisions_md, t("log.writing_order", time=now_iso(), order=", ".join(order), n=user_input))
    return order


def next_to_write(ev: Evaluation) -> Optional[outline.Chapter]:
    """The next chapter to write in the writing order (None: all written)."""
    by_id = {c.id: c for c in ev.chapter_list}
    return next((by_id[i] for i in writing_order(ev) if ev.chapters[i]["s4"] != "done"), None)


def next_batch(ev: Evaluation) -> List[str]:
    """What "write all" writes now: the content chapters still to write; once they are all approved, the frame
    chapters. The frame chapters rest on approved chapters, never on drafts that may still change."""
    by_id = {c.id: c for c in ev.chapter_list}
    order = writing_order(ev)
    todo = [i for i in order if by_id[i].type != "frame" and ev.chapters[i]["s4"] != "done"]
    return todo or [i for i in order if by_id[i].type == "frame" and ev.chapters[i]["s4"] != "done"]
