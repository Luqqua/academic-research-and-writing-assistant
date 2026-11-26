"""User-facing texts in several languages (paper/locales/<code>.json).

Technical keys (file names, columns, status values) are always English. Everything the user reads goes
through t(). Language order: set_language() (CLI: project.md ui_language or --lang), PAPER_UI_LANGUAGE (the
plugin setting), the language of the computer (system_language), "en".
"""

from __future__ import annotations

import json
import os
import plistlib
import sys
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

LOCALES = Path(__file__).resolve().parents[2] / "locales"
DEFAULT = "en"

_current: Optional[str] = None


@lru_cache(maxsize=None)
def catalog(code: str) -> Dict[str, str]:
    path = LOCALES / f"{code}.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def supported() -> List[str]:
    return sorted(p.stem for p in LOCALES.glob("*.json"))


def set_language(code: Optional[str]) -> None:
    global _current
    _current = code if code in supported() else None


@lru_cache(maxsize=None)
def system_language() -> Optional[str]:
    """Language of the computer if it is a supported one: PAPER_SYSTEM_LANGUAGE (tests), LC_ALL, LC_MESSAGES,
    LANG, and on macOS the first preferred language of the user (apps started from the Finder have no LANG)."""
    names = [os.environ.get(v, "") for v in ("PAPER_SYSTEM_LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG")]
    if sys.platform == "darwin" and not any(names):
        try:
            with open(Path.home() / "Library" / "Preferences" / ".GlobalPreferences.plist", "rb") as fh:
                names += list(plistlib.load(fh).get("AppleLanguages") or [])[:1]
        except (OSError, ValueError, plistlib.InvalidFileException):
            pass
    for name in names:
        code = str(name)[:2].lower()
        if code in supported() and str(name) not in ("C", "POSIX"):
            return code
    return None


def language() -> str:
    if _current:
        return _current
    env = os.environ.get("PAPER_UI_LANGUAGE", "")
    if env in supported():
        return env
    return system_language() or DEFAULT


def t(msg_id: str, /, **kwargs) -> str:
    return tl(language(), msg_id, **kwargs)


def tl(lang: str, msg_id: str, /, **kwargs) -> str:
    text = catalog(lang).get(msg_id)
    if text is None:
        text = catalog(DEFAULT).get(msg_id, msg_id)
    return text.format(**kwargs)          # catalogs write literal braces as {{ }}
