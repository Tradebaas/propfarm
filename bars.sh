#!/bin/bash
# Collects the lab's 5-minute bars on THIS Mac and pushes them to the `bars` branch, where GitHub Actions
# reads them. Runs out-of-band from the sim so a data-vendor rate-limit (Yahoo 429 on datacenter IPs) can
# never freeze the lab. Reuses the executor's venv and TopStep session (REST only, no hub, read-only:
# Contract/search + History/retrieveBars, never an order), so the naked-zone-bot and the executor are
# never touched. The bars store is its own standalone git repo (like the executor's exec push), so the
# push authenticates with the Tradebaas token without touching this Mac's main propfarm checkout.
# Usage: ./bars.sh install | run | logs
set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd)"
HOME_DIR="$HOME/.propfarm"
BARSDIR="$HOME_DIR/barsstore"
LABEL="com.tradebaas.propfarm-bars"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PY="$REPO/.venv/bin/python"
REMOTE="https://github.com/Tradebaas/propfarm.git"
GIT_ACCOUNT="Tradebaas"

git_url() {
  local tok
  tok="$(gh auth token -u "$GIT_ACCOUNT" 2>/dev/null || true)"
  if [ -n "$tok" ]; then echo "https://x-access-token:${tok}@github.com/Tradebaas/propfarm.git"; else echo "$REMOTE"; fi
}

setup_repo() {
  [ -x "$PY" ] || { echo "Draai eerst ./executor.sh install (venv ontbreekt)." >&2; exit 1; }
  "$PY" -m pip install -q pyarrow==26.0.1   # the bars store is parquet; executor.sh deps() doesn't install it
  if [ -f "$BARSDIR/.git" ]; then           # migrate away from the old git-worktree layout
    git -C "$REPO" worktree remove --force "$BARSDIR" 2>/dev/null || true
    rm -rf "$BARSDIR"
  fi
  if [ ! -d "$BARSDIR/.git" ]; then
    rm -rf "$BARSDIR"; mkdir -p "$BARSDIR"
    git -C "$BARSDIR" init -q -b bars
    git -C "$BARSDIR" remote add origin "$REMOTE"
  fi
  git -C "$BARSDIR" remote set-url origin "$(git_url)"   # token lives only in this repo's config, never in argv
  chmod 600 "$BARSDIR/.git/config" 2>/dev/null || true
  git -C "$BARSDIR" fetch -q origin bars
  git -C "$BARSDIR" reset -q --hard origin/bars
}

run() {
  setup_repo
  PROPFARM_BARS="$BARSDIR" "$PY" -m propfarm.bars
  git -C "$BARSDIR" add -A
  git -C "$BARSDIR" diff --cached --quiet && exit 0
  today=$(date -u +%F)
  id=(-c user.name=propfarm-bot -c user.email=propfarm-bot@users.noreply.github.com)
  if [ "$(git -C "$BARSDIR" log -1 --format=%cs 2>/dev/null)" = "$today" ]; then
    git -C "$BARSDIR" "${id[@]}" commit -q --amend -m "bars $today"
  else
    git -C "$BARSDIR" "${id[@]}" commit -q -m "bars $today"
  fi
  git -C "$BARSDIR" push -fq origin HEAD:bars
}

install() {
  setup_repo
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
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>23</integer><key>Minute</key><integer>0</integer></dict>
  <key>StandardOutPath</key><string>$HOME_DIR/bars.log</string>
  <key>StandardErrorPath</key><string>$HOME_DIR/bars.log</string>
</dict></plist>
EOF
  if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
    launchctl kickstart -k "gui/$(id -u)/$LABEL"
  else
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
  fi
  echo "Draait (één keer per dag rond 23:00, na de US-close). Volg het log met: $0 logs"
}

case "${1:-}" in
  install) install ;;
  run) run ;;
  logs) tail -f "$HOME_DIR/bars.log" ;;
  *) echo "Gebruik: $0 install | run | logs"; exit 1 ;;
esac
