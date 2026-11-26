"""Own analyses (beta, off by default; formerly the data module, stage 1): analyses of the user's own data.

07_data/raw_data/              the user's data; only scripts read it (Claude does not, see gates)
07_data/analyses/<a_id>/       plan.md, analysis.py, report.md (written by Claude),
                               results.json, run.json, tables/, figures/ (written only by the run)
07_data/results.tex            generated: values of approved analyses for \\result{a_id}{name}

One pass per analysis: describe the data -> plan (user approves) -> analysis.py -> 'paper data run' -> report ->
user approves. If data or script change after the approval, the analysis is outdated and its results are no
longer accepted in chapters.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

from . import settings as cfg, state as st
from .common import PLUGIN_ROOT, PaperError, Project, append_log, load_json, now_iso, now_precise, \
    plugin_data_dir, read_text, save_json, sha256_file, sha256_text, write_text_atomic
from .i18n import t

A_ID = re.compile(r"^a_[a-z0-9_]+$")
PACKAGES = ("pandas==2.3.3", "numpy==2.3.5", "scipy==1.16.3", "statsmodels==0.14.5", "matplotlib==3.10.0",
            "openpyxl==3.1.5")                                # tested together (statsmodels 0.14.4 fails with scipy 1.16+)
RUN_TIMEOUT = 600
DATA_DIR = "07_data"
RAW = "07_data/raw_data"
ANALYSES = "07_data/analyses"
RESULTS_TEX = "07_data/results.tex"

ALLOWED_IMPORTS = {"paper_stats", "math", "statistics", "numpy", "pandas", "scipy", "statsmodels", "matplotlib"}
FORBIDDEN_CALLS = {"open", "eval", "exec", "compile", "__import__", "input", "print", "globals", "locals", "vars",
                   "breakpoint", "getattr", "setattr", "delattr", "exit", "quit"}
FORBIDDEN_ATTRS = {"to_csv", "to_excel", "to_pickle", "to_parquet", "to_json", "to_sql", "to_clipboard", "to_html",
                   "to_latex", "to_markdown", "savefig", "read_csv", "read_excel", "read_table", "read_json",
                   "read_pickle", "read_parquet", "read_sql", "read_html", "read_clipboard", "system", "popen",
                   "remove", "unlink", "rmtree", "write_text", "write_bytes", "loadtxt", "genfromtxt", "save", "load",
                   "fromfile", "tofile", "memmap", "DataSource", "imread", "imsave", "urlopen",
                   # modules reachable as attributes of the allowed libraries (e.g. pd.io.common.os)
                   "os", "sys", "io", "subprocess", "socket", "shutil", "builtins", "importlib", "ctypes", "pathlib",
                   "Path", "urllib", "request", "tempfile", "pickle", "marshal", "glob", "runpy", "threading"}
# pandas and numpy have many read_* and to_* functions; reading goes through ps.load, writing through ps.table and
# ps.figure. These to_* only convert in memory (to_string and to_records turn rows into text: not allowed;
# paper_stats also refuses a result or table that repeats an answer or a row of the raw data).
IN_MEMORY_TO = {"to_numpy", "to_list", "to_dict", "to_frame", "to_series", "to_datetime", "to_numeric",
                "to_timedelta", "to_period", "to_timestamp", "to_flat_index", "to_pydatetime", "to_offset"}
RUNNER = PLUGIN_ROOT / "scripts" / "run_analysis.py"


# ---------------------------------------------------------------- basics

def enabled(project: Project) -> bool:
    return cfg.load_settings(project.project_md).get("data_module") == "on"


def require_on(project: Project) -> None:
    if not enabled(project):
        raise PaperError(t("err.data_off"))
    for rel in (RAW, ANALYSES):
        (project.root / rel).mkdir(parents=True, exist_ok=True)


def folder(project: Project, a_id: str) -> Path:
    if not A_ID.match(a_id):
        raise PaperError(t("err.data_id", a_id=a_id))
    return project.root / ANALYSES / a_id


def _python() -> Path:
    from .setup import venv_python
    py = venv_python()
    if py is None:
        raise PaperError(t("err.data_no_venv"))
    return py


def _state(project: Project) -> dict:
    return st.load(project).setdefault("analyses", {})


def _save_entry(project: Project, a_id: str, **changes) -> None:
    state = st.load(project)
    state.setdefault("analyses", {}).setdefault(a_id, {}).update(changes)
    st.save(project, state)


# ---------------------------------------------------------------- describe, new, plan

DATA_SUFFIXES = (".csv", ".tsv", ".txt", ".xlsx", ".xlsm", ".xls")
METHODS = ("describe", "crosstab", "correlation", "correlation_spearman", "ttest_welch", "ttest", "chi2", "ols", "logit",
           "likert", "cronbach_alpha", "mann_whitney", "anova", "factor_analysis")


def explain(project: Project, a_id: str) -> List[Dict[str, str]]:
    """The methods the last run used, each in plain words with its requirements and limits, in the language of
    the paper: a building block for the report and the methods chapter (Claude cites it only with evidence)."""
    from .i18n import tl
    require_on(project)
    path = folder(project, a_id)
    if not (path / "run.json").is_file():
        raise PaperError(t("err.data_not_run", a_id=a_id))
    lang = cfg_language(project)
    out = []
    for name in load_json(path / "run.json").get("methods", []):
        if name in METHODS:
            out.append({"method": name, "name": tl(lang, f"method.{name}.name"), "what": tl(lang, f"method.{name}.what"),
                        "limits": tl(lang, f"method.{name}.limits")})
    return out


def cfg_language(project: Project) -> str:
    """The language of the paper if the plugin has texts in it, else English."""
    from .i18n import supported
    lang = cfg.load_settings(project.project_md).get("thesis_language", "")
    return lang if lang in supported() else "en"


def log_proposal(project: Project, text: str, accepted: bool, user_input: str) -> None:
    """A proposal of an own analysis (by Claude in steps 1 or 3) and the user's decision, in decisions.md and the AI log.
    Only while own analyses are on: Claude proposes none otherwise (earlier: step 1 proposed an analysis
    with the module off, and the user switched it on in the panel by guesswork)."""
    if not enabled(project):
        raise PaperError(t("err.data_proposal_off"))
    line = t("log.data_proposal", time=now_iso(), text=text[:300],
             decision=t("log.proposal_accepted") if accepted else t("log.proposal_declined"), n=user_input)
    append_log(project.decisions_md, line)
    append_log(project.ai_log, line)


def data_files(project: Project) -> List[str]:
    """The data files in 07_data/raw_data/ (tables, and the unchanged answers the plugin fetched)."""
    raw = project.root / RAW
    if not raw.is_dir():
        return []
    return sorted(p.name for p in raw.iterdir() if p.is_file() and not p.name.startswith(".")
                  and not p.name.endswith(".source.json") and p.suffix.lower() in DATA_SUFFIXES + (".json",))


def describe(project: Project, name: Optional[str] = None) -> List[dict]:
    """Variables, types, missing values and simple statistics of the data files (no rows)."""
    require_on(project)
    raw = project.root / RAW
    files = [raw / name] if name else sorted(p for p in raw.iterdir() if p.is_file() and not p.name.startswith(".")
                                             and p.suffix.lower() in DATA_SUFFIXES)
    out = []
    env = dict(os.environ, PYTHONPATH=str(PLUGIN_ROOT / "scripts"))
    from .datasources import personal_free_files
    free = personal_free_files(project)
    for path in files:
        if raw.resolve() not in path.resolve().parents or not path.is_file():
            raise PaperError(t("err.data_file", name=path.name))
        flag = ["--no-persons"] if path.name in free else []
        r = subprocess.run([str(_python()), "-m", "paper_stats.describe", str(path)] + flag, capture_output=True,
                           text=True, env=env, timeout=RUN_TIMEOUT)
        if r.returncode != 0:
            raise PaperError(t("err.data_describe", name=path.name, details=r.stderr.strip()[-400:]))
        out.append(json.loads(r.stdout))
    return out


def new(project: Project, a_id: str, title: str) -> Path:
    require_on(project)
    path = folder(project, a_id)
    if path.exists():
        raise PaperError(t("err.data_exists", a_id=a_id))
    path.mkdir(parents=True)
    write_text_atomic(path / "plan.md", t("data.plan_template", title=title, a_id=a_id))
    _save_entry(project, a_id, title=title, created=now_iso())
    return path


def approve_plan(project: Project, a_id: str, user_input: str) -> None:
    require_on(project)
    plan = folder(project, a_id) / "plan.md"
    if not plan.is_file() or not read_text(plan).strip():
        raise PaperError(t("state.file_missing", file=project.rel(plan)))
    _save_entry(project, a_id, plan_sha=sha256_file(plan), plan_input=str(user_input), plan_approved=now_iso())
    append_log(project.decisions_md, t("log.data_plan", time=now_iso(), a_id=a_id, n=user_input))


# ---------------------------------------------------------------- the script

def check_script(source: str) -> List[str]:
    """Problems of an analysis script: only the allowed libraries, data only via load(), no files, no output."""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [t("data.syntax", line=exc.lineno, msg=exc.msg)]
    problems = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for name in names:
                if name.split(".")[0] not in ALLOWED_IMPORTS:
                    problems.append(t("data.import", name=name, line=node.lineno))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS:
            problems.append(t("data.call", name=node.func.id, line=node.lineno))
        elif isinstance(node, ast.Attribute):
            io_name = (node.attr.startswith("read_") or node.attr.startswith("to_")) and node.attr not in IN_MEMORY_TO
            if (node.attr in FORBIDDEN_ATTRS or io_name) and not (isinstance(node.value, ast.Name)
                                                                    and node.value.id == "ps"):
                problems.append(t("data.attr", name=node.attr, line=node.lineno))
            if node.attr.startswith("__"):
                problems.append(t("data.dunder", name=node.attr, line=node.lineno))
        elif isinstance(node, ast.Name) and node.id.startswith("__") and node.id != "__name__":
            problems.append(t("data.dunder", name=node.id, line=node.lineno))
    return sorted(set(problems), key=problems.index)


def _run_env(path: Path, project: Project) -> Dict[str, str]:
    """Only what the run needs: no keys, tokens or other variables of the user's session reach the script."""
    data = plugin_data_dir()
    mpl = (data / "cache" / "matplotlib") if data else (path / ".tmp" / "matplotlib")
    mpl.mkdir(parents=True, exist_ok=True)
    from .datasources import personal_free_files
    env = {"PAPER_ANALYSIS_DIR": str(path), "PAPER_DATA_DIR": str(project.root / RAW), "MPLBACKEND": "Agg",
           "MPLCONFIGDIR": str(mpl), "TMPDIR": str(path / ".tmp"), "TEMP": str(path / ".tmp"),
           "TMP": str(path / ".tmp"), "PATH": os.defpath,
           # files without details about persons, as the user recorded them: no rule on small groups
           "PAPER_PERSONAL_FREE": json.dumps(personal_free_files(project))}
    for name in ("LANG", "LC_ALL", "LC_CTYPE", "SYSTEMROOT", "WINDIR", "LOCALAPPDATA"):
        if os.environ.get(name):
            env[name] = os.environ[name]
    return env


