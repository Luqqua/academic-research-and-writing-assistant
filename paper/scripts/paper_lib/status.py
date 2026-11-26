"""Generate STATUS.md from state and project files; counters and the next command."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import csvio, settings as cfg, state as st
from .common import PaperError, Project, integrity_deviations, load_json, missing_sources, now_iso, plugin_data_dir, read_text, \
    sha256_file, write_text_atomic
from .i18n import t

CITATION_EXT = (".bib", ".ris")
IGNORED_OWN = {"_template", "README"}


def label(status: str) -> str:
    return t(f"status.{status}")


def _own_candidates(project: Project) -> Dict[str, dict]:
    """The own sources the plugin has looked at: {file in own_sources/: candidate row}."""
    return {r.get("pdf_source", ""): r for r in csvio.read_rows(project.candidates_csv)
            if r.get("kid", "").startswith("o") and r.get("pdf_source")}


def seen_rows(project: Project) -> List[dict]:
    """Every own source the plugin has looked at, also one that stopped before its full text was read."""
    return [r for r in csvio.read_rows(project.candidates_csv) if r.get("kid", "").startswith("o")]


def own_unreadable(project: Project) -> List[dict]:
    """Own PDFs that the reading check found unreadable and that the user has not set aside (a "_" before the name):
    [{file, title, authors, year, doi}]. Earlier: the user's PDFs of two key sources, printed from the
    browser, were dropped with a half sentence, and STATUS.md went on recommending to fetch them."""
    from . import candidates as cand
    out = []
    for rel, r in _own_candidates(project).items():
        path = project.root / rel
        if r.get("complete") != "no" or not path.is_file() or path.name.startswith("_"):
            continue
        if (cand.detail_load(project, r["kid"]).get("reading_check") or {}).get("result") == "unreadable":
            out.append({"file": rel, "title": r.get("title", ""), "authors": r.get("authors", ""),
                        "year": r.get("year", ""), "doi": (r.get("doi") or "").lower()})
    return out


def own_sources_issues(project: Project) -> Tuple[List[str], List[str]]:
    """(PDFs the plugin has not looked at yet, citation files without PDF) in own_sources/."""
    folder = project.own_sources
    if not folder.is_dir():
        return [], []
    files = [p for p in folder.iterdir() if p.is_file() and not p.name.startswith((".", "_")) and p.stem not in IGNORED_OWN]
    # a PDF taken over needs no citation file any more, whatever it is called now; one the
    # plugin has looked at has its own hint or a decision of the user (earlier: rejected and unreadable
    # PDFs were listed as "without citation file" until the end)
    taken = {r.get("pdf_hash") for r in csvio.read_rows(project.sources_csv) if r.get("pdf_hash")}
    seen = set(_own_candidates(project))
    pdfs = [p for p in files if p.suffix.lower() == ".pdf"]
    pdf_stems = {p.stem for p in pdfs}
    cit_stems = {p.stem for p in files if p.suffix.lower() in CITATION_EXT}
    open_pdfs = {p.stem for p in pdfs if sha256_file(p) not in taken and project.rel(p) not in seen}
    # a citation file whose work is a source already (prepared for "DeMaria2023.pdf", saved under another name)
    dois = {(r.get("doi") or "").lower() for r in csvio.read_rows(project.sources_csv) if r.get("doi")}
    # a citation file the import paired with a PDF of another name, or one describing a source taken over (earlier:
    # DeMaria2023.bib, paired with "1-s2.0-…-main.pdf", was named "without PDF" to the end)
    from . import candidates as cand, sources as src
    used = {Path((cand.detail_load(project, r["kid"]).get("own_source") or {}).get("citation") or "").stem
            for r in seen_rows(project)}
    rows = csvio.read_rows(project.sources_csv)
    lonely = set()
    for stem in cit_stems - pdf_stems - used:
        if src._citation_of_a_source(project, stem, rows):
            continue
        path = next((folder / (stem + ext) for ext in CITATION_EXT if (folder / (stem + ext)).is_file()), None)
        try:
            from . import bib
            entries = bib.read_citation_file(path) if path else []
        except PaperError:
            entries = []
        if not any((e.fields.get("doi") or "").lower().replace("https://doi.org/", "") in dois for e in entries if e.fields.get("doi")):
            lonely.add(stem)
    return sorted(open_pdfs - cit_stems), sorted(lonely)


_LATEX_CMD = re.compile(r"\\[a-zA-Z]+\*?(\[[^\]]*\])*(\{[^}]*\})?")
_MD_CITE = re.compile(r"\[@[^\]]*\]")


def word_count(path: Path) -> int:
    if not path.is_file():
        return 0
    text = read_text(path)
    text = re.sub(r"(?m)%.*$", "", text) if path.suffix == ".tex" else text
    text = _LATEX_CMD.sub(" ", text)
    text = _MD_CITE.sub(" ", text)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    return len(re.findall(r"[A-Za-zÄÖÜäöüß0-9][\wÄÖÜäöüß\-]*", text))


def counters(project: Project) -> Dict[str, object]:
    from . import pipeline
    candidates = csvio.read_rows(project.candidates_csv)
    claims = csvio.read_rows(project.claims_csv)
    values = cfg.load_settings(project.project_md)
    # the reading sample of a hit follows the selection: until then it waits for the user, not for a check
    selectable = [r for r in candidates if r.get("kid", "").startswith("c") and r.get("selection") in ("", "open")
                  and r.get("complete") == "pending" and pipeline.awaits_reading(project, r, values)]
    awaiting = {r["kid"] for r in selectable}
    return {
        "sources": len([r for r in csvio.read_rows(project.sources_csv) if r.get("key")]),
        "candidates": len(candidates),
        "candidates_complete": sum(1 for r in candidates if r.get("complete") == "yes"),
        "candidates_to_select": sum(1 for r in candidates if r.get("complete") == "yes" and r.get("selection") in ("", "open")) + len(selectable),
        "candidates_not_usable": sum(1 for r in candidates if r.get("complete") == "no"),
        # hits the user ruled out are decided; they do not wait for anything
        "candidates_pending": sum(1 for r in candidates if r.get("complete") == "pending"
                                  and r.get("selection") != "no" and r.get("kid") not in awaiting),
        "claims": dict(Counter(r.get("status", "") or "unchecked" for r in claims)),
    }


def setup_done() -> Optional[bool]:
    """True once /paper:setup has created the plugin's Python environment (PDF processing)."""
    data = plugin_data_dir()
    if data is None:
        return None
    return (data / ".venv" / "bin" / "python").is_file()


