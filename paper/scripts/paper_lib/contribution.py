"""Statement of own contribution ("Ausweis der Eigenleistung", paper contribution): who decided, wrote and computed what.

Built only from the project's own records, never by a model: the state history (approvals with the number of the
user input they rest on), the logged user inputs, the claims (who checked what), the AI log and the analyses
(plan and approval by the user, script and report by Claude, numbers computed by the script). Written in the
language of the paper to logs/contribution.md; the export adds it as a separate file on request (--contribution).
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Dict, List

from . import cite, csvio, settings as cfg, state as st, status
from .common import Project, load_json, now_iso, read_text, write_text_atomic
from .i18n import supported, tl

QUOTE = 140


def _inputs(project: Project) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if project.user_inputs.is_file():
        for line in read_text(project.user_inputs).splitlines():
            try:
                item = json.loads(line)
                out[str(item["n"])] = str(item.get("text", ""))
            except (ValueError, KeyError, TypeError):
                continue
    return out


def _quote(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= QUOTE else text[:QUOTE].rsplit(" ", 1)[0] + " …"


def build(project: Project) -> str:
    values = cfg.load_settings(project.project_md)
    lang = values.get("thesis_language", "")
    lang = lang if lang in supported() else "en"
    # positional-only like tl(): the catalogs use {key} themselves (earlier: "got multiple values for
    # argument 'key'" in the review lines, and the export with the statement broke off)
    T = lambda msg_id, /, **kw: tl(lang, msg_id, **kw)       # noqa: E731
    state = st.load(project)
    inputs = _inputs(project)
    ev = st.check(project)
    titles = {c.id: f"{c.number} {c.title}".strip() for c in ev.chapter_list}

    lines = [T("contrib.title", name=state.get("name", project.root.name)), "", T("contrib.intro", time=now_iso()), ""]

    # 1. What the user decided
    lines += [T("contrib.decided"), ""]
    from .inputs import is_agent_text, is_bare_command
    # the latest approval of each target is the one in force (earlier: the first one was shown, also
    # after a revision); an approval without a valid input of the user is named as such, never left out
    latest: Dict[tuple, dict] = {}
    for h in state.get("history", []):
        if h.get("action") in ("done", "accepted") and h.get("info") != st.NOTHING_TO_CHECK:
            latest[(h["target"], h["action"])] = h
    for (target_key, action), h in sorted(latest.items(), key=lambda x: x[1].get("time", "")):
        target = st.parse_target(target_key)
        what = titles.get(target.chapter, target.chapter) if target.chapter else st.step_name(target.step)
        said = inputs.get(str(h.get("input") or ""), "")
        if not h.get("input") or is_bare_command(said) or is_agent_text(said):
            # older projects: approved without an input, with a step command or with an agent's message
            lines.append("- " + T("contrib.without_input", what=what))
            continue
        key = "contrib.accepted" if action == "accepted" else f"contrib.approved_{target.step}"
        lines.append("- " + T(key, what=what, n=h["input"], text=_quote(said)))
    analyses_off = bool(state.get("analyses")) and values.get("data_module") != "on"
    if analyses_off:                           # switched off after analyses were made: none of them is in the paper
        lines.append("- " + T("contrib.analyses_off"))
    for a_id, entry in sorted((state.get("analyses") or {}).items()):
        if entry.get("plan_input"):
            lines.append("- " + T("contrib.plan", a_id=a_id, n=entry["plan_input"],
                                  text=_quote(inputs.get(str(entry["plan_input"]), ""))))
        if (entry.get("approved") or {}).get("input"):
            lines.append("- " + T("contrib.analysis_approved", a_id=a_id, n=entry["approved"]["input"]))
        dropped = entry.get("dropped") or {}
        if dropped.get("reason"):              # left out on purpose, never silently
            lines.append("- " + T("contrib.analysis_dropped", a_id=a_id, n=dropped.get("input") or "–",
                                  reason=_quote(dropped["reason"])))
    lines += ["- " + line for line in _review_lines(project, T)]
    claims = csvio.read_rows(project.claims_csv)
    by_user = sum(1 for r in claims if r.get("checked_by") == "user")
    by_user_all = sum(1 for r in claims if r.get("checked_by") == "user_all")
    if by_user:
        lines.append("- " + T("contrib.claims_user", n=by_user))
    if by_user_all:
        lines.append("- " + T("contrib.claims_user_all", n=by_user_all))
    if len(lines) and lines[-1] == "":
        lines.append("- " + T("contrib.none"))

    # 2. What Claude wrote
    lines += ["", T("contrib.wrote"), ""]
    mode = tl(lang, f"choice.writing_mode.{values.get('writing_mode', 'draft')}")
    if (state.get("steps", {}).get("1") or {}).get("status") == "done":
        lines.append("- " + T("contrib.drafted_topic"))
    rated = sum(1 for r in csvio.read_rows(project.candidates_csv) if r.get("relevance"))
    if rated:
        lines.append("- " + T("contrib.rated", n=rated))
    if (state.get("steps", {}).get("3") or {}).get("status") == "done":
        lines.append("- " + T("contrib.drafted_outline"))
    own_markers = 0
    for c in ev.chapter_list:
        path = st.chapter_file(project, c.id, values)
        if path.is_file():
            own_markers += len(cite.OWN.findall(read_text(path)))
            cited = sorted({r["key"] for r in claims if r.get("chapter_id") == c.id
                            and r.get("kind") in ("paraphrase", "number", "quote") and r.get("key")})
            if st.assignment_for(project, c.id):
                key = "contrib.chapter"
            else:                          # a frame chapter: it may cite every source
                key = "contrib.chapter_cites" if cited else "contrib.chapter_no_sources"
            lines.append("- " + T(key, chapter=titles[c.id], words=status.word_count(path), mode=mode,
                                  keys=", ".join(cited)))
            rev = (state.get("revisions") or {}).get(c.id)
            if rev:                        # changed by Claude after an approval
                approvals = sum(1 for h in state.get("history", [])
                                if h.get("action") == "done" and h.get("target") == f"{c.id}:4")
                again = approvals > int(rev.get("approvals", 0))
                lines.append("- " + T("contrib.revised_approved" if again else "contrib.revised_open",
                                      chapter=titles[c.id], edits=rev.get("edits", 1)))
    extracts = sorted(project.sources_dir.glob("*.extract.md")) if project.sources_dir.is_dir() else []
    if extracts:
        lines.append("- " + T("contrib.extracts", n=len(extracts)))
    proposed = sum(1 for r in csvio.read_rows(project.claims_csv)
                   if r.get("checked_by") in ("user", "user_all") and r.get("evidence"))
    if proposed:
        lines.append("- " + T("contrib.passages", n=proposed))
    for a_id in sorted(state.get("analyses") or {}):
        lines.append("- " + T("contrib.script", a_id=a_id))
    # only what the drafts show (earlier: "own thoughts are marked" stood there without any marker)
    lines.append("- " + (T("contrib.own_marked", n=own_markers) if own_markers else T("contrib.no_own_marked")))

    # 3. What was computed or checked by a script
    lines += ["", T("contrib.computed"), ""]
    counts = Counter(r.get("checked_by") or "" for r in claims if r.get("status") == "verified")
    lines.append("- " + T("contrib.claims", script=counts.get("script", 0),
                          user=counts.get("user", 0) + counts.get("user_all", 0),
                          total=len(claims)))
    for h in state.get("history", []):
        if h.get("action") == "done" and h.get("info") == "nothing_to_check":
            target = st.parse_target(h["target"])
            lines.append("- " + T("contrib.nothing_to_check", what=titles.get(target.chapter, target.chapter)))
    from . import data
    for a_id in sorted(state.get("analyses") or {}):
        run = data.folder(project, a_id) / "run.json"
        if run.is_file():
            record = load_json(run)
            methods = ", ".join(tl(lang, f"method.{m}.name") for m in record.get("methods", [])) or "–"
            line = T("contrib.analysis", a_id=a_id, n=len(record.get("results", [])), methods=methods,
                     files=", ".join(sorted(record.get("data", {}))) or "–")
            if analyses_off:
                line = T("contrib.not_used", line=line, why=T("contrib.not_used_off"))
            elif (state["analyses"][a_id].get("dropped") or {}).get("reason"):
                line = T("contrib.not_used", line=line, why=T("contrib.not_used_dropped"))
            lines.append("- " + line)
    sources = [r for r in csvio.read_rows(project.sources_csv) if r.get("key")]
    lines.append("- " + T("contrib.sources", n=len(sources)))
    lines += ["", T("contrib.note"), ""]
    return "\n".join(lines)


def _review_lines(project: Project, T) -> List[str]:
    """Borderline cases of the sources taken over that the user decided (paper review decide)."""
    from . import candidates as cand
    out = []
    for r in csvio.read_rows(project.sources_csv):
        if not r.get("kid", "").startswith("c"):
            continue
        d = cand.detail_load(project, r["kid"]).get("decisions", {})
        what = ("contrib.review_version" if d.get("version") and d.get("review_input") else
                "contrib.review_cite_as" if d.get("cite_as") else
                "contrib.review_meta" if d.get("meta_user") else
                "contrib.review_pages" if d.get("blocked_pages") else "")
        if what:
            out.append(T(what, key=r["key"], n=d.get("review_input", "?")))
    return out


def write(project: Project) -> str:
    text = build(project)
    write_text_atomic(project.root / "logs" / "contribution.md", text)
    return "logs/contribution.md"
