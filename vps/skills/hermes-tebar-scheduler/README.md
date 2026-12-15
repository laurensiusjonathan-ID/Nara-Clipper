# Hermes cron: tebar.app scheduler tick

How the production VPS triggers `run_tebar_schedule.py` when the agent container
(`profile auto`) is not deployed. Two jobs in the host's Hermes cron, both script-only
(`--no-agent`), both on `Asia/Jakarta`:

| Job | Schedule | Purpose |
|---|---|---|
| `nara-tebar-scheduler` | `0 11 * * *` | the day's decision (*Decide once a day*, `DEPLOYMENT.md` § 4.5) |
| `nara-tebar-scheduler-retry` | `30 11 * * *` | completes a post Tebar did not accept at 11:00; changes nothing when everything is in place |

Both run `nara_tebar_scheduler.sh` (installed as `~/.hermes/scripts/nara_tebar_scheduler.sh`):
one scheduler cycle. Its stdout goes to Telegram verbatim, and it only speaks up when a slot
was created or replaced, a post went out or failed to, a slot was missed, or the scheduler
exited non-zero.

```bash
hermes cron edit <job-id> --schedule "0 11 * * *" --timezone Asia/Jakarta
hermes cron create "30 11 * * *" --name nara-tebar-scheduler-retry \
    --script nara_tebar_scheduler.sh --no-agent --deliver telegram:<chat-id> --timezone Asia/Jakarta
```

The morning clipper is the 06:00 WIB job (`hermes-daily-channel-clips`); the 11:00 decision
finds its clips in the pool.

Plain cron works instead of Hermes, with one trap: Debian/Ubuntu cron ignores `CRON_TZ`,
so cron times have to be written in the **host's** time zone (the production host runs
UTC+8, not WIB).
