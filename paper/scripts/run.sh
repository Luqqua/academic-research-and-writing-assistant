#!/bin/sh
# The one way to Python for everything in the plugin "paper": hooks, the command "paper", the panel and the
# EconBiz server. POSIX sh, so it works where Python is missing and can then say what to do.
#
#   run.sh hook <name>     a hook (hooks/hooks.json); the hook input comes on stdin
#   run.sh cli <args...>   the command "paper" (bin/paper, panel); "paper setup python" needs no Python
#   run.sh econbiz         the EconBiz MCP server (.mcp.json); likewise openalex and core
#   run.sh --which         print the Python that would be used (exit 1 if none)
#
# Python, in this order: the plugin's own (<plugin data>/python, from "paper setup python"); a system Python 3.9+
# that really starts (PATH, Homebrew, python.org, /usr/bin, but not the macOS stub without the Xcode tools);
# nothing else. PAPER_RUN_PYTHONS (colon separated) replaces the system list; for tests.
#
# Gates fail closed: if no Python is found, or Python fails while running a hook, every PreToolUse hook denies
# inside a paper project (state.json with "plugin": "paper" in the folder or above, up to the home folder) and
# names /paper:setup; UserPromptSubmit and SessionStart add a note. Outside a project everything stays silent.
ROOT=$(cd "$(dirname "$0")/.." && pwd)
MIN_PY='import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'

data_dir() {
  for d in "${CLAUDE_PLUGIN_DATA:-}" "${PAPER_PLUGIN_DATA:-}"; do
    [ -n "$d" ] && { echo "$d"; return 0; }
  done
  # An installed copy lives in <base>/cache/<marketplace>/<plugin>/<version>, its data in <base>/data/<plugin>-<marketplace>
  case "$ROOT" in
    */plugins/cache/*/*/*)
      plug=$(dirname "$ROOT"); market=$(dirname "$plug"); base=$(dirname "$(dirname "$market")")
      echo "$base/data/$(basename "$plug")-$(basename "$market")"; return 0 ;;
  esac
  return 1
}

works() {
  [ -n "$1" ] && [ -x "$1" ] || return 1
  case "$1" in
    /usr/bin/python3)          # on macOS only a stub until the Xcode command line tools are installed
      if [ "$(uname -s)" = Darwin ]; then xcode-select -p >/dev/null 2>&1 || return 1; fi ;;
  esac
  "$1" -c "$MIN_PY" >/dev/null 2>&1
}

find_python() {
  data=$(data_dir) && [ -x "$data/python/bin/python3" ] && { echo "$data/python/bin/python3"; return 0; }
  if [ -n "${PAPER_RUN_PYTHONS+x}" ]; then
    list=$PAPER_RUN_PYTHONS
  else
    list="$(command -v python3 2>/dev/null):/opt/homebrew/bin/python3:/usr/local/bin/python3"
    list="$list:/Library/Frameworks/Python.framework/Versions/Current/bin/python3:/usr/bin/python3"
  fi
  old_ifs=$IFS; IFS=:
  for cand in $list; do
    if works "$cand"; then IFS=$old_ifs; echo "$cand"; return 0; fi
  done
  IFS=$old_ifs
  return 1
}

# ---------------------------------------------------------------- language and project, without Python

project_of() {
  d=$1
  [ -n "$d" ] || return 1
  case "$d" in /*) ;; *) d="$PWD/$d" ;; esac
  while [ ! -d "$d" ] && [ "$d" != / ]; do d=$(dirname "$d"); done
  while :; do
    if [ -f "$d/state.json" ] && grep -q '"plugin"[[:space:]]*:[[:space:]]*"paper"' "$d/state.json" 2>/dev/null; then
      echo "$d"; return 0
    fi
    { [ "$d" = "$HOME" ] || [ "$d" = / ]; } && return 1
    d=$(dirname "$d")
  done
}

language() {      # $1: project folder or empty
  lang=""
  [ -n "$1" ] && [ -f "$1/project.md" ] && \
    lang=$(sed -n 's/^[[:space:]]*[-*][[:space:]]*ui_language:[[:space:]]*\([a-z][a-z]\).*/\1/p' "$1/project.md" | head -n 1)
  [ -n "$lang" ] || lang=${PAPER_UI_LANGUAGE:-${CLAUDE_PLUGIN_OPTION_UI_LANGUAGE:-}}
  [ -n "$lang" ] || case "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}" in de*) lang=de ;; esac
  [ "$lang" = de ] && echo de || echo en
}

say() {           # $1 language, $2 English, $3 German
  if [ "$1" = de ]; then printf '%s' "$3"; else printf '%s' "$2"; fi
}

