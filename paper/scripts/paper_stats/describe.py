"""Describe a data file without showing rows: variables, kinds, missing values, summarised values only.

python -m paper_stats.describe <file>   (run by 'paper data describe' in the plugin's .venv; prints JSON)
Only aggregated values leave the computer this way; Claude never reads the raw data itself.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

TOP = 5
MAX_LABEL = 40
MIN_GROUP = 5          # a category with fewer answers is not shown by name (it could point to a person)
MAX_CATEGORIES = 20    # more distinct values: not a category
FREE_TEXT_LENGTH = 30  # mean length from which a text column counts as free text


def _kind(col) -> str:
    if pd.api.types.is_bool_dtype(col):
        return "category"
    if pd.api.types.is_numeric_dtype(col):
        return "number"
    text = col.dropna().astype(str)
    if text.empty:
        return "empty"
    if col.nunique(dropna=True) > MAX_CATEGORIES or text.str.len().mean() > FREE_TEXT_LENGTH:
        return "free_text"
    return "category"


def summary(path: Path, persons: bool = True) -> dict:
    """Column names, kinds, counts and summarised values only: never a row, never a free text answer, no category
    smaller than MIN_GROUP by name, and minimum and maximum only where at least MIN_GROUP values are given.
    persons False (a data source the user recorded as holding no details about persons, e.g. a deal database): every
    category up to MAX_CATEGORIES and the most common values of longer text columns are shown, so an analysis can be
    planned with the categories it will meet."""
    min_group = MIN_GROUP if persons else 1
    if path.suffix.lower() in (".xlsx", ".xlsm", ".xls"):
        df = pd.read_excel(path)
    else:
        try:
            df = pd.read_csv(path, sep=None, engine="python", encoding="utf-8-sig")
        except UnicodeDecodeError:
            df = pd.read_csv(path, sep=None, engine="python", encoding="cp1252")
    columns = []
    for name in df.columns:
        col = df[name]
        kind = _kind(col)
        info = {"name": str(name).strip()[:120], "kind": kind, "type": str(col.dtype), "count": int(col.count()),
                "missing": int(col.isna().sum())}
        if kind == "number":
            n = int(col.count())
            info.update(unique=int(col.nunique(dropna=True)),
                        mean=round(float(col.mean()), 4) if n else None,
                        sd=round(float(col.std()), 4) if n > 1 else None)
            if n >= min_group:
                info.update(min=float(col.min()), max=float(col.max()))
        elif kind == "free_text" and not persons:
            counts = col.dropna().astype(str).value_counts().head(TOP * 2)
            info["unique"] = int(col.nunique(dropna=True))
            info["top"] = [[str(k)[:MAX_LABEL], int(v)] for k, v in counts.items()]
        elif kind == "category":
            counts = col.astype(str).where(col.notna()).value_counts()
            shown = counts[counts >= min_group].head(TOP if persons else MAX_CATEGORIES)
            info["unique"] = int(col.nunique(dropna=True))
            info["top"] = [[str(k)[:MAX_LABEL], int(v)] for k, v in shown.items()]
            rest = int(counts.sum() - shown.sum())
            if rest:
                info["other"] = rest          # answers in smaller or further categories, counted together
        columns.append(info)
    privacy = {"min_group": MIN_GROUP, "free_text": "count only", "rows": "never shown"} if persons else \
        {"min_group": 1, "free_text": "most common values", "rows": "never shown", "persons": False}
    return {"file": path.name, "rows": int(len(df)), "columns": columns, "privacy": privacy}


if __name__ == "__main__":
    print(json.dumps(summary(Path(sys.argv[1]), persons="--no-persons" not in sys.argv[2:]), ensure_ascii=False))
