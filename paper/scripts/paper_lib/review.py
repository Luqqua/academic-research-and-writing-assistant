"""Borderline cases the user decides with one look at the PDF (setting source_review, default on).

A script decides what is clear. What depends only on a question a person answers at a glance goes into a short,
numbered list instead of the list of unusable hits (earlier: a working paper with "Draft" on it, a
free working paper of a published article, a free PDF without register entry, figure pages).

Kinds and the answers each allows:
  version   the PDF's version is unclear            working_paper | published | reject
  cite_as   only the working paper is free           yes (cite the working paper) | self_fetch | reject
  meta      no register entry, but a free PDF        confirm | correct (with --set field=value) | reject
  pages     some pages hard to read                  block | reject
  reading   most of the reading sample is damaged    accept | better_pdf | reject (also own sources)
  register  several register entries fit              one of their DOIs | none

A hit free only in the browser is no question: it stands in the literature list, part "get it
yourself", with the same one-click download (litlist, selffetch). Only rated hits become cases; below the minimum
relevance they are sorted out anyway, so no one is asked about a marginal hit.

Each case comes with why it is one, how much the source matters (relevance rating) and what each answer leads to,
so the user can answer without knowing the plugin.

Every decision rests on a logged input that names the case (number or ID) and the answer's label literally; every
value of a correction must stand in that input too. It is bound to the PDF (SHA-256): a new PDF makes it void, and
the case is shown again. Hard limits stay: no free full text, retracted, paywall or bot protection.

A case keeps its number while it is open (earlier: after each decision the list was numbered anew, so
the other answers of the same round no longer matched and the user was asked again). Each case remembers since when
it is in the list; an input counts only if it is newer than its case.
"""

from __future__ import annotations

import json
import re
from typing import Dict, List, Optional, Tuple

from . import bib, candidates as cand, pdftext, registry, settings as cfg, version
from .common import PaperError, Project, append_log, load_json, now_iso, now_precise, read_text, save_json, \
    write_text_atomic
from .i18n import t

MAX_PER_ROUND = 4
CHOICES = {
    "version": ("working_paper", "published", "reject"),
    "cite_as": ("yes", "self_fetch", "reject"),
    "meta": ("confirm", "correct", "reject"),
    "pages": ("block", "reject"),
    "reading": ("accept", "better_pdf", "reject"),
}
SOURCE_TYPE_WORDS = ("article", "book", "book_chapter", "working_paper", "report")
SETTABLE = ("authors", "year", "title", "journal", "volume", "issue", "pages", "booktitle", "publisher", "series",
            "number", "institution", "type")
REVIEW_KEYS = ("version", "cite_as", "meta_user", "blocked_pages", "review_reject", "self_fetch", "reading_accept",
               "review_sha")


# ---------------------------------------------------------------- which candidates are borderline

def _wp_hit(detail: dict) -> Optional[dict]:
    """A working paper record of the same work among the hits (EconBiz lists article and working paper apart)."""
    return next((h for h in detail.get("hits", []) if h.get("type") == "working_paper" and h.get("profile") == "econbiz"
                 and h.get("id")), None)


def kind_of(project: Project, row: Dict[str, str], values: dict) -> str:
    if row["selection"] in ("yes", "chosen") or cand.is_filtered(row):
        return ""
    detail = cand.detail_load(project, row["kid"])
    decisions = detail.get("decisions", {})
    if row["complete"] == "pending" and (detail.get("reading_check") or {}).get("poor") \
            and not decisions.get("reading_accept"):
        return "reading"
    if not row["kid"].startswith("c"):
        return ""
    if row["meta_status"] == registry.AMBIGUOUS and row["complete"] == "pending" and row["selection"] != "no":
        return "register"
    found = (detail.get("version") or {}).get("version", "")
    if applies(detail) and any(decisions.get(k) for k in REVIEW_KEYS if k != "review_sha"):
        # decided already, on this PDF. A decision answers its own question only: if the version is still unclear
        # after it, that is asked too (earlier: after "correct the details" Visser 2017 stayed
        # "pending" with an unclear version and stood neither in the selection list nor among the cases).
        if row["complete"] == "pending" and found == "unclear" and row["fulltext_status"] != "blocked" \
                and not decisions.get("version") and not decisions.get("review_reject"):
            return "version"
        return ""
    if row["fulltext_status"] == "blocked":
        return ""                                   # literature list, part "get it yourself"
    if row["meta_status"] == "not_found" and (detail.get("fulltext") or {}).get("info") \
            and (project.inbox_dir / f"{row['kid']}.md").is_file():
        return "meta"
    if row["complete"] == "pending" and found == "unclear":
        return "version"
    if row["complete"] == "no" and found == "manuscript" and _wp_hit(detail) \
            and values.get("allowed_versions") != "published_only":
        return "cite_as"
    if row["complete"] == "no" and row["readability"] == "medium" and row["meta_status"] == "ok" \
            and (row["reason"].count(";") == 0):
        return "pages"
    return ""


