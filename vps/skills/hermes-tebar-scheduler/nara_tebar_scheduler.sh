#!/usr/bin/env bash
# Nara Clipper - tebar.app scheduler tick (Hermes cron, no_agent): 11:00 decision, 11:30 retry (WIB).
# stdout is delivered verbatim to Telegram; empty stdout = silent; non-zero exit = error alert.
# Speaks up only when a slot changed, a post went out or failed to, or the scheduler needs attention.
set -u
out="$(sudo docker exec nara-vps python /app/automation/nara-youtube-agent/run_tebar_schedule.py 2>&1)"
status=$?
if [ "$status" -ne 0 ]; then
  echo "nara-tebar-scheduler: exit ${status}"
  printf '%s\n' "$out" | tail -n 25
  exit 1
fi
if printf '%s\n' "$out" | grep -q -E 'created=[1-9]|replaced=[1-9]|published=[1-9]|post_failed=[1-9]|missed=[1-9]'; then
  printf '%s\n' "$out" | tail -n 14
fi
exit 0