def _warm_font_cache(env: Dict[str, str]) -> None:
    """matplotlib builds its font list on first use and asks system programs for fonts. The script may not write
    the matplotlib folder and not start programs, so the plugin builds the list itself before every run (quick
    once it exists)."""
    try:
        subprocess.run([str(_python()), "-I", "-c", "import matplotlib.font_manager"], env=env, capture_output=True,
                       timeout=RUN_TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        pass


def run(project: Project, a_id: str) -> dict:
    """Run analysis.py in the plugin's .venv under the guard of run_analysis.py. Writes results.json (by
    paper_stats) and run.json. The script must pass check_script first."""
    require_on(project)
    path = folder(project, a_id)
    entry = _state(project).get(a_id, {})
    plan = path / "plan.md"
    if not entry.get("plan_sha") or sha256_file(plan) != entry["plan_sha"]:
        raise PaperError(t("err.data_plan_not_approved", a_id=a_id))
    script = path / "analysis.py"
    if not script.is_file():
        raise PaperError(t("state.file_missing", file=project.rel(script)))
    script_sha = sha256_file(script)
    problems = check_script(read_text(script))
    if problems:
        raise PaperError(t("err.data_script", problems="; ".join(problems[:8])))
    for old in ("results.json", ".used.json"):
        (path / old).unlink(missing_ok=True)
    shutil.rmtree(path / ".tmp", ignore_errors=True)
    (path / ".tmp").mkdir()
    env = _run_env(path, project)
    _warm_font_cache(env)
    try:
        r = subprocess.run([str(_python()), "-I", "-B", str(RUNNER), str(script)], cwd=str(path),
                           capture_output=True, text=True, env=env, timeout=RUN_TIMEOUT, stdin=subprocess.DEVNULL)
        error = r.stderr.strip()[-1200:] if r.returncode != 0 else ""
    except subprocess.TimeoutExpired:
        error = t("data.timeout", seconds=RUN_TIMEOUT)
    finally:
        shutil.rmtree(path / ".tmp", ignore_errors=True)
    if sha256_file(script) != script_sha or sha256_file(plan) != entry["plan_sha"]:
        error = error or t("data.changed_during_run")
    used = load_json(path / ".used.json") if (path / ".used.json").is_file() else {}
    results = load_json(path / "results.json") if (path / "results.json").is_file() and not error else {}
    free = json.loads(env["PAPER_PERSONAL_FREE"])
    record = {"time": now_precise(), "status": "error" if error else "ok", "error": error,
              "script_sha": script_sha, "plan_sha": entry["plan_sha"], "data": used.get("data", {}),
              "without_persons": sorted(f for f, sha in used.get("data", {}).items() if free.get(f) == sha),
              "outputs": used.get("outputs", []), "blocked": used.get("blocked", []), "methods": used.get("methods", []),
              "results_sha": sha256_file(path / "results.json"), "results": sorted(results), "python": _versions()}
    save_json(path / "run.json", record)
    (path / ".used.json").unlink(missing_ok=True)
    append_log(project.ai_log, t("log.data_run", time=now_iso(), a_id=a_id, status=record["status"],
                                 n=len(results)))
    return record


def _versions() -> Dict[str, str]:
    code = ("import json,sys,pandas,statsmodels,matplotlib,numpy;print(json.dumps({'python':sys.version.split()[0],"
            "'pandas':pandas.__version__,'statsmodels':statsmodels.__version__,'matplotlib':matplotlib.__version__,"
            "'numpy':numpy.__version__}))")
    try:
        r = subprocess.run([str(_python()), "-I", "-c", code], capture_output=True, text=True, timeout=60)
        return json.loads(r.stdout) if r.returncode == 0 else {}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


# ---------------------------------------------------------------- approval and state

def _current_basis(project: Project, a_id: str) -> Optional[dict]:
    path = folder(project, a_id)
    if not (path / "run.json").is_file():
        return None
    record = load_json(path / "run.json")
    return {"script_sha": sha256_file(path / "analysis.py"),
            "data": {name: sha256_file(project.root / RAW / name) for name in record.get("data", {})},
            "results_sha": sha256_file(path / "results.json")}


def approve(project: Project, a_id: str, user_input: str) -> dict:
    require_on(project)
    path = folder(project, a_id)
    if not (path / "run.json").is_file():
        raise PaperError(t("err.data_not_run", a_id=a_id))
    record = load_json(path / "run.json")
    if record.get("status") != "ok":
        raise PaperError(t("err.data_run_failed", a_id=a_id))
    basis = _current_basis(project, a_id)
    if basis["script_sha"] != record["script_sha"] or basis["data"] != record["data"] \
            or basis["results_sha"] != record["results_sha"]:
        raise PaperError(t("err.data_changed_since_run", a_id=a_id))
    if not (path / "report.md").is_file():
        raise PaperError(t("state.file_missing", file=project.rel(path / "report.md")))
    from . import datasources                          # every data file with its recorded origin
    unrecorded = datasources.file_problems(project, record.get("data", {}))
    if unrecorded:
        raise PaperError(t("err.data_source_needed", a_id=a_id, problems="; ".join(unrecorded)))
    _save_entry(project, a_id, approved={"input": str(user_input), "time": now_iso(), **basis})
    append_log(project.decisions_md, t("log.data_approved", time=now_iso(), a_id=a_id, n=user_input))
    append_log(project.ai_log, t("log.data_approved_ai", time=now_iso(), a_id=a_id))
    write_results_tex(project)
    return {"a_id": a_id, "results": record.get("results", [])}


def analysis_state(project: Project, a_id: str, entry: dict) -> str:
    """planned | plan_approved | run | error | approved | outdated | dropped (in step 3)"""
    if entry.get("dropped"):
        return "dropped"
    path = folder(project, a_id)
    approved = entry.get("approved")
    if approved:
        basis = _current_basis(project, a_id)
        keys = ("script_sha", "data", "results_sha")
        return "approved" if basis and all(basis[k] == approved.get(k) for k in keys) else "outdated"
    if (path / "run.json").is_file():
        return "run" if load_json(path / "run.json").get("status") == "ok" else "error"
    if entry.get("plan_sha") and (path / "plan.md").is_file() and sha256_file(path / "plan.md") == entry["plan_sha"]:
        return "plan_approved"
    return "planned"


STEP = "2b"      # the step "Data": after the literature (2), before the outline (3); only with own analyses on


def step_status(project: Project) -> str:
    """The step "Data" as one status: open (nothing yet), running, waiting_for_user (a run to approve), outdated,
    done (every analysis approved or dropped). It never locks step 3: an analysis not finished by then is judged by
    its plan."""
    rows = overview(project)
    if not rows:
        return "open"
    states = [r["state"] for r in rows if r["state"] != "dropped"]
    if "outdated" in states:
        return "outdated"
    if without_provenance(project):
        return "waiting_for_user"                  # the origin of the data is the user's to say
    if all(s == "approved" for s in states):
        return "done"
    return "waiting_for_user" if "run" in states else "running"


def without_provenance(project: Project) -> List[str]:
    """Approved analyses whose data files have no recorded data source, or changed since (approved before data
    sources were recorded)."""
    from .datasources import analysis_files, file_problems
    return [r["a_id"] for r in overview(project) if r["state"] == "approved"
            and file_problems(project, analysis_files(project, r["a_id"]))]


def overview(project: Project) -> List[dict]:
    return [{"a_id": a, "title": e.get("title", ""), "state": analysis_state(project, a, e),
             "chapters": list(e.get("chapters") or []), "judged": (e.get("judged") or {}).get("on", ""),
             "dropped": (e.get("dropped") or {}).get("reason", "")}
            for a, e in sorted(_state(project).items())]


# ---------------------------------------------------------------- step 3: each analysis judged like a source

def _outline_ids(project: Project) -> List[str]:
    from . import outline
    try:
        return [c.id for c in outline.load(project.outline_md)]
    except PaperError:
        return []


def assign(project: Project, a_id: str, chapters: List[str], user_input: str) -> dict:
    """Step 3: the analysis belongs to these chapters (the user's decision). Judged on its results once approved,
    else on its plan; a dropped analysis comes back this way."""
    require_on(project)
    from .inputs import require_input
    require_input(project, user_input)
    entry = _state(project).get(a_id)
    if entry is None:
        raise PaperError(t("err.data_unknown", a_id=a_id))
    ids = _outline_ids(project)
    unknown = [c for c in chapters if c not in ids]
    if not chapters or unknown:
        raise PaperError(t("err.data_assign_chapters", chapters=", ".join(unknown) or "-", known=", ".join(ids)))
    state = analysis_state(project, a_id, {k: v for k, v in entry.items() if k != "dropped"})
    on = "results" if state == "approved" else "plan"
    _save_entry(project, a_id, chapters=list(dict.fromkeys(chapters)), dropped=None,
                judged={"on": on, "input": str(user_input), "time": now_iso()})
    append_log(project.decisions_md, t("log.data_assigned", time=now_iso(), a_id=a_id, chapters=", ".join(chapters),
                                       on=t(f"data.judged.{on}"), n=user_input))
    return {"a_id": a_id, "chapters": chapters, "judged": on}


def drop(project: Project, a_id: str, reason: str, user_input: str) -> dict:
    """The analysis falls out, with the reason (the user's decision), in step 3 or at any time after. Its results can no
    longer be cited; its files stay. used_in: chapters that still refer to it
    and need a revision."""
    require_on(project)
    from .inputs import require_input
    require_input(project, user_input)
    if a_id not in _state(project):
        raise PaperError(t("err.data_unknown", a_id=a_id))
    if not (reason or "").strip():
        raise PaperError(t("err.data_drop_reason"))
    _save_entry(project, a_id, chapters=[], dropped={"reason": reason.strip(), "input": str(user_input),
                                                     "time": now_iso()},
                judged={"on": "dropped", "input": str(user_input), "time": now_iso()})
    append_log(project.decisions_md, t("log.data_dropped", time=now_iso(), a_id=a_id, reason=reason.strip(),
                                       n=user_input))
    write_results_tex(project)
    return {"a_id": a_id, "dropped": reason.strip(), "used_in": chapters_using(project).get(a_id, [])}


def chapters_using(project: Project) -> Dict[str, List[str]]:
    """{analysis ID: [IDs of the chapters whose text refers to its results, tables or figures]}, in the order of the
    outline."""
    from . import cite, writing
    if not project.outline_md.is_file():
        return {}
    values = cfg.load_settings(project.project_md)
    try:
        heads = writing.outline_heads(project)
    except PaperError:
        return {}
    out: Dict[str, List[str]] = {}
    for h in heads:
        path = st.chapter_file(project, h["id"], values) if h["id"] else None
        if path is None or not path.is_file():
            continue
        for m in cite.parse(read_text(path), values["chapter_format"]).markers:
            if m.kind in ("result", "table", "figure", "ref") and h["id"] not in out.setdefault(m.a_id, []):
                out[m.a_id].append(h["id"])
    return out


def chapters_with_analyses(project: Project) -> List[str]:
    """The chapters that refer to any analysis, in the order of the outline (with own analyses switched off: these
    need a revision)."""
    used = {c for chapters in chapters_using(project).values() for c in chapters}
    return [c for c in _outline_ids(project) if c in used]


def dropped_but_used(project: Project) -> Dict[str, List[str]]:
    """{dropped analysis: [chapters that still refer to it]}: these chapters need a revision."""
    used = chapters_using(project)
    return {r["a_id"]: used[r["a_id"]] for r in overview(project) if r["state"] == "dropped" and used.get(r["a_id"])}


def unjudged(project: Project) -> List[str]:
    """Analyses neither assigned to a chapter nor dropped in step 3."""
    return [r["a_id"] for r in overview(project) if r["state"] != "dropped" and not r["chapters"]]


def judged_on_plan_now_approved(project: Project) -> List[str]:
    """Analyses judged in step 3 by their plan whose results are approved since: worth a second look."""
    return [r["a_id"] for r in overview(project) if r["judged"] == "plan" and r["state"] == "approved"]


def assigned_analyses(project: Project, chapter_id: str) -> List[str]:
    return [r["a_id"] for r in overview(project) if chapter_id in r["chapters"]]


def approved_results(project: Project) -> Dict[str, Dict[str, dict]]:
    """{a_id: {name: result}} of approved analyses whose data and script did not change."""
    out: Dict[str, Dict[str, dict]] = {}
    for a_id, entry in _state(project).items():
        if analysis_state(project, a_id, entry) == "approved":
            out[a_id] = load_json(folder(project, a_id) / "results.json")
    return out


def format_value(res: dict, language: str) -> str:
    value = res["value"]
    if isinstance(value, str):
        return value
    decimals = int(res.get("decimals", 3))
    if isinstance(value, float) and value != 0 and abs(value) < 0.5 * 10 ** -decimals:
        # e.g. a p-value of 6.9e-27 with 3 decimals is written "< 0.001", not "0.000"
        bound = f"{10 ** -decimals:.{decimals}f}" if decimals else "1"
        text = ("< " if value > 0 else "> -") + bound
    else:
        text = f"{value:.{decimals}f}" if isinstance(value, float) else str(value)
    unit = res.get("unit")
    return localize_number(text, language, group_from=4 if unit else 5) + (f"\\,{unit}" if unit else "")


_PLAIN_NUMBER = re.compile(r"^(-?)(\d+)(?:\.(\d+))?$")


def localize_number(text: str, language: str, group_from: int = 5) -> str:
    """A number as the paper writes it: decimal comma in German, thousands grouped from group_from digits on
    (2,712,689 / 2.712.689; e.g. "2712689 ha"). Without a unit only from five digits, so a year
    (2016) stays as it is; with a unit from four (1,800 ha beside 10,000 ha). Other text unchanged."""
    m = _PLAIN_NUMBER.match(text.strip())
    if not m:
        return text.replace(".", ",") if language == "de" and re.match(r"^[<>]\s*-?[\d.]+$", text) else text
    sign, whole, frac = m.groups()
    sep, point = (".", ",") if language == "de" else (",", ".")
    if len(whole) >= group_from:
        whole = f"{int(whole):,}".replace(",", sep)
    return sign + whole + (point + frac if frac is not None else "")


def _tex_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "", text)