field() {         # first string value of a JSON key in $INPUT (enough for cwd, file_path, path, command)
  printf '%s' "$INPUT" | sed -n "s/.*\"$1\"[[:space:]]*:[[:space:]]*\"\\([^\"]*\\)\".*/\\1/p" | head -n 1
}

setup_command() { # the Bash commands that may run without Python: they install it or say what is missing
  printf '%s' "$1" | grep -Eq '^[[:space:]]*(paper|sh [^ ]*run\.sh cli|[^ ]*/bin/paper)[[:space:]]+setup[[:space:]]+(python|check)([[:space:]]+--?[a-z-]+)*[[:space:]]*$'
}

fail_closed() {   # $1 hook name, $2 reason: missing | broken
  project=$(project_of "$(field cwd)") || project=$(project_of "$(field file_path)") || \
    project=$(project_of "$(field path)") || project=$(project_of "$PWD") || exit 0
  lang=$(language "$project")
  if [ "$2" = broken ]; then
    why=$(say "$lang" "Python is there but failed while checking (details in the plugin's logs/hooks.log)" \
                      "Python ist da, ist beim Prüfen aber abgestürzt (Einzelheiten in logs/hooks.log des Plugins)")
  else
    why=$(say "$lang" "No working Python 3.9 or newer was found on this computer" \
                      "Auf diesem Rechner wurde kein funktionierendes Python 3.9 oder neuer gefunden")
  fi
  case "$1" in
    pre_*)
      if [ "$1" = pre_bash ] && setup_command "$(field command)"; then exit 0; fi
      reason=$(say "$lang" \
        "Blocked by the plugin paper: its protection rules cannot run. $why. Until this is fixed every tool is blocked in this project. Tell the user in one sentence and offer /paper:setup, which sets up Python (after their consent; the command 'paper setup python' is allowed)." \
        "Gesperrt vom Plugin paper: Seine Schutzregeln können nicht laufen. $why. Bis das behoben ist, sind in diesem Projekt alle Werkzeuge gesperrt. Sag es dem Nutzer in einem Satz und biete /paper:setup an; es richtet Python ein (nach Zustimmung; der Befehl 'paper setup python' ist erlaubt).")
      printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"%s"}}\n' "$reason" ;;
    log_prompt|session_start)
      event=UserPromptSubmit; [ "$1" = session_start ] && event=SessionStart
      note=$(say "$lang" "paper: $why. The plugin's protection rules are off, so every tool is blocked in this project. Run /paper:setup." \
                         "paper: $why. Die Schutzregeln des Plugins laufen nicht, deshalb sind in diesem Projekt alle Werkzeuge gesperrt. Bitte /paper:setup ausführen.")
      printf '{"systemMessage":"%s","hookSpecificOutput":{"hookEventName":"%s","additionalContext":"%s"}}\n' "$note" "$event" "$note" ;;
  esac
  exit 0
}

run_hook() {
  INPUT=$(cat)
  if PY=$(find_python); then
    log=/dev/null
    data=$(data_dir) && mkdir -p "$data/logs" 2>/dev/null && log="$data/logs/hooks.log"
    if OUT=$(printf '%s' "$INPUT" | "$PY" "$ROOT/scripts/hooks/hook.py" "$1" 2>>"$log"); then
      [ -n "$OUT" ] && printf '%s\n' "$OUT"
      exit 0
    fi
    fail_closed "$1" broken
  fi
  fail_closed "$1" missing
}

no_python() {
  lang=$(language "$(project_of "$PWD")")
  say "$lang" \
    "paper: no working Python 3.9 or newer found. 'paper setup python' downloads the plugin's own Python (about 25 MB from GitHub, checksum checked) into the plugin's data folder; or run /paper:setup." \
    "paper: Kein funktionierendes Python 3.9 oder neuer gefunden. 'paper setup python' lädt ein eigenes Python für das Plugin (etwa 25 MB von GitHub, Prüfsumme geprüft) in den Datenordner des Plugins; oder /paper:setup ausführen." >&2
  echo >&2
}

case "${1:-}" in
  hook)
    [ -n "${2:-}" ] || exit 0
    run_hook "$2" ;;
  cli)
    shift
    if [ "${1:-}" = setup ] && [ "${2:-}" = python ]; then
      shift 2
      PAPER_DATA_DIR=$(data_dir) exec sh "$ROOT/scripts/setup_python.sh" "$@"
    fi
    PY=$(find_python) || { no_python; exit 3; }
    exec "$PY" "$ROOT/scripts/paper_cli.py" "$@" ;;
  econbiz|openalex|core)
    PY=$(find_python) || { no_python; exit 3; }
    exec "$PY" "$ROOT/scripts/${1}_mcp.py" ;;
  --which)
    find_python ;;
  *)
    echo "usage: run.sh hook <name> | cli <args> | econbiz | openalex | core | --which" >&2
    exit 2 ;;
esac