def next_steps(ev: st.Evaluation) -> Tuple[str, Optional[dict]]:
    """The next command and, where two ways on are equally good, the second one, exactly as the panel shows them side
    by side: {"command", "kind": "write" | "batch", "chapter", "n"}. One source for the panel, STATUS.md and
    /paper:next (earlier: after an approval /paper:next named only the check, the panel check and
    writing on)."""
    s = ev.steps
    for step, cmd in (("1", "/paper:topic"), ("2", "/paper:literature"), ("3", "/paper:outline")):
        if s[step] == "outdated":
            return t("status.next_outdated_step", cmd=cmd, step=step), None
        if step == "3" and s["3"] == "open" and ev.data_step not in (None, "done"):
            # with own analyses on, the step "Data" comes first; going on to the outline is just as possible
            return "/paper:data", {"command": "/paper:outline", "kind": "outline", "chapter": "", "n": 0}
        if s[step] != "done":
            return cmd, None
    revised = t("state.revised_after_approval")
    for chapter in ev.chapter_list:
        if ev.chapters[chapter.id]["s4"] == "outdated":
            if ev.reasons.get(f"{chapter.id}:4") == [revised]:
                return t("status.next_approve", chapter=chapter.id), None   # only the text changed: read, approve again
            return t("status.next_outdated_chapter", chapter=chapter.id), None
    for chapter in ev.chapter_list:
        if ev.chapters[chapter.id]["s4"] == "waiting_for_user":
            return t("status.next_approve", chapter=chapter.id), None
    nxt = st.next_to_write(ev)            # in the writing order: the introduction last
    # an approved chapter can be checked now; writing the next chapter first is just as good
    for chapter in ev.chapter_list:
        if ev.chapters[chapter.id]["s4"] == "done" and ev.chapters[chapter.id]["s5"] != "done":
            also = {"command": f"/paper:write {nxt.id}", "kind": "write", "chapter": nxt.id, "n": 1} if nxt else None
            return f"/paper:check {chapter.id}", also
    if nxt is not None:
        batch = st.next_batch(ev)         # beside it: the whole batch at once
        also = {"command": "/paper:write all", "kind": "batch", "chapter": nxt.id, "n": len(batch)} \
            if len(batch) > 1 else None
        return f"/paper:write {nxt.id}", also
    return "/paper:export", None


