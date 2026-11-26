"""The gate to sources/: selection list, paper confirm, own sources, refs.bib.

Only what is complete (6.2) and selected by the user goes into sources/. The selection must rest on a logged
user input that is newer than the selection list and contains the selection literally.
"""

from __future__ import annotations

import difflib
import re
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import bib, candidates as cand, csvio, net, ownmatch, pdftext, pipeline, registry, reports, settings as cfg, \
    venue, version
from .common import (
    PaperError, Project, append_log, load_json, now_iso, now_precise, read_text, record_integrity, save_json, sha256_file,
    write_text_atomic,
)
from .i18n import t
from .textnorm import ascii_key, family_from_display, family_key, normalize_loose

CITATION_EXT = (".bib", ".ris")
IGNORED_STEMS = {"_template", "README"}


# ---------------------------------------------------------------- selection list

def lost_fulltexts(project: Project) -> List[str]:
    """Hits that passed the check, not decided yet, whose fetched full text is not in this project: the PDFs in
    02_literature/inbox/ stay out of git, so a clone lacks them (earlier: the selection then failed with
    "reading sample pending"). `paper check-candidates --missing` fetches them again."""
    return [r["kid"] for r in cand.load_rows(project)
            if r["kid"].startswith("c") and r["selection"] in ("", "open") and r["complete"] in ("yes", "pending")
            and r["fulltext_status"] in ("ok", "scan") and not (project.inbox_dir / f"{r['kid']}.md").is_file()]


def build_selection(project: Project) -> List[Dict[str, str]]:
    """Numbers all complete, not yet decided candidates (key sources and relevance first). A candidate that only
    waits for the reading sample is offered too: the reader agent looks at the chosen ones only (earlier: it read
    every complete candidate, also those the user did not take, at about 10 000 output tokens each)."""
    values = cfg.load_settings(project.project_md)
    rows = cand.load_rows(project)
    for r in rows:
        r["selection_no"] = ""
    is_taken = reports.taken_matcher(project)            # a work imported earlier is not offered a second time
    lost = set(lost_fulltexts(project))                  # offered again once fetched anew (STATUS says how)
    # complete and rated (an unrated candidate is rated first; the new order rates only after the check)
    open_rows = [r for r in rows if r["selection"] in ("", "open") and r["kid"].startswith("c") and r["relevance"] != ""
                 and not is_taken(r) and r["kid"] not in lost
                 and (r["complete"] == "yes" or pipeline.awaits_reading(project, r, values))]
    open_rows.sort(key=lambda r: (r["key_source"] != "yes", -int(r["relevance"] or 0), r["kid"]))
    numbers = {}
    for i, r in enumerate(open_rows, start=1):
        r["selection_no"] = str(i)
        numbers[str(i)] = r["kid"]
    cand.save_rows(project, rows)
    old = load_json(project.selection_json) if project.selection_json.is_file() else {}
    save_json(project.selection_json, {"created": now_precise(), "numbers": numbers, "done": old.get("done") or {}})
    lines = [t("selection.title"), "", t("selection.note"), ""]
    if not open_rows:
        lines.append(t("selection.empty"))
    for r in open_rows:
        key = " – **" + t("selection.key_source") + "**" if r["key_source"] == "yes" else ""
        pages = ", " + (r["pages"] if r["pages"].startswith("Article ") else t("selection.pages", pages=r["pages"])) if r["pages"] else ""
        lines += [f"{r['selection_no']}. **{r['title'] or r['hit_title']}**{key} `[{r['kid']}]`",
                  f"   {r['authors']} ({r['year']}), {r['journal_or_publisher']} {r['volume_issue']}{pages}",
                  "   " + t("selection.line", version=t(f"value.version.{r['version']}"),
                               readability=t(f"value.readability.{r['readability']}"), relevance=r["relevance"])
                  + (f" · {r['relevance_reason']}" if r["relevance_reason"] else "")
                  + (" · " + t("selection.sample_after") if r["complete"] != "yes" else "")]
        warning = venue.note(project, r["kid"])
        lines += ([f"   ⚠ {warning}"] if warning else []) + [""]
    write_text_atomic(project.selection_md, "\n".join(lines) + "\n")
    return open_rows


# ---------------------------------------------------------------- user inputs (rules in inputs.py)

from .inputs import (  # noqa: E402,F401  (re-exported: older callers import them from here)
    AGENT_MARKERS, AGENT_SOURCE, is_agent_text, is_bare_command, load_inputs, require_input,
)


ALL_WORDS = r"\balle?\b|\ball\b"
RANGE_WORDS = r"-|–|bis|to"
# A number right after one of these words is excluded, not chosen ("not no. 2", "alle außer 3").
NOT_WORDS = (r"nicht|kein|keine|keinen|ohne|außer|ausser|bis auf|not|no|without|except|but not|all but|apart from"
             r"|other than")
# A number before one of these words is a count, not a list number ("3 Fragen", "2 minutes").
COUNT_WORDS = (r"fragen?|quellen?|minuten?|stunden?|tage?n?|seiten?|jahren?|prozent|mal|punkte?n?|questions?|sources?"
               r"|minutes?|hours?|days?|pages?|years?|percent|times|points?|%")


def _negated(text: str, start: int) -> bool:
    """True if one of NOT_WORDS stands in the four words before position start (in the same sentence)."""
    before = re.sub(r"\b(?:nr|no|num|nummer)\.", "nr ", text[:start])     # "Nr. 2", "no. 2": no end of a sentence
    before = re.split(r"[.!?;\n]", before)[-1]
    window = " ".join(re.findall(r"[\wäöüß%]+", before)[-4:])
    return re.search(rf"(?:^|\s)(?:{NOT_WORDS})(?:\s|$)", window) is not None


def _item_in_text(item: str, text: str) -> bool:
    item = item.strip()
    low = text.lower()
    if item.lower() in ("all", "alle"):
        m = re.search(ALL_WORDS, low)
        # "alle außer 3", "all but 2": not all
        return m is not None and re.search(rf"^\W*(?:{NOT_WORDS}|but)\b", low[m.end():]) is None
    m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", item)
    if m:
        found = re.search(rf"(?<!\d){m.group(1)}\s*(?:{RANGE_WORDS})\s*{m.group(2)}(?!\d)", low)
        return found is not None and not _negated(low, found.start())
    if item.isdigit():
        for found in re.finditer(rf"(?<![\d.,]){item}(?![\d.,]\d|\d)", low):
            after = low[found.end():]
            if re.match(rf"\s*(?:{COUNT_WORDS})\b", after) or after.startswith("%"):
                continue
            if not _negated(low, found.start()):
                return True
        return False
    return item.lower() in low


