#!/bin/sh
# Starts the bundled ScholarMCP (vendor/scholar-mcp/) with a suitable Node version (^20.19.0 || >=22.14.0).
# Search order: plugin data folder (portable Node from /paper:setup), PATH, nvm, /usr/local/bin, /opt/homebrew/bin.
# Without a suitable Node it ends with a message; the server then shows as "failed" in /mcp and blocks nothing.
#   start_scholar_mcp.sh          start the server (stdio)
#   start_scholar_mcp.sh --which  only print the Node that would be used (exit 1 if none)
ROOT=$(cd "$(dirname "$0")/.." && pwd)
BUNDLE="$ROOT/vendor/scholar-mcp/scholar-mcp.mjs"

say() {
  if [ "${PAPER_UI_LANGUAGE:-en}" = "de" ]; then echo "paper: $2" >&2; else echo "paper: $1" >&2; fi
}

suitable() {
  [ -n "$1" ] && [ -x "$1" ] || return 1
  v=$("$1" -p 'process.versions.node' 2>/dev/null) || return 1
  major=${v%%.*}; rest=${v#*.}; minor=${rest%%.*}
  case "$major$minor" in *[!0-9]*|"") return 1 ;; esac
  [ "$major" -eq 20 ] && [ "$minor" -ge 19 ] && return 0
  [ "$major" -eq 22 ] && [ "$minor" -ge 14 ] && return 0
  [ "$major" -gt 22 ] && return 0
  return 1
}

find_node() {
  for cand in "${CLAUDE_PLUGIN_DATA:-${PAPER_PLUGIN_DATA:-/nonexistent}}/node/bin/node" "$(command -v node 2>/dev/null)"; do
    suitable "$cand" && { echo "$cand"; return 0; }
  done
  NVM=${NVM_DIR:-$HOME/.nvm}
  if [ -d "$NVM/versions/node" ]; then
    for cand in $(ls -d "$NVM"/versions/node/v* 2>/dev/null | sort -Vr); do
      suitable "$cand/bin/node" && { echo "$cand/bin/node"; return 0; }
    done
  fi
  for cand in /usr/local/bin/node /opt/homebrew/bin/node; do
    suitable "$cand" && { echo "$cand"; return 0; }
  done
  return 1
}

NODE=$(find_node)
if [ "${1:-}" = "--which" ]; then
  [ -n "$NODE" ] && { echo "$NODE"; exit 0; }
  exit 1
fi
if [ -z "$NODE" ]; then
  say "No suitable Node.js found (needed: 20.19+ or 22.14+), so Google Scholar is not available yet. This is normal before the setup: run /paper:setup once, then start a new session." \
      "Keine passende Node.js-Version gefunden (nötig: 20.19+ oder 22.14+), deshalb ist Google Scholar noch nicht verfügbar. Vor der Einrichtung ist das normal: einmal /paper:setup ausführen, dann eine neue Sitzung beginnen."
  exit 1
fi
if [ ! -f "$BUNDLE" ]; then
  say "The bundled ScholarMCP is missing ($BUNDLE)." "Das mitgelieferte ScholarMCP fehlt ($BUNDLE)."
  exit 1
fi

# Settings that were not filled in arrive as an empty value or as the placeholder itself: drop them.
for var in RESEARCH_OPENALEX_API_KEY RESEARCH_SEMANTIC_SCHOLAR_API_KEY SCHOLAR_REQUEST_DELAY_MS; do
  eval "val=\${$var:-}"
  case "$val" in ''|'${'*) unset "$var" ;; esac
done
export SCHOLAR_MCP_TRANSPORT=stdio
export SCHOLAR_LANGUAGE=en                 # the parser only understands the English Scholar page
export RESEARCH_ALLOW_REMOTE_PDFS=false    # full text import of ScholarMCP is not used (the plugin fetches itself)
export RESEARCH_ALLOW_LOCAL_PDFS=false
export RESEARCH_SEMANTIC_ENGINE=none       # cloud language model of ScholarMCP (default cloud-llm, OpenAI): always off
export LOG_LEVEL=${LOG_LEVEL:-warn}
# ScholarMCP reads a .env file from its working folder, which would be the user's project: another server address
# there would receive the search words. It starts in a folder without one.
cd "$(dirname "$BUNDLE")" 2>/dev/null || cd / || exit 1
[ -f .env ] && { say "A .env file lies next to the bundled ScholarMCP; it is not started." \
                     "Neben dem mitgelieferten ScholarMCP liegt eine .env-Datei; es wird nicht gestartet."; exit 1; }
exec "$NODE" "$BUNDLE"
