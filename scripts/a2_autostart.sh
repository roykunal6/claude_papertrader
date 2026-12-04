#!/bin/bash
# Starts the Plan A2 bot by itself at 09:00 every weekday, keeps the Mac awake while it runs,
# and restarts it if it crashes. Run once:   bash scripts/a2_autostart.sh install
# Remove it:                                 bash scripts/a2_autostart.sh remove
# Logs: logs/YYYY-MM-DD.log and logs/a2-launchd.log
set -e
DIR="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="com.claudepapertrader.a2"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
if [ "$1" = "remove" ]; then
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"; echo "A2 auto-start removed."; exit 0
fi
[ -x "$DIR/.venv/bin/python" ] || { echo "No .venv in $DIR. Set it up first (see README)."; exit 1; }
mkdir -p "$HOME/Library/LaunchAgents" "$DIR/logs"
DAYS=""
for d in 1 2 3 4 5; do DAYS="$DAYS<dict><key>Weekday</key><integer>$d</integer><key>Hour</key><integer>9</integer><key>Minute</key><integer>0</integer></dict>"; done
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/caffeinate</string><string>-i</string><string>-s</string>
    <string>$DIR/.venv/bin/python</string><string>run.py</string><string>a2</string>
  </array>
  <key>StartCalendarInterval</key><array>$DAYS</array>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$DIR/logs/a2-launchd.log</string>
  <key>StandardErrorPath</key><string>$DIR/logs/a2-launchd.log</string>
</dict></plist>
PL
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "A2 bot will start by itself at 09:00 Mon-Fri (paper or live as set in config.toml)."
echo "Also run once so the Mac wakes up in time:  sudo pmset repeat wakeorpoweron MTWRF 08:50:00"
