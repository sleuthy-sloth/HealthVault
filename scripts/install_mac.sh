#!/usr/bin/env bash
# Sets up the MacBook research-browser daemon (companions/mac_browser_sync.py).
# Does NOT install system services; pass --install-launchd to copy the launchd plist
# into ~/Library/LaunchAgents and load it (asks first).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROFILE_DIR="${BROWSER_PROFILE_DIR:-$HOME/Library/Application Support/Firefox/Profiles/healthvault-research}"
HUB_URL="${HUB_URL:-http://127.0.0.1:8000}"
STATE_DIR="$HOME/.healthvault"
PYTHON_BIN="${PYTHON_BIN:-python3}"

echo "== HealthVault Mac companion setup =="
echo "Repo:        $ROOT"
echo "Profile dir: $PROFILE_DIR"
echo "Hub URL:     $HUB_URL"

mkdir -p "$STATE_DIR"

if [ ! -d "$PROFILE_DIR" ]; then
  echo ""
  echo "NOTE: dedicated browser profile not found yet."
  echo "Create a separate Firefox profile for medical research (Profile Manager: firefox -P -no-remote)"
  echo "or a separate Chromium profile directory, then set BROWSER_PROFILE_DIR."
fi

cat > "$STATE_DIR/research-sync.env" <<EOF
# Written by scripts/install_mac.sh
PROFILE_DIR="$PROFILE_DIR"
HUB_URL="$HUB_URL"
STATE_FILE="$STATE_DIR/browser_sync_state.json"
# Set HEALTHVAULT_TOKEN in your shell/launchd environment to the Hub token.
# The daemon refuses non-local/non-tailnet Hub URLs (see --allow-remote).
EOF
if [ -z "${HEALTHVAULT_TOKEN:-}" ]; then
  echo "NOTE: HEALTHVAULT_TOKEN is not set in this shell. If the Hub has a token"
  echo "configured, export HEALTHVAULT_TOKEN before running/installing the daemon."
fi

echo ""
echo "Test the daemon once (dry run):"
echo "  $PYTHON_BIN \"$ROOT/companions/mac_browser_sync.py\" --profile-dir \"$PROFILE_DIR\" --hub \"$HUB_URL\" --dry-run"
echo ""
echo "Install the launchd job (runs every 15 minutes):"
echo "  $PYTHON_BIN \"$ROOT/companions/mac_browser_sync.py\" --profile-dir \"$PROFILE_DIR\" --hub \"$HUB_URL\""

if [ "${1:-}" = "--install-launchd" ]; then
  PLIST_SRC="$ROOT/companions/launchd/com.healthvault.research-sync.plist"
  PLIST_DST="$HOME/Library/LaunchAgents/com.healthvault.research-sync.plist"
  mkdir -p "$HOME/Library/LaunchAgents"
  sed \
    -e "s|__REPO_ROOT__|$ROOT|g" \
    -e "s|__PROFILE_DIR__|$PROFILE_DIR|g" \
    -e "s|__HUB_URL__|$HUB_URL|g" \
    -e "s|__PYTHON_BIN__|$PYTHON_BIN|g" \
    -e "s|__HOME__|$HOME|g" \
    "$PLIST_SRC" > "$PLIST_DST"
  echo "Wrote $PLIST_DST"
  read -r -p "Load the launchd agent now? [y/N] " answer
  if [ "$answer" = "y" ] || [ "$answer" = "Y" ]; then
    launchctl unload "$PLIST_DST" 2>/dev/null || true
    launchctl load "$PLIST_DST"
    echo "Loaded. Check status with: launchctl list | grep healthvault"
  fi
fi
