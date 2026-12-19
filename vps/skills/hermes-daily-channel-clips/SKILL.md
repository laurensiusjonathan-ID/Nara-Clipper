---
name: hermes-daily-channel-clips
description: Daily check the Suara Berkelas YouTube channel for new episodes and submit
  new ones to the Nara Clipper VPS pipeline (sumo8, loopback API) for automatic Shorts
  clipping. Run once per day. Reports submitted/skipped/failed and pipeline health.
---

# Daily Channel Check → Nara Clipper Pipeline

You are checking a YouTube channel for new podcast episodes and feeding them to a
self-hosted clipping pipeline. Everything runs **on the sumo8 VPS itself** — the
pipeline API is reachable at `http://127.0.0.1:5000` (loopback only, no tunnel needed).

## Facts you must not change

| Item | Value |
|---|---|
| Channel | `https://www.youtube.com/channel/UCG1nz4KZccV2vfxgg-gfSEg` (SUARA BERKELAS, @berkelaspodcast) |
| Pipeline API | `http://127.0.0.1:5000` (POST `/api/download-video`, GET `/api/jobs/<id>`) |
| Pipeline container | `nara-vps` (Docker, on this host) |
| yt-dlp runner | `sudo docker exec nara-vps yt-dlp …` (cookies + PO-token live inside the container) |
| State file | `/var/lib/nara-vps/data/agent/clipper-state.json` (tracks already-submitted video IDs) |
| Submission cap | **Max 3 new episodes per run** (pipeline capacity on a shared 2-core host) |

## Hard rules

1. **Never** modify `/etc/dokploy/nara-vps/*`, `/opt`, other Docker containers, or the
   Dokploy UI. Your scope: read channel, POST URLs to the API, maintain the state file.
2. **Never** print, copy, or transmit the cookies file
   (`/var/lib/nara-vps/data/cookies/cookies.txt`). It contains the channel owner's
   YouTube session.
3. **A video gets at most 2 submission attempts — ever.** Failures are recorded in the
   state file's `failed` map with an attempt count. On the second failure the video moves
   to `skipped` permanently. Pipeline-wide failures (PIPELINE DOWN, COOKIES EXPIRED)
   don't count — nothing was attempted.
4. If the pipeline container is unhealthy → **stop and report**. Do not attempt repairs.

## Workflow

### Step 1 — Health check

```bash
sudo docker ps --filter name=nara-vps --format '{{.Status}}'
curl -s --max-time 5 http://127.0.0.1:5000/api/health
```

Expected: status contains `Up` and health JSON contains `"app_mode":"vps"`.
If either fails → report `PIPELINE DOWN: <detail>` and stop (skip all remaining steps).

### Step 2 — List recent uploads

```bash
sudo docker exec nara-vps yt-dlp --no-warnings --cookies /app/cookies/cookies.txt \
  --flat-playlist --playlist-end 8 \
  --print "%(id)s|%(title)s" \
  "https://www.youtube.com/channel/UCG1nz4KZccV2vfxgg-gfSEg/videos"
```

Output lines: `<video_id>|<title>`. If you see `Sign in to confirm you're not a bot`
→ report `COOKIES EXPIRED — need human to re-export cookies.txt` and stop. Do not try
to fix cookies yourself.

### Step 3 — Diff against state

Read `/var/lib/nara-vps/data/agent/clipper-state.json`. Its shape:

```json
{"submitted": {"<id>": {"job_id": "...", "date": "YYYY-MM-DD", "title": "..."}},
 "skipped": {"<id>": {"reason": "...", "date": "..."}},
 "failed": {"<id>": {"reason": "...", "attempts": 1, "date": "..."}}}
```

(`failed` may be absent in older state files — treat as empty.)

New candidates = listed IDs not present in `submitted` **or** `skipped`.
Any candidate sitting in `failed` with `attempts >= 2` is done trying: move it
to `skipped` (reason: `"<failed reason> — gave up after 2 attempts"`) and
exclude it. Take at most **3 newest** of the rest. If zero → report
`NO NEW EPISODES` and stop.

### Step 4 — Submit each new episode

For each candidate, oldest first:

```bash
curl -s --max-time 150 -X POST http://127.0.0.1:5000/api/download-video \
  -H 'Content-Type: application/json' \
  -d '{"url": "https://youtu.be/<VIDEO_ID>"}'
```

