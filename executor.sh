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
  "$PY" -m pip install -q pandas==3.0.5 numpy==2.5.3 curl_cffi==0.7.4 playwright==1.49.1 python-dotenv==1.0.1
  "$PY" -m playwright install chromium
}

setup_env() {
  mkdir -p "$HOME_DIR"; chmod 700 "$HOME_DIR"
  if ! grep -q '^TOPSTEPX_PASSWORD=' "$ENV_FILE" 2>/dev/null; then
    echo "TopstepX-login (dezelfde als BYOS). Wordt alleen lokaal in $ENV_FILE gezet, nooit gedeeld."
    read -rp "  TopstepX gebruikersnaam (niet je e-mail): " user
    read -rsp "  TopstepX wachtwoord (wordt niet getoond): " pw; echo
    umask 077
    printf 'TOPSTEPX_USERNAME=%s\nTOPSTEPX_PASSWORD=%s\n' "$user" "$pw" >> "$ENV_FILE"
  fi
  if ! grep -q '^ACCOUNT_SIL=' "$ENV_FILE"; then
    echo; echo "Je Practice-accounts (gebruik NIET het account van de naked-zone-bot):"
    (cd "$REPO" && "$PY" - <<'EOF'
from propfarm.executor import settings, make_client
settings()
for a in make_client().accounts():
    print(f"  {a['name']}  saldo {a.get('balance')}  canTrade {a.get('canTrade')}")
EOF
    )
    echo "Geef per strategie de laatste tekens van de accountnaam (zelfde account voor alle drie mag):"
    for m in SIL MGC M2K; do
      read -rp "  account voor $m: " suffix
      echo "ACCOUNT_$m=$suffix" >> "$ENV_FILE"
    done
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
  start) start ;;
  stop) stop ;;
  logs) tail -f "$HOME_DIR/exec.log" ;;
  *) echo "Gebruik: $0 install | check | start | stop | logs"; exit 1 ;;
esac