def build(project: Project) -> List[dict]:
    """Numbers the borderline cases (most relevant first) into 02_literature/review.json and review.md."""
    values = cfg.load_settings(project.project_md)
    found: List[dict] = []
    if values.get("source_review", "on") == "on":
        rows = cand.load_rows(project)
        rows.sort(key=lambda r: (-int(r["relevance"] or 0), -int(r["cited_by"] or 0), r["kid"]))
        for r in rows:
            # rated first; own sources are chosen by the user, they need no rating
            kind = kind_of(project, r, values) if r["relevance"] != "" or r["kid"].startswith("o") else ""
            if kind:
                found.append({"kid": r["kid"], "kind": kind, "title": r["title"] or r["hit_title"]})
    created, old = _items(project)
    stamp = now_precise()
    known = {(i["kid"], i["kind"]): i for i in old}
    items = [dict(f, no=known[(f["kid"], f["kind"])]["no"], since=known[(f["kid"], f["kind"])].get("since") or created)
             for f in found if (f["kid"], f["kind"]) in known]
    # new cases get numbers after every number of this round; once the list is empty, it starts at 1 again
    last = max((int(i["no"]) for i in old), default=0) if items else 0
    for f in found:
        if (f["kid"], f["kind"]) not in known:
            last += 1
            items.append(dict(f, no=str(last), since=stamp))
    items.sort(key=lambda i: int(i["no"]))
    save_json(project.root / REVIEW_JSON, {"created": stamp, "items": items})
    lines = [t("review.title"), "", t("review.note", n=MAX_PER_ROUND), ""]
    for item in items:
        case = show(project, item["no"])
        lines += [f"{item['no']}. **{item['title']}** `[{item['kid']}]`", f"   {case['question']}",
                  f"   {case['why']} {case['importance']}"]
        lines += [f"   > {e['text']} ({t('review.page', page=e['page'])})" for e in case["evidence"]]
        if case["citation"]:
            lines.append(f"   {t('review.citation')}: {case['citation']}")
        lines += [f"   – **{o['label']}**"
                  f"{' (' + t('review.recommended') + ')' if o['value'] == case['recommended'] else ''}: {o['then']}"
                  for o in case["options"]] + [""]
    if not items:
        lines.append(t("review.empty"))
    write_text_atomic(project.root / REVIEW_MD, "\n".join(lines) + "\n")
    return items


REVIEW_JSON = "02_literature/review.json"
REVIEW_MD = "02_literature/review.md"


def _items(project: Project) -> Tuple[str, List[dict]]:
    data = load_json(project.root / REVIEW_JSON) if (project.root / REVIEW_JSON).is_file() else {}
    return data.get("created", ""), data.get("items", [])


def _item(project: Project, no_or_kid: str) -> dict:
    _, items = _items(project)
    item = next((i for i in items if no_or_kid in (i["no"], i["kid"])), None)
    if item is None:
        raise PaperError(t("err.review_unknown", what=no_or_kid))
    return item


# ---------------------------------------------------------------- what the user sees

def _pages(project: Project, kid: str) -> List[dict]:
    md = project.inbox_dir / f"{kid}.md"
    return pdftext.split_pages(read_text(md)) if md.is_file() else []


def _lines(text: str) -> List[str]:
    return [re.sub(r"\s+", " ", line).strip() for line in text.splitlines() if line.strip()]