def panel_forms(text: str) -> Optional[Tuple[set, set]]:
    """The numbers in the two sentence forms the panel writes (E7), in every language:
    "Take over from the selection list: no. 1, 3." and "Reject from the selection list: no. 2."
    Returns (take, reject) as sets of numbers, or None if the text holds neither form (typed freely)."""
    from .i18n import supported, tl
    take: set = set()
    reject: set = set()
    found = False
    for lang in supported():
        for key, bucket in (("panel.fill_take", take), ("panel.fill_reject", reject)):
            head, _, tail = tl(lang, key, items="@@").partition("@@")
            pattern = re.escape(head.strip()) + r"\s*(\d+(?:\s*,\s*\d+)*)\s*" + re.escape(tail.strip())
            for m in re.finditer(pattern, text, flags=re.IGNORECASE):
                found = True
                bucket.update(x.strip() for x in m.group(1).split(","))
    return (take, reject) if found else None


_JOINERS = ("und", "and", "sowie", "&", "+")


def _expand(expr: str, numbers: Dict[str, str], rows_by_kid: Dict[str, dict]) -> Tuple[List[str], List[str]]:
    """'1-3,5' | 'all' | 'c0004' -> (kids, single items for the literal check)."""
    kids: List[str] = []
    # "1-8, 15 und 22" as a user writes it (earlier: "und" was refused as an unknown candidate ID)
    items = [x for x in re.split(r"[,;\s]+", expr.strip()) if x and x.lower() not in _JOINERS]
    for item in items:
        if item.lower() in ("all", "alle"):
            kids += list(numbers.values())
        elif re.fullmatch(r"\d+-\d+", item):
            a, b = map(int, item.split("-"))
            for n in range(min(a, b), max(a, b) + 1):
                if str(n) not in numbers:
                    raise PaperError(t("err.selection_number", n=n, total=len(numbers)))
                kids.append(numbers[str(n)])
        elif item.isdigit():
            if item not in numbers:
                raise PaperError(t("err.selection_number", n=item, total=len(numbers)))
            kids.append(numbers[item])
        elif item in rows_by_kid:
            kids.append(item)
        else:
            raise PaperError(t("err.selection_item", item=item))
    return list(dict.fromkeys(kids)), items


# ---------------------------------------------------------------- keys, citation file

def _isbn13(isbn: str) -> str:
    digits = re.sub(r"[^0-9Xx]", "", isbn or "").upper()
    if len(digits) == 10:
        core = "978" + digits[:9]
        check = (10 - sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(core)) % 10) % 10
        return core + str(check)
    return digits if len(digits) == 13 else ""


def work_of_row(row: Dict[str, str]) -> dict:
    """What tells a work apart, from a row of sources.csv or candidates.csv."""
    authors = row.get("authors") or row.get("hit_authors") or ""
    return {"doi": row.get("doi", ""), "isbn": row.get("isbn", ""), "title": row.get("title") or row.get("hit_title", ""),
            "year": row.get("year") or row.get("hit_year", ""),
            "first_author": family_from_display(authors.split(";")[0]) if authors else ""}


def work_of_meta(meta: dict) -> dict:
    authors = meta.get("authors") or []
    return {"doi": meta.get("doi", ""), "isbn": meta.get("isbn", ""), "title": meta.get("title", ""),
            "year": str(meta.get("year") or ""), "first_author": authors[0].get("family", "") if authors else ""}


def same_work(a: dict, b: dict) -> bool:
    """One rule for "the same work" (earlier: the take-over compared only the DOI, the candidates also
    the title; a book or a working paper without a DOI became a source twice). Two different DOIs or ISBNs are two
    works; otherwise the same title (as candidates.same_work compares it), the same first author and year ±1."""
    if a.get("doi") and b.get("doi"):
        return a["doi"].lower() == b["doi"].lower()
    isbn_a, isbn_b = _isbn13(a.get("isbn", "")), _isbn13(b.get("isbn", ""))
    if isbn_a and isbn_b and isbn_a == isbn_b:
        return True
    if not a.get("first_author") or family_key(a["first_author"]) != family_key(b.get("first_author", "")):
        return False
    years = [int(y) for y in (str(a.get("year") or ""), str(b.get("year") or "")) if y.isdigit()]
    return cand.same_work({"doi": "", "title": a.get("title", ""), "year": years[0] if len(years) == 2 else None},
                          {"doi": "", "title": b.get("title", ""), "year": years[1] if len(years) == 2 else None})


def twin_of(sources: List[Dict[str, str]], work, own_key: str = "") -> str:
    """Key of the source that is this work already ("" if there is none): the same work must not become a source twice
    (e.g. a second PDF of a work, a browser's "Name (1).pdf", or a hit of the search for a work imported
    earlier each became a source "…a"). `work` is a DOI or a dict from work_of_row / work_of_meta."""
    if isinstance(work, str):
        work = {"doi": work}
    if not any(work.get(k) for k in ("doi", "isbn", "title")):
        return ""
    return next((x["key"] for x in sources if x.get("key") and x["key"] != own_key and same_work(work, work_of_row(x))),
                "")


_PARTICLES = {"de", "da", "di", "del", "della", "van", "von", "der", "den", "du", "le", "la", "dos", "das", "ten", "ter"}


def _key_base(person: dict) -> str:
    """The author part of a key. Earlier: "De Maria" became Maria2023 and the Rights and Resources
    Initiative Initiative2017. A name with a particle keeps it (DeMaria), an organisation (no given name, several
    words) its words (WorldBank) or, from three on, its initials (RRI); every other name its last word, as before."""
    family, given = person.get("family", ""), person.get("given", "")
    words = [w for w in re.split(r"[\s-]+", family) if w]
    if not given and len(words) > 1:
        capital = [w for w in words if w[0].isupper()]
        if len(capital) >= 3:
            return ascii_key("".join(w[0] for w in capital))                 # RRI
        return ascii_key("".join(w[:1].upper() + w[1:] for w in capital or words))   # WorldBank
    if len(words) > 1 and words[0].lower() in _PARTICLES:
        return ascii_key("".join(w[:1].upper() + w[1:] for w in words))
    if re.search(r"['’ʼ]", family):                  # Dell’Angelo, O'Brien: both parts (run 01: Angelo2017)
        last = re.sub(r"['’ʼ]", "", words[-1]) if words else ""
        return ascii_key(last[:1].upper() + last[1:])
    return ascii_key(family_key(family).capitalize())


def make_key(meta: dict, taken: set, wish: str = "") -> str:
    """Author and year. A file name counts only if it says the same (Mueller2021, Mueller2021b). Earlier,
    a browser saved a PDF as "bestelluebersicht", and that stayed the citation key."""
    if meta.get("authors"):
        base = _key_base(meta["authors"][0])
    else:
        base = ascii_key(meta.get("institution") or meta.get("title", ""))
    base = (base or "Source")[:24]
    if wish and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{1,40}", wish) and base.lower() in wish.lower() \
            and str(meta.get("year") or "") in wish and wish[0].upper() + wish[1:] not in taken:
        return wish[0].upper() + wish[1:]
    base = base[0].upper() + base[1:] + str(meta.get("year") or "")
    key, suffix = base, "a"
    while key in taken:
        key = base + suffix
        suffix = chr(ord(suffix) + 1)
    return key


