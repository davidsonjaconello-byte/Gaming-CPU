#!/bin/bash
# Mac setup for the OLX CPU tracker.
#
#   bash setup_mac.sh            check OLX once, open the report, then schedule
#                                automatic checks (every check_interval_minutes)
#   bash setup_mac.sh --remove   stop the automatic checks
#
# The schedule uses a macOS LaunchAgent, which keeps running after restarts
# and catches up after the Mac wakes from sleep.

set -euo pipefail

LABEL="local.cpu-tracker"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DIR="$(cd "$(dirname "$0")" && pwd)"
DOMAIN="gui/$(id -u)"

if [[ "${1:-}" == "--remove" ]]; then
    launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    echo "Automatic checks stopped. Your data in $DIR/data was kept."
    exit 0
fi

# 1. Python
if ! PY="$(command -v python3)" || ! "$PY" -c "import sys; sys.exit(sys.version_info < (3, 7))" 2>/dev/null; then
    echo "Python 3 is not ready yet."
    echo "If a window popped up offering to install the 'command line developer tools',"
    echo "click Install, wait for it to finish, then run this script again."
    exit 1
fi
echo "Using $("$PY" --version) at $PY"

# 2. macOS blocks background jobs from reading Desktop, Documents and Downloads.
case "$DIR" in
    "$HOME/Desktop"*|"$HOME/Documents"*|"$HOME/Downloads"*|"$HOME/Library/Mobile Documents"*)
        echo
        echo "This folder is inside Desktop, Documents, Downloads or iCloud Drive:"
        echo "  $DIR"
        echo "macOS won't let the hourly background check read files there."
        echo "Move it to your home folder first, for example:"
        echo "  mv \"$DIR\" ~/cpu-tracker && cd ~/cpu-tracker && bash setup_mac.sh"
        exit 1
        ;;
esac

# 3. First check, right now
echo
echo "Checking OLX now..."
if ! "$PY" "$DIR/cpu_tracker.py"; then
    echo
    echo "The first check failed (see the message above). Fix that before scheduling."
    exit 1
fi
[[ -f "$DIR/report.html" ]] && open "$DIR/report.html"

# 4. Schedule it
INTERVAL_MIN="$("$PY" -c "import json,sys; print(max(15, int(json.load(open(sys.argv[1])).get('check_interval_minutes', 60))))" "$DIR/config.json")"
mkdir -p "$HOME/Library/LaunchAgents" "$DIR/data"

"$PY" - "$PLIST" "$LABEL" "$PY" "$DIR" "$INTERVAL_MIN" <<'EOF'
import plistlib, sys
plist, label, py, d, minutes = sys.argv[1:]
with open(plist, "wb") as f:
    plistlib.dump({
        "Label": label,
        "ProgramArguments": [py, f"{d}/cpu_tracker.py"],
        "WorkingDirectory": d,
        "StartInterval": int(minutes) * 60,
        "RunAtLoad": False,
        "StandardOutPath": f"{d}/data/tracker.log",
        "StandardErrorPath": f"{d}/data/tracker.log",
    }, f)
EOF

launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
launchctl bootstrap "$DOMAIN" "$PLIST"

echo
echo "Done. OLX will be checked every $INTERVAL_MIN minutes while your Mac is awake."
echo "  Latest results:  open \"$DIR/report.html\""
echo "  Log:             $DIR/data/tracker.log"
echo "  Stop it:         bash \"$DIR/setup_mac.sh\" --remove"
