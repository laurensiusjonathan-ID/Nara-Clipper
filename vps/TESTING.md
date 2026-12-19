# Testing Guide — Nara VPS Pipeline

Three layers of testing: unit (local PC), integration (local PC, Docker Desktop), and
E2E (on a real VPS).

---

## 1. Unit tests (local PC)

From the `vps/` folder with the dedicated VPS venv (Windows; the venv lives at the repo
root):

```bash
cd vps
../venv-vps/Scripts/python.exe -m pytest tests/ -v
```

Any Python 3.11 with `vps/requirements.txt` installed works too:

```bash
python -m pytest tests/ -v
```

**507 tests** in total (1 skip is expected — the CPU-whisper model download test):

| File | Tests | Coverage |
|---|---|---|
| `tests/test_ai_clip_detector.py` | 37 | LLM clip selection: response parsing, score mapping, validation/clamping, campaign guardrails, the moments prompt (content zones, cold open, question text, standalone-first-sentence rule), transcript chunking and merge, `infer_content_start` |
| `tests/test_app.py` | 1 | `app_vps.py` entrypoint (`/api/health`) |
| `tests/test_boundary_snap.py` | 27 | `job_flow._snap_clip_boundaries` — sentence-boundary snap of clip edges |
| `tests/test_caption_timeline.py` | 11 | Captions on a cold-open timeline: rebased word timings, group breaks at span edges, the topic-sticker box in the ASS output |
| `tests/test_clip_quality_flow.py` | 17 | The moments flow end to end through `process_video_vps`: clip gate + head trim + rank ordering, cold-open renders on a real encoder (frame-grid snap, durations, a real cut, body identical to the contiguous render), sticker switch, summary/API provenance |
| `tests/test_config_defaults.py` | 10 | Shipped defaults for the env-driven knobs (incl. the clip moments + opening flags) |
| `tests/test_config_llm.py` | 3 | LLM provider / key / model resolution |
| `tests/test_content_map.py` | 32 | `content_map.py`: intro anchor, sponsor windows, outro, editor highlights; the gate / mask / rank / head-trim rules |
| `tests/test_dashboard_api.py` | 37 | Dashboard `build_summary` / `build_system` + GET routes |
| `tests/test_detect_shots.py` | 5 | Adaptive shot detection and its fallbacks |
| `tests/test_downloader.py` | 3 | `YTDLP_PLAYER_CLIENT` parsing and defaults |
| `tests/test_face_sampler.py` | 6 | MediaPipe face sampler (counts, centers, failure paths) |
| `tests/test_gate.py` | 14 | 1080p pre-gate (yt-dlp metadata) and post-gate (ffprobe) |
| `tests/test_hybrid_reframer.py` | 24 | Hybrid reframer: crop/fill/center decisions, the filter graph incl. a cold-open timeline (span-cut video + audio), `setsar`, caption burn-in, `fontsdir` |
| `tests/test_hook_cover_fonts.py` | 15 | Hook cover font/style assets |
| `tests/test_main_pipeline_api.py` | 8 | API contract (`/api/download-video`, status, 422 gate, metadata merge) and the torch-free job flow |
| `tests/test_metadata_gen.py` | 16 | Per-clip YouTube metadata via LLM (prompts, request formats, parsing, the 45-char title fit, graceful fallback) |
| `tests/test_oauth_flow.py` | 19 | Dashboard OAuth loopback-paste flow |
| `tests/test_provider.py` | 6 | Transcript provider chain (subs → whisper) and transcript modes |
| `tests/test_retention.py` | 4 | Retention cleaner: cutoffs, language buckets, dry-run safety |
| `tests/test_same_origin_guard.py` | 6 | Same-origin guard |
| `tests/test_tebar_client.py` | 23 | Tebar REST client primitives |
| `tests/test_tebar_scheduler.py` | 82 | Rolling-window scheduler: slot planning, the decide-once lock, episode windows, the publish loop |
| `tests/test_tebar_uploader.py` | 64 | Upload client: auth, post creation, error mapping |
| `tests/test_timeline.py` | 15 | `core/timeline.py`: cold-open spans, clamping, the last-sentence fallback, word onsets, frame-grid snap incl. an extract's clock origin |
| `tests/test_hook_cover_tts.py` | 3 | Hook cover TTS: Edge endpoint blips must retry and never ship a 0-byte voice over |
| `tests/test_whisper_cpu.py` | 4 | faster-whisper CPU fallback (`small`, int8) |
| `tests/test_youtube_subs.py` | 15 | Subtitle parser (json3 / auto-subs), language priority, cookie handling |

