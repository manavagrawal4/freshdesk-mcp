#!/usr/bin/env bash
# Schedule scripts/daily_triage.sh with launchd (macOS) on weekdays.
#   scripts/schedule_daily_triage.sh install [HH:MM]   default 09:30, local time
#   scripts/schedule_daily_triage.sh uninstall
#   scripts/schedule_daily_triage.sh run               run once now, in the background via launchd
# If the Mac is asleep at that time, launchd runs it when it wakes.
set -euo pipefail

LABEL="com.github.freshdesk-mcp.daily-triage"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
SRC="$(cd "$(dirname "$0")/.." && pwd)"
OUT_DIR="${TRIAGE_OUT_DIR:-$HOME/.local/share/freshdesk-mcp/triage}"
# macOS blocks launchd jobs from reading ~/Documents, ~/Desktop and ~/Downloads, so the job runs a
# copy of the script and skill from here. `install` refreshes the copy.
RUN_DIR="$HOME/.local/share/freshdesk-mcp/triage-runner"
SCRIPT="$RUN_DIR/scripts/daily_triage.sh"

case "${1:-}" in
  install)
    at="${2:-09:30}"
    hour=$((10#${at%%:*})); minute=$((10#${at##*:}))
    mkdir -p "$(dirname "$PLIST")" "$OUT_DIR/logs" "$RUN_DIR/scripts" "$RUN_DIR/skills/daily-triage"
    cp "$SRC/scripts/daily_triage.sh" "$RUN_DIR/scripts/"
    cp "$SRC/skills/daily-triage/SKILL.md" "$RUN_DIR/skills/daily-triage/"
    days=""
    for wd in 1 2 3 4 5; do
      days+="<dict><key>Weekday</key><integer>$wd</integer><key>Hour</key><integer>$hour</integer><key>Minute</key><integer>$minute</integer></dict>"
    done
    cat >"$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$SCRIPT</string></array>
  <key>StartCalendarInterval</key><array>$days</array>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
  </dict>
  <key>StandardOutPath</key><string>$OUT_DIR/logs/launchd.out</string>
  <key>StandardErrorPath</key><string>$OUT_DIR/logs/launchd.err</string>
</dict>
</plist>
PLIST
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    printf 'Scheduled weekdays at %02d:%02d. Digests: %s\n' "$hour" "$minute" "$OUT_DIR"
    echo "If it reads anything in ~/Documents, ~/Desktop or ~/Downloads, give /bin/bash Full Disk Access"
    echo "(System Settings > Privacy & Security), or the run fails with 'Operation not permitted'."
    ;;
  uninstall)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    echo "Removed."
    ;;
  run)
    launchctl kickstart "gui/$(id -u)/$LABEL"
    echo "Started. Digest will appear in $OUT_DIR (latest.md)."
    ;;
  *)
    echo "Usage: $0 install [HH:MM] | uninstall | run" >&2
    exit 2
    ;;
esac