TITLE_DOUBTS = "title_doubts.json"
_TITLE_LINE = re.compile(r"^(\s*(?:title|booktitle)\s*=\s*\{)(.*)(\},?\s*)$", re.M)


def regenerate_refs(project: Project) -> int:
    rows = [r for r in csvio.read_rows(project.sources_csv) if r.get("key")]
    parts = [t("init.refs_header")]
    doubts: Dict[str, List[str]] = {}
    for r in rows:
        path = project.root / (r.get("bib_file") or f"sources/{r['key']}.bib")
        if path.is_file():
            md = project.root / (r.get("md_file") or f"sources/{r['key']}.md")
            fulltext = read_text(md) if md.is_file() else None

            def fix(m) -> str:
                # recomputed each time: every brace in sources/<key>.bib was written by the plugin, older ones too
                plain = bib.drop_label(re.sub(r"\{([^{}]*)\}", r"\1", m.group(2)), fulltext)
                words = bib.title_doubts(plain, fulltext or "")
                if words:
                    doubts.setdefault(r["key"], []).extend(w for w in words if w not in doubts.get(r["key"], []))
                return m.group(1) + bib.protect_names(plain, fulltext) + m.group(3)

            parts.append(_TITLE_LINE.sub(fix, read_text(path).strip()) + "\n")
    from . import datasources                       # the data sources of own analyses are cited like sources
    parts += datasources.bib_entries(project)
    write_text_atomic(project.refs_bib, "\n".join(parts))
    save_json(project.work_dir / TITLE_DOUBTS, doubts)
    return len(rows)


def _paper_language(project: Project) -> str:
    from .i18n import supported
    lang = cfg.load_settings(project.project_md).get("thesis_language", "")
    return lang if lang in supported() else "en"


def _manuscript_note(meta: dict, lang: str = "en") -> str:
    """The note in refs.bib, in the language of the paper (it stands in the bibliography)."""
    from .i18n import tl
    where = meta.get("journal") or meta.get("booktitle") or meta.get("publisher") or ""
    pages = meta.get("pages") or ""
    if pages and not pages.startswith("Article "):
        pages = tl(lang, "bib.pages_short", pages=pages)
    detail = ", ".join(x for x in (where, meta.get("volume", ""), pages) if x)
    return tl(lang, "bib.manuscript_published", detail=detail) if detail else tl(lang, "bib.manuscript")


def _install(project: Project, row: Dict[str, str], detail: dict, key: str, origin: str, selected_by: str,
             pdf_src: Path, md_src: Path, move: bool) -> Dict[str, str]:
    meta = detail["meta"]
    folder = project.sources_dir
    folder.mkdir(parents=True, exist_ok=True)
    pdf_dst, md_dst, bib_dst = folder / f"{key}.pdf", folder / f"{key}.md", folder / f"{key}.bib"
    for dst in (pdf_dst, md_dst, bib_dst):
        if dst.exists():
            raise PaperError(t("err.source_exists", file=project.rel(dst)))
    (shutil.move if move else shutil.copy2)(str(pdf_src), str(pdf_dst))
    shutil.move(str(md_src), str(md_dst))
    record_integrity(project.root, [project.rel(pdf_dst), project.rel(md_dst)])   # A-5: the full text as checked
    note = _manuscript_note(meta, _paper_language(project)) if row["version"] == "manuscript" else ""
    from .pdftext import split_pages
    front = "\n".join(str(p["text"]) for p in split_pages(read_text(md_dst))[:bib.FRONT_PAGES])
    if bib.edited_volume(meta, front):          # the editors of a handbook are no authors
        meta = bib.as_edited_volume(meta)
        detail["meta"] = meta
        cand.detail_save(project, row["kid"], detail)
    write_text_atomic(bib_dst, bib.meta_to_bibtex(meta, key, note))
    return {
        "key": key, "kid": row["kid"], "type": meta.get("type", ""), "doi": meta.get("doi", ""),
        "isbn": meta.get("isbn", ""), "title": row["title"], "authors": row["authors"], "year": row["year"],
        "journal_or_publisher": row["journal_or_publisher"], "volume_issue": row["volume_issue"], "pages": row["pages"],
        "version": row["version"], "page_offset": row["page_offset"], "blocked_pages": row["blocked_pages"],
        "origin": origin, "pdf_file": project.rel(pdf_dst), "md_file": project.rel(md_dst),
        "bib_file": project.rel(bib_dst), "readability": row["readability"], "pdf_hash": sha256_file(pdf_dst),
        "openalex_id": row.get("openalex_id", ""), "selected_at": now_iso(), "selected_by": selected_by, "note": "",
    }


# ---------------------------------------------------------------- confirm

def hide_own(project: Project, digest: str, rows: List[Dict[str, str]], move=None) -> List[str]:
    """Puts "_" before the own files of a source the user does not want, so that the import leaves them alone; taking the
    "_" away brings them back. Found by content (the user may have renamed the PDF) and by the name the import knew."""
    folder = project.own_sources
    if not folder.is_dir():
        return []
    stems = {r["hit_url"].rpartition("/")[2] for r in rows if r.get("hit_url", "").startswith("own_sources/")}
    pdfs = [p for p in folder.iterdir() if p.suffix.lower() == ".pdf" and not p.name.startswith(("_", "."))]
    stems |= {p.stem for p in pdfs if digest and sha256_file(p) == digest}
    moved = []
    for path in sorted(p for p in folder.iterdir() if p.is_file() and p.stem in stems
                       and p.suffix.lower() in (".pdf",) + CITATION_EXT):
        target, n = folder / f"_{path.name}", 2
        while target.exists():
            target, n = folder / f"_{path.stem}_{n}{path.suffix}", n + 1
        (move or Path.rename)(path, target)
        moved.append(target.name)
    return moved


def skip(project: Project, kids: List[str], user_input: int) -> dict:
    """The user does not want these hits (part B or the selection): they stay out of every list from now on."""
    require_input(project, user_input)
    rows = cand.load_rows(project)
    by_kid = {r["kid"]: r for r in rows}
    unknown = [k for k in kids if k not in by_kid]
    if unknown or not kids:
        raise PaperError(t("err.skip_unknown", kids=", ".join(unknown) or "-"))
    # also a hit whose work came in as an own source: hiding the hit would leave the source in place
    taken = csvio.read_rows(project.sources_csv)
    for k in kids:
        key = by_kid[k]["key"] if by_kid[k]["selection"] == "yes" else twin_of(taken, work_of_row(by_kid[k]))
        if key:
            raise PaperError(t("err.skip_taken", kid=k, key=key))
    from . import selffetch
    waiting = {e["kid"] for e in selffetch.entries(project)}
    for k in kids:
        by_kid[k]["selection"] = "no"
        if k.startswith("o"):
            hide_own(project, "", [by_kid[k]])
        if k in waiting:
            selffetch.drop(project, k)                    # whoever does not want it does not download it either
        append_log(project.decisions_md, t("log.skipped", time=now_iso(), kid=k,
                                           title=(by_kid[k]["title"] or by_kid[k]["hit_title"])[:80], input=user_input))
    cand.save_rows(project, rows)
    return {"skipped": kids}