The suite needs the agent's requirements too (`pip install -r ../agent/requirements.txt`)
for the tebar upload tests — `google-auth` is not in `vps/requirements.txt`.

The suite is hermetic: it needs no `.env` and no network. Tests that exercise the LLM
path mock the HTTP call and set a throwaway key (the `dummy_llm_key` fixture in
`test_metadata_gen.py`), so the result is the same on a fresh clone and on a machine with
a real key loaded.

Running from the **repo root** gives the same result — `vps/conftest.py` removes `config`,
`core`, `main_pipeline`, `job_flow` from `sys.modules` so root modules do not leak into
the VPS tests.

---

## 2. Integration tests (local PC, Docker Desktop)

Make sure `vps/.env` exists (copy it from `.env.example` — compose requires it when
reading the project), then build:

```bash
cd vps/docker
docker compose build
docker compose up -d nara-vps
curl http://127.0.0.1:5000/api/health
# -> {"app_mode":"vps","torch_free":true,"version":"1.0.0"}
```

### Test video fixture (60 seconds, 1080p, with audio)

```bash
ffmpeg -f lavfi -i testsrc2=duration=60:size=1920x1080:rate=30 \
       -f lavfi -i sine=frequency=440:duration=60 \
       -c:v libx264 -c:a aac fixture.mp4
```

### Checking hybrid reframe behavior (mixed crop + fill)

Once a job has finished (or use the `test_hybrid_reframer.py` unit tests for the filter
level), reframe several clips at once through the API:

```bash
curl -H "Origin: http://127.0.0.1:5000" -H "Content-Type: application/json" \
     -d '{"selected_clips":[1,2],"resolutions":["9:16"]}' \
     http://127.0.0.1:5000/api/reframe/<job_id>
```

Poll `GET /api/reframe/<reframe_job_id>/status` until `status: "completed"`, then verify
the output files with `ffprobe`.

Expected: a mixed list of `crop` + `fill` modes produces **1080x1920** files. Verify with
`ffprobe` (dimensions 1080x1920, SAR still 1:1). The `setsar=1` regression is guarded by a
unit test: without `setsar=1`, the crop 608x1080 carries SAR 1216:1215 and the fill path
SAR 10240:10239 — concat rejects streams with differing SAR; `test_filter_complex_mixed`
pins exactly one `setsar=1` per branch.

### Real job through the API (short YouTube video)

From the local PC through the tunnel (`ssh -L 5000:127.0.0.1:5000`), or directly on the
local machine when the server runs there — the `Origin` header is required to pass the
guard:

```bash
curl -H "Origin: http://127.0.0.1:5000" -H "Content-Type: application/json" \
     -d '{"url":"https://www.youtube.com/watch?v=<SHORT_VIDEO_WITH_AUTO_SUBS>"}' \
     http://127.0.0.1:5000/api/download-video
# -> {"job_id":"...","message":"Download started"}

curl http://127.0.0.1:5000/api/status/<job_id>
```

Expected: the state progresses
`DOWNLOADING → TRANSCRIBING → ANALYZING → CLIPPING → COMPOSING → COMPLETED`, clips are
available at `/api/clips/<job_id>`, and the burned-in captions are visible on the
reframed output.

### Per-clip YouTube metadata (LLM)

When `LLM_API_KEY` is set, a COMPLETED job stores per-clip metadata in
`temp/<job_id>/final_clips.json` — check the `youtube` field of each clip:

```bash
python -c "import json;c=json.load(open('temp/<job_id>/final_clips.json'));print([(x['final_clip_id'],x['youtube'].get('title')) for x in c])"
```

Expected: a meaningful title/caption/hashtags per clip (one batched LLM call per job, see
the server log `Generating YouTube metadata for N clips`). Empty key → `youtube` stays
`{}` and the job still COMPLETES — the agent falls back to "Clip NN" (safe behavior, not
an error). The metadata also appears in `output/<lang>/<job_id>/captions.md`.

