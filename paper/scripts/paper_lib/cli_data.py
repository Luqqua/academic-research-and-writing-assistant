"""Subcommands 'paper data ...' of the own analyses (beta, off by default) and 'paper contribution'."""

from __future__ import annotations

from . import data, status
from .cli_sources import _out
from .common import PaperError, read_text, require_project
from .i18n import t


def cmd_data(args) -> int:
    project = require_project()
    action = args.action
    if action == "list":
        data.require_on(project)
        rows = data.overview(project)
        lines = []
        for r in rows:
            label = t(f"data.state.{r['state']}")
            where = t("cli.data_in_chapters", chapters=", ".join(r["chapters"])) if r["chapters"] else \
                t("cli.data_dropped_why", reason=r["dropped"]) if r["dropped"] else ""
            lines.append(f"{r['a_id']}: {label} – {r['title']}" + (f" ({where})" if where else ""))
        return _out(args, rows, lines or [t("cli.data_none")])
    if action == "describe":
        res = data.describe(project, args.name)
        lines = []
        for f in res:
            lines.append(t("cli.data_file", file=f["file"], rows=f["rows"], cols=len(f["columns"])))
            for c in f["columns"]:
                if c["kind"] == "number":
                    extra = f"mean {c['mean']}, sd {c['sd']}" + (f", min {c['min']}, max {c['max']}" if "min" in c else "")
                elif c["kind"] == "category":
                    extra = ", ".join(f"{k} ({n})" for k, n in c.get("top", []))
                    extra += (", " if extra else "") + t("cli.data_other", n=c["other"]) if c.get("other") else ""
                elif c["kind"] == "free_text" and c.get("top"):        # no details about persons: shown
                    extra = ", ".join(f"{k} ({n})" for k, n in c["top"]) + " " + t("cli.data_more", n=c["unique"])
                elif c["kind"] == "free_text":
                    extra = t("cli.data_free_text", n=c["count"])
                else:
                    extra = ""
                lines.append(f"  {c['name']} [{c['kind']}] missing {c['missing']}" + (f": {extra}" if extra else ""))
        return _out(args, res, lines or [t("cli.data_no_files")])
    if action == "results":
        data.require_on(project)
        res = data.approved_results(project)
        if args.name:
            res = {k: v for k, v in res.items() if k == args.name}
        lines = [f"\\result{{{a}}}{{{n}}} = {r['value']} ({r.get('label', '')})" for a, rs in sorted(res.items())
                 for n, r in sorted(rs.items())]
        # tables and figures to place with [TABLE|FIGURE: a/n] (earlier: there was no way to)
        for a_id in sorted(res):
            for name in sorted(data.object_names(project, {a_id: res[a_id]})):
                info = data.object_info(project, a_id, "ref", name)
                marker = "TABLE" if info["kind"] == "table" else "FIGURE"
                lines.append(f"[{marker}: {a_id}/{name}] {info['caption']}".rstrip())
        return _out(args, res, lines or [t("cli.data_no_results")])
    if action == "fetch":
        from . import opendata
        if not args.name or not args.dataset:
            raise PaperError(t("err.opendata_usage"))
        filters: dict = {}
        for item in args.filter or []:
            key, _, value = item.partition("=")
            filters.setdefault(key.strip(), []).extend(v.strip() for v in value.split(",") if v.strip())
        res = opendata.fetch(project, args.name, args.dataset, filters=filters, since=args.since or "",
                             until=args.until or "", countries=[c.strip() for c in (args.countries or "").split(",")
                                                                 if c.strip()],
                             years=args.years or "", name=args.save_as or "")
        return _out(args, res, [t("cli.data_fetched", file=res["file"], rows=res["rows"]), res["source"]["cite"],
                                t("cli.data_fetched_key", key=res["source"]["key"])])
    if action == "sources":
        from . import datasources
        data.require_on(project)
        recs = datasources.all_sources(project)
        lines = [t("cli.data_source_line", key=k, title=r["title"], retrieved=r["retrieved"],
                   files=", ".join(sorted(r["files"])), personal=t(f"data.personal.{r['personal']}"))
                 for k, r in sorted(recs.items())]
        unrecorded = sorted(set(data.data_files(project)) - set(datasources.source_of_file(project)))
        if unrecorded:
            lines.append(t("cli.data_sources_unrecorded", files=", ".join(unrecorded)))
        return _out(args, {"sources": recs, "unrecorded": unrecorded}, lines or [t("cli.data_sources_none")])
    if action == "source":
        from . import datasources
        if not args.name:
            raise PaperError(t("err.data_source_key", key=""))
        rec = datasources.record(project, args.name, [f.strip() for f in (args.files or "").split(",") if f.strip()],
                                 title=args.title or "", author=args.author or "", year=args.year or "",
                                 url=args.url or "", retrieved=args.retrieved or "", filters=args.filters or "",
                                 personal=args.personal or "", user_input=_input(args), license=args.license or "",
                                 version=args.data_version or "")
        status.write(project)
        return _out(args, rec, [t("cli.data_source_recorded", key=rec["key"], files=", ".join(sorted(rec["files"])))])
    if action == "proposal":
        if args.decision not in ("yes", "no") or not args.text:
            raise PaperError(t("err.data_proposal"))
        data.log_proposal(project, args.text, args.decision == "yes", _input(args))
        return _out(args, {"logged": True}, [t("cli.data_proposal_logged")])
    if not args.name:
        raise PaperError(t("err.data_id_missing"))
    if action == "assign":
        res = data.assign(project, args.name, [c.strip() for c in (args.chapters or "").split(",") if c.strip()],
                          _input(args))
        status.write(project)
        return _out(args, res, [t("cli.data_assigned", a_id=args.name, chapters=", ".join(res["chapters"]),
                                  on=t(f"data.judged.{res['judged']}"))])
    if action == "drop":
        res = data.drop(project, args.name, args.reason or "", _input(args))
        status.write(project)
        lines = [t("cli.data_dropped", a_id=args.name)]
        if res["used_in"]:                     # dropped after writing: these chapters still refer to it
            lines.append(t("cli.data_dropped_used", chapters=", ".join(res["used_in"])))
        return _out(args, res, lines)
    if action == "explain":
        res = data.explain(project, args.name)
        lines = [f"- **{m['name']}**: {m['what']} {m['limits']}" for m in res]
        return _out(args, res, lines or [t("cli.data_no_methods")])
    if action == "new":
        path = data.new(project, args.name, args.title or args.name)
        status.write(project)
        return _out(args, {"folder": project.rel(path)}, [t("cli.data_new", folder=project.rel(path))])
    if action == "approve-plan":
        data.approve_plan(project, args.name, _input(args))
        status.write(project)
        return _out(args, {"a_id": args.name}, [t("cli.data_plan_approved", a_id=args.name)])
    if action == "check":
        data.require_on(project)
        problems = data.check_script(read_text(data.folder(project, args.name) / "analysis.py"))
        return _out(args, problems, [t("cli.data_script_ok")] if not problems else problems)
    if action == "run":
        record = data.run(project, args.name)
        status.write(project)
        blocked = [t("cli.data_blocked", items="; ".join(record["blocked"]))] if record["blocked"] else []
        from . import datasources                     # said at once, not only at the approval
        blocked += [t("cli.data_source_hint", problems="; ".join(p))
                    for p in [datasources.file_problems(project, record.get("data") or {})] if p]
        if record["status"] != "ok":
            raise PaperError("\n".join([t("err.data_run", a_id=args.name, error=record["error"])] + blocked))
        return _out(args, record, [t("cli.data_ran", a_id=args.name, n=len(record["results"]),
                                     outputs=", ".join(record["outputs"]) or "-")] + blocked)
    if action == "approve":
        res = data.approve(project, args.name, _input(args))
        status.write(project)
        lines = [t("cli.data_approved", a_id=args.name, n=len(res["results"]))]
        if data.step_status(project) == "done":          # the step "Data" is complete: say so, as for every step
            from . import stepreports
            lines.append(stepreports.step_complete_note(data.STEP))
        return _out(args, res, lines)
    raise PaperError(t("err.data_action", action=action))


