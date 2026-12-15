#!/bin/sh
set -e
case "$1" in
  server)
    exec python app_vps.py
    ;;
  agent)
    # Download phase + publish phase each cycle (separate checkpoints; safe to repeat).
    # TEBAR_API_KEY + a "tebar" block in channels.json switch the publish phase to
    # the scheduler (run_tebar_schedule.py: public posts at fixed daily slots)
    # instead of the upload-only QC loop (run_upload_only.py: private Tebar
    # posts right away). Never run both — the same clip would go up twice.
    while true; do
      python /app/automation/nara-youtube-agent/run_once.py --download-only --max-source-videos-per-run 1 || true
      if [ -n "${TEBAR_API_KEY:-}" ]; then
        # Right after a job finished, so a fresh episode takes over open slots at once.
        # (lock_on_plan is NOT for this loop: the cycle after midnight would fill the whole
        # window from yesterday's pool and freeze it — run that mode from cron, DEPLOYMENT.md 4.5.)
        status=0
        python /app/automation/nara-youtube-agent/run_tebar_schedule.py || status=$?
        if [ "$status" -eq 3 ]; then
          # No schedule configured yet: keep the QC loop.
          python /app/automation/nara-youtube-agent/run_upload_only.py --max-candidates-per-run 3 || true
        fi
      else
        python /app/automation/nara-youtube-agent/run_upload_only.py --max-candidates-per-run 3 || true
      fi
      # A malformed AGENT_INTERVAL_SECONDS must not kill the loop (set -e)
      sleep "${AGENT_INTERVAL_SECONDS:-3600}" 2>/dev/null || sleep 60
    done
    ;;
  *)
    exec "$@"
    ;;
esac
