#!/usr/bin/env bash
# Download and run the eLO Textual installer menu.
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/leonguyen/eLO/main/tools/run-elo-menu.sh | bash
set -euo pipefail

RAW_BASE="https://raw.githubusercontent.com/leonguyen/eLO/main"
MENU_URL="${ELO_MENU_URL:-$RAW_BASE/tools/elo_install_menu.py}"
TMP_MENU="$(mktemp -t elo_install_menu.XXXXXX.py)"
cleanup() { rm -f "$TMP_MENU"; }
trap cleanup EXIT

need() { command -v "$1" >/dev/null 2>&1; }

if ! need python3; then
  echo "python3 is required. Install Python 3 and retry." >&2
  exit 1
fi

# Ensure pip is available (best effort).
if ! python3 -m pip --version >/dev/null 2>&1; then
  echo "python3-pip not found; attempting to bootstrap..." >&2
  if need apt-get; then
    apt-get update >/dev/null 2>&1 && apt-get install -y python3-pip >/dev/null 2>&1 || true
  fi
fi

# Ensure textual is installed.
if ! python3 -c "import textual" >/dev/null 2>&1; then
  echo "Installing textual..." >&2
  python3 -m pip install -q --upgrade textual
fi

echo "Downloading eLO installer menu..." >&2
if need curl; then
  curl -fsSL "$MENU_URL" -o "$TMP_MENU"
elif need wget; then
  wget -qO "$TMP_MENU" "$MENU_URL"
else
  echo "curl or wget is required." >&2
  exit 1
fi

chmod +x "$TMP_MENU"
exec python3 "$TMP_MENU" "$@"