def confirm(project: Project, user_input: int, selection: str, reject: str = "") -> dict:
    sel = load_json(project.selection_json) if project.selection_json.is_file() else None
    if sel and str(user_input) in (sel.get("done") or {}):
        # the same answer a second time: it was recorded, the list was made anew since
        require_input(project, user_input)
        return dict(sel["done"][str(user_input)], already=True)
    if not sel or not sel.get("numbers"):
        raise PaperError(t("err.no_selection_list"))
    inputs = load_inputs(project)
    require_input(project, user_input)
    item = inputs[user_input]
    if str(item.get("time", "")) <= sel["created"]:
        raise PaperError(t("err.input_too_old", n=user_input, created=sel["created"]))
    text = str(item.get("text", ""))
    rows = cand.load_rows(project)
    by_kid = {r["kid"]: r for r in rows}
    yes, yes_items = _expand(selection, sel["numbers"], by_kid) if selection else ([], [])
    no, no_items = _expand(reject, sel["numbers"], by_kid) if reject else ([], [])
    forms = panel_forms(text)
    if forms is not None:
        # E7: a text in the panel's sentence forms is read exactly: each number counts only in its own form
        kid_of = sel["numbers"]
        take = {kid_of[n] for n in forms[0] if n in kid_of}
        refuse = {kid_of[n] for n in forms[1] if n in kid_of}
        unknown = sorted((forms[0] | forms[1]) - set(kid_of), key=int)
        if unknown:
            raise PaperError(t("err.selection_number", n=", ".join(unknown), total=len(kid_of)))
        if set(yes) != take or set(no) != refuse:
            number = {kid: n for n, kid in kid_of.items()}
            names = lambda kids: ", ".join(sorted((number.get(k, k) for k in kids), key=lambda x: (len(x), x))) or "-"  # noqa: E731
            raise PaperError(t("err.selection_form_mismatch", n=user_input, take=names(take), reject=names(refuse),
                               got_take=names(yes), got_reject=names(no)))
    else:
        missing = [i for i in yes_items + no_items if not _item_in_text(i, text)]
        if missing:
            raise PaperError(t("err.selection_not_literal", items=", ".join(missing), n=user_input, text=text[:200]))
    yes = [k for k in yes if k not in no]
    lost = [k for k in yes if k in set(lost_fulltexts(project))]
    if lost:
        raise PaperError(t("err.fulltext_lost", kids=", ".join(lost)))
    values = cfg.load_settings(project.project_md)
    later = [k for k in yes if by_kid[k]["complete"] != "yes" and pipeline.awaits_reading(project, by_kid[k], values)]
    problems = [f"{k}: {by_kid[k]['complete'] or '-'} ({by_kid[k]['reason']})" for k in yes
                if by_kid[k]["complete"] != "yes" and k not in later]
    problems += [t("err.already_taken", kid=k) for k in yes if by_kid[k]["selection"] in ("yes", "chosen")]
    taken_rows = csvio.read_rows(project.sources_csv)
    problems += [t("err.same_work_taken", kid=k, key=twin_of(taken_rows, work_of_row(by_kid[k]))) for k in yes
                 if by_kid[k]["selection"] not in ("yes", "chosen") and twin_of(taken_rows, work_of_row(by_kid[k]))]
    if problems:
        raise PaperError(t("err.not_takeable", problems="; ".join(problems)))
    for kid in later:                       # taken over once the reading sample is fine (install_chosen)
        by_kid[kid].update(selection="chosen", selection_no="")
        detail = cand.detail_load(project, kid)
        detail.setdefault("decisions", {})["chosen_input"] = str(user_input)
        cand.detail_save(project, kid, detail)
    yes = [k for k in yes if k not in later]
    sources = csvio.read_rows(project.sources_csv)
    taken = {r["key"] for r in sources if r.get("key")}
    added = []
    for kid in yes:
        row = by_kid[kid]
        detail = cand.detail_load(project, kid)
        key = make_key(detail["meta"], taken)
        taken.add(key)
        sources.append(_install(project, row, detail, key, (row["found_in"] or "search").split(", ")[0],
                                t("sources.selected_by_user", n=user_input), project.inbox_dir / f"{kid}.pdf",
                                project.inbox_dir / f"{kid}.md", move=True))
        row.update(selection="yes", key=key, selection_no="")
        added.append(key)
    for kid in no:
        by_kid[kid].update(selection="no", selection_no="")
    csvio.write_schema(project.sources_csv, "sources", sources)
    cand.save_rows(project, rows)
    regenerate_refs(project)
    append_log(project.decisions_md, t("log.selected", time=now_iso(), n=user_input, text=text[:160],
                                       keys=", ".join(added + later) or "-",
                                       rejected=t("log.rejected", kids=", ".join(no)) if no else ""))
    if added:
        append_log(project.ai_log, t("log.taken_over", time=now_iso(), n=len(added), keys=", ".join(added)))
    result = {"taken_over": added, "after_reading": later, "rejected": no}
    sel.setdefault("done", {})[str(user_input)] = result
    save_json(project.selection_json, sel)
    return result


def install_chosen(project: Project, kid: str) -> dict:
    """After the reading sample of a chosen candidate: taken over if it is complete now, else back to the open hits
    with its reason (the user is told; nothing is taken over that failed the sample)."""
    rows = cand.load_rows(project)
    row = next(r for r in rows if r["kid"] == kid)
    if row["selection"] != "chosen":
        return {"kid": kid, "taken_over": None}
    if row["complete"] != "yes":
        row.update(selection="")
        cand.save_rows(project, rows)
        return {"kid": kid, "taken_over": None, "reason": row["reason"]}
    detail = cand.detail_load(project, kid)
    sources = csvio.read_rows(project.sources_csv)
    twin = twin_of(sources, work_of_meta(detail["meta"]))
    if twin:                                  # the same work came in as an own source while this one waited
        row.update(selection="")
        cand.save_rows(project, rows)
        return {"kid": kid, "taken_over": None, "reason": t("own.same_work", key=twin)}
    key = make_key(detail["meta"], {r["key"] for r in sources if r.get("key")})
    n = (detail.get("decisions") or {}).get("chosen_input", "")
    sources.append(_install(project, row, detail, key, (row["found_in"] or "search").split(", ")[0],
                            t("sources.selected_by_user", n=n), project.inbox_dir / f"{kid}.pdf",
                            project.inbox_dir / f"{kid}.md", move=True))
    row.update(selection="yes", key=key, selection_no="")
    csvio.write_schema(project.sources_csv, "sources", sources)
    cand.save_rows(project, rows)
    regenerate_refs(project)
    append_log(project.ai_log, t("log.taken_over", time=now_iso(), n=1, keys=key))
    return {"kid": kid, "taken_over": key}


