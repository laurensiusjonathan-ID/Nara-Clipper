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
3. **Never** retry a failed submission more than once. Failed items stay un-recorded in
   the state file so the next daily run retries them naturally.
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
{"submitted": {"<video_id>": {"job_id": "...", "date": "YYYY-MM-DD", "title": "..."}}, "skipped": {"<video_id>": {"reason": "...", "date": "..."}}}
```

New candidates = listed IDs not present in `submitted` **or** `skipped`.
Take at most **3 newest**. If zero → report `NO NEW EPISODES` and stop.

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
| `422 {"error": ..., "job_id": null}` | Pre-gate rejected (below 1080p — e.g. a video-only podcast clip) | Record under `skipped`, reason from `error` |
| `400` / `500` / timeout / connection refused | Pipeline problem | **Do not record** — report, move on to next candidate |

### Step 5 — Persist state

Write the updated JSON back to
`/var/lib/nara-vps/data/agent/clipper-state.json` (atomic: write temp file + `mv`).
Keep the file compact — prune `skipped` entries older than 30 days.

### Step 6 — Report

End with a compact report:

```
Daily clipper check <YYYY-MM-DD>
- Channel: SUARA BERKELAS
- New episodes found: N
- Submitted: <id1> → <job_id1> ("<title>")
- Skipped: <id2> ("<reason>")
- Failed: <id3> ("<detail>")
- Pipeline: <health summary, e.g. "Up, mem 1.2G/3G">
```

### Optional — check pending jobs

```bash
curl -s http://127.0.0.1:5000/api/jobs/<job_id> | python3 -c "import sys,json;d=json.load(sys.stdin);print(d['state'],'| clips:',len(d.get('clips',[])))"
```

States: `QUEUED → DOWNLOADING → TRANSCRIBING → ANALYZING → CLIPPING → COMPOSING → COMPLETED | FAILED`.
Yesterday's jobs still in `FAILED` with `error` containing `LLM` or `API key` → report
`PIPELINE CONFIG ISSUE — LLM key needs human attention`.

## Manual sanity test (run once after any pipeline change)

```bash
curl -s http://127.0.0.1:5000/api/health
sudo docker exec nara-vps yt-dlp --no-warnings --cookies /app/cookies/cookies.txt \
  --flat-playlist --playlist-end 2 --print "%(id)s|%(title).50s" \
  "https://www.youtube.com/channel/UCG1nz4KZccV2vfxgg-gfSEg/videos"
```

Both must succeed before trusting the daily loop.