def evidence(project: Project, kid: str) -> List[dict]:
    """Short passages from the PDF, never the full text: the first lines of the title page and every line with a
    version note (Draft, Working Paper, accepted manuscript ...) on the first three pages."""
    pages = _pages(project, kid)
    if not pages:
        return []
    first = pages[0]
    out = [{"page": first["printed"] if first["printed"] != "?" else f"PDF {first['pdf']}",
            "text": " / ".join(_lines(first["text"])[:4])[:300]}]
    patterns = [p for p, _ in version.MANUSCRIPT_MARKERS + version.WP_MARKERS]
    header = (cand.detail_load(project, kid).get("fulltext") or {}).get("header_text", "")
    for line in _lines(header):                     # notes in a running head ("ACCEPTED MANUSCRIPT")
        if any(re.search(p, line, re.I) for p in patterns) and len(out) < 5:
            entry = {"page": t("review.header"), "text": line[:200]}
            if entry not in out:
                out.append(entry)
    for page in pages[:3]:
        for line in _lines(page["text"]):
            if any(re.search(p, line, re.I) for p in patterns) and len(out) < 5:
                entry = {"page": page["printed"] if page["printed"] != "?" else f"PDF {page['pdf']}", "text": line[:200]}
                if entry not in out:
                    out.append(entry)
    return out


def draft_meta(project: Project, row: Dict[str, str], detail: dict) -> dict:
    """Citation from the search hit (kind meta): only a proposal, every field marked by where it comes from."""
    hit = next((h for h in detail.get("hits", []) if h.get("title")), {})
    authors = [{"family": family, "given": given} for family, given in
               (_split_name(a) for a in (hit.get("authors") or []) if a)]
    kind = hit.get("type") or ("article" if hit.get("source") else "report")
    return registry.empty_meta(type=kind, authors=authors, title=hit.get("title", ""), year=hit.get("year"),
                               years=[hit["year"]] if hit.get("year") else [], journal=hit.get("source", "")
                               if kind == "article" else "", publisher=hit.get("publisher", ""),
                               series=hit.get("series", ""), url=hit.get("url", ""))


def _split_name(name: str) -> Tuple[str, str]:
    if "," in name:
        family, given = name.split(",", 1)
        return family.strip(), given.strip()
    parts = name.split()
    return (parts[-1], " ".join(parts[:-1])) if parts else ("", "")


def _meta_for(project: Project, item: dict, detail: dict, row: Dict[str, str]) -> Optional[dict]:
    decisions = detail.get("decisions", {})
    if item["kind"] == "meta":
        if decisions.get("meta_user"):
            return decisions["meta_user"]
        meta = draft_meta(project, row, detail)
        for field, value in (detail.get("review_fields") or {}).items():   # read off the title page, checked
            meta[field] = _field_value(field, value)
        if meta.get("journal") and meta.get("type") not in ("article", "book_chapter"):
            meta["type"] = "article"
        return meta
    if item["kind"] == "cite_as":
        hit = _wp_hit(detail) or {}
        return registry.empty_meta(type="working_paper", authors=[{"family": n, "given": g} for n, g in
                                                                  (_split_name(a) for a in hit.get("authors") or [])],
                                   title=hit.get("title", ""), year=hit.get("year"), series=hit.get("series", ""),
                                   publisher=hit.get("publisher", ""))
    return detail.get("meta")


def citation_line(meta: Optional[dict]) -> str:
    if not meta:
        return ""
    where = meta.get("journal") or meta.get("booktitle") or " ".join(x for x in (meta.get("series"), meta.get("number")) if x) \
        or meta.get("publisher") or meta.get("institution") or ""
    vol = meta.get("volume", "") + (f"({meta['issue']})" if meta.get("issue") else "")
    parts = [bib.display_names(meta.get("authors") or []), f"({meta.get('year') or '?'})", meta.get("title", "")]
    tail = ", ".join(x for x in (where, vol, meta.get("pages", "")) if x)
    return " ".join(p for p in parts if p) + (f". {tail}." if tail else ".")