# ---------------------------------------------------------------- own sources

def own_pairs(project: Project) -> Tuple[List[Tuple[Path, Path]], List[str], List[str]]:
    folder = project.own_sources
    if not folder.is_dir():
        return [], [], []
    files = [p for p in folder.iterdir() if p.is_file() and not p.name.startswith((".", "_")) and p.stem not in IGNORED_STEMS]
    pdfs = {p.stem: p for p in files if p.suffix.lower() == ".pdf"}
    cits = {p.stem: p for p in files if p.suffix.lower() in CITATION_EXT}
    pairs = [(pdfs[s], cits[s]) for s in sorted(pdfs) if s in cits]
    return pairs, sorted(s for s in pdfs if s not in cits), sorted(s for s in cits if s not in pdfs)


def _own_row(rows: List[Dict[str, str]], stem: str) -> Optional[Dict[str, str]]:
    return next((r for r in rows if r["kid"].startswith("o") and r["hit_url"] == f"own_sources/{stem}"), None)


def _drop_stale_own(project: Project, rows: List[Dict[str, str]]) -> None:
    """Open own entries whose PDF is gone or hidden with "_". They said things about a file that no longer exists (e.g.
    "the citation says 41-51, the PDF 41-51" for an old Mann2016.pdf). Sources taken over stay. The
    detail goes too: the number can come back, and with it an old sample and old answers."""
    stale = [r for r in rows if r["kid"].startswith("o") and r["selection"] != "yes" and r["complete"] != "yes"
             and r["hit_url"].startswith("own_sources/")
             and not (project.own_sources / f"{r['hit_url'].partition('/')[2]}.pdf").is_file()]
    for row in stale:
        rows.remove(row)
        cand.detail_path(project, row["kid"]).unlink(missing_ok=True)
        for path in [project.inbox_dir / f"{row['kid']}{ext}" for ext in (".pdf", ".md")] \
                + list(project.sample_dir.glob(f"{row['kid']}_p*.md")):
            path.unlink(missing_ok=True)
    if stale:
        cand.save_rows(project, rows)


def _pair_by_content(project: Project, pdfs: Dict[str, Path], pdf_only: List[str], cit_only: List[str],
                     hashes: set) -> Tuple[List[Tuple[Path, Path]], Dict[str, str]]:
    """A citation file without a PDF of the same name, next to a PDF without one: if DOI or title and first author of
    the citation stand on the PDF's first pages, they belong together. A citation of the user must not be passed over
    because of a typing error (e.g. holem2015.bib, holmen2015.pdf)."""
    open_pdfs = {s: pdfs[s] for s in pdf_only if s in pdfs and sha256_file(pdfs[s]) not in hashes}
    pairs, notes = [], {}
    texts: Dict[str, str] = {}
    for stem in cit_only:
        path = next((project.own_sources / f"{stem}{ext}" for ext in CITATION_EXT
                     if (project.own_sources / f"{stem}{ext}").is_file()), None)
        try:
            entries = bib.read_citation_file(path) if path else []
        except PaperError:
            continue
        if len(entries) != 1:
            continue
        meta = bib.entry_to_meta(entries[0])
        fitting = []
        for name, pdf in open_pdfs.items():
            text = texts.setdefault(name, ownmatch.first_pages(pdf))
            if (meta.get("doi") and meta["doi"].lower() in text.lower()) or ownmatch.fits(meta, text):
                fitting.append(name)
        if len(fitting) == 1:
            pairs.append((open_pdfs.pop(fitting[0]), path))
            notes[stem] = t("own.paired_by_content", citation=path.name, pdf=f"{fitting[0]}.pdf")
        else:
            close = difflib.get_close_matches(stem, list(open_pdfs), 1, 0.8)
            if close:
                notes[stem] = t("own.maybe_pair", citation=path.name, pdf=f"{close[0]}.pdf")
    return pairs, notes


def _citation_of_a_source(project: Project, stem: str, sources: List[Dict[str, str]]) -> str:
    """A citation file without a PDF that describes a source taken over already (same DOI, or the same work by title,
    author and year): it is not needed (earlier: DeMaria2023.bib next to the very PDF the plugin had
    downloaded itself was reported as "PDF of the same name missing")."""
    path = next((project.own_sources / f"{stem}{ext}" for ext in CITATION_EXT
                 if (project.own_sources / f"{stem}{ext}").is_file()), None)
    try:
        entries = bib.read_citation_file(path) if path else []
    except PaperError:
        return ""
    if len(entries) != 1:
        return ""
    meta = bib.entry_to_meta(entries[0])
    probe = {"doi": meta.get("doi", ""), "isbn": meta.get("isbn", ""), "title": meta.get("title", ""),
             "authors": "; ".join(f"{a.get('family', '')}, {a.get('given', '')}" for a in meta.get("authors", [])),
             "year": str(meta.get("year") or "")}
    found = next((r for r in sources if same_work(probe, r)), None)
    return t("own.citation_of_source", key=found["key"]) if found else ""


def _other_files(project: Project) -> List[Path]:
    """Files in own_sources/ that are neither a PDF nor a citation file: said once, so that the user does not wait for
    them (earlier: notizen.txt was passed over without a word)."""
    if not project.own_sources.is_dir():
        return []
    return sorted(p for p in project.own_sources.iterdir() if p.is_file() and not p.name.startswith((".", "_"))
                  and p.stem not in IGNORED_STEMS and p.suffix.lower() not in (".pdf",) + CITATION_EXT)


