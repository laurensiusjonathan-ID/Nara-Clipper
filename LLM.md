# LLM.md — Agent Installation Guide

Instructions for an AI agent installing/deploying this project. Every command and
footgun below was verified against a live production deployment (2026-12-02/03, Ubuntu
24.04, Docker 29, Dokploy-managed host). Read this file top-to-bottom before acting;
do not improvise around the footguns — each one was hit the hard way.

## What this repo is

Two modes from one codebase:

| Mode | Entry | Runs where | Docs |
|---|---|---|---|
| **VPS mode** (flagship) | `vps/app_vps.py` → Flask on `127.0.0.1:5000`, Docker Compose | a 2-core VPS; YouTube URL in → vertical captioned Shorts out | `vps/DEPLOYMENT.md`, this file |
| **GPU mode** (full UI) | `main.py` / `app_full.py`, venv on the machine | a GPU workstation | `QUICKSTART.md`, `README.md` |

This guide covers **VPS mode** end-to-end: deploy → clip a real episode → upload to
YouTube as private (§5) or schedule public posts through tebar.app (§5a). GPU mode: follow `QUICKSTART.md` instead (gotcha there: build the
venv with `uv venv --seed`, not `python -m venv` — uv-managed Pythons crash on the
latter).

## 0. Requirements (VPS mode)