def write_results_tex(project: Project) -> Path:
    language = cfg.load_settings(project.project_md).get("thesis_language", "en")
    lines = [f"% {t('data.results_tex')}", "\\makeatletter",
             "\\providecommand{\\result}[2]{\\ifcsname paper@r@#1@#2\\endcsname\\csname paper@r@#1@#2\\endcsname"
             "\\else\\textbf{??}\\fi}"]
    # tables and figures: \\resulttable{a}{n} / \\resultfigure{a}{n} place them, \\resultref{a}{n} refers to them
    # under each table and figure its data source: "Source: own calculation based on ..." (paper@s@...)
    lines += ["\\usepackage{graphicx}",
              "\\providecommand{\\resulttable}[2]{\\begin{table}[htbp]\\centering\\csname paper@c@#1@#2\\endcsname"
              "\\label{paper:#1:#2}\\input{07_data/analyses/#1/tables/#2}\\csname paper@s@#1@#2\\endcsname\\end{table}}",
              "\\providecommand{\\resultfigure}[2]{\\begin{figure}[htbp]\\centering"
              "\\includegraphics[width=\\linewidth]{07_data/analyses/#1/figures/#2}\\csname paper@c@#1@#2\\endcsname"
              "\\label{paper:#1:#2}\\csname paper@s@#1@#2\\endcsname\\end{figure}}",
              "\\providecommand{\\resultref}[2]{\\csname paper@k@#1@#2\\endcsname~\\ref{paper:#1:#2}}"]
    from .writing import escape
    from . import datasources
    paper_language = language if language in ("de", "en") else "en"
    for a_id, results in sorted(approved_results(project).items()):
        note = datasources.source_line(project, a_id, "latex", paper_language)
        for name, res in sorted(results.items()):
            lines.append(f"\\expandafter\\def\\csname paper@r@{_tex_name(a_id)}@{_tex_name(name)}\\endcsname"
                         f"{{{format_value(res, language)}}}")
        for name in sorted(object_names(project, {a_id: results})):
            info = object_info(project, a_id, "ref", name)
            kind = "\\tablename" if info["kind"] == "table" else "\\figurename"
            lines.append(f"\\expandafter\\def\\csname paper@k@{a_id}@{name}\\endcsname{{{kind}}}")
            lines.append(f"\\expandafter\\def\\csname paper@c@{a_id}@{name}\\endcsname"
                         f"{{\\caption{{{escape(info['caption'])}}}}}")
            if note:
                lines.append(f"\\expandafter\\def\\csname paper@s@{a_id}@{name}\\endcsname"
                             f"{{\\par\\smallskip{{\\footnotesize {note}\\par}}}}")
    lines += ["\\makeatother", ""]
    path = project.root / RESULTS_TEX
    write_text_atomic(path, "\n".join(lines))
    return path