def import_own(project: Project, check_only: bool = False, mailto: str = "") -> List[dict]:
    """Checks own sources and takes complete ones over directly (the user put them there)."""
    values = cfg.load_settings(project.project_md)
    pairs, pdf_only, cit_only = own_pairs(project)
    rows = cand.load_rows(project)
    if not check_only:
        _drop_stale_own(project, rows)
    sources = csvio.read_rows(project.sources_csv)
    hashes = {r.get("pdf_hash") for r in sources}
    key_of = {r.get("pdf_hash"): r["key"] for r in sources if r.get("pdf_hash")}

    def already(pdf: Path, sha: str) -> dict:
        # which source it is, and that the copy is not needed (e.g. "Name (1).pdf" and a PDF the
        # plugin had downloaded itself only said "already taken over")
        own = _own_row(rows, pdf.stem)
        taken_here = own is not None and (own.get("selection") == "yes" or own.get("complete") == "yes")
        key = key_of.get(sha, "?")
        return {"file": project.rel(pdf), "result": t("own.already", key=key) if taken_here else t("own.copy", key=key)}

    report: List[dict] = []
    identified: Dict[str, dict] = {}
    pdfs = {p.stem: p for p in project.own_sources.iterdir() if p.suffix.lower() == ".pdf"} \
        if project.own_sources.is_dir() else {}
    by_content, cit_notes = _pair_by_content(project, pdfs, pdf_only, cit_only, hashes)
    pairs += by_content
    paired = {pdf.stem for pdf, _ in by_content}
    for stem in pdf_only:
        if stem in paired:
            continue
        # no citation file: the plugin looks for the citation itself (ownmatch); only what it cannot find is asked
        pdf = pdfs.get(stem)
        if pdf is not None and sha256_file(pdf) in hashes:
            report.append(already(pdf, sha256_file(pdf)))
            continue
        old = _own_row(rows, stem)
        found = ((cand.detail_load(project, old["kid"]).get("own_source") or {}).get("identified")
                 if old and not check_only else None)
        if old and not check_only and old.get("complete") == "no" and pdf is not None:
            found = _identify_again(project, old["kid"], pdf, found, mailto)
        elif found is None and pdf is not None and not check_only:
            found = ownmatch.identify(project, pdf, mailto)
        if found and found.get("unreachable"):
            report.append({"file": f"own_sources/{stem}.pdf", "result": t("own.register_unreachable")})
        elif found:
            identified[stem] = found
            pairs.append((pdf, None))
        else:
            report.append({"file": f"own_sources/{stem}.pdf",
                           "result": t("own.no_citation", stem=stem) if not check_only else t("own.will_look")})
    report += [{"file": f"own_sources/{s}", "result": cit_notes.get(s) or _citation_of_a_source(project, s, sources)
                or t("own.no_pdf")} for s in cit_only]
    report += [{"file": project.rel(p), "result": t("own.ignored")} for p in _other_files(project)]
    for pdf, cit in pairs:
        sha = sha256_file(pdf)
        if sha in hashes:
            report.append(already(pdf, sha))
            continue
        row = _own_row(rows, pdf.stem)
        if check_only:
            if row is None:
                state = t("own.new")
            else:
                state = (t(f"value.complete.{row['complete']}") if row["complete"] else t("own.not_checked")) + \
                        (f" ({row['reason']})" if row["reason"] else "")
            report.append({"file": project.rel(pdf), "result": state})
            continue
        if row is None:
            row = {c: "" for c in csvio.SCHEMAS["candidates"]}
            row.update(kid=cand.next_id(rows, "o"), found_in="own_sources", hit_url=f"own_sources/{pdf.stem}",
                       selection="open")
            rows.append(row)
        found = identified.get(pdf.stem)
        report.append(_check_own(project, row, pdf, cit, sha, values, mailto, sources, found))
        if found and found.get("kid") and row.get("selection") == "yes":
            for r in rows:                                    # the hit of the search is taken now
                if r["kid"] == found["kid"]:
                    r.update(selection="yes", key=row["key"])
        cand.save_rows(project, rows)
    if not check_only:
        csvio.write_schema(project.sources_csv, "sources", sources)
        regenerate_refs(project)
    return report


# answers that belong to the work a PDF was taken for, not to the PDF itself (its sample and page numbering stay)
_ANSWERS_ON_THE_WORK = ("version", "cite_as", "meta_doi", "meta_user", "meta_user_fields", "review_reject",
                        "review_sha", "review_input")


def _identify_again(project: Project, kid: str, pdf: Path, stored: Optional[dict], mailto: str) -> Optional[dict]:
    """An own PDF that was not taken over is recognised anew at the next import (earlier: a browser printout
    taken for another work kept that work, the rejection with it, until the file was renamed). If it is another work
    now, the answers given about the former one no longer apply."""
    fresh = ownmatch.identify(project, pdf, mailto)
    if not fresh or fresh.get("unreachable"):
        return stored
    detail = cand.detail_load(project, kid)
    if _work_id(fresh) != _work_id(stored or {"meta": detail.get("meta") or {}}):
        for name in _ANSWERS_ON_THE_WORK:
            (detail.get("decisions") or {}).pop(name, None)
        cand.detail_save(project, kid, detail)
    return fresh


def _work_id(found: dict) -> tuple:
    meta = found.get("meta") or {}
    return registry.normalize_doi(meta.get("doi") or ""), normalize_loose(meta.get("title") or ""), found.get("kid")


def _register_for_own(meta: dict, hint: dict, mailto: str) -> dict:
    if meta["doi"]:
        return registry.check_doi(meta["doi"], hint, mailto)
    if meta["isbn"]:
        return registry.check_isbn(meta["isbn"], hint)
    if meta["type"] in ("article", "book_chapter"):
        reg = registry.resolve_meta(meta["title"], hint["first_author"], meta["year"], "", mailto)
        if reg["status"] == registry.UNIQUE:
            reg["status"] = net.OK
            return reg
        if reg["status"] == net.NETWORK_ERROR:
            return reg
    return {"status": "no_register", "differences": []}


_INITIALS = re.compile(r"^(?:[A-ZÄÖÜ]\.?\s*-?\s*)+$")


def _prefer_register(meta: dict, reg_meta: dict) -> List[str]:
    """For a DOI that the register knows: the journal name as the register has it (not an abbreviation such as "Agric
    Hum Values") and the given names where the citation has initials only and the family names are the same. A name
    the user wrote out in full is never replaced. Returns the fields changed."""
    changed = []
    if meta.get("type") == "article" and reg_meta.get("journal") \
            and normalize_loose(meta.get("journal", "")) != normalize_loose(reg_meta["journal"]):
        meta["journal"] = reg_meta["journal"]
        changed.append("journal")
    mine, theirs = meta.get("authors") or [], reg_meta.get("authors") or []
    if mine and len(mine) == len(theirs) \
            and all(_INITIALS.match((a.get("given") or "").strip()) and a["family"] == b["family"]
                    and (b.get("given") or "").strip() for a, b in zip(mine, theirs)):
        meta["authors"] = theirs
        changed.append("authors")
    return changed


def _register_year(meta: dict, reg_meta: dict) -> Optional[int]:
    """Earlier: an own .bib said 2015, the register knows 2017 (print) and 2016 (online first).
    The match allows one year either way, so the work was found, but the paper would have cited "2015". For a DOI
    the register knows, a year it does not list is replaced by its year; a year it lists (the online year) stays.
    Returns the user's year when it was replaced."""
    mine, theirs = meta.get("year"), reg_meta.get("year")
    listed = reg_meta.get("years") or ([theirs] if theirs else [])
    if not mine or not theirs or int(mine) in [int(y) for y in listed]:
        return None
    meta["year"] = theirs
    return int(mine)


