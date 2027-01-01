#!/bin/bash
# Collects the lab's 5-minute bars on THIS Mac and pushes them to the `bars` branch, where GitHub Actions
# reads them. Runs out-of-band from the sim so a data-vendor rate-limit (Yahoo 429 on datacenter IPs) can
# never freeze the lab. Reuses the executor's venv and TopStep session (REST only, no hub), so the
# naked-zone-bot and the executor are never touched.
# Usage: ./bars.sh install | run | logs
set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd)"
HOME_DIR="$HOME/.propfarm"
WORKTREE="$HOME_DIR/barsstore"
LABEL="com.tradebaas.propfarm-bars"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PY="$REPO/.venv/bin/python"

worktree() {
  [ -x "$PY" ] || { echo "Draai eerst ./executor.sh install (venv ontbreekt)." >&2; exit 1; }
  git -C "$REPO" fetch -q origin bars
  if [ ! -d "$WORKTREE/.git" ] && [ ! -f "$WORKTREE/.git" ]; then
    git -C "$REPO" worktree add -B bars "$WORKTREE" origin/bars
  fi
  git -C "$WORKTREE" config user.name "propfarm-bot"
  git -C "$WORKTREE" config user.email "propfarm-bot@users.noreply.github.com"
}

run() {
  worktree
  PROPFARM_BARS="$WORKTREE" "$PY" -m propfarm.bars
  cd "$WORKTREE"
  git add -A
  git diff --cached --quiet && exit 0
  today=$(date -u +%F)
  if [ "$(git log -1 --format=%cs 2>/dev/null)" = "$today" ]; then
    git commit -q --amend -m "bars $today"
  else
    git commit -q -m "bars $today"
  fi
  git push -fq origin HEAD:bars
}

install() {
  [ -x "$PY" ] || { echo "Draai eerst ./executor.sh install (venv ontbreekt)." >&2; exit 1; }
  "$PY" -m pip install -q pyarrow==26.0.1   # the bars store is parquet; executor.sh deps() doesn't install it
  worktree
  mkdir -p "$HOME/Library/LaunchAgents"
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>/bin/bash</string><string>$REPO/bars.sh</string><string>run</string>
  </array>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
  <key>RunAtLoad</key><true/>
  <key>StartInterval</key><integer>7200</integer>
  <key>StandardOutPath</key><string>$HOME_DIR/bars.log</string>
  <key>StandardErrorPath</key><string>$HOME_DIR/bars.log</string>
</dict></plist>
EOF
  if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
    launchctl kickstart -k "gui/$(id -u)/$LABEL"
  else
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
  fi
  echo "Draait (elke 2 uur). Volg het log met: $0 logs"
}

case "${1:-}" in
  install) install ;;
  run) run ;;
  logs) tail -f "$HOME_DIR/bars.log" ;;
  *) echo "Gebruik: $0 install | run | logs"; exit 1 ;;
esac