### Whisper fallback (video WITHOUT subtitles)

Set `VPS_TRANSCRIPT_MODE=force_whisper` in `vps/.env`, recreate the container
(`docker compose up -d --force-recreate`), then process a video without subtitles. The job
must still finish through the faster-whisper `small` int8 fallback. Note: **the first run
downloads ≈460 MB** of model from HuggingFace — the `TRANSCRIBING` stage will be very long
on that first run only; afterwards the model is cached in `models/hf/`.

### 1080p gate (a source at ≤720p is rejected)

```bash
curl -H "Origin: http://127.0.0.1:5000" -H "Content-Type: application/json" \
     -d '{"url":"https://www.youtube.com/watch?v=<VIDEO_720P>"}' \
     http://127.0.0.1:5000/api/download-video
# -> HTTP 422 {"error":"Source max resolution ...p is below mandatory 1080p","job_id":null}
```

No job and no download are created.

### Dashboard (`/dashboard` through the tunnel)

Open `http://127.0.0.1:5000/dashboard` in a browser (through the same tunnel as the API).
The dashboard UI itself is in Indonesian; the labels below are quoted as they appear, with
their meaning in parentheses. What to verify:

1. **4 populated panels** — Jobs (history from `output/`), Uploads (`Hari ini: 0 / 3` —
   "today: 0 / 3" — when the agent is not running yet; normal), Access (cookies status +
   OAuth profiles from `channels.json`), System (real disk usage, folder sizes, config
   chips). Also check: `curl http://127.0.0.1:5000/api/dashboard/system` → 200 JSON.
2. **The OAuth paste-flow yields a bound channel** — make sure
   `agent-data/tokens/client_secret_main.json` exists on the host, pick a profile →
   "Login YouTube" → complete it in the Google tab → copy the redirect URL (the
   `localhost:1` page fails to connect — expected) → paste → "Selesaikan" (Finish).
   Expected: "Terikat: <channel name>" ("Bound: …") appears and the Access panel shows
   `token: ada` (present) with an expiry. The file `agent-data/tokens/token_main-upload.json`
   is created on the host (the same one the agent reads — no restart needed).
3. **A cookie upload is detected** — upload a `cookies.txt` (Netscape format) through the
   Access panel: a green "Tersimpan" ("Saved") result (with a note to run
   `docker compose restart` for the download leg), the cookie status row in the panel
   changes (size/age filled in), and the host file `cookies/cookies.txt` has the same
   contents. 409 footgun case: make `cookies/cookies.txt` a DIRECTORY on the host, upload
   again → 409 + the repair instructions are shown.
4. **A FAILED job shows its reason** — process a video that is guaranteed to fail (e.g. a
   private or deleted video URL via `POST /api/download-video`), wait for the FAILED state:
   the red card in the Jobs panel shows an "Alasan gagal" ("failure reason") block (the
   `error` field from `/api/status/<job_id>`).

---

## 3. E2E (on the VPS)

Prerequisite: a complete deployment following `DEPLOYMENT.md` (server running,
`channels.json` filled in, OAuth token copied over, `docker compose --profile auto up -d`).

### Agent end-to-end flow

1. Upload one new video to the source channel (or run a manual backfill).
2. Wait one agent cycle (`AGENT_INTERVAL_SECONDS`, default 3600) — or
   `docker logs -f nara-agent` to watch.
3. Verify: **a private draft appears in YouTube Studio** on the target channel (uploads
   are always `privacy_status: private`).
4. The uploaded clips are archived in `agent-data/spool/uploaded/<date>/<job_id>/` on the
   VPS.

### Resources and throughput

While a 1-hour source job is running, watch:

```bash
docker stats --no-stream
```

Targets (design spec):

- **RAM peak < 2.5 GB** in `docker stats` (container limit `mem_limit: 3g` + 2 GB swap).
- **Wall-clock ≤ 40 minutes** for a 1-hour source (realistically 20–40 minutes).

### Fallback-leg benchmark

Process one 1-hour source WITHOUT subtitles (`VPS_TRANSCRIPT_MODE=force_whisper`) and
measure the duration of the `TRANSCRIBING` stage in `docker logs nara-vps`.