def provenance(project: Project, kid: str, meta: dict, detail: dict) -> Dict[str, str]:
    """Per field: register, title page (the value stands on page 1), search hit (unchecked) or the user."""
    register = (detail.get("register") or {}).get("register", "")
    user = set((detail.get("decisions", {}).get("meta_user_fields") or []))
    first = re.sub(r"\s+", " ", (_pages(project, kid) or [{"text": ""}])[0]["text"]).lower()
    out = {}
    for field in ("authors", "year", "title", "journal", "volume", "issue", "pages", "series", "number", "publisher"):
        value = meta.get(field)
        if field == "authors":
            value = (meta.get("authors") or [{}])[0].get("family", "")
        if not value:
            continue
        if field in user:
            out[field] = "user"
        elif register and register != "user" and detail.get("meta") is meta:
            out[field] = "register"
        elif str(value).lower() in first:
            out[field] = "title_page"
        else:
            out[field] = "search_hit"
    return out


def _register_options(project: Project, detail: dict) -> List[dict]:
    """The DOIs on offer, each saying what it is; what the settings rule out says so, the rest of the list stays open."""
    rule = cfg.load_settings(project.project_md).get("allowed_versions")
    options = []
    for c in (detail.get("register") or {}).get("candidates", []):
        excluded = rule == "published_only" and c.get("type") == "working_paper"
        options.append({"value": c["doi"], "type": c.get("type", ""), "excluded": excluded,
                        "label": registry.candidate_label(c),
                        "then": t("review.then_register_excluded" if excluded else "review.then_register_doi")})
    options.append({"value": "none", "type": "", "excluded": False, "label": t("review.choice_register_none"),
                    "then": t("review.then_register_none")})
    return options


def _choices(project: Project, kind: str) -> Tuple[str, ...]:
    """The answers that can work under the settings. "Cite as working paper" under published_only would only drop the
    source without saying so (e.g. Łuczyk)."""
    values = cfg.load_settings(project.project_md)
    if kind == "version" and values.get("allowed_versions") == "published_only":
        return tuple(c for c in CHOICES[kind] if c != "working_paper")
    return CHOICES[kind]


def show(project: Project, no_or_kid: str) -> dict:
    item = _item(project, no_or_kid)
    rows = cand.load_rows(project)
    row = next(r for r in rows if r["kid"] == item["kid"])
    detail = cand.detail_load(project, item["kid"])
    meta = _meta_for(project, item, detail, row)
    signals = (detail.get("version") or {}).get("signals", [])
    question = {
        "version": t("review.q_version", signals="; ".join(signals[:3]) or "-"),
        "cite_as": t("review.q_cite_as", series=(_wp_hit(detail) or {}).get("series", ""),
                     year=(_wp_hit(detail) or {}).get("year", "")),
        "meta": t("review.q_meta"),
        "pages": t("review.q_pages", pages=printed_list(project, item["kid"], [p["pdf"] for p in _limited_pages(detail)])),
        "reading": _reading_question(project, item["kid"], detail),
        "register": t("review.q_register"),
    }[item["kind"]]
    weight = importance(row)
    if item["kind"] == "register":
        offered = _register_options(project, detail)
        best = next((o["value"] for o in offered if o["type"] == "article" and not o["excluded"]), "")
        options = [{"value": o["value"], "label": o["label"], "then": o["then"],
                    "fill": t("review.fill", no=item["no"], label=o["value"] if o["value"] != "none" else o["label"])}
                   for o in offered]
        return {"no": item["no"], "kid": item["kid"], "kind": item["kind"], "title": item["title"], "question": question,
                "why": t("review.why_register"), "importance": weight["text"], "recommended": best,
                "evidence": [], "citation": "", "provenance": {}, "options": options, "pdf": None, "link": None}
    choices = _choices(project, item["kind"])
    labels = {c: t(f"review.choice_{item['kind']}_{c}") for c in choices}
    return {"no": item["no"], "kid": item["kid"], "kind": item["kind"], "title": item["title"], "question": question,
            "why": t(f"review.why_{item['kind']}"), "importance": weight["text"],
            "recommended": _recommended(item["kind"], weight["level"]),
            # the reading case names its damaged pages with the reader's reasons in the question; the title page says
            # nothing about them (earlier: the card showed page 1 and "columns mixed" for every source)
            "evidence": [] if item["kind"] == "reading" else evidence(project, item["kid"]),
            "citation": citation_line(meta), "provenance": provenance(project, item["kid"], meta, detail) if meta else {},
            "options": [{"value": c, "label": labels[c], "then": t(f"review.then_{item['kind']}_{c}"),
                         "fill": t("review.fill", no=item["no"], label=labels[c])}
                        for c in choices],
            "pdf": project.rel(project.inbox_dir / f"{item['kid']}.pdf")
            if (project.inbox_dir / f"{item['kid']}.pdf").is_file() else None,
            "link": None}


