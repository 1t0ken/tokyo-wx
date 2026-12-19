#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PROJECT_DIR}/.venv/bin/python"
LOG_FILE="${PROJECT_DIR}/data/cron.log"
CRON_LINE="*/30 * * * * cd ${PROJECT_DIR} && ${PYTHON_BIN} scripts/run_once.py >> ${LOG_FILE} 2>&1 # tokyo-snow-watch"

mkdir -p "${PROJECT_DIR}/data"

if crontab -l 2>/dev/null | grep -Fq "# tokyo-snow-watch"; then
  echo "Existing tokyo-snow-watch cron entry found. Updating..."
  (crontab -l 2>/dev/null | grep -Fv "# tokyo-snow-watch"; echo "${CRON_LINE}") | crontab -
else
  (crontab -l 2>/dev/null || true; echo "${CRON_LINE}") | crontab -
fi

echo "Installed cron schedule:"
crontab -l | grep "# tokyo-snow-watch"
