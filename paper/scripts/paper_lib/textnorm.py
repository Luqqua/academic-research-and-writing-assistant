"""Normalisation of text, titles and names for comparisons (quote search, register matching, duplicates)."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache
from typing import List, Optional

# Thresholds, documented in one place.
TITLE_MATCH = 0.90          # title similarity for "same work"
TITLE_SCOUT_MATCH = 0.93    # title from the scout list against raw hits

# Letters without a combining accent stay as they are in NFKD: without them "Łuczyk" lost its first letter in the
# comparison key and was not found on her own title page.
_FOLD = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss", "Ł": "L", "ł": "l",
                       "Ø": "Oe", "ø": "oe", "Đ": "D", "đ": "d", "Æ": "Ae", "æ": "ae", "Œ": "Oe", "œ": "oe",
                       "Þ": "Th", "þ": "th", "Ð": "D", "ð": "d", "ı": "i"})
_QUOTES = str.maketrans({c: '"' for c in "„“”‟«»‹›‚‘’‛'`´"})
_DASHES = str.maketrans({c: "-" for c in "‐‑‒–—―−"})
_LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}
_SOFT = dict.fromkeys(map(ord, "­​‌‍﻿"), None)


def fold(text: str) -> str:
    """Spell out umlauts, drop accents: Müller -> Mueller, Gödel -> Goedel, Šik -> Sik."""
    text = text.translate(_FOLD)
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c))


def normalize_text(text: str) -> str:
    """For the quote search: NFKC, ligatures, quotation marks, dashes, hyphenation, whitespace.

    Case is kept (a verbatim quote must match it).
    """
    for lig, rep in _LIGATURES.items():
        text = text.replace(lig, rep)
    text = unicodedata.normalize("NFKC", text).translate(_SOFT).translate(_QUOTES).translate(_DASHES)
    # Hyphenation at line end: "Wett-\nbewerb" -> "Wettbewerb" (only before lowercase letters).
    text = re.sub(r"(\w)-\s*\n\s*([a-zäöüß])", r"\1\2", text)
    return " ".join(text.split())


def normalize_text_hyphen_kept(text: str) -> str:
    """As normalize_text, but a hyphen at the end of a line stays and only the line break goes ("commercia-\\nlisation"
    -> "commercia-lisation"; "large-\\nscale" -> "large-scale"). A checker that copies a passage line by line keeps the
    hyphen; such a passage is then found as it stands (earlier: 5 passages were found only with
    tolerance and went to the user for "check by hand")."""
    for lig, rep in _LIGATURES.items():
        text = text.replace(lig, rep)
    text = unicodedata.normalize("NFKC", text).translate(_SOFT).translate(_QUOTES).translate(_DASHES)
    text = re.sub(r"(\w)-\s*\n\s*([a-zäöüß])", r"\1-\2", text)
    return " ".join(text.split())


def normalize_loose(text: str) -> str:
    """For similarity and tolerant search: additionally lowercase, umlauts folded, punctuation removed."""
    text = fold(normalize_text(text)).lower()
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


@lru_cache(maxsize=8192)
def normalize_title(title: str) -> str:
    title = re.sub(r"\s*(\.\.\.|…)\s*$", "", title or "")
    title = re.sub(r"<[^>]+>", "", title)   # Crossref sometimes delivers <i>…</i>
    return normalize_loose(title)


def title_variants(title: str, subtitle: str = "") -> List[str]:
    """Main title, full title, title with subtitle (normalised)."""
    return list(_title_variants(title or "", subtitle or ""))


@lru_cache(maxsize=8192)
def _title_variants(title: str, subtitle: str) -> tuple:
    variants = {normalize_title(title)}
    if subtitle:
        variants.add(normalize_title(f"{title}: {subtitle}"))
    main = re.split(r"\s*[:?!.]\s+|\s+-\s+", title or "", maxsplit=1)[0]
    if main and len(main) >= 12:
        variants.add(normalize_title(main))
    return tuple(v for v in variants if v)


def ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def similar_at_least(a: str, b: str, threshold: float) -> bool:
    """ratio(a, b) >= threshold, with the cheap upper bounds first (earlier: 400 hits took 129 s)."""
    if not a or not b:
        return False
    if 2 * min(len(a), len(b)) / (len(a) + len(b)) < threshold:
        return False
    m = SequenceMatcher(None, a, b, autojunk=False)
    return m.quick_ratio() >= threshold and m.ratio() >= threshold


def titles_match(a: str, b: str, threshold: float) -> bool:
    """title_similarity(a, b) >= threshold, quickly."""
    truncated = bool(re.search(r"(\.\.\.|…)\s*$", a or ""))
    na = normalize_title(a or "")
    for nb in title_variants(b):
        if truncated and len(na) >= 20 and nb.startswith(na):
            return True
        if similar_at_least(na, nb, threshold):
            return True
    return False


def title_similarity(a: str, b: str, b_subtitle: str = "") -> float:
    """Highest similarity of two titles; truncated titles ("…") count as a prefix."""
    truncated = bool(re.search(r"(\.\.\.|…)\s*$", a or ""))
    na = normalize_title(a)
    best = 0.0
    for nb in title_variants(b, b_subtitle):
        if truncated and len(na) >= 20 and nb.startswith(na):
            return 1.0
        best = max(best, ratio(na, nb))
    return best


def family_key(name: str) -> str:
    """Comparison key for a family name: last word, folded, lowercase ("K. Li" -> "li")."""
    name = fold(name or "").lower()
    name = re.sub(r"[^a-z\s-]", " ", name)
    parts = [p for p in re.split(r"[\s-]+", name) if p]
    return parts[-1] if parts else ""


def family_from_display(name: str) -> str:
    """Family name from "Müller, Anna", "Anna Müller", "A Müller" or "AK Müller"."""
    name = (name or "").strip()
    if "," in name:
        return name.split(",", 1)[0].strip()
    parts = name.split()
    return parts[-1] if parts else ""


def same_family(a: str, b: str) -> bool:
    ka, kb = family_key(a), family_key(b)
    return bool(ka) and ka == kb


def article_pages(pages: str, article_number: str = "") -> str:
    """Pages of a journal article as they belong in the citation. Many online journals have no pages but an article
    number (Elsevier 100427, PLOS e0123456); registers list it as the "page". It is kept as "Article 100427" (APA 7
    prints "6, Article 100427") and never taken for a page or filled with the pages of the PDF (earlier: Maua et al. was
    cited with pages 1-12, which the journal does not have)."""
    value = (pages or "").strip() or (article_number or "").strip()
    m = re.fullmatch(r"(?i)article\s+(\S+)", value)
    if m:
        return f"Article {m.group(1)}"
    if re.fullmatch(r"\d{5,}|[eE]\d+", value) or (not (pages or "").strip() and value):
        return f"Article {value}"
    return value


def year_matches(year: Optional[int], candidates, tolerance: int = 1) -> bool:
    if year is None:
        return True
    return any(c is not None and abs(int(c) - int(year)) <= tolerance for c in candidates)


def to_int(value) -> Optional[int]:
    try:
        return int(str(value).strip()[:4])
    except (TypeError, ValueError):
        return None


def year_of(value) -> Optional[int]:
    """Year from any text ("August 2026", "2021-05", 2019)."""
    m = re.search(r"(?<!\d)(1[5-9]\d{2}|20\d{2})(?!\d)", str(value or ""))
    return int(m.group(1)) if m else None


def normalize_doi(doi: str) -> str:
    doi = (doi or "").strip()
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", doi, flags=re.I)
    doi = re.sub(r"\s*\[DOI\]\s*$", "", doi)
    return doi.lower() if doi.startswith("10.") else ""


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    url = re.sub(r"^https?://", "", url, flags=re.I)
    url = re.sub(r"^www\.", "", url)
    return url.rstrip("/").lower()


def ascii_key(text: str) -> str:
    """For citation keys: letters and digits only, umlauts spelled out."""
    return re.sub(r"[^A-Za-z0-9]", "", fold(text or ""))