def _input(args) -> str:
    if not args.input:
        raise PaperError(t("err.data_input"))
    from .common import find_project, Project
    from .sources import require_input
    root = find_project()
    if root is not None:
        require_input(Project(root), args.input)
    return str(args.input)


def cmd_contribution(args) -> int:
    from . import contribution
    project = require_project()
    rel = contribution.write(project)
    text = contribution.build(project)
    return _out(args, {"file": rel, "text": text}, [t("cli.contribution", file=rel)])


def register(sub) -> None:
    p = sub.add_parser("data", help="own analyses (beta): list | describe | new | approve-plan | check | run | approve "
                                    "| results | explain | fetch | proposal | source | sources | assign | drop")
    p.add_argument("action", choices=("list", "describe", "new", "approve-plan", "check", "run", "approve", "results",
                                       "explain", "fetch", "proposal", "source", "sources", "assign", "drop"))
    p.add_argument("name", nargs="?", help="analysis ID (a_...); for describe a file in 07_data/raw_data/; "
                                          "for fetch the provider (eurostat, worldbank); for source the citation key")
    p.add_argument("dataset", nargs="?", help="for fetch: Eurostat dataset code or World Bank indicator code")
    p.add_argument("--title", help="for new: short title of the analysis; for source: title of the data set")
    p.add_argument("--files", help="for source: the files in 07_data/raw_data/ of this data source, comma separated")
    p.add_argument("--author", help="for source: who publishes the data (an organisation, or 'Family, Given')")
    p.add_argument("--year", help="for source: year of the data set (as its publisher asks to cite it)")
    p.add_argument("--url", help="for source: web address of the data set")
    p.add_argument("--retrieved", help="for source: date of the download, YYYY-MM-DD")
    p.add_argument("--filters", help="for source: what was selected before the download, in words")
    p.add_argument("--license", help="for source: licence of the data, if stated")
    p.add_argument("--data-version", dest="data_version", help="for source: version of the data set, if stated")
    p.add_argument("--personal", choices=("yes", "no"), help="for source: does the data hold details about persons "
                                                           "(the user's answer)")
    p.add_argument("--input", help="number of the user input the approval rests on")
    p.add_argument("--filter", action="append", help="for fetch eurostat: dimension=code[,code], e.g. geo=DE,FR")
    p.add_argument("--since", help="for fetch eurostat: first period, e.g. 2015")
    p.add_argument("--until", help="for fetch eurostat: last period")
    p.add_argument("--countries", help="for fetch worldbank: ISO codes, comma separated, e.g. DEU,FRA")
    p.add_argument("--years", help="for fetch worldbank: 2010:2020")
    p.add_argument("--as", dest="save_as", help="for fetch: file name in 07_data/raw_data/ (without .csv)")
    p.add_argument("--chapters", help="for assign (step 3): the chapter IDs the analysis belongs to, comma separated")
    p.add_argument("--reason", help="for drop (step 3): why the analysis adds nothing to the research question")
    p.add_argument("--decision", choices=("yes", "no"), help="for proposal: the user's decision")
    p.add_argument("--text", help="for proposal: what was proposed (data, method, use) in one sentence")
    p.set_defaults(func=cmd_data)

    p = sub.add_parser("contribution", help="statement of own contribution: who decided, wrote and computed what "
                                            "(logs/contribution.md)")
    p.set_defaults(func=cmd_contribution)

