#!/bin/sh
set -e
case "$1" in
  server)
    exec python app_vps.py
    ;;
  agent)
    # Download phase + upload phase each cycle (separate checkpoints; safe to repeat)
    while true; do
      python /app/automation/nara-youtube-agent/run_once.py --download-only --max-source-videos-per-run 1 || true
      python /app/automation/nara-youtube-agent/run_upload_only.py --max-candidates-per-run 3 || true
      sleep "${AGENT_INTERVAL_SECONDS:-3600}"
    done
    ;;
  *)
    exec "$@"
    ;;
esac