def next_command(ev: st.Evaluation) -> str:
    return next_steps(ev)[0]


def next_also(ev: st.Evaluation) -> Optional[dict]:
    """The second, equally good way on, with the reason in words for STATUS.md and /paper:next ("why")."""
    also = next_steps(ev)[1]
    if also is None:
        return None
    titles = {c.id: f"{c.number} {c.title}".strip() for c in ev.chapter_list}
    if also["kind"] == "outline":
        why = t("status.also_outline")
    elif also["kind"] == "batch":
        why = t("status.also_batch", n=also["n"])
    else:
        why = t("status.also_write", chapter=titles.get(also["chapter"], also["chapter"]))
    return {**also, "why": why}


def next_lines(ev: st.Evaluation) -> List[str]:
    """The next command and, if there is one, the way beside it, as lines for STATUS.md and the session start."""
    lines = [t("status.next_command", cmd=next_command(ev))]
    also = next_also(ev)
    if also:
        lines.append(t("status.next_also", cmd=also["command"], why=also["why"]))
    return lines


def _step_detail(step: str, ev: st.Evaluation, cnt: Dict[str, object], values: Dict[str, str], project: Project) -> str:
    status = ev.steps[step]
    if status == "locked":
        return t("status.locked_until_5") if step == "5" else t("status.locked_until", step=int(step) - 1)
    detail = label(status)
    if step == "2" and cnt["candidates"]:
        # only what is there, in plain words (earlier: "5 complete papers, 0 of them not yet selected")
        parts = [t("status.detail_lit_sources", n=cnt["sources"])]
        if cnt["candidates_to_select"]:
            parts.append(t("status.detail_lit_select", n=cnt["candidates_to_select"]))
        # the same groups as the literature list (earlier: "149 hits not usable" counted part B too)
        from . import litlist
        lit = litlist.parts(project)
        parts += [t(f"status.detail_lit_{key}", n=n) for key, n in
                  (("b", len(lit["b"])), ("out", sum(lit["out"].values()))) if n]
        # a hit not checked to the end stands in part B or among the sorted out as well: named as part of them (e.g. 8 +
        # 2 + 127 + 235 = 372 of 370 hits)
        if cnt["candidates_pending"]:
            parts.append(t("status.detail_lit_pending", n=cnt["candidates_pending"]))
        detail += " (" + "; ".join(parts) + ")"
    elif step == "2" and cnt["sources"]:
        detail += " " + t("status.detail_sources", sources=cnt["sources"])
    if step == "4" and ev.chapter_list:
        done = sum(1 for v in ev.chapters.values() if v["s4"] == "done")
        words = sum(word_count(st.chapter_file(project, c.id, values)) for c in ev.chapter_list)
        detail += " " + t("status.detail_writing", done=done, total=len(ev.chapter_list), words=words,
                          target=values.get("target_words") or "?")
    if step == "5" and ev.chapter_list:
        done = sum(1 for v in ev.chapters.values() if v["s5"] == "done")
        open_claims = sum(n for k, n in cnt["claims"].items() if k not in ("verified", "own"))
        detail += " " + t("status.detail_checking", done=done, total=len(ev.chapter_list), open=open_claims)
    return detail


def data_step_detail(project: Project, ev: st.Evaluation) -> str:
    """The step "Data" in STATUS.md: its status, the analyses and the recorded data sources."""
    from . import data, datasources
    rows = [r for r in data.overview(project) if r["state"] != "dropped"]
    return label(ev.data_step or "open") + " " + t("status.detail_data", n=len(rows),
                                                   approved=sum(1 for r in rows if r["state"] == "approved"),
                                                   sources=len(datasources.all_sources(project)))


def _volumes_cited_whole(project: Project, values: Dict[str, str]) -> Dict[str, List[str]]:
    """{key of an edited volume: chapters that cite it as a whole} (its own chapters are better cited one by one)."""
    from . import cite, claims, sources
    volumes = set(sources.edited_volume_keys(project))
    if not volumes:
        return {}
    out: Dict[str, List[str]] = {}
    for cid, path in claims.chapter_files(project, values).items():
        for key in set(cite.parse(read_text(path), values["chapter_format"]).keys()) & volumes:
            out.setdefault(key, []).append(cid)
    return out