def _citation_line(meta: dict) -> str:
    where = ", ".join(x for x in (meta.get("journal") or meta.get("booktitle") or meta.get("publisher")
                                  or meta.get("institution") or "",
                                  (meta.get("volume") or "") + (f"({meta['issue']})" if meta.get("issue") else ""),
                                  meta.get("pages") or "") if x)
    return f"{bib.display_names(meta.get('authors', []))} ({meta.get('year') or '?'}). {meta.get('title', '')}." \
           + (f" {where}." if where else "")


def _check_own(project: Project, row: Dict[str, str], pdf: Path, cit: Optional[Path], sha: str, values: dict,
               mailto: str, sources: List[Dict[str, str]], identified: Optional[dict] = None) -> dict:
    kid = row["kid"]
    detail = cand.detail_load(project, kid)
    decisions = detail.get("decisions", {})
    if (detail.get("own_source") or {}).get("sha256", sha) != sha:      # another PDF: its sample and answers are open
        detail.pop("reading_check", None)
        for name in ("reading_accept", "review_reject", "review_sha"):
            decisions.pop(name, None)
    row["checked_at"] = now_iso()
    out = lambda result: {"file": project.rel(pdf), "kid": kid, "result": result}  # noqa: E731
    if identified is not None:
        meta = dict(identified["meta"])                     # found by the plugin (ownmatch), no file to read
    else:
        try:
            entries = bib.read_citation_file(cit)
        except PaperError as exc:
            row.update(complete="no", reason=t("own.citation_unreadable", error=exc))
            return out(row["reason"])
        if len(entries) != 1:
            row.update(complete="no", reason=t("own.citation_entries", n=len(entries)))
            return out(row["reason"])
        meta = bib.entry_to_meta(entries[0])
    hint = {"title": meta["title"], "first_author": meta["authors"][0]["family"] if meta["authors"] else "",
            "year": meta["year"]}
    added, corrected, retracted = [], [], ("no" if meta["doi"] else "not_checkable")
    year_note = ""
    row.update(hit_title=meta["title"], hit_authors=bib.display_names(meta["authors"]), hit_year=str(meta["year"] or ""))
    reg = _register_for_own(meta, hint, mailto)
    if reg["status"] == net.OK and reg.get("meta"):
        # Fill gaps of the user's file from the register and show them; existing values stay.
        for k in ("doi", "volume", "issue", "pages", "journal", "booktitle", "publisher", "place", "isbn"):
            if not meta.get(k) and reg["meta"].get(k):
                meta[k] = reg["meta"][k]
                added.append(k)
        if meta["doi"] and retracted == "not_checkable":
            retracted = "no"
        if meta["doi"] and reg.get("register") in ("crossref", "openalex"):
            corrected = _prefer_register(meta, reg["meta"])
            year_was = _register_year(meta, reg["meta"])
            if year_was:
                row["hit_year"] = str(meta["year"])
                year_note = t("own.year_from_register", mine=year_was, theirs=meta["year"])
    detail["register"] = {k: v for k, v in reg.items() if k not in ("crossref_raw", "meta")}

    def found() -> str:
        """How the plugin recognised the PDF, in every answer (earlier: it was missing when the check stopped
        early, so the user did not learn which work the plugin had taken the PDF for)."""
        if not identified:
            return ""
        if identified["how"] == ownmatch.LIST:
            return t("own.identified_list", citation=_citation_line(meta)) + " "
        return t("own.identified_doi", citation=_citation_line(meta)) + " "

    def stop(**changes):
        row.update(changes)
        cand.detail_save(project, kid, detail)
        return out(found() + row["reason"])

    twin = twin_of(sources, work_of_meta(meta), row.get("key", ""))
    if twin:
        return stop(complete="no", reason=t("own.same_work", key=twin))
    if reg["status"] == net.NETWORK_ERROR:
        return stop(meta_status="network_error", complete="pending", reason="; ".join(reg["differences"]))
    if reg["status"] == registry.MISMATCH:
        return stop(meta_status="mismatch", complete="no",
                    reason=t("own.contradicts_register", diffs="; ".join(reg["differences"])))
    if reg["status"] == net.NOT_FOUND:
        return stop(meta_status="not_found", complete="no",
                    reason=t("own.id_not_found", diffs="; ".join(reg["differences"])))
    row["meta_status"] = reg["status"]
    if reg.get("retracted") is True:
        retracted = "yes"
    elif meta.get("doi"):
        oa_resp, work = registry.openalex_work(meta["doi"])
        if oa_resp.ok and work:
            oa = registry.openalex_summary(work)
            if meta.get("type") == "article":
                oa["venue"] = registry.openalex_venue(work)
            row["openalex_id"] = oa["openalex_id"]
            detail["openalex"] = oa
            retracted = "yes" if oa["retracted"] else "no"
        elif oa_resp.status == net.NETWORK_ERROR:
            retracted = "unknown"
    row["retracted"] = retracted
    detail["meta"] = meta
    detail["own_source"] = {"pdf": project.rel(pdf), "citation": project.rel(cit) if cit else "", "sha256": sha,
                            "added": added, "corrected": corrected,
                            "identified": {k: v for k, v in (identified or {}).items()} or None}
    row.update(pipeline.meta_columns(meta))
    md_path = project.inbox_dir / f"{kid}.md"
    info = pdftext.convert(pdf, md_path, kid, decisions.get("page_offset"))
    if not info.get("ok"):
        return stop(fulltext_status="broken", complete="no", reason=info.get("reason", ""))
    vers = version.detect(info, meta)
    detail["version"] = vers
    row.update(pipeline.meta_columns(meta))              # an article number found in the check
    detail["fulltext"] = {"info": {k: v for k, v in info.items() if k not in ("text_start", "header_text")},
                          "url": project.rel(pdf)}
    if vers["pages_match"] == "no" and meta.get("pages") and decisions.get("page_offset") is None:
        first, last = version.page_range(meta["pages"])
        if info.get("first_page") == first and (last is None or info.get("last_page") == last):
            # the same pages, but not recognised on enough of them: the user can confirm them, but only once the
            # reading sample found the PDF readable (earlier: the confirmation was asked for a
            # browser printout that the sample then found unreadable)
            rc = detail.get("reading_check") or {}
            if rc.get("status") != "done":
                detail["pages_wait_for_sample"] = True
                return stop(fulltext_status="ok", complete="pending", version=vers["version"],
                            reason=t("own.pages_after_sample"))
            if rc.get("result") == "unreadable":
                return stop(fulltext_status="ok", complete="no", version=vers["version"],
                            reason=t("verdict.sample_unreadable", reason=rc.get("reason", "")))
            reason = t("own.pages_unsure", kid=kid, pages=meta["pages"])
        elif identified is None and not ownmatch.names_any(meta, info.get("text_start", "") + "\n" +
                                                             info.get("header_text", "")):
            reason = t("own.other_work", pages=meta["pages"], first=info.get("first_page"), last=info.get("last_page"),
                       author=meta["authors"][0]["family"] if meta.get("authors") else "-",
                       citation=project.rel(cit) if cit else "")
        else:
            reason = t("own.pages_contradict", pages=meta["pages"], first=info.get("first_page"),
                       last=info.get("last_page"), kid=kid)
        return stop(fulltext_status="ok", complete="no", version=vers["version"], reason=reason)
    row.update(fulltext_status="scan" if info["readability"] == "scan" else "ok", pdf_source=project.rel(pdf))
    row.update(pipeline.evaluate(meta, info, vers, values, decisions, retracted, detail.get("reading_check"), kid))
    cand.detail_save(project, kid, detail)
    message = t(f"value.complete.{row['complete']}")
    if row["complete"] == "yes":
        taken = {r["key"] for r in sources if r.get("key")}
        shutil.copy2(str(pdf), str(project.inbox_dir / f"{kid}.pdf"))
        key = make_key(meta, taken, pdf.stem)
        sources.append(_install(project, row, detail, key, "own_sources", t("sources.selected_own"),
                                project.inbox_dir / f"{kid}.pdf", md_path, move=True))
        row.update(selection="yes", key=key)
        append_log(project.ai_log, t("log.own_taken_over", time=now_iso(), key=key, file=project.rel(pdf)))
        message = t("own.taken_over", key=key)
    if added:
        message += " " + t("own.added_from_register", fields=", ".join(added))
    if corrected:
        message += " " + t("own.corrected_from_register", fields=", ".join(t(f"field.{c}") for c in corrected))
    if year_note:
        message += " " + year_note
    added_note = t("own.printout") if info.get("printout") else ""
    message = found() + message
    return out(message + (f": {row['reason']}" if row["reason"] else "") + (f" {added_note}" if added_note else ""))


