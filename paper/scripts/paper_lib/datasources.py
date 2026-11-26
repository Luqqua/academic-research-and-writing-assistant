"""Data sources of the own analyses: where every data file comes from, citable like a source.

Earlier: the Land Matrix, downloaded by hand, had no record of its origin and was missing from the
bibliography; the export check did not notice. Now every file in 07_data/raw_data/ that an analysis uses belongs to a
recorded data source:

  key        citation key, e.g. LandMatrix2026 (written to refs.bib as @dataset, cited like any source)
  title, author, year, url, version, license
  retrieved  date of the download (YYYY-MM-DD)
  filters    what was selected before the download, in words ("target countries Kenya and South Sudan")
  files      {file in raw_data/: SHA-256 at the time of recording}
  personal   "yes" | "no": does the data hold details about persons (a survey)? Only for "no", the user's decision,
             does the small-group rule of paper_stats not apply (a deal of the Land Matrix is no person).
  provider   "eurostat" | "worldbank" for statistics the plugin fetched itself (recorded automatically), else ""

The records live in state.json (written only by the plugin). An analysis is approved only if each data file it used
belongs to a data source and is unchanged since it was recorded.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from . import csvio, state as st
from .common import PaperError, Project, append_log, now_iso, sha256_file
from .i18n import t

KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{1,40}$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
RAW = "07_data/raw_data"


def all_sources(project: Project) -> Dict[str, dict]:
    """{key: record} of the recorded data sources."""
    return dict(st.load(project).get("data_sources") or {})


def source_of_file(project: Project) -> Dict[str, str]:
    """{file in raw_data/: key of its data source}."""
    return {name: key for key, rec in all_sources(project).items() for name in (rec.get("files") or {})}


def _literature_keys(project: Project) -> set:
    return {r["key"] for r in csvio.read_rows(project.sources_csv) if r.get("key")}


def free_key(project: Project, base: str) -> str:
    """base, or base with a, b, ... if a source or data source has that key already."""
    taken = _literature_keys(project) | set(all_sources(project))
    key, suffix = base, "a"
    while key in taken:
        key = base + suffix
        suffix = chr(ord(suffix) + 1)
    return key


def record(project: Project, key: str, files: List[str], *, title: str, author: str, year: str, url: str,
           retrieved: str, filters: str, personal: str, user_input: Optional[str], license: str = "",
           version: str = "", provider: str = "") -> dict:
    """Record (or record again, after a new download) a data source. user_input: the user's answer that confirms the
    details, above all whether the data hold details about persons (None only for statistics the plugin fetched)."""
    from . import data
    data.require_on(project)
    if user_input is not None:
        from .inputs import require_input
        require_input(project, user_input)
    elif not provider:
        raise PaperError(t("err.data_input"))
    if not KEY.match(key or ""):
        raise PaperError(t("err.data_source_key", key=key))
    if key in _literature_keys(project):
        raise PaperError(t("err.data_source_key_taken", key=key))
    missing = [x for x, v in (("--title", title), ("--author", author), ("--year", year), ("--url", url),
                              ("--retrieved", retrieved), ("--files", files)) if not v]
    if missing:
        raise PaperError(t("err.data_source_fields", fields=", ".join(missing)))
    if not DATE.match(retrieved):
        raise PaperError(t("err.data_source_date", value=retrieved))
    if personal not in ("yes", "no"):
        raise PaperError(t("err.data_source_personal"))
    raw = project.root / RAW
    hashes = {}
    for name in files:
        path = (raw / name).resolve()
        if raw.resolve() not in path.parents or not path.is_file():
            raise PaperError(t("err.data_file", name=name))
        hashes[path.name] = sha256_file(path)
    owners = {f: k for f, k in source_of_file(project).items() if k != key}
    taken = sorted(f"{f} ({owners[f]})" for f in hashes if f in owners)
    if taken:
        raise PaperError(t("err.data_source_file_taken", files=", ".join(taken)))
    entry = {"title": title.strip(), "author": author.strip(), "year": str(year).strip(), "url": url.strip(),
             "retrieved": retrieved, "filters": filters.strip(), "license": license.strip(),
             "version": version.strip(), "files": hashes, "personal": personal, "provider": provider,
             "input": str(user_input) if user_input is not None else "", "time": now_iso()}
    state = st.load(project)
    state.setdefault("data_sources", {})[key] = entry
    st.save(project, state)
    who = t("log.data_source_by_user", n=user_input) if user_input is not None else t("log.data_source_fetched")
    append_log(project.decisions_md, t("log.data_source", time=now_iso(), key=key, title=entry["title"],
                                       retrieved=retrieved, files=", ".join(sorted(hashes)),
                                       personal=t(f"data.personal.{personal}"), who=who))
    from . import sources
    sources.regenerate_refs(project)
    return {"key": key, **entry}


def file_problems(project: Project, files: Dict[str, str]) -> List[str]:
    """Why the data files an analysis used ({name: SHA-256 of its run}) cannot be shown as recorded: a file without a
    data source, or one that changed since its source was recorded."""
    owners = source_of_file(project)
    recs = all_sources(project)
    out = []
    for name, sha in sorted(files.items()):
        if name not in owners:
            out.append(t("data.source_missing", file=name))
        elif recs[owners[name]]["files"].get(name) != sha:
            out.append(t("data.source_changed", file=name, key=owners[name]))
    return out


def keys_for_files(project: Project, files) -> List[str]:
    owners = source_of_file(project)
    return sorted({owners[f] for f in files if f in owners})


def personal_free_files(project: Project) -> Dict[str, str]:
    """{file: SHA-256} of the files of data sources that hold no details about persons, as recorded. A file changed
    since is not among them: the small-group rule applies to it again until it is recorded anew."""
    out = {}
    for rec in all_sources(project).values():
        if rec.get("personal") != "no":
            continue
        for name, sha in (rec.get("files") or {}).items():
            path = project.root / RAW / name
            if path.is_file() and sha256_file(path) == sha:
                out[name] = sha
    return out


def _bib_value(value: str) -> str:
    from .bib import _bib_escape
    return _bib_escape(" ".join(str(value).split()))


def bibtex(key: str, rec: dict) -> str:
    """The data source as a biblatex @dataset (CSL "dataset" in the Word export: "[Data set]" in APA)."""
    author = rec.get("author", "")
    # a person is written "Family, Given" (several joined by " and "); anything else is an organisation, kept whole
    author = _bib_value(author) if ("," in author or " and " in author) else "{" + _bib_value(author) + "}"
    fields = [("author", author), ("title", "{" + _bib_value(rec.get("title", "")) + "}"),
              ("year", _bib_value(rec.get("year", "")))]
    if rec.get("version"):
        fields.append(("version", _bib_value(rec["version"])))
    fields += [("url", rec.get("url", "")), ("urldate", rec.get("retrieved", ""))]
    body = ",\n".join(f"  {name} = {{{value}}}" for name, value in fields if value)
    return f"@dataset{{{key},\n{body}\n}}\n"


def bib_entries(project: Project) -> List[str]:
    return [bibtex(k, r) for k, r in sorted(all_sources(project).items())]


# ---------------------------------------------------------------- cited in the text, under tables, in the appendix

def analysis_files(project: Project, a_id: str) -> Dict[str, str]:
    """{file: SHA-256} of the data the last run of an analysis read."""
    from . import data
    from .common import load_json
    if not data.A_ID.match(a_id or ""):
        return {}
    run_file = data.folder(project, a_id) / "run.json"
    return dict(load_json(run_file).get("data") or {}) if run_file.is_file() else {}


def analysis_keys(project: Project, a_id: str) -> List[str]:
    return keys_for_files(project, analysis_files(project, a_id))


def citation_gaps(project: Project, text: str, fmt: str) -> List[str]:
    """What a chapter owes the data it uses: every analysis whose results, tables or figures it refers to needs its
    data sources recorded and cited in the chapter at least once."""
    from . import cite
    parsed = cite.parse(text, fmt)
    cited = set(parsed.keys())
    out = []
    for a_id in sorted({m.a_id for m in parsed.markers if m.kind in ("result", "table", "figure", "ref")}):
        files = analysis_files(project, a_id)
        if not files:
            continue
        unrecorded = file_problems(project, files)
        if unrecorded:
            out.append(t("data.analysis_without_source", a_id=a_id, problems="; ".join(unrecorded)))
            continue
        missing = [k for k in analysis_keys(project, a_id) if k not in cited]
        if missing:
            example = f"\\autocite{{{missing[0]}}}" if fmt == "latex" else f"[@{missing[0]}]"
            out.append(t("data.source_not_cited", a_id=a_id, keys=", ".join(missing), example=example))
    return out


def source_line(project: Project, a_id: str, fmt: str, lang: str) -> str:
    """"Source: own calculation based on Land Matrix Initiative (2026)." under a table or figure, in the language of
    the paper; fmt "latex" (\\textcite) or "markdown" (@key). Empty if the analysis has no recorded data source."""
    from .i18n import tl
    keys = analysis_keys(project, a_id)
    if not keys:
        return ""
    cites = f"\\textcite{{{','.join(keys)}}}" if fmt == "latex" else ", ".join(f"@{k}" for k in keys)
    return tl(lang, "export.source_line", cites=cites)


def used_in_paper(project: Project, values: Dict[str, str]) -> Dict[str, List[str]]:
    """{data source key: [titles of the analyses that use it]} for the data sources the paper uses: cited in a chapter,
    or behind a result, table or figure a chapter refers to."""
    from . import cite, data, writing
    recs = all_sources(project)
    used: Dict[str, List[str]] = {}
    titles = {a: e.get("title", a) for a, e in (st.load(project).get("analyses") or {}).items()}
    from .common import read_text
    for h in writing.outline_heads(project):
        path = st.chapter_file(project, h["id"], values) if h["id"] else None
        if path is None or not path.is_file():
            continue
        parsed = cite.parse(read_text(path), values["chapter_format"])
        for key in parsed.keys():
            if key in recs:
                used.setdefault(key, [])
        for a_id in {m.a_id for m in parsed.markers if m.kind in ("result", "table", "figure", "ref")}:
            for key in analysis_keys(project, a_id):
                names = used.setdefault(key, [])
                if titles.get(a_id, a_id) not in names:
                    names.append(titles.get(a_id, a_id))
    return dict(sorted(used.items()))


def _hash_groups(sha: str) -> str:
    return " ".join(sha[i:i + 16] for i in range(0, len(sha), 16))


APPENDIX_ID = "paper-data-sources"


def appendix(project: Project, values: Dict[str, str], fmt: str) -> str:
    """The appendix "Data sources" of the paper: per data source its citation, publisher, address, download date,
    selection, version, licence and every file with its SHA-256, and the analyses that use it. fmt "latex" or
    "markdown". Empty if the paper uses no data source."""
    from .i18n import tl
    from .writing import escape
    lang = values.get("thesis_language", "en")
    lang = lang if lang in ("de", "en") else "en"
    used = used_in_paper(project, values)
    if not used:
        return ""
    recs = all_sources(project)
    word = lambda key, **kw: tl(lang, f"export.ds_{key}", **kw)      # noqa: E731
    latex = fmt == "latex"
    esc = escape if latex else (lambda s: re.sub(r"([*_`\[\]<>#])", r"\\\1", str(s)))
    title = word("heading")
    if latex:
        out = [f"\\section*{{{esc(title)}}}\\label{{{APPENDIX_ID}}}",
               f"\\addcontentsline{{toc}}{{section}}{{{esc(title)}}}", "", esc(word("intro")), ""]
    else:
        out = [f"# {title} {{#{APPENDIX_ID} .unnumbered}}", "", esc(word("intro")), ""]
    for key, analyses in used.items():
        rec = recs[key]
        cite = f"\\parencite{{{key}}}" if latex else f"[@{key}]"
        rows = [(word("publisher"), esc(rec.get("author", ""))),
                (word("url"), f"\\url{{{rec['url']}}}" if latex else f"<{rec['url']}>"),
                (word("retrieved"), esc(rec.get("retrieved", "")))]
        rows += [(word(name), esc(rec[field])) for name, field in (("filters", "filters"), ("version", "version"),
                                                                      ("license", "license")) if rec.get(field)]
        files = [f"{esc(name)} (SHA-256 {_hash_groups(sha)})" for name, sha in sorted(rec["files"].items())]
        rows.append((word("files"), "; ".join(files)))
        if analyses:
            rows.append((word("used_in"), esc("; ".join(analyses))))
        if latex:
            out.append(f"\\paragraph{{{esc(rec.get('title', key))}}} {cite}")
            out.append("\\begin{description}")
            out += [f"  \\item[{label}] {value}" for label, value in rows]
            out += ["\\end{description}", ""]
        else:
            out += [f"**{esc(rec.get('title', key))}** {cite}", ""]
            out += [f"- *{label}:* {value}" for label, value in rows]
            out.append("")
    return "\n".join(out)
