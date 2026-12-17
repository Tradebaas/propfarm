#!/bin/bash
# Runs the propfarm executor on THIS Mac (personal device, as Topstep requires).
# Reuses the BYOS headless login (same TopstepX username/password), REST only, no realtime hub,
# on its own Practice accounts, so the naked-zone-bot is never touched.
# Usage: ./executor.sh install | check | start | stop | logs
set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd)"
HOME_DIR="$HOME/.propfarm"
ENV_FILE="$HOME_DIR/topstepx.env"
LABEL="com.tradebaas.propfarm-exec"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PY="$REPO/.venv/bin/python"

python_bin() {
  for p in python3.13 python3.12 python3.11; do
    command -v "$p" >/dev/null && { command -v "$p"; return; }
    [ -x "/opt/homebrew/bin/$p" ] && { echo "/opt/homebrew/bin/$p"; return; }
  done
  echo "Python 3.11+ ontbreekt. Installeer met: brew install python@3.12" >&2
  exit 1
}

deps() {
  [ -x "$PY" ] || "$(python_bin)" -m venv "$REPO/.venv"
  "$PY" -m pip install -q --upgrade pip
  "$PY" -m pip install -q pandas==3.0.5 numpy==2.5.3 requests==2.34.2 curl_cffi playwright python-dotenv
  "$PY" -m playwright install chromium
}

setup_env() {
  mkdir -p "$HOME_DIR"; chmod 700 "$HOME_DIR"
  local acct=""
  if [ -f "$ENV_FILE" ]; then
    acct="$(grep '^TOPSTEPX_ACCOUNT_ID=' "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"
  fi
  echo "TopstepX-login: het e-mailadres en wachtwoord waarmee je inlogt op topstep.com. Alleen lokaal in $ENV_FILE, nooit gedeeld."
  read -rp "  TopstepX e-mailadres: " user
  read -rsp "  TopstepX wachtwoord (wordt niet getoond): " pw; echo
  umask 077
  printf 'TOPSTEPX_USERNAME=%s\nTOPSTEPX_PASSWORD=%s\n' "$user" "$pw" > "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  if [ -n "$acct" ]; then
    echo "TOPSTEPX_ACCOUNT_ID=$acct" >> "$ENV_FILE"
  else
    echo; echo "Inloggen bij TopStep. Je krijgt eenmalig een code in je mail; typ die hieronder."
    (cd "$REPO" && "$PY" -m propfarm.executor login)
    echo; echo "Je accounts (gebruik NIET het account van de naked-zone-bot):"
    (cd "$REPO" && "$PY" - <<'PYEOF'
from propfarm.executor import settings, make_client
settings()
for a in make_client().accounts():
    print(f"  id {a['id']}  {a['name']}  saldo {a.get('balance')}")
PYEOF
    )
    read -rp "  Account-ID voor de live strategie (prior_break op zilver): " acct
    echo "TOPSTEPX_ACCOUNT_ID=$acct" >> "$ENV_FILE"
  fi
  chmod 600 "$ENV_FILE"
}

install() {
  deps
  setup_env
  (cd "$REPO" && "$PY" -m propfarm.executor check)
  mkdir -p "$HOME/Library/LaunchAgents"
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/caffeinate</string><string>-i</string>
    <string>$PY</string><string>-m</string><string>propfarm.executor</string>
  </array>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HOME_DIR/exec.log</string>
  <key>StandardErrorPath</key><string>$HOME_DIR/exec.log</string>
</dict></plist>
EOF
  start
  echo "Draait. Volg het log met: $0 logs"
}

start() {
  rm -f "$HOME_DIR/STOP"
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$PLIST"
}

stop() {
  touch "$HOME_DIR/STOP"
  echo "STOP gezet: open posities gaan binnen 5 min dicht, daarna geen nieuwe trades."
  echo "Proces helemaal uit: launchctl bootout gui/$(id -u)/$LABEL"
}

case "${1:-}" in
  install) install ;;
  check) (cd "$REPO" && "$PY" -m propfarm.executor check) ;;
  login) (cd "$REPO" && "$PY" -m propfarm.executor login) ;;
  start) start ;;
  stop) stop ;;
  logs) tail -f "$HOME_DIR/exec.log" ;;
  *) echo "Gebruik: $0 install | check | start | stop | logs"; exit 1 ;;
esac