# ---------------------------------------------------------------- chapters of an edited volume

def edited_volume_keys(project: Project) -> List[str]:
    """Sources that are edited volumes (their entry names editors, no authors), e.g. a handbook."""
    out = []
    for r in csvio.read_rows(project.sources_csv):
        path = project.root / (r.get("bib_file") or f"sources/{r.get('key')}.bib")
        if not r.get("key") or r.get("type") != "book" or not path.is_file():
            continue
        try:
            entry = bib.parse_bibtex(read_text(path))[0]
        except (PaperError, IndexError):
            continue
        if entry.fields.get("editor") and not entry.fields.get("author"):
            out.append(r["key"])
    return out


def chapters_of(project: Project, key: str) -> List[str]:
    """Keys of the chapter entries made from a volume (they share its full text)."""
    rows = csvio.read_rows(project.sources_csv)
    volume = next((r for r in rows if r.get("key") == key), None)
    if volume is None or not volume.get("md_file") or volume.get("type") == "book_chapter":
        return []
    return [r["key"] for r in rows if r.get("key") and r["key"] != key and r.get("type") == "book_chapter"
            and r.get("md_file") == volume["md_file"]]


def chapter_pages(row: Dict[str, str]) -> Optional[Tuple[int, int]]:
    """(first, last) printed page of a chapter entry, None for any other source."""
    if row.get("type") != "book_chapter":
        return None
    m = re.fullmatch(r"\s*(\d+)\s*[-–]+\s*(\d+)\s*", row.get("pages") or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def add_chapter(project: Project, volume_key: str, pages: str, authors: str, title: str, user_input,
                doi: str = "") -> dict:
    """A chapter of an edited volume as a source of its own: its authors and title, "In: <editors> (Eds.), <volume>",
    its pages. It shares the volume's full text (the check looks up its pages there) and is assigned to the chapters
    the volume is assigned to (earlier: the handbook of Neef et al. was cited as a whole)."""
    require_input(project, user_input)
    rows = csvio.read_rows(project.sources_csv)
    volume = next((r for r in rows if r.get("key") == volume_key), None)
    if volume is None:
        raise PaperError(t("err.key_not_in_sources", key=volume_key))
    if volume_key not in edited_volume_keys(project):
        raise PaperError(t("err.chapter_not_volume", key=volume_key))
    m = re.fullmatch(r"\s*(\d+)\s*[-–]+\s*(\d+)\s*", pages or "")
    if not m or int(m.group(1)) > int(m.group(2)):
        raise PaperError(t("err.chapter_pages", pages=pages))
    printed = {str(p["printed"]) for p in pdftext.split_pages(read_text(project.root / volume["md_file"]))}
    missing = [p for p in (m.group(1), m.group(2)) if p not in printed]
    if missing:
        raise PaperError(t("err.chapter_pages_missing", pages=", ".join(missing), key=volume_key))
    people = [n for n in bib.split_names(" and ".join(a.strip() for a in authors.split(";") if a.strip()))]
    if not people or not title.strip():
        raise PaperError(t("err.chapter_fields"))
    entry = bib.parse_bibtex(read_text(project.root / volume["bib_file"]))[0]
    f = entry.fields
    meta = registry.empty_meta(type="book_chapter", authors=people, editors=bib.split_names(f.get("editor", "")),
                               title=title.strip(), year=int(f["year"]) if f.get("year", "").isdigit() else f.get("year"),
                               booktitle=f.get("title", ""), publisher=f.get("publisher", ""),
                               place=f.get("address", ""), pages=f"{m.group(1)}-{m.group(2)}",
                               doi=registry.normalize_doi(doi) if doi else "", isbn=f.get("isbn", ""),
                               edition=f.get("edition", ""))
    from . import datasources
    taken = {r["key"] for r in rows if r.get("key")} | set(datasources.all_sources(project))
    key = make_key(meta, taken)
    bib_dst = project.sources_dir / f"{key}.bib"
    write_text_atomic(bib_dst, bib.meta_to_bibtex(meta, key))
    row = {**volume, "key": key, "type": "book_chapter", "doi": meta["doi"], "title": meta["title"],
           "authors": "; ".join(bib.join_names([p]) for p in people), "pages": meta["pages"],
           "bib_file": project.rel(bib_dst), "origin": t("sources.chapter_origin", key=volume_key),
           "selected_at": now_iso(), "selected_by": t("sources.selected_by_user", n=user_input),
           "note": t("sources.chapter_note", key=volume_key)}
    csvio.write_schema(project.sources_csv, "sources", rows + [row])
    assignment = csvio.read_rows(project.assignment_csv)
    chapters = sorted({r["chapter_id"] for r in assignment if r.get("key") == volume_key})
    if chapters:
        csvio.write_schema(project.assignment_csv, "assignment",
                           assignment + [{"chapter_id": c, "key": key} for c in chapters])
    regenerate_refs(project)
    append_log(project.decisions_md, t("log.chapter_added", time=now_iso(), key=key, volume=volume_key,
                                       pages=meta["pages"], title=meta["title"][:80], n=user_input))
    return {"key": key, "volume": volume_key, "pages": meta["pages"], "chapters": chapters}