def _dropped(project: Project, a_id: str) -> str:
    """The reason the analysis was dropped for ("" = not dropped)."""
    return ((_state(project).get(a_id) or {}).get("dropped") or {}).get("reason", "")


def marker_problem(project: Project, a_id: str, name: str, approved: Optional[dict] = None) -> Optional[str]:
    """Why a reference \\result{a_id}{name} is not allowed (None = allowed)."""
    if not enabled(project):
        return t("data.marker_off", a_id=a_id, name=name)
    approved = approved_results(project) if approved is None else approved
    if a_id not in approved:
        reason = _dropped(project, a_id)
        if reason:
            return t("data.marker_dropped", a_id=a_id, name=name, reason=reason)
        return t("data.marker_not_approved", a_id=a_id, name=name)
    if name not in approved[a_id]:
        return t("data.marker_unknown", a_id=a_id, name=name)
    return None


def object_info(project: Project, a_id: str, kind: str, name: str) -> Optional[dict]:
    """A table or figure the run of an analysis wrote: {kind, caption, tex, png, pdf} (paths relative to the
    project), or None. kind "ref" finds either."""
    run_file = folder(project, a_id) / "run.json" if A_ID.match(a_id) else None
    outputs = set((load_json(run_file).get("outputs") or []) if run_file and run_file.is_file() else [])
    base = f"{ANALYSES}/{a_id}"
    if kind in ("table", "ref") and f"tables/{name}" in outputs:
        tex = project.root / base / "tables" / f"{name}.tex"
        caption = ""
        if tex.is_file():
            first = read_text(tex).splitlines()[:1]
            caption = first[0][len("% caption:"):].strip() if first and first[0].startswith("% caption:") else ""
        return {"kind": "table", "caption": caption, "tex": f"{base}/tables/{name}.tex"}
    if kind in ("figure", "ref") and f"figures/{name}" in outputs:
        cap = project.root / base / "figures" / f"{name}.txt"
        return {"kind": "figure", "caption": read_text(cap).strip() if cap.is_file() else "",
                "png": f"{base}/figures/{name}.png", "pdf": f"{base}/figures/{name}.pdf"}
    return None


