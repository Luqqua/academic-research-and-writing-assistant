"""Subcommands for literature, sources and evidence checks (phase 2)."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from . import (bib, candidates as cand, cite, claims, csvio, decisions, net, outline, pipeline, profiles, quotes,
               registry, reports, settings as cfg, sources, state as st, status, writing)
from . import checking, litlist
from .common import PaperError, Project, append_log, now_iso, read_text, require_project
from .snapshot import snapshot
from .i18n import t

# commands that need pypdfium2 (run in the plugin's .venv)
NEEDS_PDF = {"check-candidates", "import", "pdf-to-md", "decide", "reading-check", "review", "fetch"}


def _out(args, data, text_lines=None) -> int:
    if args.json or text_lines is None:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        for line in text_lines:
            print(line)
    return 0


def free_path(raw: str, write: bool = False) -> Path:
    """A path given to a check tool. Never the quarantine, the raw answers or the user's raw data; written only outside
    a project or into its _work/ (earlier: 'paper pdf-to-md' read a quarantined PDF for Claude and
    overwrote sources/<key>.md, both past every gate)."""
    import os
    from .common import find_project
    from .gates import absolute
    from .protect import QUARANTINE, RAW, RAW_DATA, inside
    path = absolute(raw, os.getcwd())
    root = find_project(path.parent)
    if root is None:
        return path
    rel = Project(root).rel(path)
    inner = rel[len("_versions/"):] if rel.startswith("_versions/") else rel
    if any(inside(inner, place) for place in (QUARANTINE, RAW, RAW_DATA)):
        raise PaperError(t("err.path_closed", file=rel))
    if write and not inside(rel, "_work"):
        raise PaperError(t("err.path_write", file=rel))
    return path


def _mailto(args) -> str:
    return getattr(args, "mailto", "") or registry.mailto_default()


def _after_literature(project: Project) -> dict:
    """Regenerate the reports after every change to the candidates."""
    from . import litlist, review
    reports.mark_key_sources(project)
    selection = sources.build_selection(project)
    reports.write_search_log(project)
    borderline = review.build(project)
    lit = litlist.write(project)
    status.write(project)
    return {"to_select": len(selection), "literature": lit, "review": len(borderline)}


# ---------------------------------------------------------------- candidates

def cmd_add_candidates(args) -> int:
    project = require_project()
    if args.all:
        values = cfg.load_settings(project.project_md)
        ratings = cand.unrated_ratings(project, cfg.get_list(values, "search_profiles"))
    elif args.rating:
        text = sys.stdin.read() if args.rating == "-" else read_text(free_path(args.rating))
        ratings = cand.parse_rating(text)
    else:
        raise PaperError(t("err.add_candidates_what"))
    report = cand.add_candidates(project, ratings)
    if args.rating and ratings:
        append_log(project.ai_log, t("log.ai_rated", time=now_iso(), n=len(ratings)))
    # a rating changes what is filtered and what is offered: the literature list must follow at once (earlier: it stayed
    # as before the rating and said 43 usable sources instead of 18)
    _after_literature(project)
    lines = [t("cli.added", new=len(report["new"]), updated=len(report["updated"]), filtered=len(report["filtered"]))]
    lines += [t("cli.rejected", what=r["title"] or r["url"]) for r in report["rejected"]]
    lines += [t("cli.raw_error", file=e["file"], error=e["error"]) for e in report["raw_errors"]]
    return _out(args, report, lines)


def cmd_show_raw(args) -> int:
    return _out(args, cand.show_raw(require_project(), args.files))


def cmd_check_candidates(args) -> int:
    project = require_project()
    kids = [k for k in (args.kid or "").split(",") if k]
    if args.missing:                                 # full texts a copy of the project lacks
        kids = sources.lost_fulltexts(project)
        if not kids:
            return _out(args, {"checked": 0}, [t("cli.nothing_lost")])
        args.refetch = True

    def progress(i, n, row):
        # every tenth hit: each line goes back to Claude (e.g. 140 lines, about 3,000 tokens a run)
        if i == 1 or i % 10 == 0 or i == n:
            print(f"[{i}/{n}] {row['kid']} {row['hit_title'][:70]}", file=sys.stderr)

    summary = pipeline.check_all(project, kids or None, _mailto(args), args.refetch, progress,
                                 free_only=args.free_only, limit=args.limit, until=args.until, rated_only=args.rated)
    summary.update(_after_literature(project))
    lit = summary["literature"]
    lines = [t("cli.checked", n=summary["checked"], yes=summary["usable_checked"], no=summary["no"],
               pending=summary["open_checked"]),
             t("cli.after_check", usable=lit["usable"], manual=lit["manual"], out=lit["out"], found=lit["found"])]
    if summary["reasons"]:
        lines.append(t("cli.check_reasons", reasons=", ".join(f"{t(f'category.{k}')}: {n}" for k, n in
                                                              sorted(summary["reasons"].items(), key=lambda x: -x[1]))))
    if summary.get("failed"):
        lines.append(t("cli.check_failed", n=len(summary["failed"]), kids=", ".join(summary["failed"])))
    to_rate = len(cand.to_rate(project))
    if to_rate:
        lines.append(t("cli.to_rate", n=to_rate))
    if summary["review"]:
        lines.append(t("cli.review_list", n=summary["review"]))
    return _out(args, summary, lines)


def cmd_review(args) -> int:
    from . import review
    project = require_project()
    if args.action == "list":
        items = review.build(project)
        return _out(args, items, [t("cli.review_list", n=len(items))] +
                    [f"{i['no']}. [{i['kid']}] {i['title'][:70]} ({i['kind']})" for i in items])
    if not args.case:
        raise PaperError(t("err.review_unknown", what="-"))
    if args.action == "sample":
        return _out(args, review.sample(project, args.case))
    if args.action == "fields":
        text = sys.stdin.read() if args.file == "-" else read_text(free_path(str(project.root / (args.file or ""))))
        res = review.store_fields(project, args.case, text)
        return _out(args, res, [t("cli.review_fields", n=len(res["accepted"]), rejected=len(res["rejected"]))])
    if args.action == "show":
        case = review.show(project, args.case)
        lines = [f"{case['no']}. {case['title']}", case["question"], f"  {case['why']}", f"  {case['importance']}"]
        lines += [f"  > {e['text']} ({t('review.page', page=e['page'])})" for e in case["evidence"]]
        if case["citation"]:
            lines.append(f"  {t('review.citation')}: {case['citation']}")
        lines += [f"  - {o['value']}: {o['label']}{' *' if o['value'] == case['recommended'] else ''} → {o['then']}"
                  for o in case["options"]]
        return _out(args, case, lines)
    if not args.input or not args.choice:
        raise PaperError(t("err.review_choice", choice=args.choice or "-", allowed="..."))
    res = review.decide(project, args.case, args.choice, args.set or [], args.input, _mailto(args))
    status.write(project)
    return _out(args, res, [f"{res['kid']}: {_outcome(res)}"])


def cmd_candidates(args) -> int:
    project = require_project()
    rows = cand.load_rows(project)
    if args.kid:
        row = next((r for r in rows if r["kid"] == args.kid), None)
        if row is None:
            raise PaperError(t("err.candidate_unknown", kid=args.kid))
        detail = cand.detail_load(project, args.kid)
        return _out(args, {"row": row, **{k: detail.get(k) for k in ("register", "version", "downloads",
                                                                     "reading_check", "decisions")}})
    if args.to_rate:
        return _out(args, cand.to_rate(project))
    keys = ("kid", "complete", "selection", "relevance", "key_source", "hit_title", "reason")
    return _out(args, [{k: r[k] for k in keys} for r in rows])


def cmd_selection(args) -> int:
    from . import litlist
    project = require_project()
    rows = sources.build_selection(project)
    litlist.write(project)                       # the numbers of part A follow the selection
    return _out(args, [{k: r[k] for k in ("selection_no", "kid", "title", "authors", "year", "version", "relevance",
                                          "key_source")} for r in rows], [t("cli.selection", n=len(rows))])


def cmd_top_sources(args) -> int:
    project = require_project()
    text = litlist.top_sources(project, args.n)
    return _out(args, {"text": text}, [text])


def cmd_skip(args) -> int:
    project = require_project()
    result = sources.skip(project, args.kids, int(args.input))
    _after_literature(project)
    return _out(args, result, [t("cli.skipped", kids=", ".join(result["skipped"]))])


def cmd_remove_source(args) -> int:
    from . import sourceedit
    project = require_project()
    result = sourceedit.remove(project, args.key, int(args.input))
    _after_literature(project)
    return _out(args, result, [t("cli.source_removed", key=args.key)])


def cmd_add_chapter(args) -> int:
    project = require_project()
    result = sources.add_chapter(project, args.volume, args.pages, args.authors, args.title, args.input, args.doi or "")
    _after_literature(project)
    return _out(args, result, [t("cli.chapter_added", key=result["key"], volume=result["volume"],
                                 pages=result["pages"], chapters=", ".join(result["chapters"]) or "-")])


def cmd_rekey(args) -> int:
    from . import sourceedit
    project = require_project()
    keys = {r["key"] for r in csvio.read_rows(project.sources_csv) if r.get("key")}
    if args.old not in keys and args.new in keys:
        # run twice: done already, not an error (earlier: "'Angelo2017' is not in sources.csv")
        return _out(args, {"old": args.old, "new": args.new, "done_already": True},
                    [t("cli.rekey_done", old=args.old, new=args.new)])
    result = sourceedit.rekey(project, args.old, args.new, int(args.input))
    _after_literature(project)
    return _out(args, result, [t("cli.source_rekeyed", old=args.old, new=args.new,
                                 chapters=", ".join(result["chapters"]) or "-")])


def cmd_confirm(args) -> int:
    project = require_project()
    result = sources.confirm(project, int(args.input), " ".join(args.selection), args.reject or "")
    if result.get("already"):
        return _out(args, result, [t("cli.already_confirmed", n=args.input,
                                     keys=", ".join(result["taken_over"] + result["after_reading"]) or "-")])
    _after_literature(project)
    line = t("cli.confirmed", keys=", ".join(result["taken_over"]) or "-")
    if result["rejected"]:
        line += "; " + t("cli.confirmed_rejected", kids=", ".join(result["rejected"]))
    lines = [line]
    if result["after_reading"]:
        lines.append(t("cli.confirmed_after_reading", kids=", ".join(result["after_reading"])))
    return _out(args, result, lines)


def _outcome(res: dict) -> str:
    """"not usable: no fitting citation data …" instead of the raw value ("no no fitting …")."""
    label = t(f"value.complete.{res['complete']}") if res.get("complete") else "-"
    return f"{label}: {res['reason']}" if res.get("reason") else label


def cmd_import(args) -> int:
    project = require_project()
    report = sources.import_own(project, args.check_only, _mailto(args))
    if not args.check_only:
        _after_literature(project)
    return _out(args, report, [f"{r['file']}: {r['result']}" for r in report] or [t("cli.no_own_sources")])


def cmd_decide(args) -> int:
    project = require_project()
    if args.value is None:
        if args.kind != "pages":
            raise PaperError(t("err.decide_value_missing"))
        help_ = decisions.pages_help(project, args.kid)
        return _out(args, help_, [help_["text"]])
    result = decisions.decide(project, args.kind, args.kid, args.value, args.input, _mailto(args))
    _after_literature(project)
    outcome = result.get("result") or _outcome(result)
    return _out(args, result, [t("cli.decided", kid=result["kid"], decision=result["decision"], outcome=outcome)])


def cmd_reading(args) -> int:
    project = require_project()
    if args.action == "pending":
        kids = pipeline.reading_pending(project)
        return _out(args, kids, [" ".join(kids) if kids else t("cli.reading_none")])
    if not args.kid:
        raise PaperError(t("err.kid_missing"))
    if args.action == "sample":
        return _out(args, pipeline.sample_pages(project, args.kid))
    verdicts = {}
    for spec in args.page or []:
        parts = spec.split(":", 2)
        if len(parts) < 2 or not parts[0].isdigit() or parts[1] not in ("readable", "partial", "unreadable"):
            raise PaperError(t("err.verdict_format"))
        verdicts[int(parts[0])] = (parts[1], parts[2] if len(parts) > 2 else "")
    expected = set(pipeline.sample_pages(project, args.kid)["pages"])
    if set(verdicts) != expected:
        raise PaperError(t("err.verdict_pages", pages=sorted(expected)))
    result = pipeline.record_reading(project, args.kid, verdicts)
    if args.kid.startswith("o"):
        sources.import_own(project, mailto=_mailto(args))
    else:
        rows = cand.load_rows(project)
        row = next(r for r in rows if r["kid"] == args.kid)
        pipeline.check_candidate(project, row, cfg.load_settings(project.project_md), _mailto(args))
        cand.save_rows(project, rows)
        result["install"] = sources.install_chosen(project, args.kid)
    _after_literature(project)
    installed = result.get("install") or {}
    # one message per source (earlier: "partly readable (pages blocked)" and then "reading sample fine")
    if installed.get("taken_over") and result.get("blocked"):
        from .review import printed_list
        lines = [t("cli.chosen_taken_blocked", kid=args.kid, key=installed["taken_over"],
                   pages=printed_list(project, args.kid, result["blocked"], installed["taken_over"]))]
    elif installed.get("taken_over"):
        lines = [t("cli.chosen_taken", kid=args.kid, key=installed["taken_over"])]
    else:
        lines = [t("cli.reading_done", kid=args.kid, result=t(f"value.reading.{result['result']}"))]
    if installed.get("reason") and not installed.get("taken_over"):
        lines.append(t("cli.chosen_failed", kid=args.kid, reason=installed["reason"]))
    return _out(args, result, lines)


def cmd_self_fetch(args) -> int:
    from . import selffetch
    project = require_project()
    res = selffetch.start(project, args.kid)
    status.write(project)
    return _out(args, res, [t("cli.self_fetch_citation", file=res["citation"]), t("cli.self_fetch_open", url=res["pdf_link"]),
                            t("cli.self_fetch_save", file=res["save_pdf_as"])])


def cmd_fetch(args) -> int:
    """Sources the user gets in the browser: list, open the page, drop."""
    from . import selffetch
    project = require_project()
    if args.action == "list":
        items = selffetch.still_open(project)
        return _out(args, items, [t("cli.fetch_entry", title=e["title"][:70], kid=e["kid"],
                                    state=t(f"fetch.state_{e['state']}")) for e in items] or [t("cli.fetch_none")])
    if not args.kid:
        raise PaperError(t("err.fetch_not_waiting", kid="-"))
    if args.action == "open":
        res = selffetch.open_page(project, args.kid)
        line = t("cli.fetch_opened" if res["opened"] else "cli.fetch_open_yourself", link=res["link"])
        return _out(args, res, [line])
    res = selffetch.drop(project, args.kid)
    return _out(args, res, [t("cli.fetch_dropped", kid=args.kid)])


# ---------------------------------------------------------------- registers and files

def cmd_check_doi(args) -> int:
    res = registry.check_doi(args.doi, {"title": args.title, "first_author": args.author, "year": args.year}, _mailto(args))
    res.pop("crossref_raw", None)
    return _out(args, res)


def cmd_resolve_meta(args) -> int:
    res = registry.resolve_meta(args.title, args.author or "", args.year, args.doi or "", _mailto(args))
    res.pop("crossref_raw", None)
    return _out(args, res)


def cmd_check_isbn(args) -> int:
    return _out(args, registry.check_isbn(args.isbn, {"title": args.title, "first_author": args.author, "year": args.year}))


def cmd_check_url(args) -> int:
    state, hint = net.check_url(args.url)
    return _out(args, {"url": args.url, "status": state, "hint": hint}, [f"{state} {hint}".strip()])


def cmd_pdf_to_md(args) -> int:
    from . import pdftext
    pdf, md = free_path(args.pdf), free_path(args.md, write=True)
    info = pdftext.convert(pdf, md, pdf.stem, int(args.offset) if args.offset is not None else None)
    info.pop("text_start", None)
    info.pop("header_text", None)
    info.pop("page_quality", None)         # one entry per page: 130 pages made 1,500 lines in the chat
    return _out(args, info)


def cmd_bib(args) -> int:
    entries = bib.read_citation_file(free_path(args.file))
    return _out(args, [{"key": e.key, "kind": e.kind, "meta": bib.entry_to_meta(e),
                        "missing": bib.missing_fields(bib.entry_to_meta(e))} for e in entries])


def cmd_refs(args) -> int:
    n = sources.regenerate_refs(require_project())
    return _out(args, {"sources": n}, [t("cli.refs", n=n)])


# ---------------------------------------------------------------- chapters and evidence

def cmd_cite(args) -> int:
    path = free_path(args.file)
    parsed = cite.parse(read_text(path), "latex" if path.suffix == ".tex" else "markdown")
    return _out(args, {"citations": [{"raw": c.raw, "sources": [{"key": i.key, "page": i.page_text(), "prefix": i.prefix}
                                                                 for i in c.items]} for c in parsed.citations],
                       "markers": [{"kind": m.kind, "raw": m.raw} for m in parsed.markers], "notes": parsed.warnings})


def cmd_claims(args) -> int:
    project = require_project()
    report = claims.sync(project, args.chapter)
    status.write(project)
    lines = []
    for cid, r in report.items():
        lines.append(t("cli.claims_line", chapter=cid, words=r["words"], claims=r["claims"], unchanged=r["unchanged"],
                       changed=r["new_or_changed"], removed=r["removed"], share=int(r["share_changed_sentences"] * 100)))
        lines += ["  " + t("cli.note", note=n) for n in r["notes"]]
    return _out(args, report, lines or [t("cli.no_chapters")])


def cmd_find_quote(args) -> int:
    project = require_project()
    pages = None
    if args.page:
        raw, start, end, following, valid = cite.parse_page(args.page)
        if not valid:
            raise PaperError(t("cite.page_not_recognised", page=args.page, where="--page"))
        pages = cite.CiteItem("x", raw, start, end, following).page_labels()
    return _out(args, quotes.find_quote(project, args.key, args.quote, pages))


def cmd_similarity(args) -> int:
    project = require_project()
    values = cfg.load_settings(project.project_md)
    files = claims.chapter_files(project, values)
    if args.chapter:
        if args.chapter not in files:
            raise PaperError(t("err.chapter_file_missing", chapter=args.chapter))
        files = {args.chapter: files[args.chapter]}
    known = {r["key"] for r in csvio.read_rows(project.sources_csv)}
    cache, results = {}, []
    for cid, path in files.items():
        for sentence, parsed in claims.sentences(read_text(path), values["chapter_format"]):
            for key in parsed.keys():
                if key not in known:
                    continue
                if key not in cache:
                    cache[key] = quotes.source_ngrams(project, key)
                hits = quotes.too_close(sentence, cache[key])
                if hits:
                    results.append({"chapter": cid, "sentence": sentence, "key": key, "hits": hits})
    lines = [t("cli.too_close", chapter=r["chapter"], key=r["key"], page=r["hits"][0]["page"],
               words=r["hits"][0]["sequences"][0]) for r in results] or [t("cli.not_too_close")]
    repeated = claims.repeats(project, list(files), values)
    lines += [t("cli.repeats", chapter=st.chapter_title(project, r["chapter"]), other=st.chapter_title(project, r["other"]),
                sentence=r["sentence"][:160]) for r in repeated]
    return _out(args, {"too_close": results, "repeats": repeated}, lines)


# ---------------------------------------------------------------- reports, OpenAlex, profiles

def cmd_reports(args) -> int:
    return _out(args, _after_literature(require_project()), [t("cli.reports")])


def cmd_openalex(args) -> int:
    project = require_project()
    if args.action == "search":
        res = reports.openalex_search(project, " ".join(args.text), args.count)
    else:
        res = reports.openalex_snowball(project, " ".join(args.text), args.direction, args.count)
    line = t("cli.openalex", n=res["hits"], file=res["file"])
    return _out(args, res, [line + (f" ({t('cli.error')}: {res['error']})" if res["error"] else "")])


def cmd_write_order(args) -> int:
    """The order in which the chapters are written (step 4): show it, or store the order the user confirmed."""
    project = require_project()
    from . import state as st
    if args.action == "set":
        st.set_writing_order(project, [x for x in re.split(r"[,\s]+", " ".join(args.chapters)) if x], args.input)
    ev = st.check(project)
    by_id = {c.id: c for c in ev.chapter_list}
    order = st.writing_order(ev)
    rows = [{"id": i, "number": by_id[i].number, "title": by_id[i].title, "type": by_id[i].type,
             "written": ev.chapters[i]["s4"]} for i in order]
    data = {"order": rows, "confirmed": st.writing_order_confirmed(ev), "batch": st.next_batch(ev)}
    from .status import label
    lines = [f"{n}. {r['number']} {r['title']} ({r['id']}, {r['type']}): {label(r['written'])}"
             for n, r in enumerate(rows, 1)]
    lines.append(t("cli.writing_order_confirmed") if data["confirmed"] else t("cli.writing_order_proposed"))
    if data["batch"]:
        lines.append(t("cli.writing_order_batch", ids=", ".join(data["batch"])))
    return _out(args, data, lines)


def cmd_assign(args) -> int:
    """Assign sources to a chapter (03_outline/assignment.csv) or remove the assignment."""
    project = require_project()
    from . import state as project_state
    from .inputs import content_time
    # the assignment rests on the outline the user saw (earlier: it ran without any input)
    sources.require_input(project, args.input, after=content_time(project, project.outline_md,
                                                                  dict(project_state.load(project).get("seen") or {})),
                          what=project.rel(project.outline_md))
    chapters = {c.id: c for c in outline.load(project.outline_md)}
    if args.chapter not in chapters:
        raise PaperError(t("err.assign_chapter", chapter=args.chapter, file=project.rel(project.outline_md)))
    known = {r["key"] for r in csvio.read_rows(project.sources_csv) if r.get("key")}
    unknown = [k for k in args.keys if k not in known]
    if unknown and not args.remove:
        raise PaperError(t("err.assign_key", keys=", ".join(unknown)))
    rows = csvio.read_rows(project.assignment_csv)
    pairs = {(r.get("chapter_id"), r.get("key")) for r in rows}
    if args.remove:
        new = [r for r in rows if not (r.get("chapter_id") == args.chapter and r.get("key") in args.keys)]
    else:
        new = rows + [{"chapter_id": args.chapter, "key": k} for k in args.keys if (args.chapter, k) not in pairs]
    if new != rows:
        snapshot(project, project.assignment_csv)
        csvio.write_schema(project.assignment_csv, "assignment", new)
        action = t("log.removed") if args.remove else t("log.added")
        append_log(project.decisions_md, t("log.assigned", time=now_iso(), chapter=args.chapter, action=action,
                                           keys=", ".join(args.keys), input=t("log.input_ref", n=args.input)))
    status.write(project)
    keys = sorted(r["key"] for r in new if r.get("chapter_id") == args.chapter)
    return _out(args, {"chapter": args.chapter, "keys": keys}, [t("cli.assigned", chapter=args.chapter,
                                                                  keys=", ".join(keys) or "-")])


def cmd_save_extract(args) -> int:
    project = require_project()
    text = sys.stdin.read() if args.file == "-" else read_text(free_path(str(project.root / args.file)))
    res = writing.save_extract(project, args.key, text)
    append_log(project.ai_log, t("log.ai_extract", time=now_iso(), key=args.key, n=sum(res["checked"].values())))
    counts = ", ".join(f"{t(f'extract.status.{k}')}: {n}" for k, n in sorted(res["checked"].items())) or "-"
    return _out(args, res, [t("cli.extract_saved", file=res["file"], counts=counts)])


def cmd_extracts(args) -> int:
    project = require_project()
    rows = writing.extracts_for(project, args.chapter)
    lines = []
    for r in rows:
        state = t(f"extract.state.{r['status']}")
        lines.append(f"{r['key']}: {state} ({r['file']})" + (" " + t("cli.extract_chapter_pages", file=r["fulltext"],
                                                                     pages=r["pages"]) if r["pages"] else ""))
    return _out(args, rows, lines or [t("cli.no_assigned", chapter=args.chapter)])


def cmd_latex(args) -> int:
    project = require_project()
    res = writing.build_latex(project)
    line = t("cli.latex", n=len(res["chapters"]))
    return _out(args, res, [line + (" " + t("cli.preamble_created") if res["preamble_created"] else "")])


def cmd_ai_log(args) -> int:
    project = require_project()
    entry = writing.ai_log_chapter(project, args.chapter, args.input)
    return _out(args, entry, [t("cli.ai_logged", chapter=args.chapter)])


def cmd_check_claims(args) -> int:
    project = require_project()
    res = checking.machine_check(project, args.chapter)
    status.write(project)
    lines = [t("cli.check_counts", counts=", ".join(f"{t(f'claim.{k}')}: {n}" for k, n in sorted(res["counts"].items())))]
    for cid, r in res["sync"].items():
        lines += ["  " + t("cli.note", note=n) for n in r["notes"]]
    lines.append(t("cli.to_checker", n=len(res["to_checker"])))
    if res["reapproval"]:
        lines.append(t("cli.reapproval", chapters=", ".join(res["reapproval"])))
    for chapter in res["closed"]:
        lines.append(t("cli.nothing_to_check", chapter=chapter))
    return _out(args, res, lines)


def cmd_record_check(args) -> int:
    project = require_project()
    text = sys.stdin.read() if args.file == "-" else read_text(free_path(str(project.root / args.file)))
    res = checking.record_check(project, text)
    if res["recorded"]:
        append_log(project.ai_log, t("log.ai_checker", time=now_iso(), n=res["recorded"]))
    status.write(project)
    counts = checking.counts(project)
    return _out(args, {**res, "counts": counts},
                [t("cli.recorded", n=res["recorded"], skipped=len(res["skipped"])),
                 t("cli.check_counts", counts=", ".join(f"{t(f'claim.{k}')}: {n}" for k, n in sorted(counts.items())))])


def cmd_accept_claims(args) -> int:
    project = require_project()
    ids = [i for i in (args.ids or "").split(",") if i]
    reject = [i for i in (args.reject or "").split(",") if i]
    if not ids and not args.all and not reject:
        raise PaperError(t("err.accept_what"))
    res = checking.accept(project, int(args.input), args.chapter, ids, args.all or "", reject)
    if res.get("already"):
        return _out(args, res, [t("cli.claims_already", n=args.input, n_claims=res["already"])])
    if res.get("none"):
        return _out(args, res, [t("cli.claims_none", status=t(f"claim.{res['none']}"))])
    status.write(project)
    return _out(args, res, [t("cli.accepted_claims", accepted=len(res["accepted"]), rejected=len(res["rejected"]))])


def cmd_check_report(args) -> int:
    project = require_project()
    checking.write_report(project)
    return _out(args, {"file": project.rel(project.check_report)}, [t("cli.report_written", file=project.rel(project.check_report))])


def cmd_recheck_sources(args) -> int:
    project = require_project()
    res = checking.recheck_sources(project, _mailto(args))
    sources.regenerate_refs(project)
    status.write(project)
    return _out(args, res, [t("cli.recheck_line", key=r["key"], state=t(f"value.retracted.{r['retracted']}")) for r in res]
                or [t("cli.no_sources")])


def cmd_followup_log(args) -> int:
    project = require_project()
    rows = {r["id"]: r for r in csvio.read_rows(project.claims_csv)}
    sentences = [rows[i]["sentence"][:200] for i in (args.claim or []) if i in rows]
    append_log(project.followup_log, t("log.followup", time=now_iso(), chapter=args.chapter,
                                       claims=" | ".join(sentences) or "-", queries=" | ".join(args.query or []) or "-",
                                       taken=", ".join(args.taken or []) or "-",
                                       input=t("log.input_ref", n=args.input) if args.input else ""))
    return _out(args, {"chapter": args.chapter}, [t("cli.followup_logged")])


def cmd_abstracts(args) -> int:
    project = require_project()
    out = []
    for r in cand.load_rows(project):
        if not r["selection_no"] or r["selection"] not in ("", "open") or not r["kid"].startswith("c"):
            continue                    # what the selection list offers (also those whose reading sample follows)
        detail = cand.detail_load(project, r["kid"])
        text, origin = (detail.get("meta") or {}).get("abstract", ""), (detail.get("register") or {}).get("source", "")
        if not text:
            text, origin = (detail.get("openalex") or {}).get("abstract", ""), "openalex"
        out.append({"kid": r["kid"], "selection_no": r["selection_no"], "title": r["title"], "authors": r["authors"],
                    "year": r["year"], "relevance": r["relevance"], "abstract": text, "abstract_from": origin if text else ""})
    lines = []
    for a in out:
        lines += [f"{a['selection_no'] or '-'}. [{a['kid']}] {a['title']} ({a['authors']}, {a['year']})",
                  f"   {a['abstract'] or t('cli.no_abstract')}", ""]
    return _out(args, out, lines or [t("cli.no_complete")])


def cmd_profiles(args) -> int:
    if args.action == "check":
        return _profile_check(args)
    out = []
    for name, path in sorted(profiles.available().items()):
        try:
            out.append({"name": name, "file": str(path), "description": profiles.description(profiles.load(name)),
                        "error": None})
        except PaperError as exc:
            out.append({"name": name, "file": str(path), "description": "", "error": str(exc)})
    return _out(args, out, [f"{p['name']}: {p['description']}" + (f" – {t('cli.error')}: {p['error']}" if p["error"] else "")
                            for p in out])


def _profile_check(args) -> int:
    """Which fields of the profile are filled in the stored raw answers (schema check against real answers)."""
    from .setup import field_coverage
    project = require_project()
    if not args.name:
        raise PaperError(t("err.profile_name_missing"))
    prof = profiles.load(args.name)
    files = [project.root / f for f in args.raw] if args.raw else profiles.raw_files(project)
    hits, errors = [], []
    for path in files:
        data = profiles.read_raw(path)
        if data.get("profile") != prof["name"] or not prof["tools"].get(data.get("tool"), {}).get("role") == "search":
            continue
        error = profiles.response_error(data["response"])
        found = profiles.results(data["response"], prof.get("results_path", ""))
        if error or found is None:
            errors.append({"file": project.rel(path), "error": error or t("profile.results_not_found")})
            continue
        hits += found
    coverage = field_coverage(prof, hits)
    res = {"profile": prof["name"], "hits": len(hits), "fields": coverage,
           "empty_fields": [k for k, n in coverage.items() if hits and n == 0], "errors": errors}
    lines = [t("cli.profile_check", profile=prof["name"], hits=len(hits))]
    lines += [f"  {k}: {n}/{len(hits)}" for k, n in coverage.items()]
    lines += [t("cli.raw_error", file=e["file"], error=e["error"]) for e in errors]
    return _out(args, res, lines)


def register_commands(sub) -> None:
    def add(name, func, help_text):
        p = sub.add_parser(name, help=help_text)
        p.set_defaults(func=func)
        return p

    p = add("add-candidates", cmd_add_candidates, "take hits from the raw data into candidates.csv (rated or not)")
    p.add_argument("--rating", help="JSON file or - for stdin: [{title|url|kid, relevance, reason}]")
    p.add_argument("--all", action="store_true", help="take every raw hit in without a rating (rated after the check)")
    p = add("show-raw", cmd_show_raw, "raw hits as a short list (for the scout)")
    p.add_argument("files", nargs="*")
    p = add("check-candidates", cmd_check_candidates, "check citation data, full text, version and readability")
    p.add_argument("--kid", help="only these candidates (comma separated)")
    p.add_argument("--refetch", action="store_true", help="download full texts again")
    p.add_argument("--missing", action="store_true",
                   help="fetch again the full texts of checked hits that this project lacks (e.g. after git clone)")
    p.add_argument("--mailto", default="")
    p.add_argument("--free-only", action="store_true", help="only candidates with a known free link")
    p.add_argument("--rated", action="store_true",
                   help="only rated candidates (after the rating: relevant hits still open or without a known link)")
    p.add_argument("--limit", type=int, help="check at most this many")
    p.add_argument("--until", type=int, help="stop once this many candidates are usable")
    p = add("review", cmd_review, "borderline cases the user decides (list, show, decide)")
    p.add_argument("action", choices=("list", "show", "sample", "fields", "decide"))
    p.add_argument("case", nargs="?", help="number in the list or candidate ID")
    p.add_argument("choice", nargs="?", help="the answer, e.g. working_paper, confirm, correct, block")
    p.add_argument("--set", action="append", help="field=value for 'correct' (each value must be in the input)")
    p.add_argument("--input", help="number of the user input with the answer")
    p.add_argument("--file", help="for 'fields': the reader agent's JSON (in _work/), or - for stdin")
    p.add_argument("--mailto", default="")
    p = add("candidates", cmd_candidates, "show candidates (with an ID: details)")
    p.add_argument("kid", nargs="?")
    p.add_argument("--to-rate", action="store_true", help="what still needs a relevance rating after the check")
    add("selection", cmd_selection, "regenerate the selection list of complete sources")
    p = add("top-sources", cmd_top_sources, "the most important sources to get yourself, with links to click")
    p.add_argument("--n", type=int, default=5, help="how many (default 5)")
    p = add("skip", cmd_skip, "the user does not want these hits: they leave every list")
    p.add_argument("kids", nargs="+", help="candidate IDs, e.g. c0042")
    p.add_argument("--input", required=True, help="number of the user input that says so")
    p = add("remove-source", cmd_remove_source, "take a source back out of sources/ and refs.bib (not while a chapter cites it)")
    p.add_argument("key")
    p.add_argument("--input", required=True, help="number of the user input that says so")
    p = add("add-chapter", cmd_add_chapter, "a chapter of an edited volume (handbook) as a source of its own; it shares "
                                            "the volume's full text")
    p.add_argument("volume", help="key of the edited volume")
    p.add_argument("--pages", required=True, help="printed pages of the chapter, e.g. 45-60")
    p.add_argument("--authors", required=True, help="authors of the chapter: 'Family, Given; Family, Given'")
    p.add_argument("--title", required=True, help="title of the chapter")
    p.add_argument("--doi", help="DOI of the chapter, if it has one")
    p.add_argument("--input", required=True, help="number of the user input that says so")
    p = add("rekey", cmd_rekey, "rename a citation key everywhere, also in the chapters")
    p.add_argument("old")
    p.add_argument("new")
    p.add_argument("--input", required=True, help="number of the user input that says so")
    p = add("confirm", cmd_confirm, "take selected complete candidates over into sources/")
    p.add_argument("--input", required=True, help="number of the user input with the selection")
    p.add_argument("selection", nargs="*", help="e.g. 1-8 10, all, c0004")
    p.add_argument("--reject", help="numbers the user explicitly does not want")
    p = add("import", cmd_import, "check own sources in own_sources/ and take them over")
    p.add_argument("--check-only", action="store_true", help="only check the pairs, no download or take-over")
    p.add_argument("--mailto", default="")
    p = add("decide", cmd_decide, "decision about a candidate: meta, version, pages")
    p.add_argument("kind", choices=("meta", "version", "pages"))
    p.add_argument("kid")
    p.add_argument("value", nargs="?")
    p.add_argument("--input", help="number of the user input with the answer (needed with a value)")
    p.add_argument("--mailto", default="")
    p = add("reading-check", cmd_reading, "reading sample: write the sample pages or store the verdicts")
    p.add_argument("action", choices=("pending", "sample", "verdict"))
    p.add_argument("kid", nargs="?")
    p.add_argument("--page", action="append", help="<pdf page>:readable|partial|unreadable[:reason]")
    p.add_argument("--mailto", default="")
    p = add("self-fetch", cmd_self_fetch, "put the checked citation into own_sources/; the user gets the PDF in the browser")
    p.add_argument("kid")
    p = add("fetch", cmd_fetch, "sources the user gets in the browser: list, open, drop")
    p.add_argument("action", choices=("list", "open", "drop"))
    p.add_argument("kid", nargs="?")
    p = add("check-doi", cmd_check_doi, "check a DOI in the registers")
    p.add_argument("doi")
    p.add_argument("--title", default="")
    p.add_argument("--author", default="")
    p.add_argument("--year", default=None)
    p.add_argument("--mailto", default="")
    p = add("resolve-meta", cmd_resolve_meta, "find the register entry for title, first author, year")
    p.add_argument("--title", required=True)
    p.add_argument("--author", default="")
    p.add_argument("--year", default=None)
    p.add_argument("--doi", default="")
    p.add_argument("--mailto", default="")
    p = add("check-isbn", cmd_check_isbn, "check an ISBN at the DNB / Open Library")
    p.add_argument("isbn")
    p.add_argument("--title", default="")
    p.add_argument("--author", default="")
    p.add_argument("--year", default=None)
    p = add("check-url", cmd_check_url, "check whether a link is reachable")
    p.add_argument("url")
    p = add("pdf-to-md", cmd_pdf_to_md, "convert a PDF with page markers (check tool)")
    p.add_argument("pdf")
    p.add_argument("md")
    p.add_argument("--offset", default=None)
    p = add("bib", cmd_bib, "read a BibTeX or RIS file and check the required fields")
    p.add_argument("file")
    add("refs", cmd_refs, "regenerate refs.bib from sources/*.bib")
    p = add("cite", cmd_cite, "show citations and markers of a chapter file")
    p.add_argument("file")
    p = add("claims", cmd_claims, "reconcile claims.csv with the chapters")
    p.add_argument("action", choices=("sync",))
    p.add_argument("chapter", nargs="?")
    p = add("find-quote", cmd_find_quote, "search a verbatim quote in the full text of a source")
    p.add_argument("key")
    p.add_argument("quote")
    p.add_argument("--page", help="cited page, e.g. '14', '14 f.', '14-16'")
    p = add("similarity", cmd_similarity, "find sentences that are too close to the original without quotation marks")
    p.add_argument("chapter", nargs="?")
    add("reports", cmd_reports, "regenerate selection list, literature list (reports/2_literature.md) and search log")
    p = add("openalex", cmd_openalex, "fallback and snowball search via OpenAlex (stores raw data)")
    p.add_argument("action", choices=("search", "snowball"))
    p.add_argument("text", nargs="+", help="search query or candidate/key")
    p.add_argument("--direction", default="references", choices=("references", "cited_by"))
    p.add_argument("--count", type=int, default=10)
    p = add("write-order", cmd_write_order, "the order in which the chapters are written; 'set' stores the user's")
    p.add_argument("action", nargs="?", choices=("show", "set"), default="show")
    p.add_argument("chapters", nargs="*", help="for set: all chapter IDs in the order to write them")
    p.add_argument("--input", default=None, help="for set: number of the user input this rests on")
    p = add("assign", cmd_assign, "assign sources to a chapter (03_outline/assignment.csv)")
    p.add_argument("chapter")
    p.add_argument("keys", nargs="+")
    p.add_argument("--remove", action="store_true", help="remove the assignment instead")
    p.add_argument("--input", required=True, help="number of the user input this rests on")
    p = add("save-extract", cmd_save_extract, "check the extractor's excerpts in the full text and save the extract")
    p.add_argument("key")
    p.add_argument("--file", required=True, help="JSON file in the project (e.g. _work/extract.json) or - for stdin")
    p = add("extracts", cmd_extracts, "state of the extracts of the sources assigned to a chapter")
    p.add_argument("chapter")
    add("latex", cmd_latex, "generate main.tex from the outline (preamble.tex is created once and never overwritten)")
    p = add("ai-log", cmd_ai_log, "record in logs/ai_log.md which sources a drafted chapter cites")
    p.add_argument("chapter")
    p.add_argument("--input", help="number of the user input this rests on")
    p = add("check-claims", cmd_check_claims, "step 5: reconcile claims and check what a script can check")
    p.add_argument("chapter", nargs="?")
    p = add("record-check", cmd_record_check, "store the checker's evidence; the script verifies it on the cited page")
    p.add_argument("--file", required=True, help="JSON file in the project (e.g. _work/check.json) or - for stdin")
    p = add("accept-claims", cmd_accept_claims, "the user confirms or rejects statements (rests on a logged input)")
    p.add_argument("--input", required=True)
    p.add_argument("--chapter")
    p.add_argument("--ids", help="claim IDs, comma separated")
    p.add_argument("--all", choices=checking.USER_DECIDES, help="all statements with this status (in --chapter)")
    p.add_argument("--reject", help="claim IDs the user rejects, comma separated")
    add("check-report", cmd_check_report, "regenerate 05_check/check_report.md")
    p = add("recheck-sources", cmd_recheck_sources, "check all sources with a DOI again for retractions")
    p.add_argument("--mailto", default="")
    p = add("followup-log", cmd_followup_log, "record a follow-up search in logs/followup_log.md")
    p.add_argument("chapter")
    p.add_argument("--claim", action="append", help="claim ID the search was for")
    p.add_argument("--query", action="append", help="query as run")
    p.add_argument("--taken", action="append", help="key of a source taken over")
    p.add_argument("--input")
    add("abstracts", cmd_abstracts, "abstracts from the registers for the complete candidates (short review)")
    p = add("profiles", cmd_profiles, "show search profiles; 'check <name>' compares raw answers with the profile")
    p.add_argument("action", nargs="?", choices=("list", "check"), default="list")
    p.add_argument("name", nargs="?")
    p.add_argument("--raw", action="append", help="raw file in 02_literature/raw/ (default: all of the profile)")