def _reading_question(project: Project, kid: str, detail: dict) -> str:
    """The damaged sample pages, each with its printed page and the reader's reason."""
    rc = detail.get("reading_check") or {}
    printed = {p["pdf"]: p["printed"] for p in _pages(project, kid)}
    damaged = [(int(p), v.get("reason", "")) for p, v in (rc.get("verdicts") or {}).items()
               if v.get("verdict") in ("partial", "unreadable")]
    pages = "; ".join(t("verdict.page_reason", page=printed.get(p, "?") if printed.get(p, "?") != "?" else f"PDF {p}",
                        reason=(reason or "-").rstrip(". ")) for p, reason in sorted(damaged))
    return t("review.q_reading", bad=len(damaged), total=len(rc.get("verdicts") or {}), pages=pages or "-")


def printed_list(project: Project, kid: str, pdf_pages: List[int], key: str = "") -> str:
    """Pages as the user finds them in the PDF's own numbering (earlier: some messages named PDF pages,
    others printed ones); "PDF n" where the PDF has no number on that page. With `key`, the full text of a source
    taken over is read."""
    md = project.sources_dir / f"{key}.md" if key else None
    pages = pdftext.split_pages(read_text(md)) if md is not None and md.is_file() else _pages(project, kid)
    printed = {p["pdf"]: p["printed"] for p in pages}
    return ", ".join(str(printed[p]) if printed.get(p, "?") != "?" else f"PDF {p}" for p in pdf_pages) or "-"


def importance(row: Dict[str, str]) -> dict:
    """How much the source matters, in one sentence from the relevance rating (earlier: the user
    rejected the key source of the paper because the question did not say it was one). An own source is not rated:
    the user brought it (earlier: Mann's PDF was called marginal, "little lost without it")."""
    if row.get("kid", "").startswith("o") and not row.get("relevance"):
        return {"level": "own", "text": t("review.importance_own")}
    relevance = int(row.get("relevance") or 0)
    level = "high" if relevance >= 3 or row.get("key_source") == "yes" else "medium" if relevance == 2 else "low"
    text = t(f"review.importance_{level}", reason=(row.get("relevance_reason") or "").rstrip(".") or "-")
    if int(row.get("cited_by") or 0):
        text += " " + t("review.importance_cited", n=row["cited_by"])
    return {"level": level, "text": text}


def _recommended(kind: str, level: str) -> str:
    """The answer to suggest, only where the importance decides it: get an important source, drop a marginal one.
    Whether a working paper or a version is acceptable stays the user's call, without a suggestion."""
    if kind == "cite_as":
        return {"high": "self_fetch", "low": "reject"}.get(level, "")
    if kind == "pages" and level != "low":
        return "block"
    return ""


def _limited_pages(detail: dict) -> List[dict]:
    info = (detail.get("fulltext") or {}).get("info") or {}
    blocked = set(info.get("blocked_pages", []))
    return [p for p in info.get("page_quality", []) if p["quality"] in ("medium", "poor") and p["pdf"] not in blocked]


# ---------------------------------------------------------------- the user's decision