If Whisper transcription exceeds ±30 minutes on 2 cores, lower the beam and measure
again: add `"beam_size": 1` to the `kwargs` dict in `vps/transcript/whisper_cpu.py` (the
`model.transcribe(audio_path, **kwargs)` call), then rebuild
(`docker compose build && docker compose up -d`). Note: the design plan mentions an env
knob `VPS_WHISPER_BEAM_SIZE` (default 5), but that env knob does not exist in the code
yet — the adjustment is currently made directly in `whisper_cpu.py`.

### Failure drills

- **Restart the server mid-job** — `docker compose restart` (restart both; never the
  server alone — the agent shares the server's netns). The in-flight video attempt ends in
  failure: the `nara-agent` log records `Failed processing source video ...`, the source
  video is not committed as done, and the agent continues to the next cycle (the video is
  retried).
- **Disk with < 1 GB free** — fill the disk until it is almost full, then process one job:
  the job must fail cleanly (state `FAILED`, error message in the API) without exhausting
  the host's memory (OOM).

---

## Live-run evidence

The live run used as evidence for the whole pipeline (executed locally through an ad-hoc
runner that mirrors the `/api/download-video` route without Flask — the scratch runner has
been deleted; the local log transcript is untracked):

- **Run #225 — 2026-11-05, video `zFT1y2WJbxg` (SUARA BERKELAS)**:
  `JOB_ID=20261105-SuaraBerkelas-CaraMenyulapKeraguan-9922c9`,
  `FINAL_STATE=COMPLETED`, **17 full-bleed 9:16 shorts with captions**
  (`clip_01`–`clip_17`, `viral_score` in each file name) in `output/id/<job_id>/`. This
  run validated these features working together: LLM clip selection (zai),
  sentence-boundary snap, adaptive shot detection.
- **Backlog from testing**: while testing AI selection (video `Givhp73Ojkc`), the subtitle
  fetch was temporarily patched to read from disk first in order to dodge YouTube 429s.
  The native salvage path already covers that failure case; candidate improvement = make
  disk-first the default in `transcript/youtube_subs` (avoids a network call; it is not a
  bug fix).

### Clip moments + opening (2026-12-17/18)

- **Content map on real episodes (2026-12-17):** 5 Suara Berkelas episodes — content
  start correct 5/5, all 10 sponsor windows found, outro located on every episode.
- **Cold open on real 1080p footage (2026-12-18):** a full `process_video_vps` run with
  cold open ON vs OFF — frame counts exact to the video's real frame grid (167 + 958 =
  1125), audio sample-exact against the source, body frames identical to the contiguous
  render (low PSNR only at shot-cut frames = encoder noise). The render artifacts lived
  in `/tmp` and were lost with the 2026-12-18 reboot; the same assertions run on every
  test pass as the real-render tests in `test_clip_quality_flow.py`.

### Fresh-clone verification (2026-11-30)

The evidence standard before publishing: proof must come from a clean clone, not from the
machine that wrote the code. Latest results:

- `git clone` into a folder outside the repo, **without `.env`** — root `tests/` 9/9,
  `vps/tests/` 192/192 (also 192/192 with a dummy key in the environment, and 192/192
  with outbound network blocked).
- `docker build -f docker/Dockerfile .` from that clone **succeeds** — protobuf resolves
  to 3.20.3, matching mediapipe 0.10.9's declaration and the last image that ever worked.
- Inside the image: 192/192 tests (the repo layout is provided through a symlink because
  the Dockerfile relocates `agent/`), the face sampler detects faces identically to the
  dev-machine baseline (40/40 test frames), and the YouTube client composes offline
  (`videos().insert` + `MediaFileUpload`, without `execute`).
- The container boots from its own entrypoint; `/api/health` answers
  `{"app_mode":"vps","torch_free":true,"version":"1.0.0"}` within ±6 seconds, and
  `/dashboard` returns 200.

That audit found and fixed three defects invisible on the dev machine: a protobuf pin that
made every clean build fail since 2026-10-05 (masked by cached layers), a CRLF shebang on
every Windows checkout, and 3 tests that only passed because a real key was present in the
environment. Not covered here: a real YouTube upload (needs a token + network) and a full
job processed inside the container — both remain E2E procedures on a VPS (section 3).
