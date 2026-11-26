"""Sources the user gets in the browser because the publisher lets no script download them.

Earlier: "the full text only opens in the browser" meant nothing to the user, and what to do after
"prepare the citation" stood only in a side note. Now the plugin does everything around the one click:
  start  puts the checked citation into own_sources/<name>.bib and notes the source as waiting (self_fetch.json)
  open   opens the page in the user's own browser (their library login works there, a script's never would)
The user saves the PDF into own_sources/; /paper:import then checks it like every other own source.

The plugin looks only into own_sources/, never into a folder of the user such as Downloads (what the user wants used,
the user puts there).
"""

from __future__ import annotations

import os
import webbrowser
from pathlib import Path
from typing import Dict, List

from . import candidates as cand, reports
from .common import PaperError, Project, load_json, save_json
from .i18n import t

FILE = "02_literature/self_fetch.json"


def _path(project: Project) -> Path:
    return project.root / FILE


def entries(project: Project) -> List[dict]:
    path = _path(project)
    return load_json(path).get("items", []) if path.is_file() else []


def still_open(project: Project) -> List[dict]:
    """What the user still has to act on: no finished downloads (earlier: "the PDF is in own_sources/,
    next /paper:import" for a source already imported)."""
    taken = reports.taken_dois(project)
    return [e for e in entries(project)
            if e["state"] in ("waiting", "taken") and not (e.get("doi") and e["doi"].lower() in taken)]


def _save(project: Project, items: List[dict]) -> None:
    save_json(_path(project), {"items": items})


def _row(project: Project, kid: str) -> Dict[str, str]:
    row = next((r for r in cand.load_rows(project) if r["kid"] == kid), None)
    if row is None:
        raise PaperError(t("err.candidate_unknown", kid=kid))
    return row


def start(project: Project, kid: str) -> dict:
    """Citation file into own_sources/ (kept if this candidate's file is there already) and the source noted as
    waiting from now on."""
    row = _row(project, kid)
    stem = reports.suggested_stem(row)
    bib = project.own_sources / f"{stem}.bib"
    if not (bib.is_file() and kid in bib.read_text(encoding="utf-8", errors="replace")):
        reports.prepare_self_fetch(project, kid)
    meta = cand.detail_load(project, kid).get("meta") or {}
    entry = {"kid": kid, "stem": stem, "title": meta.get("title") or row["title"] or row["hit_title"],
             "author": ((meta.get("authors") or [{}])[0]).get("family", ""), "year": row["year"],
             "doi": row["doi"], "link": row["pdf_source"] or (f"https://doi.org/{row['doi']}" if row["doi"] else row["hit_url"]),
             "state": "waiting"}
    _save(project, [e for e in entries(project) if e["kid"] != kid] + [entry])
    return {"citation": project.rel(bib), "save_pdf_as": f"own_sources/{stem}.pdf", "pdf_link": entry["link"],
            "waiting": True}


def open_page(project: Project, kid: str) -> dict:
    """Opens the page of a waiting source in the user's default browser (notes it as waiting first if needed)."""
    items = entries(project)
    entry = next((e for e in items if e["kid"] == kid), None)
    if entry is None or entry["state"] != "waiting":
        start(project, kid)
        items = entries(project)
        entry = next(e for e in items if e["kid"] == kid)
    opened = False
    if entry["link"] and not os.environ.get("PAPER_NO_BROWSER"):
        try:
            opened = webbrowser.open(entry["link"])
        except webbrowser.Error:
            opened = False
    return {"kid": kid, "title": entry["title"], "link": entry["link"], "opened": opened,
            "save_pdf_as": f"own_sources/{entry['stem']}.pdf"}


def drop(project: Project, kid: str) -> dict:
    """The user does not want to get it after all: no longer waiting; the prepared citation file goes too, unless a
    PDF lies next to it."""
    items = entries(project)
    entry = next((e for e in items if e["kid"] == kid), None)
    if entry is None:
        raise PaperError(t("err.fetch_not_waiting", kid=kid))
    bib = project.own_sources / f"{entry['stem']}.bib"
    removed: Optional[str] = None
    if bib.is_file() and kid in bib.read_text(encoding="utf-8", errors="replace") \
            and not (project.own_sources / f"{entry['stem']}.pdf").exists():
        bib.unlink()
        removed = project.rel(bib)
    _save(project, [e for e in items if e["kid"] != kid])
    return {"kid": kid, "removed": removed}
