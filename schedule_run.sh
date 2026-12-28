#!/usr/bin/env bash
# Scheduled run for job_parser. Intended for cron:
#
#   0 9 * * * /path/to/job_parser/schedule_run.sh
#
# Exits non-zero on failure so cron can mail the operator.

set -euo pipefail

cd "$(dirname "$0")"

# Activate venv if present; otherwise assume deps are on PATH.
if [ -d "./venv" ]; then
    . ./venv/bin/activate
fi

# Load .env if present (SLACK_WEBHOOK_URL, SMTP_*, etc.).
if [ -f "./.env" ]; then
    set -a
    . ./.env
    set +a
fi

python auto_apply.py fetch --headless --days 2 --pages 2 --max-details 40