- 2 vCPU / 4 GB RAM / **20 GB+ free disk**, Ubuntu 22.04/24.04
- **2 GB swap mandatory** (realistic RAM peak ~2–2.5 GB; container `mem_limit: 3g`)
- Docker Engine + Compose plugin
- YouTube download from a **datacenter IP** needs cookies + PO-token infra — see §4
  (this is the #1 thing agents get wrong: everything works on a laptop, then "formats
  not available" on the VPS)

## 1. Transfer + config (order matters)

```bash
tar -cz vps | ssh user@vps "mkdir -p ~/nara-vps && tar -xz --strip-components=1 -C ~/nara-vps"
ssh user@vps
cd ~/nara-vps
cp .env.example .env        # create BEFORE building — compose env_file is mandatory
# edit .env: set ZAI_API_KEY (LLM clip selection; without it jobs FAIL by design)
mkdir -p cookies agent-data/tokens
touch cookies/cookies.txt   # FOOTGUN: must be a regular FILE before first `up`,
                            # otherwise Docker creates a DIRECTORY at the bind source
                            # and yt-dlp fails silently forever
```

Then upload real YouTube cookies (Netscape format, from a browser signed in to
YouTube) into `cookies/cookies.txt` — an empty file passes nothing.

## 2. Build + verify

```bash
cd ~/nara-vps/docker
docker compose build
docker compose up -d nara-vps      # NO profile: the `agent` service is opt-in
curl http://127.0.0.1:5000/api/health
# -> {"app_mode":"vps","torch_free":true,"version":"1.0.0"}
```

The server binds `127.0.0.1:5000` with a same-origin guard (host networking is
deliberate; a `-p 127.0.0.1:5000:5000` published port breaks every browser POST with
403). Browser/dashboard access is **SSH-tunnel only**: `ssh -L 5000:127.0.0.1:5000 user@vps`.

## 3. First real job (E2E gate)

```bash
curl -s -X POST http://127.0.0.1:5000/api/download-video \
  -H 'Content-Type: application/json' -d '{"url":"<PODCAST_EPISODE_URL>"}'
# -> {"job_id": "...", "message": "Download started"}
curl -s http://127.0.0.1:5000/api/jobs/<job_id>   # poll state
```

State machine: `QUEUED → DOWNLOADING → TRANSCRIBING → ANALYZING → CLIPPING → COMPOSING
→ COMPLETED | FAILED`. Expect ~50 min for a 1-hour episode on 2 cores. Sources below
1080p are rejected up front (`422`, by design). Output: `output/<lang>/<job_id>/
clip_NN_score_SS_<sec>s.mp4` (1080×1920 h264+aac, title/caption/hashtags generated per
clip in `captions.md`). Scanner + uploader expect `metadata.json`, `summary.json`,
`captions.md` **alongside** the mp4s in the same folder — the pipeline writes them
there; do not move files around.

## 4. Datacenter-IP download gating (PO tokens + JS challenge)

YouTube serves **no media formats** (storyboards only) to datacenter IPs without:
1. cookies (`--cookies`/`cookiefile` — the empty `cookies/cookies.txt` above),
2. a **PO token provider** (e.g. bgutil: `brainicism/bgutil-ytdlp-pot-provider` container
   on the same host, plugin `pip install bgutil-ytdlp-pot-provider`, provider default
   port **4416**),
3. a **JS runtime + solver**: yt-dlp ≥2026 needs `deno` on PATH **and** the
   `yt-dlp-ejs` pip package, or every format is silently dropped
   (`n challenge solving failed` in verbose logs).

Install all three into the container (persistent bind or image layer), then verify.
The image already ships ③ for one proven pair (`vps/docker/Dockerfile`: yt-dlp
nightly `2026.12.10.232943.dev0` + `yt-dlp-ejs==0.9.0`, pinned together — bump
both). A `pip install` done by hand in a running container is lost on recreate.

```bash
docker exec nara-vps yt-dlp --cookies /app/cookies.txt -f b \
  --print "%(title)s | %(height)s" "<URL>"
```

If it errors, debug in this order: bot-check (cookies) → `grep -i challenge` on verbose
(deno/ejs) → verbose `[pot:bgutil:http]` lines (provider reachable on 127.0.0.1:4416).
Do **not** try `android_vr` player client (blocked since yt-dlp 2026.08); plain client
switches (`tv`, `ios`, `web_safari`, `mweb`) do not bypass any of the three gates.

## 5. YouTube upload (agent, opt-in)

Uploads run through the vendored agent (OAuth, YouTube Data API v3):

1. `agent/config/channels.json` (copy `channels.example.json`): set `source_channel_id`,
   route → `upload_profile_id`, `policy.privacy_status` (default `private`),
   `policy.max_daily_uploads` (env `MAX_DAILY_UPLOADS` also caps).
2. Put `client_secret_<profile>.json` + `token_<profile>.json` into
   `agent-data/tokens/`. Fresh token: dashboard → "Akses: YouTube OAuth" → Login
   (paste-flow: Google redirects to `http://localhost:1/...`, copy that full URL back
   into the dashboard). If the Google Cloud OAuth consent screen is in "Testing"
   status, refresh tokens die after 7 days — publish it to Production for a durable
   token.
3. Test, then upload:

```bash
docker exec nara-vps python /app/automation/nara-youtube-agent/run_profile_whoami.py \
  --upload-profile-id main-upload                       # verify token + channel
docker exec nara-vps python /app/automation/nara-youtube-agent/run_upload_only.py \
  --dry-run --max-candidates-per-run 6 --since-hours 24  # list top-score candidates
docker exec nara-vps python /app/automation/nara-youtube-agent/run_upload_only.py \
  --max-candidates-per-run 6 --since-hours 24            # real upload
```

Candidates are sorted by score, descending. Watch the container TZ: `--since-hours`
is relative to container time (UTC on stock images) — a job finished 13 hours ago in
UTC+7 is 13+ hours old in UTC; widen the window rather than debugging the scanner.

### 5a. Publish via tebar.app: QC loop vs scheduler (when `TEBAR_API_KEY` is set)

With the key set, `run_upload_only.py` posts the day's top clips through Tebar as
**private** posts right away (the QC phase — `tebar_uploader.py`, verified live). The
scheduler is the phase after it: **public posts at fixed slots, YouTube + TikTok in one
post**, re-planned every cycle (`tebar_scheduler.py` on `tebar_client.py`, which rides on
the QC uploader's transport — keep ONE HTTP path to Tebar).

- Adding `tebar.schedules` to `channels.json` switches the agent loop from the QC loop to
  `run_tebar_schedule.py`. Without that block the CLI exits **3** and the entrypoint keeps
  running the QC loop (never both: that would upload every clip twice).
- Config: `channels.json` → `tebar` (merge `agent/config/tebar.example.json`). Never add a
  `tebar` block to `channels.example.json` — it is the loader's fallback when `channels.json`
  is missing, and from there it would opt every such deployment in. The YouTube
  target posts to `upload_profiles[].tebar_account_id` / `TEBAR_YOUTUBE_ACCOUNT_ID` — the
  QC uploader's binding; TikTok takes `TEBAR_TIKTOK_ACCOUNT_ID`. An unset target is skipped
  with a warning. **The agent container bakes its config into the image** — rebuild after
  editing it. The compose on a Dokploy host bind-mounts `agent-config`, so there no rebuild
  is needed.
- Order of first contact: `run_tebar_schedule.py --verify` (key, accounts, quota, posts
  endpoint) → `--dry-run` (the plan) → a real cycle. Exit codes: 1 = attention, 2 = config
  problem, 3 = no schedule configured.
- State: `agent-data/data/tebar_state.json` (+ `tebar.lock`). Corrupt/unreadable state
  stops the scheduler on purpose (running with empty books would double-post). Lost state
  is survivable: the scheduler asks Tebar which slots are taken and leaves them alone. If
  `GET /v1/posts` does not work, **nothing is created** by design.
- Semantics that surprise people: a slot is re-planned every cycle until
  `min_lead_minutes` before it (a fresh episode takes it over: cancel, then create); a
  post cancelled by hand in Tebar = that slot stays empty and that clip is never planned
  again; `days_ahead: 1` means "today only" and therefore plans nothing after the last
  slot of the day (use 2).
- Decide once a day (`"lock_on_plan": true` + `"last_day_until": "07:00"` with `days_ahead: 2`,
  run from cron only — `DEPLOYMENT.md` § 4.5): a slot is frozen the moment its post exists, so a
  run only fills empty slots, and the window is "the rest of today + tomorrow's first slot". Run it
  at 11:00 and 11:30 WIB (11:00, not 12:00, because of `min_lead_minutes` before a 12:30 slot).
  Never with hourly cycles: the cycle after midnight fills the window from yesterday's pool and
  freezes it. On the production VPS the trigger is two Hermes cron jobs, not system cron
  (`vps/skills/hermes-tebar-scheduler`); Debian/Ubuntu cron ignores `CRON_TZ`, so plain cron
  times go in the host's zone (sumo8 runs UTC+8). After a decision `--dry-run` prints
  `open slots: 0` — use `--status` to see the frozen slots.
- Upload-log rows use the QC loop's fields (`backend`, `tebar_post_id`,
  `publish_status: "scheduled"`, …): the dashboard renders them, and `run_upload_only.py`
  dedupes on them. A clip only counts as published once a row is public or scheduled —
  private QC posts do not block it.
- YouTube via Tebar shares one upload quota with every Tebar user (10/day, reset
  ~14.00–15.00 WIB): morning posts can come out late when it is exhausted. Private QC
  posts use the account's 10/day too.
- Deployment without the agent container (the production VPS): whatever cron runs
  `run_upload_only.py` must be stopped when the scheduler starts, or it keeps making
  private posts next to the public schedule. The scheduler needs no LLM: run it hourly from
  a plain cron or a script-only cron job (on the production VPS: a Hermes cron job — twice in
  the morning with the decide-once settings) and forward its output only when `created` /
  `replaced` / `published` / `post_failed` is non-zero or the exit code is
  (`DEPLOYMENT.md` § 4.5).
- Verified live on 2026-12-14 with a YouTube-only `unlisted` schedule: create, takeover (cancel,
  then create), manual-cancel detection, and the publish at the slot time (Tebar publishes
  seconds after `scheduled_at`; the permalink shows up in `--status`). A YouTube + TikTok post
  has not been run live yet — start with YouTube only.

## 6. Known-good deployment variant (Dokploy)

On Dokploy-managed hosts: Dokploy executes compose commands **inside the Dokploy
container** — the compose file passed via Run Command override must live under
`/etc/dokploy/` (mounted 1:1), not `/opt` or the home dir. Keep runtime data outside
the clone dir (redeploys re-clone). The Run Command field already prepends `docker`
— write `compose -p <name> -f /etc/dokploy/... up -d --build` without the leading
`docker`. Do **not** attach a Dokploy domain/route to this app (the same-origin guard
requires genuine loopback; dashboard goes through the SSH tunnel).

## 7. Failure triage quick table

| Symptom | Cause | Fix |
|---|---|---|
| `422` at submit | source below 1080p (pre-gate) | pick a 1080p source; not a bug |
| job finishes with fewer clips than expected | the content map put them in montage/sponsor/outro zones (by design) | check `temp/<job>/content_map.json` and `clip_gate` in the job metadata; a genuinely dense source can raise `AI_CLIP_MAX_COUNT` |
| job `FAILED` at TRANSCRIBING/ANALYZING, error mentions LLM/API key | `ZAI_API_KEY` empty/invalid | fill `.env`, re-run job |
| download: `Sign in to confirm you're not a bot` | cookies missing/expired | re-export cookies into `cookies/cookies.txt`, `docker compose restart` |
| download: `Requested format is not available` | PO token / deno / ejs missing (§4) — or a recreate dropped an in-container pip fix | install all three (the image ships ejs), see verify command |
| `Errno 30 Read-only file system: /app/cookies.txt` | compose bind has `:ro` | fixed in this repo; ensure your compose matches |
| upload: `got multiple values for keyword argument 'redirect_uri'` | old oauth_flow.py | fixed in this repo; rebuild image |
| browser POST 403 `Forbidden origin` | access not through SSH tunnel | use `ssh -L 5000:127.0.0.1:5000` |
| tebar: `TEBAR_API_KEY is not set` (exit 2) | key missing from `.env` | add it and recreate the agent container |
| tebar: `403 plan_required` | Free plan has no API | upgrade to Starter or higher |
| tebar: `could not check which slots Tebar already holds … nothing created` | `GET /v1/posts` failed | check the key scope / an API change; the scheduler stays fail-closed |
| tebar: target `has no account id — set …` | account env var empty | copy the id from the Tebar dashboard; the target is skipped until then |
| tebar: cycle exits `1`, log says slot `ended as failed/partial` | Tebar could not publish the post | retry it from the Tebar dashboard; the scheduler never retries a sent-or-failed post itself |
| tebar: log says slot `passed with an unconfirmed create` | a create's answer never arrived and no cycle ran before the slot | the slot is not replayed (it could go out late); check the Tebar dashboard for a post there |

## 8. Operational notes

- `MAX_DAILY_UPLOADS` (env) and `policy.max_daily_uploads` (channels.json) both cap
  uploads per day; upload checkpoint lives in `agent-data/data/` — deleting it
  re-allows duplicates, keep it.
- The dashboard can also take cookies (`POST /api/dashboard/cookies`, multipart
  `cookiesfile`) — same host file, atomic write.
- Retention: `retention.py` prunes old artifacts by mtime; keep an eye on disk on
  shared hosts (source video ≈ 2–4 GB per hour of content).
- Clip moments + opening flags (content map, clip gate, transcript masking, head
  trim, cold open, frame-0 check, topic sticker): all in `.env.example` under
  "Clip moments + opening". None of them changes the crop or the speaker focus.
- Tests: `pytest` from `vps/` (500+ tests, no network/LLM key needed after the
  key-required tests were made skippable).