Interpret the response:

| Response | Meaning | Action |
|---|---|---|
| `{"job_id": "...", "message": ...}` | Accepted | Record under `submitted` |
| `422 {"error": ..., "job_id": null}` | Pre-gate rejected — PERMANENT by design: below 1080p, `members-only video: ...`, or `... likely a Short ...` (the pipeline gates all three) | Record under `skipped` with the `error` as reason. Never retried, never probed, move on |
| `400` / `500` / timeout / connection refused | Pipeline problem, possibly transient | Record in `failed` with the reason and `attempts: <previous + 1>`. If that brings `attempts` to 2 → move to `skipped` (`gave up after 2 attempts`). Report and move on |

A members-only video MUST end up in `skipped` the day it is first diagnosed
(by a 422 reason or the probe below) — it can never succeed, so retrying it
daily is wrong: it also blocks the "3 newest" window with a dead candidate.

If **2+ submissions fail** with 500/timeout, run the single-video probe to
identify the root cause before finishing the report:

```bash
sudo docker exec nara-vps yt-dlp --no-warnings --skip-download \
  --cookies /app/cookies/cookies.txt --print "%(id)s" "https://youtu.be/<FAILED_ID>"
```

If the probe returns `Sign in to confirm you're not a bot` (or another auth
error) while the Step 2 listing still worked → YouTube invalidated the cookies
for **per-video access**. Report `COOKIES EXPIRED (video path) — need human to
re-export cookies.txt` and stop submitting further candidates. Channel listing
is NOT proof cookies are alive: the listing endpoint works without auth, only
the per-video path needs valid cookies.

### Step 5 — Persist state

Write the updated JSON back to
`/var/lib/nara-vps/data/agent/clipper-state.json` (atomic: write temp file + `mv`).
Keep the file compact — prune `skipped` entries older than 30 days and `failed`
entries older than 14 days (an old `failed` entry whose attempts were reset by
pruning may be retried twice again — acceptable for a two-week-old listing).

### Step 6 — Report

End with a compact report:

```
Daily clipper check <YYYY-MM-DD>
- Channel: SUARA BERKELAS
- New episodes found: N
- Submitted: <id1> → <job_id1> ("<title>")
- Skipped: <id2> ("<reason>")
- Failed: <id3> ("<detail>", attempt <n>/2)
- Clip gate: <one line per finished job from "check pending jobs", or "no job finished yet">
- Pipeline: <health summary, e.g. "Up, mem 1.2G/3G">
```

### Optional — check pending jobs

```bash
curl -s http://127.0.0.1:5000/api/jobs/<job_id> | python3 -c "import sys,json;d=json.load(sys.stdin);g=d.get('clip_gate') or {};print(d['state'],'| clips:',len(d.get('clips',[])),'| gate:',g.get('selected','-'),'->',g.get('kept','-'),'| dropped:',g.get('dropped') or 'none')"
```

States: `QUEUED → DOWNLOADING → TRANSCRIBING → ANALYZING → CLIPPING → COMPOSING → COMPLETED | FAILED`.
Yesterday's jobs still in `FAILED` with `error` containing `LLM` or `API key` → report
`PIPELINE CONFIG ISSUE — LLM key needs human attention`.

`gate: selected -> kept` is the clip gate (`vps/content_map.py`): the LLM picked
`selected` moments, `kept` survived. A `dropped` list of `montage` / `intro` /
`promo` / `outro` is the gate doing its job (the opening block, sponsor reads
and closing thanks are not content) — report it, do not act on it. A `COMPLETED`
job that kept **fewer than 3 clips** gets its own line in the report:
`LOW CLIP COUNT — <job_id> kept <n> clips` (the gate never backfills; the human
decides whether the episode is worth another look).

## Manual sanity test (run once after any pipeline change)

```bash
curl -s http://127.0.0.1:5000/api/health
sudo docker exec nara-vps yt-dlp --no-warnings --cookies /app/cookies/cookies.txt \
  --flat-playlist --playlist-end 2 --print "%(id)s|%(title).50s" \
  "https://www.youtube.com/channel/UCG1nz4KZccV2vfxgg-gfSEg/videos"
```

Both must succeed before trusting the daily loop.