def decide(project: Project, no_or_kid: str, choice: str, sets: List[str], user_input: str, mailto: str = "") -> dict:
    from . import pipeline, selffetch, sources
    item = _item(project, no_or_kid)
    created, _ = _items(project)
    since = item.get("since") or created
    entry = sources.require_input(project, user_input)
    text = str(entry.get("text", ""))
    if str(entry.get("time", "")) <= since:
        raise PaperError(t("err.review_input_too_old", n=user_input, no=item["no"]))
    if item["kind"] == "register":
        offered = _register_options(project, cand.detail_load(project, item["kid"]))
        choices = tuple(o["value"] for o in offered)
        label = choice if choice != "none" else t("review.choice_register_none")
    else:
        choices = _choices(project, item["kind"])
        label = t(f"review.choice_{item['kind']}_{choice}") if choice in choices else ""
    if choice not in choices:
        raise PaperError(t("err.review_choice", choice=choice, allowed=", ".join(choices)))
    changes = _parse_sets(sets)
    names_case = bool(re.search(rf"(?:nr\.?|no\.?|#)\s*{re.escape(item['no'])}\b", text, re.I)) \
        or bool(re.search(rf"\b{re.escape(item['kid'])}\b", text))
    # a correction typed in own words names the case and the values instead of the label
    if not names_case or (label.lower() not in text.lower() and not (choice == "correct" and changes)):
        raise PaperError(t("err.review_literal", n=user_input, no=item["no"], label=label))
    # the kind of source is checked by its word ("working paper", "Buchkapitel"), every other value literally
    missing_in_text = [v for f, v in changes.items()
                       if (t(f"source_type.{v}") if f == "type" else v).lower() not in text.lower()]
    if missing_in_text:
        raise PaperError(t("err.review_value_not_in_input", n=user_input, values=", ".join(missing_in_text)))

    rows = cand.load_rows(project)
    row = next(r for r in rows if r["kid"] == item["kid"])
    detail = cand.detail_load(project, item["kid"])
    decisions = detail.setdefault("decisions", {})
    decisions["review_sha"] = (detail.get("fulltext") or {}).get("sha256", "")
    decisions["review_input"] = str(user_input)
    result_extra: Dict[str, object] = {}
    if choice in ("reject", "better_pdf"):
        decisions["review_reject"] = True
    elif item["kind"] == "reading":
        decisions["reading_accept"] = True
    elif item["kind"] == "register":
        if choice == "none":
            decisions["review_reject"] = True
            row["selection"] = "no"
        else:
            decisions["meta_doi"] = choice
    elif item["kind"] == "version":
        decisions["version"] = choice
    elif item["kind"] == "cite_as":
        if choice == "yes":
            decisions["cite_as"] = {"econbiz_id": (_wp_hit(detail) or {}).get("id", "")}
        else:
            decisions["self_fetch"] = True
            result_extra.update(selffetch.start(project, item["kid"]))
    elif item["kind"] == "meta":
        meta = dict(_meta_for(project, item, detail, row) or registry.empty_meta())
        for field, value in changes.items():
            meta[field] = _field_value(field, value)
        meta["years"] = [meta["year"]] if meta.get("year") else []
        missing = bib.missing_fields(meta)
        if missing:
            raise PaperError(t("err.review_meta_incomplete", fields=", ".join(missing)))
        decisions["meta_user"] = meta
        decisions["meta_user_fields"] = sorted(changes)
    elif item["kind"] == "pages":
        decisions["blocked_pages"] = [p["pdf"] for p in _limited_pages(detail)]
    decisions["time"] = now_iso()
    cand.detail_save(project, item["kid"], detail)
    append_log(project.decisions_md, t("log.review", time=now_iso(), kid=item["kid"], title=item["title"][:80],
                                       label=label, input=user_input))
    if item["kid"].startswith("o"):                       # own sources are checked (and taken over) by the import
        sources.import_own(project, mailto=mailto)
        build(project)
        row = next(r for r in cand.load_rows(project) if r["kid"] == item["kid"])
        return {"kid": item["kid"], "choice": choice, "complete": row["complete"], "reason": row["reason"]}
    values = cfg.load_settings(project.project_md)
    pipeline.check_candidate(project, row, values, mailto)
    chosen = item["kind"] == "reading" and choice == "accept" and row["complete"] == "yes"
    if chosen:
        row["selection"] = "chosen"                       # the sample only comes after the user chose this source
    cand.save_rows(project, rows)
    if chosen:
        result_extra.update(sources.install_chosen(project, item["kid"]))
    build(project)
    return {"kid": item["kid"], "choice": choice, "complete": row["complete"], "reason": row["reason"], **result_extra}


