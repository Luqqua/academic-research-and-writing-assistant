#!/usr/bin/env python3
"""Entry command "paper <subcommand> ...". Called via bin/paper or directly with python3."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from paper_lib import (  # noqa: E402
    __version__, candidates as cand, cli_sources, i18n, net, permissions, settings as cfg, snapshot as snap, sources, state as st, status,
)
from paper_lib.common import (  # noqa: E402
    PLUGIN_ROOT, PaperError, append_log, find_project, integrity_deviations, missing_sources, now_iso, plugin_data_dir, record_integrity,
    require_project,
)
from paper_lib.i18n import t  # noqa: E402
from paper_lib.init_project import init_project  # noqa: E402


def _print_json(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def cmd_init(args) -> int:
    from paper_lib.init_project import not_a_paper_folder
    if args.dir != "." and not_a_paper_folder(Path.cwd()):
        # no project in some other folder from a session in the home folder: the session must run in the project
        raise PaperError(t("err.init_not_own_folder", path=Path.cwd()))
    result = init_project(Path(args.dir), args.name, args.format, args.profiles, args.lang, force=args.force)
    if args.json:
        _print_json(result)
        return 0
    print(t("cli.init_done", path=result["project"]))
    print(t("cli.init_created", files=", ".join(result["created"])))
    if result["changed"]:
        print(t("cli.init_changed", files="; ".join(result["changed"])))
    return 0


def _evaluation_summary(ev: st.Evaluation) -> dict:
    also = status.next_also(ev)
    return {"steps": ev.steps, "chapters": ev.chapters, "reasons": ev.reasons, "next_command": status.next_command(ev),
            "next_also": {"command": also["command"], "why": also["why"]} if also else None,
            "outline_error": ev.outline_error, "removed_chapters": ev.removed_chapters}


def cmd_state(args) -> int:
    project = require_project()
    if args.action in ("check", "show"):
        ev = st.check(project)
        status.write(project, ev)
        summary = _evaluation_summary(ev)
        if args.json or args.action == "show":
            _print_json(summary)
            return 0
        for step in st.STEPS:
            print(f"{step} {st.step_name(step)}: {status.label(ev.steps[step])}")
        for key, reasons in ev.reasons.items():
            target = st.parse_target(key)
            if ev.status_of(target) == "outdated":
                print(t("cli.outdated_line", target=st.name(project, target, ev.chapter_list), reasons="; ".join(reasons)))
        if ev.outline_error:
            print(t("status.hint_outline_error", error=ev.outline_error))
        print(t("cli.next_command", cmd=summary["next_command"]))
        if summary["next_also"]:
            print(t("cli.next_also", **summary["next_also"]))
        return 0
    if not args.target:
        raise PaperError(t("err.target_missing"))
    target = st.parse_target(args.target)
    if args.action == "set":
        if not args.value:
            raise PaperError(t("err.status_missing"))
        st.set_status(project, target, args.value, args.input)
        print(f"{st.name(project, target)}: {status.label(args.value)}")
    elif args.action == "done":
        if st.mark_done(project, target, args.input).get("already_done"):
            print(t("cli.already_done", target=st.name(project, target), n=args.input))
            return 0
        print(f"{st.name(project, target)}: {status.label('done')}")
        if target.chapter is None and target.step in ("1", "3"):
            append_log(project.ai_log, t("log.ai_step", time=now_iso(), step=st.step_name(target.step),
                                         input=t("log.input_ref", n=args.input)))
        _refresh_latex(project, target)
        status.write(project)
        _step_note(project, target)
        return 0
    elif args.action == "accept":
        _, reasons = st.accept(project, target, args.reason or "", args.input)
        print(t("cli.accepted", target=st.name(project, target), reasons="; ".join(reasons)))
    status.write(project)
    return 0


def _step_note(project, target) -> None:
    """After an approval: is the step complete, where is its report, what comes next."""
    from paper_lib import stepreports
    ev = st.check(project)
    if ev.steps[target.step] == "done":
        print(stepreports.step_complete_note(target.step))
    else:
        also = status.next_also(ev)
        cmd = t("steprep.next_or", cmd=status.next_command(ev), also=also["command"], why=also["why"]) if also \
            else status.next_command(ev)
        print(t("steprep.chapter_note", file=stepreports.FILES[target.step], cmd=cmd))


def _refresh_latex(project, target) -> None:
    """main.tex follows the outline: renewed after step 3 and after every chapter approval (LaTeX projects)."""
    from paper_lib import writing
    if cfg.load_settings(project.project_md)["chapter_format"] != "latex" or not project.outline_md.is_file():
        return
    if target.step in ("3", "4"):
        try:
            res = writing.build_latex(project)
            print(t("cli.latex", n=len(res["chapters"])))
        except PaperError as exc:
            print(f"{t('cli.error')}: {exc}", file=sys.stderr)


def _setting_rows(values: dict) -> list:
    problems = cfg.validate(values)
    return [{"key": s.key, "value": values.get(s.key, ""), "section": s.section, "allowed": cfg.describe(s.key),
             "problem": problems.get(s.key)} for s in cfg.SPEC]


def cmd_set(args) -> int:
    project = require_project()
    values = cfg.load_settings(project.project_md)
    if not args.key or not args.value:
        rows = _setting_rows(values)
        if args.key:
            if args.key not in cfg.SPEC_BY_KEY:
                raise PaperError(t("err.setting_unknown", key=args.key))
            rows = [r for r in rows if r["key"] == args.key]
        if args.json:
            _print_json(rows)
            return 0
        section = None
        for r in rows:
            if r["section"] != section:
                section = r["section"]
                print(t(f"cli.section.{section}") + ":")
            print(f"  {r['key']}: {r['value'] or t('cli.empty')}    [{r['allowed']}]"
                  + (f"  {t('cli.error')}: {r['problem']}" if r["problem"] else ""))
        return 0
    value = " ".join(args.value)
    key = args.key
    if key in cfg.SPEC_BY_KEY and cfg.normalize(key, value) == values.get(key):
        print(t("cli.unchanged", key=key, value=values[key] or t("cli.empty")))
        return 0
    if key not in cfg.SPEC_BY_KEY:
        raise PaperError(t("err.setting_unknown", key=key))
    problem = cfg.check_value(key, cfg.normalize(key, value))
    if problem:                                      # the value first: an input does not make a wrong value right
        raise PaperError(f"{cfg.label(key)}: {problem}.")
    if args.via != "panel":
        # a setting is a decision of the user: typed in the panel (the gate refuses --via from Claude's Bash) or
        # resting on a logged input (earlier: Claude could switch Google Scholar on by itself)
        sources.require_input(project, args.input)
    if key in cfg.SPEC_BY_KEY and cfg.check_value(key, cfg.normalize(key, value)) is None:
        snap.snapshot(project, project.project_md)
    old, new = cfg.set_setting(project.project_md, key, value)
    if key == "ui_language":
        i18n.set_language(new)
    ref = t("log.via_panel") if args.via == "panel" else t("log.input_ref", n=args.input)
    append_log(project.decisions_md, t("log.setting_changed", time=now_iso(), key=key, old=old, new=new, input=ref))
    if key == "data_module" and new == "on":
        from paper_lib import data
        data.require_on(project)
        print(t("cli.data_on"))
    if key == "search_profiles":
        result = permissions.apply(project)
        if result["added"] or result["removed"]:
            print(t("cli.permissions", added=result["added"], removed=result["removed"]))
    reopened = changed = 0
    if key in ("min_relevance", "year_from", "year_to", "languages", "source_types"):
        changed = cand.apply_settings(project)   # the lists follow the new value
    elif key == "allowed_versions":
        reopened = changed = cand.reopen_version_exclusions(project)
    if changed:
        cli_sources._after_literature(project)   # selection list, literature list, search log
    ev = st.check(project)
    status.write(project, ev)
    print(f"{key}: {old or t('cli.empty')} → {new or t('cli.empty')}")
    if reopened:
        print(t("cli.versions_reopened", n=reopened))
    if cfg.SPEC_BY_KEY[key].section == cfg.CONTENT and ev.steps["1"] == "outdated":
        print(t("cli.content_outdated"))
    return 0


def cmd_status(args) -> int:
    project = require_project()
    text = status.write(project)
    if args.json:
        _print_json({"counters": status.counters(project), **_evaluation_summary(st.check(project))})
    else:
        print(text)
    return 0


def cmd_panel(args) -> int:
    from paper_lib import panel
    _print_json(panel.build())
    return 0


def cmd_open(args) -> int:
    """Opens a file of the project with the computer's default app, or shows it in its folder (--reveal).
    Only paths inside the project; used by the panel's "Open file" and "Show folder" buttons."""
    import subprocess
    project = require_project()
    path = (project.root / args.path).resolve() if not Path(args.path).is_absolute() else Path(args.path).resolve()
    if not (path == project.root or str(path).startswith(str(project.root) + os.sep)) or not path.exists():
        raise PaperError(t("err.open_outside", path=args.path))
    if platform.system() == "Darwin":
        command = ["open", "-R", str(path)] if args.reveal else ["open", str(path)]
    else:
        command = ["xdg-open", str(path.parent if args.reveal and path.is_file() else path)]
    try:
        r = subprocess.run(command, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PaperError(t("err.open_failed", path=project.rel(path), error=exc))
    if r.returncode != 0:
        raise PaperError(t("err.open_failed", path=project.rel(path), error=(r.stderr or "").strip()[:200]))
    print(t("panel.opened"))
    return 0


def cmd_snapshot(args) -> int:
    project = require_project()
    result = snap.snapshot(project, Path(args.file).resolve())          # files of this project only
    print(t("cli.backed_up", file=project.rel(result)) if result else t("cli.nothing_to_back_up", file=args.file))
    return 0


def cmd_versions(args) -> int:
    project = require_project()
    versions = snap.list_versions(project, Path(args.file).resolve() if args.file else None)
    if not versions:
        print(t("cli.no_backups"))
        return 0
    for v in versions:
        print(f"{snap.label(project, v)}  ->  {project.rel(snap.original_path(project, v))}")
    return 0


def cmd_restore(args) -> int:
    project = require_project()
    # putting an older version back is a decision of the user (earlier: it ran without any input)
    item = sources.require_input(project, args.input)
    target = snap.restore(project, Path(args.backup))
    append_log(project.decisions_md, t("log.restored", time=now_iso(), file=project.rel(target), backup=args.backup,
                                       n=args.input, text=str(item.get("text", ""))[:120]))
    print(t("cli.restored", file=project.rel(target)))
    status.write(project)
    return 0


def cmd_integrity(args) -> int:
    from paper_lib.common import register_sources
    project = require_project()
    register_sources(project.root)                   # projects from before the register knew the sources
    changed = integrity_deviations(project.root)
    if args.accept:
        if not changed:
            print(t("cli.integrity_ok"))
            return 0
        if not args.reason:
            raise PaperError(t("err.reason_missing"))
        # the user must have agreed after the change happened (it is the change they take over)
        from paper_lib.inputs import file_time, newest
        sources.require_input(project, args.input, after=newest(file_time(project.root / rel) for rel in changed),
                              what=", ".join(changed))
        record_integrity(project.root, changed)
        append_log(project.decisions_md, t("log.integrity_accepted", time=now_iso(), files=", ".join(changed),
                                           reason=args.reason, input=t("log.input_ref", n=args.input)))
        status.write(project)
        print(t("cli.integrity_accepted", files=", ".join(changed)))
        return 0
    missing = missing_sources(project.root)
    if args.json:
        _print_json({"changed_outside": [r for r in changed if r not in missing], "missing": missing})
    else:
        if missing:
            print(t("cli.integrity_missing", files=", ".join(missing)))
        rest = [r for r in changed if r not in missing]
        if rest or not missing:
            print(t("cli.integrity_changed", files=", ".join(rest)) if rest else t("cli.integrity_ok"))
    return 0


def cmd_permissions(args) -> int:
    project = require_project()
    result = permissions.apply(project)
    status.write(project)
    print(t("cli.permissions", added=result["added"], removed=result["removed"]))
    return 0


def cmd_setup(args) -> int:
    from paper_lib import setup
    progress = lambda line: print(line, file=sys.stderr)   # noqa: E731
    if args.action in ("check", "plan"):
        result = setup.check()
        result["keys"] = setup.search_keys()
        if args.json:
            _print_json(result)
            return 0
        for line in setup.key_lines(result["keys"]):
            print(line)                                    # first: a cut-off listing (head) must not hide the key
        for c in result["components"]:
            mark = "✓" if c["installed"] else ("•" if c["recommended"] else "○")
            print(f"{mark} {c['label']}: {c['state']}")
            if not c["installed"]:
                print("    " + t("setup.component_line", purpose=c["purpose"], size=c["size"], source=c["source"]))
        missing = [c["label"] for c in result["components"] if c["recommended"] and not c["installed"]]
        print(t("setup.todo", steps=", ".join(missing)) if missing else t("setup.all_done"))
        from paper_lib.i18n import language
        print(t("setup.requirements", url=result.get("requirements_url") or setup.requirements_url(language())))
        return 0
    if args.action == "install":
        if not args.items:
            raise PaperError(t("err.setup_component", items="-", allowed=", ".join(setup.COMPONENTS)))
        result = setup.install(args.items, progress)
        if args.json:
            _print_json(result)
            return 0
        for r in result["results"]:
            print(t(f"setup.result.{r['result']}", label=r["label"], error=r.get("error", "")))
        if result["reload_servers"]:
            print(t("setup.reload_note"))
        print(t("setup.finished_next_project") if find_project() else t("setup.finished_next_init"))
        return 0 if all(r["result"] != "failed" for r in result["results"]) else 1
    if args.action == "python":
        return setup.install_python(force=args.force)
    if args.action == "venv":
        result = setup.create_venv(progress)
        line = t("setup.venv_done", version=result["pdf_reader"], path=result["venv"])
    elif args.action == "data":
        result = setup.install_data_packages(progress)
        line = t("setup.data_done", packages=", ".join(result["packages"]))
    elif args.action == "word":
        result = setup.install_pandoc(progress)
        line = t("setup.word_done", version=result["pandoc"])
    elif args.action == "pdf":
        present = setup.pdf_engine()
        if present == "latexmk" and not args.force:
            result, line = {"engine": present, "installed": False}, t("setup.pdf_present")
        else:
            result = setup.install_pdf_tools(progress)
            line = t("setup.pdf_done", path=result["tectonic"])
    elif args.action == "node":
        present = setup.find_node()
        if present and not args.force:
            result, line = {"node": present, "installed": False}, t("setup.node_present", node=present)
        else:
            result = setup.install_node(progress)
            line = t("setup.node_done", version=result["version"], path=result["node"])
    else:
        if not args.items:
            raise PaperError(t("err.profile_name_missing"))
        result = setup.probe(args.items[0], " ".join(args.query or []), args.n, cli_sources.free_path(args.save, write=True) if args.save else None)
        if args.json:
            _print_json(result)
            return 0
        print(t("setup.probe_tools", server=result["server"], n=len(result["tools"])))
        if result["missing_tools"]:
            print(t("setup.probe_missing", tools=", ".join(result["missing_tools"])))
        if result["unknown_tools"]:
            print(t("setup.probe_unknown", tools=", ".join(result["unknown_tools"])))
        if "hits" in result:
            if result["error"]:
                print(t("setup.probe_error", error=result["error"]))
            print(t("setup.probe_hits", n=result["hits"], tool=result["search_tool"]))
            for key, n in result["fields"].items():
                print(f"  {key}: {n}/{result['hits']}")
        return 0
    if args.json:
        _print_json(result)
    else:
        print(line)
    return 0


def cmd_export(args) -> int:
    from paper_lib import export
    project = require_project()
    if args.check:
        problems = export.preflight(project)
        if args.json:
            _print_json(problems)
        else:
            print("\n".join(f"- {p}" for p in problems) if problems else t("cli.export_ready"))
            from paper_lib import settings as cfg
            if cfg.ai_disclosure_required(project.project_md):     # no obstacle, but never left unsaid
                print(t("export.ai_disclosure_reminder", rules=cfg.ai_rules(project.project_md)[:200].rstrip(". ")))
        return 0
    if not args.format:
        raise PaperError(t("err.export_format", fmt=""))
    result = export.export(project, args.format, args.draft, contribution=args.contribution,
                           data_appendix=not args.no_data_appendix)
    if args.json:
        _print_json(result)
        return 0
    print(t("cli.exported", file=result["file"]))
    if result.get("contribution"):
        print(t("cli.exported", file=result["contribution"]))
    if result["draft"] and result["problems"]:
        print(t("cli.export_draft_problems", n=len(result["problems"])))
    for w in result.get("warnings") or []:
        print(f"  {w}")
    if result.get("ai_note"):
        print(result["ai_note"])
    return 0


def cmd_report(args) -> int:
    """The step reports in reports/: renew them, or export one (Word; the literature list also as BibTeX)."""
    from paper_lib import csvio, litlist, reportexport, stepreports
    project = require_project()
    status.write(project)                          # what the files say now
    if csvio.read_rows(project.candidates_csv):
        litlist.write(project)
    if args.action == "write":
        files = [f for s, f in sorted(stepreports.FILES.items()) if (project.root / f).is_file()]
        if args.json:
            _print_json(files)
        else:
            print(t("cli.reports_written", files=", ".join(files) or t("cli.reports_none")))
        return 0
    if not args.step:
        raise PaperError(t("err.report_step", step=""))
    result = reportexport.export(project, args.step, args.format)
    message = t("cli.report_exported", file=result["file"])
    if args.json:
        _print_json({**result, "message": message})
    else:
        print(message)
    return 0


def cmd_doctor(args) -> int:
    data = plugin_data_dir()
    info = {
        "plugin_version": __version__,
        "plugin_folder": str(PLUGIN_ROOT),
        "python": platform.python_version(),
        "python_path": sys.executable,
        "data_folder": str(data) if data else None,
        "setup_done": bool(status.setup_done()),
        "node_in_path": shutil.which("node"),
        "https": net.tls_status(),
        "pdf_environment": _venv_python() or "-",
        "ui_language": i18n.language(),
    }
    try:                                            # written by the SessionStart hook (hook_events.record_runtime)
        runtime = json.loads((data / "logs" / "runtime.json").read_text(encoding="utf-8")) if data else {}
    except (OSError, ValueError):
        runtime = {}
    info["hooks_python"] = runtime.get("python")
    info["hooks_path"] = runtime.get("path")
    info["hooks_checked"] = runtime.get("time")
    if args.json:
        _print_json(info)
        return 0
    for key, value in info.items():
        if isinstance(value, bool):
            value = t("doctor.yes") if value else t("doctor.no")
        print(f"{t(f'doctor.{key}')}: {value if value not in (None, '') else '–'}")
    print(t("doctor.hint"))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="paper", description="Commands of the 'paper' plugin.")
    parser.add_argument("--json", action="store_true", help="output as JSON")
    parser.add_argument("--lang", choices=i18n.supported(), help="language of the output (default: project setting)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="create a new project")
    p.add_argument("--name", required=True)
    p.add_argument("--format", choices=("latex", "markdown"), default="latex")
    p.add_argument("--profiles", default=None, help="search profiles, comma separated (default: scholarmcp, econbiz, openalex; core too with a CORE key)")
    p.add_argument("--dir", default=".")
    p.add_argument("--force", action="store_true", help="create the project in a non-empty folder too")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("state", help="check and change the state")
    p.add_argument("action", choices=("check", "show", "set", "done", "accept"))
    p.add_argument("target", nargs="?")
    p.add_argument("value", nargs="?")
    p.add_argument("--input", help="number of the user input this rests on")
    p.add_argument("--reason")
    p.set_defaults(func=cmd_state)

    p = sub.add_parser("set", help="check and change a setting in project.md; without arguments show all")
    p.add_argument("key", nargs="?")
    p.add_argument("value", nargs="*", help='new value; empty value as ""')
    p.add_argument("--input", help="number of the user input this rests on")
    p.add_argument("--via", choices=("panel",), help="changed by the user in the panel (noted in decisions.md)")
    p.set_defaults(func=cmd_set)

    p = sub.add_parser("panel", help="data for the panel beside the chat (always JSON)")
    p.set_defaults(func=cmd_panel)

    p = sub.add_parser("open", help="open a project file with the default app (--reveal: show it in its folder)")
    p.add_argument("path")
    p.add_argument("--reveal", action="store_true")
    p.set_defaults(func=cmd_open)

    p = sub.add_parser("status", help="generate and show STATUS.md")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("snapshot", help="back up a file to _versions/")
    p.add_argument("file")
    p.set_defaults(func=cmd_snapshot)

    p = sub.add_parser("versions", help="list backups")
    p.add_argument("file", nargs="?")
    p.set_defaults(func=cmd_versions)

    p = sub.add_parser("restore", help="restore a backup (as 'paper versions' names it)")
    p.add_argument("backup")
    p.add_argument("--input", required=True, help="number of the user input that says so")
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("integrity", help="protected files changed outside the plugin; --accept takes them over")
    p.add_argument("--accept", action="store_true")
    p.add_argument("--reason")
    p.add_argument("--input", help="number of the user input this rests on")
    p.set_defaults(func=cmd_integrity)

    p = sub.add_parser("permissions", help="update the permission rules in .claude/settings.json")
    p.set_defaults(func=cmd_permissions)

    p = sub.add_parser("setup",
                       help="set up this computer once: check | plan | install <components> | python | venv | node | "
                            "probe <profile> | data | word | pdf")
    p.add_argument("action", choices=("check", "plan", "install", "python", "venv", "node", "probe", "data", "word",
                                      "pdf"))
    p.add_argument("items", nargs="*", help="for install: components (python pdf node word pdf_export data); "
                                            "for probe: search profile of a bundled server (scholarmcp, econbiz, openalex, core)")
    p.add_argument("--query", nargs="+", help="for probe: run one search with these words")
    p.add_argument("--n", type=int, default=3, help="for probe: number of hits")
    p.add_argument("--save", help="for probe: store the raw answer in this file")
    p.add_argument("--force", action="store_true",
                   help="for python / node / pdf: install even if it (or a suitable Node / TeX installation) exists")
    p.set_defaults(func=cmd_setup)

    p = sub.add_parser("export", help="export into 06_export/: pdf | word | overleaf (--check: what is still missing)")
    p.add_argument("format", nargs="?", choices=("pdf", "word", "overleaf"))
    p.add_argument("--draft", action="store_true", help="export although not every chapter is checked (marked as draft)")
    p.add_argument("--check", action="store_true", help="only list what stands against a final export")
    p.add_argument("--contribution", action="store_true",
                   help="also write the statement of own contribution beside the export (<name>_contribution.md)")
    p.add_argument("--no-data-appendix", action="store_true",
                   help="leave out the appendix 'Data sources' (origin of the data of own analyses)")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("report", help="the step reports in reports/: write | export <step> --format word|bib")
    p.add_argument("action", choices=("write", "export"))
    p.add_argument("step", nargs="?", help="1-5")
    p.add_argument("--format", default="word", choices=("word", "bib"),
                   help="word (needs Pandoc) or bib (only step 2, the literature list)")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("doctor", help="check the environment")
    p.set_defaults(func=cmd_doctor)

    cli_sources.register_commands(sub)
    from paper_lib import cli_data
    cli_data.register(sub)
    return parser


def _venv_python():
    """Python of the plugin environment (with pypdfium2), see setup.venv_python."""
    from paper_lib.setup import venv_python
    found = venv_python()
    return str(found) if found else None


def _ensure_pdf_python(command: str, argv) -> None:
    """Run commands with PDF processing in the plugin environment if pypdfium2 is missing here."""
    if command not in cli_sources.NEEDS_PDF or os.environ.get("PAPER_IN_VENV"):
        return
    try:
        import pypdfium2  # noqa: F401
        return
    except ImportError:
        pass
    venv = _venv_python()
    # The Python file of a venv is usually only a link; what counts is the environment (sys.prefix).
    if venv and Path(sys.prefix).resolve() != Path(venv).parent.parent.resolve():
        os.environ["PAPER_IN_VENV"] = "1"
        os.execv(venv, [venv, str(Path(__file__).resolve()), *argv])


def _choose_language(args) -> None:
    if args.lang:
        i18n.set_language(args.lang)
        return
    root = find_project()
    if root is not None:
        try:
            i18n.set_language(cfg.load_settings(root / "project.md").get("ui_language"))
        except PaperError:
            pass                                    # the command itself names the unreadable project.md


def main(argv=None) -> int:
    parser = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    for flag in ("--json",):                        # global flags may also follow the subcommand
        if flag in argv:
            argv.remove(flag)
            argv.insert(0, flag)
    if "--lang" in argv[1:]:
        i = argv.index("--lang")
        if i + 1 < len(argv):
            pair = argv[i:i + 2]
            del argv[i:i + 2]
            argv[0:0] = pair
    args = parser.parse_args(argv)
    _choose_language(args)
    _ensure_pdf_python(args.command, argv)
    try:
        return args.func(args)
    except PaperError as exc:
        print(f"{t('cli.error')}: {exc}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, SystemExit):
        raise
    except Exception:                                # an error in the plugin itself: no traceback for the user
        log = _log_internal_error(argv)
        command = f"paper {args.command}"
        print(t("cli.internal_error", command=command, log=log) if log else
              t("cli.internal_error_nolog", command=command), file=sys.stderr)
        return INTERNAL_ERROR


INTERNAL_ERROR = 70                                  # named in the skills: tell the user, stop, never patch the plugin


def _log_internal_error(argv) -> str:
    """Appends the traceback to <plugin data>/logs/cli.log (local only). Returns the path or ""."""
    from paper_lib.common import log_crash
    return log_crash(f"paper {' '.join(argv)}")


if __name__ == "__main__":
    sys.exit(main())
