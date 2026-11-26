"""Permission rules in <project>/.claude/settings.json: fixed rules from the template plus MCP rules from profiles.

The ask rules make Claude Code ask before every run of an analysis script ('paper data run'); ask rules take
precedence over allow rules, also over Bash(paper *) and the allowed tools of a skill.

MCP rules are generated: allow the tools of the active profiles, deny their blocked tools and every tool of
servers that only inactive profiles use. Rules for known profile servers are replaced on every run, all other
rules of the user stay untouched.
"""

from __future__ import annotations

import json
from typing import Dict, List, Set, Tuple

from . import profiles, settings as cfg
from .common import PaperError, Project, read_text, save_json
from .i18n import t
from .snapshot import snapshot


# Rules of earlier versions that are wrong now. "inbox/*" also matches the folder inbox/sample/ and with it
# everything inside, so the reader agent could not read its sample pages.
OBSOLETE = {"Read(/02_literature/inbox/*)", "Read(/02_literature/inbox/**)"}
KEYS = ("allow", "ask", "deny")


def settings_path(project: Project):
    return project.root / ".claude" / "settings.json"


def _template() -> Dict[str, List[str]]:
    from .init_project import template
    return json.loads(template("settings.project.json"))["permissions"]


def _server(prefix: str) -> str:
    return prefix.rstrip("_")


def mcp_rules(active: List[str]) -> Tuple[List[str], List[str], Set[str]]:
    """(allow, deny, prefixes of all known profile servers)."""
    allow: List[str] = []
    deny: List[str] = []
    known: Dict[str, bool] = {}
    for name in sorted(profiles.available()):
        try:
            prof = profiles.load(name)
        except PaperError:
            continue
        prefix = prof.get("tool_prefix", "")
        if not prefix:
            continue
        is_active = name in active
        known[prefix] = known.get(prefix, False) or is_active
        if is_active:
            allow += [prefix + tool for tool in prof.get("tools", {})]
            deny += [prefix + tool for tool in prof.get("blocked", [])]
    deny += [_server(prefix) for prefix, used in known.items() if not used]
    return sorted(set(allow)), sorted(set(deny)), set(known)


def _managed(rule: str, prefixes: Set[str]) -> bool:
    return any(rule.startswith(p) or rule == _server(p) for p in prefixes)


def wanted(project: Project) -> Dict[str, List[str]]:
    values = cfg.load_settings(project.project_md)
    base = _template()
    allow, deny, _ = mcp_rules(cfg.get_list(values, "search_profiles"))
    return {"allow": base["allow"] + allow, "ask": base.get("ask", []), "deny": base["deny"] + deny}


def _load(project: Project) -> dict:
    path = settings_path(project)
    if not path.is_file():
        return {}
    try:
        data = json.loads(read_text(path))
    except ValueError:
        raise PaperError(t("err.settings_json_invalid"))
    return data if isinstance(data, dict) else {}


def missing(project: Project) -> List[str]:
    """Rules that should be there but are not (empty = up to date)."""
    perms = _load(project).get("permissions", {})
    want = wanted(project)
    lacking = [r for key in KEYS for r in want[key] if r not in perms.get(key, [])]
    return lacking + sorted(r for key in KEYS for r in perms.get(key, []) if r in OBSOLETE)


def apply(project: Project) -> Dict[str, int]:
    """Brings the rules up to date. Returns the number of added and removed rules."""
    values = cfg.load_settings(project.project_md)
    _, _, prefixes = mcp_rules(cfg.get_list(values, "search_profiles"))
    want = wanted(project)
    current = _load(project)
    perms = current.setdefault("permissions", {})
    added = removed = 0
    for key in KEYS:
        old = perms.get(key, [])
        keep = [r for r in old if (not _managed(r, prefixes) or r in want[key]) and r not in OBSOLETE]
        removed += len(old) - len(keep)
        new = keep + [r for r in want[key] if r not in keep]
        added += len(new) - len(keep)
        perms[key] = new
    if added or removed or not settings_path(project).is_file():
        snapshot(project, settings_path(project))
        save_json(settings_path(project), current)
    return {"added": added, "removed": removed}
