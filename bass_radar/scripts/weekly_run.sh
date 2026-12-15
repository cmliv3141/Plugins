#!/usr/bin/env bash
# Wrapper for cron/launchd: runs BassRadar from its own folder inside its venv
# and keeps a log. Usage: scripts/weekly_run.sh [extra bassradar.py args]
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p output
if [ -f .venv/bin/activate ]; then source .venv/bin/activate; fi
# Optional secrets file (export BASSRADAR_... lines), kept out of git
if [ -f .env ]; then set -a; source .env; set +a; fi
python bassradar.py "$@" >> output/bassradar.log 2>&1