def kind_word(kind: str) -> str:
    return {"table": t("data.kind_table"), "figure": t("data.kind_figure")}.get(kind) or t("data.kind_ref")


def object_problem(project: Project, kind: str, a_id: str, name: str,
                   approved: Optional[dict] = None) -> Optional[str]:
    """Why a table, figure or reference [TABLE|FIGURE|REF: a_id/name] is not allowed (None = allowed)."""
    if not enabled(project):
        return t("data.marker_off", a_id=a_id, name=name)
    approved = approved_results(project) if approved is None else approved
    if a_id not in approved:
        reason = _dropped(project, a_id)
        if reason:
            return t("data.marker_dropped", a_id=a_id, name=name, reason=reason)
        return t("data.object_not_approved", a_id=a_id, name=name)
    if object_info(project, a_id, kind, name) is None:
        return t("data.object_unknown", a_id=a_id, name=name, kind=kind_word(kind))
    return None


def object_names(project: Project, approved: Optional[dict] = None) -> Dict[str, str]:
    """{name: a_id} of all tables and figures of approved analyses (to find names written as plain text)."""
    approved = approved_results(project) if approved is None else approved
    out: Dict[str, str] = {}
    for a_id in approved:
        run_file = folder(project, a_id) / "run.json"
        for rel in (load_json(run_file).get("outputs") or []) if run_file.is_file() else []:
            out[rel.split("/", 1)[-1]] = a_id
    return out


def fingerprint(project: Project, a_ids: List[str]) -> str:
    """Hash of the approval state of the analyses a chapter refers to (for step 5 'outdated')."""
    if not a_ids:
        return "none"
    entries = _state(project)
    parts = []
    for a_id in sorted(set(a_ids)):
        approved = (entries.get(a_id) or {}).get("approved") or {}
        state = analysis_state(project, a_id, entries[a_id]) if a_id in entries else "-"
        parts.append(f"{a_id}:{approved.get('results_sha', '-')}:{state}")
    return sha256_text("|".join(parts))
