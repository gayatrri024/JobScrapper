#!/bin/bash
# Double-click to see today's jobs (the first time, it asks a few questions).
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 isn't installed. Install it from https://www.python.org/downloads/ and double-click this again."
  read -r -p "Press Enter to close..."
  exit 1
fi
python3 job_alert.py "$@"
echo
read -r -p "Press Enter to close..."