def _parse_sets(sets: List[str]) -> Dict[str, str]:
    out = {}
    for item in sets or []:
        field, sep, value = item.partition("=")
        field, value = field.strip(), value.strip()
        if not sep or field not in SETTABLE or not value or (field == "type" and value not in SOURCE_TYPE_WORDS):
            raise PaperError(t("err.review_set", item=item, fields=", ".join(SETTABLE)))
        out[field] = value
    return out


def _field_value(field: str, value: str):
    if field == "year":
        if not re.fullmatch(r"(1[5-9]|20)\d{2}", value):
            raise PaperError(t("err.review_set", item=f"year={value}", fields="year: four digits"))
        return int(value)
    if field == "pages":
        if not re.fullmatch(r"\d+(\s*[-–]\s*\d+)?", value):
            raise PaperError(t("err.review_set", item=f"pages={value}", fields="pages: n or n-m"))
        return value.replace("–", "-").replace(" ", "")
    if field == "authors":
        return [{"family": f, "given": g} for f, g in (_split_name(a) for a in value.split(";") if a.strip())]
    return value


# ---------------------------------------------------------------- the title page read by the reader agent

FIELD_FORMATS = {"year": r"(1[5-9]|20)\d{2}", "volume": r"\d{1,5}", "issue": r"[\w./-]{1,12}",
                 "pages": r"\d+\s*[-–]\s*\d+|\d+", "number": r"[\w./-]{1,20}"}
TITLE_PAGE_FIELDS = ("journal", "volume", "issue", "pages", "year", "publisher", "series", "number", "booktitle")


def sample(project: Project, no_or_kid: str) -> dict:
    """The title page as a sample file for the reader agent (kind meta): only this page, never the full text."""
    item = _item(project, no_or_kid)
    pages = [p for p in _pages(project, item["kid"]) if p["text"].strip()]
    if not pages:
        raise PaperError(t("err.decide_no_fulltext", kid=item["kid"]))
    first = pages[0]
    path = project.sample_dir / f"{item['kid']}_p{first['pdf']}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"<!-- {item['kid']}, PDF page {first['pdf']}, title page -->\n\n{first['text']}\n", encoding="utf-8")
    return {"kid": item["kid"], "page": first["pdf"], "file": project.rel(path)}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def store_fields(project: Project, no_or_kid: str, text: str) -> dict:
    """Takes over the details the reader agent read off the title page: only a value that stands in a line that
    stands word for word on the title page, and only in the right format. Everything else is rejected."""
    item = _item(project, no_or_kid)
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise PaperError(t("err.rating_json", error=exc))
    fields = data.get("fields", data) if isinstance(data, dict) else {}
    pages = [p for p in _pages(project, item["kid"]) if p["text"].strip()]
    page_text = _norm(pages[0]["text"]) if pages else ""
    accepted, rejected = {}, []
    for field, entry in (fields or {}).items():
        value = str((entry or {}).get("value", "")).strip() if isinstance(entry, dict) else ""
        line = _norm(str((entry or {}).get("line", ""))) if isinstance(entry, dict) else ""
        if field not in TITLE_PAGE_FIELDS or not value:
            continue
        if not line or line not in page_text:
            rejected.append({"field": field, "why": t("review.field_line_missing")})
        elif _norm(value) not in line:
            rejected.append({"field": field, "why": t("review.field_value_missing")})
        elif field in FIELD_FORMATS and not re.fullmatch(FIELD_FORMATS[field], value):
            rejected.append({"field": field, "why": t("review.field_format")})
        else:
            accepted[field] = value
    detail = cand.detail_load(project, item["kid"])
    detail["review_fields"] = accepted
    cand.detail_save(project, item["kid"], detail)
    return {"kid": item["kid"], "accepted": accepted, "rejected": rejected}


def applies(detail: dict) -> bool:
    """A review decision counts only for the PDF it was made on."""
    decisions = detail.get("decisions", {})
    sha = decisions.get("review_sha")
    return not sha or sha == (detail.get("fulltext") or {}).get("sha256", "")


def drop_outdated(detail: dict) -> bool:
    """Removes review decisions made on another PDF. True if something was removed."""
    if applies(detail):
        return False
    decisions = detail.get("decisions", {})
    for key in REVIEW_KEYS:
        decisions.pop(key, None)
    detail["review_outdated"] = now_iso()
    return True
