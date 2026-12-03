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
YouTube as private. GPU mode: follow `QUICKSTART.md` instead (gotcha there: build the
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

Install all three into the container (persistent bind or image layer), then verify:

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
| job `FAILED` at TRANSCRIBING/ANALYZING, error mentions LLM/API key | `ZAI_API_KEY` empty/invalid | fill `.env`, re-run job |
| download: `Sign in to confirm you're not a bot` | cookies missing/expired | re-export cookies into `cookies/cookies.txt`, `docker compose restart` |
| download: `Requested format is not available` | PO token / deno / ejs missing (§4) | install all three, see verify command |
| `Errno 30 Read-only file system: /app/cookies.txt` | compose bind has `:ro` | fixed in this repo; ensure your compose matches |
| upload: `got multiple values for keyword argument 'redirect_uri'` | old oauth_flow.py | fixed in this repo; rebuild image |
| browser POST 403 `Forbidden origin` | access not through SSH tunnel | use `ssh -L 5000:127.0.0.1:5000` |

## 8. Operational notes

- `MAX_DAILY_UPLOADS` (env) and `policy.max_daily_uploads` (channels.json) both cap
  uploads per day; upload checkpoint lives in `agent-data/data/` — deleting it
  re-allows duplicates, keep it.
- The dashboard can also take cookies (`POST /api/dashboard/cookies`, multipart
  `cookiesfile`) — same host file, atomic write.
- Retention: `retention.py` prunes old artifacts by mtime; keep an eye on disk on
  shared hosts (source video ≈ 2–4 GB per hour of content).
- Tests: `pytest` from `vps/` (192 tests, no network/LLM key needed after the
  key-required tests were made skippable).