def working_papers_taken(project: Project) -> List[str]:
    """Keys of sources taken over that look like working papers: a working-paper series by DOI, or a note "Working
    Paper" in the PDF of a source not cited as one (earlier: Deininger2023, a World Bank Policy Research
    Working Paper, was cited as a book although the chair allows only published work)."""
    from .registry import WORKING_PAPER_DOI
    from .version import WP_MARKERS
    labels = [t("version.note", label=label) for _, label in WP_MARKERS]
    signals = {r.get("key"): r.get("version_signals", "") for r in csvio.read_rows(project.candidates_csv)
               if r.get("key")}
    out = []
    for r in csvio.read_rows(project.sources_csv):
        if not r.get("key") or r.get("type") == "working_paper":
            continue
        # a journal article whose printed pages match is the published version, whatever its first page mentions
        # (Krieger & Leroch name CESifo in their affiliation)
        noted = r.get("type") != "article" and any(x in signals.get(r["key"], "") for x in labels)
        if (r.get("doi") or "").startswith(WORKING_PAPER_DOI) or noted:
            out.append(r["key"])
    return out


def collect_hints(project: Project, ev: st.Evaluation, values: Dict[str, str]) -> List[str]:
    """The hints of STATUS.md (also shown in the panel)."""
    hints: List[str] = []
    for key, reasons in ev.reasons.items():
        target = st.parse_target(key)
        if ev.status_of(target) == "outdated":
            hints.append(t("status.hint_outdated", target=st.name(project, target, ev.chapter_list), reasons="; ".join(reasons)))
    if ev.outline_error:
        hints.append(t("status.hint_outline_error", error=ev.outline_error))
    from . import sources as src
    lost = src.lost_fulltexts(project)
    if lost:
        hints.append(t("status.hint_fulltext_lost", n=len(lost)))
    if ev.removed_chapters:
        hints.append(t("status.hint_removed_chapters", chapters=", ".join(ev.removed_chapters)))
    from . import reports
    got = reports.taken_dois(project)
    unreadable = own_unreadable(project)
    tried = {u["doi"] for u in unreadable if u["doi"]}          # fetched already: their own hint says what is wrong
    recommended = sum(1 for r in csvio.read_rows(project.candidates_csv) if r.get("key_source") == "yes"
                      and r.get("complete") == "no" and not r.get("reason", "").startswith("[filter] ")
                      and (r.get("doi") or "").lower() not in got and (r.get("doi") or "").lower() not in tried)
    if recommended:
        hints.append(t("status.hint_key_sources", n=min(recommended, 5)))
    if unreadable:
        hints.append(t("status.hint_own_unreadable", items="; ".join(
            f"{u['file']} ({u['authors'].split(';')[0].strip()} {u['year']}: {u['title'][:70]})" for u in unreadable)))
    doubts_file = project.work_dir / "title_doubts.json"
    doubts = load_json(doubts_file) if doubts_file.is_file() else {}
    # only sources the chapters cite stand in the bibliography (earlier: the hint named a source no
    # chapter cited)
    cited = {r.get("key") for r in csvio.read_rows(project.claims_csv) if r.get("key")}
    doubts = {k: v for k, v in doubts.items() if k in cited}
    if doubts:
        hints.append(t("status.hint_title_doubts", items="; ".join(f"{k}: {', '.join(v)}" for k, v in doubts.items())))
    from .init_project import customised_files
    changed = customised_files(project)
    if changed:
        hints.append(t("status.hint_files_customised", files=", ".join(changed)))
    pdf_only, cit_only = own_sources_issues(project)
    if pdf_only:
        hints.append(t("status.hint_pdf_without_citation", files=", ".join(f"own_sources/{s}.pdf" for s in pdf_only)))
    if cit_only:
        hints.append(t("status.hint_citation_without_pdf", files=", ".join(cit_only)))
    if ev.steps["2"] == "done":                # earlier: South Sudan rested only on such journals
        from . import venue
        for cid, keys in venue.chapters_on_weak_sources(project).items():
            hints.append(t("status.hint_weak_chapter", chapter=cid, keys=", ".join(keys)))
    volumes = _volumes_cited_whole(project, values)
    if volumes:                                # earlier: the handbook of Neef et al. cited as a whole
        hints.append(t("status.hint_edited_volume", items="; ".join(f"{k} ({', '.join(c)})" for k, c in volumes.items())))
    if values.get("allowed_versions") == "published_only":
        wp = working_papers_taken(project)
        if wp:
            hints.append(t("status.hint_working_papers", keys=", ".join(wp), setting=cfg.label("allowed_versions")))
    for key, msg in cfg.validate(values).items():
        hints.append(t("status.hint_setting", key=cfg.label(key), msg=msg))
    if not setup_done():
        hints.append(t("status.hint_setup"))
    if values.get("data_module") == "on":
        from . import data
        outdated = [r["a_id"] for r in data.overview(project) if r["state"] == "outdated"]
        if outdated:
            hints.append(t("status.hint_data_outdated", ids=", ".join(outdated)))
        used = data.dropped_but_used(project)
        if used:                               # dropped after writing: the references are refused from now on
            hints.append(t("status.hint_data_dropped_used",
                           items="; ".join(f"{a} ({', '.join(c)})" for a, c in used.items())))
        unrecorded = data.without_provenance(project)
        if unrecorded:                         # earlier: the Land Matrix was not in the bibliography
            hints.append(t("status.hint_data_provenance", ids=", ".join(unrecorded)))
        if ev.steps["3"] == "done":
            open_ids = data.unjudged(project)
            if open_ids:                       # added after step 3: judged there like a source
                hints.append(t("status.hint_data_unjudged", ids=", ".join(open_ids)))
            again = data.judged_on_plan_now_approved(project)
            if again:
                hints.append(t("status.hint_data_judge_again", ids=", ".join(again)))
    elif st.load(project).get("analyses"):     # switched off after analyses were made (a beta)
        from . import data
        still = data.chapters_with_analyses(project)
        if still:
            hints.append(t("status.hint_data_off_used", chapters=", ".join(still)))
    missing = missing_sources(project.root)
    if missing:
        hints.append(t("status.hint_sources_missing", files=", ".join(missing)))
    changed = [rel for rel in integrity_deviations(project.root) if rel not in missing]
    if changed:
        hints.append(t("status.hint_integrity", files=", ".join(changed)))
    try:
        from . import permissions
        if permissions.missing(project):
            hints.append(t("status.hint_permissions"))
    except PaperError:
        pass
    hints += _export_hint(project)
    return hints


