"""Changing a source that is already taken over: take it back (paper remove-source) or rename its citation key
(paper rekey). Earlier: neither was possible; a dropped source stayed in refs.bib, and the name of a
PDF ("bestelluebersicht") stayed the key.

Both change many files together, so both first back up to _versions/ and put everything back if a step fails. Neither
makes a finished step outdated by itself: what was done stays valid, only the name changed or an unused source left.
A step that was outdated before stays outdated.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import candidates as cand, checking, cite, claims, csvio, selffetch, settings as cfg, snapshot, sources, \
    state as st
from .common import (
    PaperError, Project, append_log, now_iso, read_text, record_integrity, sha256_file, write_text_atomic,
)
from .i18n import t

_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_-]{1,40}")


class _Undo:
    """Remembers files and moves, to put them back if a later step fails."""

    def __init__(self) -> None:
        self.files: Dict[Path, Optional[bytes]] = {}
        self.moves: List[Tuple[Path, Path]] = []

    def keep(self, *paths: Path) -> None:
        for path in paths:
            if path not in self.files:
                self.files[path] = path.read_bytes() if path.is_file() else None

    def move(self, source: Path, target: Path) -> None:
        source.rename(target)
        self.moves.append((source, target))

    def rollback(self) -> None:
        for path, data in self.files.items():
            if data is None:
                if path.is_file():
                    path.unlink()
            else:
                path.write_bytes(data)
        for source, target in reversed(self.moves):
            target.rename(source)


def _row(project: Project, key: str) -> Dict[str, str]:
    row = next((r for r in csvio.read_rows(project.sources_csv) if r.get("key") == key), None)
    if row is None:
        raise PaperError(t("err.key_not_in_sources", key=key))
    return row


def _source_files(project: Project, key: str) -> List[Path]:
    folder = project.sources_dir
    return sorted(p for p in folder.iterdir() if p.is_file() and p.name.startswith(f"{key}.")) if folder.is_dir() else []


def _common_files(project: Project) -> List[Path]:
    return [project.sources_csv, project.candidates_csv, project.assignment_csv, project.claims_csv, project.refs_bib]


def _guarded_files(project: Project) -> List[Path]:
    return _common_files(project) + [project.root / "state.json", project.root / "logs/.integrity.json",
                                     project.check_report, project.work_dir / sources.TITLE_DOUBTS]


def _done_targets(state: dict) -> List[st.Target]:
    targets = [st.Target("3")] if state["steps"].get("3", {}).get("status") == "done" else []
    for chapter, entry in state.get("chapters", {}).items():
        targets += [st.Target(s, chapter) for s in ("4", "5") if entry.get(f"s{s}", {}).get("status") == "done"]
    return targets


def _rebase(project: Project, state: dict, before: Dict[st.Target, dict], old: str, new: Optional[str]) -> None:
    """Moves the stored basis of the finished steps along. Only what agreed before the change: a value that already
    differed keeps differing, so an outdated step stays outdated."""
    for target, was in before.items():
        stored = st._stored(state, target).get("basis")
        if not stored:
            continue
        now = st.compute_basis(project, target)
        for name, value in list(stored.items()):
            if isinstance(value, dict):
                merged = {}
                for key, item in value.items():
                    renamed = (new if key == old else key)
                    if renamed is not None:
                        same = was.get(name, {}).get(key) == item
                        merged[renamed] = now.get(name, {}).get(renamed, item) if same else item
                stored[name] = merged
            elif was.get(name) == value and name in now:
                stored[name] = now[name]
    st.save(project, state)


# ---------------------------------------------------------------- take a source back

def _chapters_using(project: Project, key: str, values: dict) -> List[str]:
    fmt = values["chapter_format"]
    using = {cid for cid, path in claims.chapter_files(project, values).items()
             if any(i.key == key for c in cite.parse(read_text(path), fmt).citations for i in c.items)}
    using |= {r["chapter_id"] for r in csvio.read_rows(project.claims_csv) if r.get("key") == key}
    return sorted(using)


def remove(project: Project, key: str, user_input: int) -> dict:
    """The user does not want a source any more. Refused while a chapter cites it: first the text has to change."""
    sources.require_input(project, user_input)
    if not any(r.get("key") == key for r in csvio.read_rows(project.sources_csv)):
        raise PaperError(t("err.remove_unknown", key=key))     # removed already, or a typing error
    row = _row(project, key)
    values = cfg.load_settings(project.project_md)
    using = _chapters_using(project, key, values)
    if using:
        raise PaperError(t("err.source_in_use", key=key, chapters=", ".join(using)))
    parts = sources.chapters_of(project, key)       # chapter entries share the volume's full text
    if parts:
        raise PaperError(t("err.source_has_chapters", key=key, keys=", ".join(parts)))
    files = _source_files(project, key)
    pdf = project.root / row["pdf_file"] if row.get("pdf_file") else None
    digest = row.get("pdf_hash") or (sha256_file(pdf) if pdf and pdf.is_file() else "")
    state = st.load(project)
    before = {target: st.compute_basis(project, target) for target in _done_targets(state)}
    undo = _Undo()
    undo.keep(*_guarded_files(project), *files)
    for path in _common_files(project) + files:
        snapshot.snapshot(project, path)
    try:
        rows = cand.load_rows(project)
        doi = (row.get("doi") or "").lower()                # a hit of the same work may have no key (own PDF of it)
        taken = [r for r in rows if r.get("key") == key or r["kid"] == row.get("kid")
                 or (doi and (r.get("doi") or "").lower() == doi)]
        own = [r for r in taken if r["kid"].startswith("o")]
        hidden = sources.hide_own(project, digest, own, undo.move)
        for r in taken:
            r.update(selection="no", key="", selection_no="")
        # an own row has nothing left once its files are hidden: it goes with its notes, so that a later import of the
        # same PDF starts afresh (earlier: the old rows stayed "complete" without their full text, beside
        # the new ones of the same work)
        gone = {r["kid"] for r in own}
        cand.save_rows(project, [r for r in rows if r["kid"] not in gone])
        for kid in sorted(gone):
            for path in sorted(project.inbox_dir.glob(f"{kid}.*")):
                undo.keep(path)
                path.unlink()
        kids = {r["kid"] for r in taken}
        selffetch._save(project, [e for e in selffetch.entries(project) if e["kid"] not in kids])
        csvio.write_schema(project.sources_csv, "sources",
                           [r for r in csvio.read_rows(project.sources_csv) if r.get("key") != key])
        csvio.write_schema(project.assignment_csv, "assignment",
                           [r for r in csvio.read_rows(project.assignment_csv) if r.get("key") != key])
        for path in files:
            path.unlink()
        record_integrity(project.root, [project.rel(path) for path in files])     # gone from the register too
        sources.regenerate_refs(project)
        _rebase(project, state, before, key, None)
    except Exception:
        undo.rollback()
        record_integrity(project.root, [project.rel(path) for path in files])
        raise
    append_log(project.decisions_md, t("log.source_removed", time=now_iso(), key=key, title=row.get("title", "")[:80],
                                       input=user_input))
    return {"key": key, "kids": sorted(kids), "own_files": hidden}


# ---------------------------------------------------------------- rename the key

def _extract_text(text: str, old: str, new: str) -> str:
    """The key stands only in the head of an extract; its excerpts stay word for word."""
    lines = text.split("\n")
    pattern = rf"(?<![\w-]){re.escape(old)}(?![\w-])"
    return "\n".join([re.sub(pattern, new, line) for line in lines[:6]] + lines[6:])


def _new_claims(project: Project, chapters: Dict[str, Tuple[str, str]], fmt: str, old: str, new: str) -> None:
    """Same statements, new key: id and sentence hash contain the citation, so they follow; the check results stay."""
    mapping: Dict[str, Dict[str, str]] = {}
    for cid, (before, after) in chapters.items():
        for was, now in zip(claims.chapter_claims(cid, before, fmt), claims.chapter_claims(cid, after, fmt)):
            mapping[was["id"]] = now
    rows = csvio.read_rows(project.claims_csv)
    for row in rows:
        now = mapping.get(row["id"])
        if now:
            row.update(id=now["id"], sentence=now["sentence"], sentence_hash=now["sentence_hash"], key=now["key"])
        elif row.get("key") == old:
            row.update(key=new, sentence=cite.rename_key(row["sentence"], old, new, fmt))
    csvio.write_schema(project.claims_csv, "claims", rows)


def rekey(project: Project, old: str, new: str, user_input: int) -> dict:
    """Renames a citation key everywhere: files in sources/, the lists, refs.bib and the citations in the chapters."""
    sources.require_input(project, user_input)
    _row(project, old)
    known = {r["key"] for r in csvio.read_rows(project.sources_csv) if r.get("key") and r["key"] != old}
    if not _KEY.fullmatch(new) or new == old:
        raise PaperError(t("err.rekey_invalid", key=new))
    if new.casefold() in {k.casefold() for k in known}:                # the same file name on a Mac
        raise PaperError(t("err.rekey_taken", key=new))
    values = cfg.load_settings(project.project_md)
    fmt = values["chapter_format"]
    chapters = {cid: path for cid, path in claims.chapter_files(project, values).items()
                if cite.rename_key(read_text(path), old, new, fmt) != read_text(path)}
    state = st.load(project)
    before = {target: st.compute_basis(project, target) for target in _done_targets(state)}
    undo = _Undo()
    undo.keep(*_guarded_files(project), *chapters.values())
    for path in _common_files(project) + list(chapters.values()):
        snapshot.snapshot(project, path)
    moved = [(path, path.with_name(new + path.name[len(old):])) for path in _source_files(project, old)]
    touched = [project.rel(p) for pair in moved for p in pair]
    try:
        for path, target in moved:
            undo.move(path, target)
        record_integrity(project.root, touched)
        bib_path = project.sources_dir / f"{new}.bib"
        if bib_path.is_file():
            undo.keep(bib_path)
            write_text_atomic(bib_path, re.sub(rf"^(@\w+\{{){re.escape(old)},", rf"\g<1>{new},", read_text(bib_path),
                                               count=1, flags=re.M))
        extract = project.sources_dir / f"{new}.extract.md"
        if extract.is_file():
            undo.keep(extract)
            write_text_atomic(extract, _extract_text(read_text(extract), old, new))
        rows = csvio.read_rows(project.sources_csv)
        prefix = f"{project.sources_dir.name}/{old}."
        for row in rows:
            if row.get("key") == old:
                row["key"] = new
            # the files renamed, also where the chapter entries of a volume share them
            for field in ("pdf_file", "md_file", "bib_file"):
                if (row.get(field) or "").startswith(prefix):
                    row[field] = str(Path(row[field]).with_name(new + Path(row[field]).name[len(old):]))
        csvio.write_schema(project.sources_csv, "sources", rows)
        rows = cand.load_rows(project)
        for row in rows:
            if row.get("key") == old:
                row["key"] = new
        cand.save_rows(project, rows)
        rows = csvio.read_rows(project.assignment_csv)
        for row in rows:
            if row.get("key") == old:
                row["key"] = new
        csvio.write_schema(project.assignment_csv, "assignment", rows)
        texts = {}
        for cid, path in chapters.items():
            text = read_text(path)
            texts[cid] = (text, cite.rename_key(text, old, new, fmt))
            write_text_atomic(path, texts[cid][1])
        _new_claims(project, texts, fmt, old, new)
        sources.regenerate_refs(project)
        if project.check_report.is_file():
            checking.write_report(project)
        _rebase(project, state, before, old, new)
    except Exception:
        undo.rollback()
        record_integrity(project.root, touched)
        raise
    append_log(project.decisions_md, t("log.source_rekeyed", time=now_iso(), old=old, new=new, input=user_input))
    return {"old": old, "new": new, "chapters": sorted(chapters)}
