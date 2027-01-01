#!/usr/bin/env bash
# Scheduled run for job_parser. Intended for cron:
#
#   0 9 * * * /path/to/job_parser/schedule_run.sh
#
# Fetches hh.ru, zarplata.ru and career.habr.com, applies pending letters and
# always posts the three-source Slack report. Exits non-zero when any stage
# fails so cron can mail the operator.

set -euo pipefail

cd "$(dirname "$0")"

# Prefer the project venv; otherwise use python3 from PATH.
if [ -x "./venv/bin/python" ]; then
    PYTHON="./venv/bin/python"
else
    PYTHON="${PYTHON:-python3}"
fi

# Load .env if present (SLACK_WEBHOOK_URL, CAREER_HABR_PASSWORD, etc.).
if [ -f "./.env" ]; then
    set -a
    . ./.env
    set +a
fi

export PYTHONPATH="$PWD/src:$PWD${PYTHONPATH:+:$PYTHONPATH}"
DAYS="${JOB_PARSER_DAYS:-3}"
status=0

"$PYTHON" auto_apply.py fetch --headless --days "$DAYS" --pages 2 --max-details 40 --habr || status=$?

if [ -f "./letters_batch.json" ]; then
    "$PYTHON" auto_apply.py apply --letters letters_batch.json --headless --habr || status=$?
else
    echo "[warn] letters_batch.json not found; skipping apply" >&2
fi

"$PYTHON" post_report.py || status=$?

exit "$status"
