#!/bin/sh
# "paper setup python": downloads the plugin's own Python into <plugin data>/python. POSIX sh, because it must run
# where no Python exists yet. Called by run.sh (PAPER_DATA_DIR set there); only after the user's consent.
#
# The build is python-build-standalone (Astral, CPython under the PSF license) in a fixed version. Each archive is
# checked against the SHA-256 fixed below (taken from the release's SHA256SUMS and GitHub's asset digests) before
# anything is unpacked. macOS brings curl and shasum, Linux curl and sha256sum.
#   setup_python.sh [--force]     --force: install again although the same version is there
set -u
VERSION=3.12.15
RELEASE=20261003
BASE_URL=${PAPER_PYTHON_BASE_URL:-https://github.com/astral-sh/python-build-standalone/releases/download/$RELEASE}

lang=${PAPER_UI_LANGUAGE:-${CLAUDE_PLUGIN_OPTION_UI_LANGUAGE:-}}
[ -n "$lang" ] || case "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}" in de*) lang=de ;; esac
say() { if [ "$lang" = de ]; then echo "$2"; else echo "$1"; fi; }
fail() { say "paper: $1" "paper: $2" >&2; exit 1; }

case "$(uname -s)-$(uname -m)" in
  Darwin-arm64)  TRIPLE=aarch64-apple-darwin;      SHA=ad8d0c637c0a36b967b310e2c07254f4d2ca8cabaa7699e55ed6290aceb481a2; MB=25 ;;
  Darwin-x86_64) TRIPLE=x86_64-apple-darwin;       SHA=562c30864ece2cb1d3e0ad66a1acd498611a47e5a10ce81b99158bef1ccbd355; MB=25 ;;
  Linux-x86_64)  TRIPLE=x86_64-unknown-linux-gnu;  SHA=731af898886c5f821890dc901eca3c651cca8e51fa7308c159d12a1194aeac91; MB=34 ;;
  Linux-aarch64|Linux-arm64)
                 TRIPLE=aarch64-unknown-linux-gnu; SHA=6541297dd1798dec8b98c3ad7492808a5b9d1c126801ceb2011e7754cd20d1ce; MB=30 ;;
  *) fail "no Python build for this system ($(uname -s) $(uname -m)). Install Python 3.9 or newer yourself." \
          "Für dieses System ($(uname -s) $(uname -m)) gibt es kein Python zum Herunterladen. Bitte Python 3.9 oder neuer selbst installieren." ;;
esac
NAME="cpython-$VERSION+$RELEASE-$TRIPLE-install_only_stripped.tar.gz"

DATA=${PAPER_DATA_DIR:-}
[ -n "$DATA" ] || fail "the plugin's data folder is unknown (start a new session with the plugin active)." \
                       "Der Datenordner des Plugins ist unbekannt (eine neue Sitzung mit aktivem Plugin starten)."
TARGET="$DATA/python"
if [ "${1:-}" != --force ] && [ -x "$TARGET/bin/python3" ] && grep -q "\"version\": \"$VERSION\"" "$DATA/python.json" 2>/dev/null; then
  say "Python $VERSION is already set up: $TARGET/bin/python3" "Python $VERSION ist schon eingerichtet: $TARGET/bin/python3"
  exit 0
fi

command -v curl >/dev/null 2>&1 || fail "curl is missing." "curl fehlt."
if command -v shasum >/dev/null 2>&1; then sum() { shasum -a 256 "$1" | cut -d' ' -f1; }
elif command -v sha256sum >/dev/null 2>&1; then sum() { sha256sum "$1" | cut -d' ' -f1; }
else fail "neither shasum nor sha256sum found." "Weder shasum noch sha256sum gefunden."; fi

mkdir -p "$DATA" || fail "cannot create $DATA." "$DATA lässt sich nicht anlegen."
WORK=$(mktemp -d "$DATA/.python-download.XXXXXX") || fail "cannot create a temporary folder." "Kein Zwischenordner möglich."
trap 'rm -rf "$WORK"' EXIT INT TERM

say "Downloading Python $VERSION ($NAME, about $MB MB) from GitHub …" \
    "Lade Python $VERSION ($NAME, etwa $MB MB) von GitHub …" >&2
curl -fsSL --retry 2 --connect-timeout 20 --max-time 900 -o "$WORK/$NAME" "$BASE_URL/$NAME" \
  || fail "download failed ($BASE_URL/$NAME)." "Download fehlgeschlagen ($BASE_URL/$NAME)."
GOT=$(sum "$WORK/$NAME")
[ "$GOT" = "$SHA" ] || fail "checksum of $NAME does not match (expected $SHA, got $GOT); nothing was installed." \
                            "Die Prüfsumme von $NAME stimmt nicht (erwartet $SHA, erhalten $GOT); nichts wurde installiert."

mkdir "$WORK/x" && tar -xzf "$WORK/$NAME" -C "$WORK/x" \
  || fail "the archive could not be unpacked." "Das Archiv ließ sich nicht entpacken."
"$WORK/x/python/bin/python3" -c 'import sys, ssl, venv; assert sys.version_info >= (3, 9)' >/dev/null 2>&1 \
  || fail "the downloaded Python does not start." "Das heruntergeladene Python startet nicht."

rm -rf "$DATA/python.old"
[ -e "$TARGET" ] && mv "$TARGET" "$DATA/python.old"
mv "$WORK/x/python" "$TARGET" || fail "cannot move Python into $TARGET." "Python lässt sich nicht nach $TARGET verschieben."
rm -rf "$DATA/python.old"
printf '{"version": "%s", "release": "%s", "file": "%s", "sha256": "%s", "installed": "%s"}\n' \
  "$VERSION" "$RELEASE" "$NAME" "$SHA" "$(date +%Y-%m-%dT%H:%M:%S)" > "$DATA/python.json"
say "Python $VERSION is set up: $TARGET/bin/python3" "Python $VERSION ist eingerichtet: $TARGET/bin/python3"