def _export_hint(project: Project) -> List[str]:
    from . import export as exp
    try:
        last = exp.last_export(project)
    except (PaperError, OSError, ValueError):
        return []
    if last is None:
        return []
    kind = t("export.kind_draft") if last.get("draft") else t("export.kind_final")
    line = t("status.hint_last_export", kind=kind, fmt=exp.FORMAT_NAMES.get(last.get("format", ""), ""),
             time=str(last.get("time", ""))[:16].replace("T", " "), file=last.get("file", ""))
    changed = exp.changed_since(project, last)
    if changed:
        line += " " + t("status.hint_export_changed", files=", ".join(changed))
    return [line]


def render(project: Project, ev: st.Evaluation, state: dict) -> str:
    values = cfg.load_settings(project.project_md)
    cnt = counters(project)
    lines = [t("status.title", name=state.get("name", project.root.name)), "", t("status.generated_note"), "", "```"]
    for step in st.STEPS:
        lines.append(f"{step} {st.step_name(step):<22} {_step_detail(step, ev, cnt, values, project)}")
        if step == "2" and ev.data_step is not None:
            lines.append(f"2b {st.step_name('2b'):<21} {data_step_detail(project, ev)}")
    lines.append("```")
    if ev.chapter_list:
        lines += ["", t("status.chapters_heading"), "", t("status.chapters_table_head"), "|---|---|---|---|"]
        for c in ev.chapter_list:
            v = ev.chapters[c.id]
            lines.append(f"| {(c.number + ' ') if c.number else ''}{c.title} | `{c.id}` | {label(v['s4'])} | {label(v['s5'])} |")
    lines.append("")
    for line in next_lines(ev):                 # a paragraph each: the way beside the next command on its own line
        lines += [line, ""]
    hints = collect_hints(project, ev, values)
    lines += [t("status.hints_heading"), ""]
    lines += [f"- {h}" for h in hints] if hints else [f"- {t('status.none')}"]
    lines += ["", t("status.updated", time=now_iso()), ""]
    return "\n".join(lines)


def write(project: Project, ev: Optional[st.Evaluation] = None) -> str:
    if ev is None:
        ev = st.check(project)
    st.note_contents(project, ev)
    text = render(project, ev, st.load(project))
    write_text_atomic(project.status_md, text)
    from . import stepreports                          # late import: the reports use this module
    stepreports.write_all(project, ev)
    return text
