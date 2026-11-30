# Design: Nara VPS Pipeline (track 1 LITE — self-contained, torch-free)

- **Date:** 2026-10-02
- **Status:** Draft for review
- **Target environment:** 2-core / 4 GB RAM Linux VPS (no GPU), Docker
- **Scope:** A self-contained `vps/` folder inside this repo — deployable without any other file from the repo.

## 1. Background & Goals

Nara Clipper currently runs on a local GPU PC (Full mode). The goal of this design: run the same pipeline on a small VPS with three strategic changes:

1. **Subtitle-first transcription** — no local Whisper/torch as the main path; the transcript comes from the video's YouTube subtitle track (manual → auto-subs json3), with a **faster-whisper `small` int8** fallback (CTranslate2, torch-free) for videos without subtitles.
2. **Hybrid MediaPipe reframe** — replaces YOLO + speaker diarization: per shot, count the faces; **1 face → crop following the face**, **≥2 faces → scale-to-fit blurred fill**. Nobody gets cut out of the frame.
3. **YouTube draft auto-upload** — clips are uploaded automatically as `private` drafts to the YouTube account, so reviewing results is just YouTube Studio (using the existing automation agent).

All captions, hook titles, hook cover VO (edge-tts), metadata (`final_clips.json`, `captions.md`, `summary.json`), and the REST API **stay the same**. Only the transcript source and the frame-selection logic change.

## 2. Design Decisions

| # | Decision | Reason |
|---|---|---|
| D1 | `vps/` folder is self-contained: files to reuse are **copied** (vendored) into the folder, not imported from the repo root | Deploying means uploading one folder; no cross-dependencies on other files. Trade-off: code duplication with root (see §9) |
| D2 | No torch/whisper/ultralytics/speechbrain — only `opencv-python-headless`, `mediapipe`, `faster-whisper` | RAM peak drops from ~3–3.5 GB to ~2–2.5 GB; verified that `core/` modules do not import torch at module level |
| D3 | Docker Compose as the deployment vehicle | System deps (`ffmpeg`, `libglib`) are baked in; `mem_limit`/`cpus` are mandatory on a 4 GB VPS; `restart: unless-stopped` for unattended operation |
| D4 | Auto-upload via a **fully vendored agent** (track 2) as the second compose service, talking to the server through its REST API | The agent code is battle-tested (dedupe, daily cap, checkpoints, per-profile OAuth tokens); splitting upload out of the server keeps the server's memory low |
| D5 | `vps/` internal layout mirrors root (`config.py`, `core/`, `main_pipeline.py`) | Imports in vendored files (`import config`, `from core.utils import ...`) do not need to change at all |
| D6 | Quality gate: sources **must be ≥1080p** (`min(width, height) ≥ 1080`) — below that the job is rejected; downloads are capped to the 1080p variant (not 4K) | Shorts quality follows source quality; rejecting before downloading saves bandwidth; the 1080p cap keeps bandwidth & RAM consumption predictable |

## 3. `vps/` Folder Structure

```
vps/
├── config.py                  # ADAPTED from root config.py — VPS/LITE flags on, resource-aware
├── app_vps.py                 # NEW — Flask entrypoint (:5000), API contract identical to main.py
├── main_pipeline.py           # ADAPTED (subset) of main.py — routes + process_video, torch-free
├── core/                      # COPY (nearly unedited) from root core/:
│   │                            downloader, validators, job_manager, clip_extractor,
│   │                            clip_composer, caption_generator, hook_cover_generator,
│   │                            ffmpeg_utils, utils, settings_manager, batch_manager,
│   │                            caption_manager, pipeline_helpers, history_scanner
├── transcript/
│   ├── provider.py            # NEW — TranscriptProvider interface + fallback chain
│   ├── youtube_subs.py        # NEW — yt-dlp --write-auto-subs (json3) → word timestamps
│   └── whisper_cpu.py         # NEW — faster-whisper small int8 (fallback)
├── reframe/
│   └── hybrid_reframer.py     # NEW — MediaPipe face detection sampling → crop/fill decision
├── agent/                     # FULL COPY of automation/nara-youtube-agent
│                                (run_once.py, run_upload_only.py, src/, config/channels.example.json)
├── docker/
│   ├── Dockerfile             # python:3.11-slim + ffmpeg + libgl1 + libglib2.0 (required by mediapipe)
│   ├── docker-compose.yml     # services: nara-vps, agent (profile: auto)
│   └── entrypoint.sh
├── requirements.txt           # VPS stack (no torch — see §8)
├── tests/                     # unit + integration (see §8)
├── DEPLOYMENT.md              # VPS deployment guide
├── TESTING.md                 # three-layer testing guide
└── README.md                  # summary + quick start
```

Note: `full/` (whisper, YOLO, diarization, lip-sync) is **not copied** — that is the
whole point of the resource saving.

## 4. Transcript: Subtitle-First

`TranscriptProvider.produce(video_path_or_url) -> transcript_data` (format identical to the current Whisper transcript — the schema is pinned from a real job transcript file at implementation time):

1. **Manual YouTube subtitles** (when present) — per-line timing → per-segment captions (non-karaoke).
2. **Auto-subs json3** (`yt-dlp --write-auto-subs --sub-langs "id,en.*" --sub-format json3`) — `events[].segs[].utf8` + `tOffsetMs` mapped to word-level timestamps → karaoke captions still work.
3. **Fallback faster-whisper `small` int8** — only for videos with neither kind of subtitle.

Controlled via env: `VPS_TRANSCRIPT_MODE=auto|force_subs|force_whisper`. The `TRANSCRIBING` stage is still reported in the progress API (its content is the subtitle fetch, measured in seconds). Optional yt-dlp cookies, mounted into the container.

## 5. Reframe: Hybrid MediaPipe

Per clip, the existing `process_clip_with_dynamic_crop` flow is modified:

1. PySceneDetect splits the clip per shot (already in the stack).
2. MediaPipe FaceDetection (CPU) is sampled per shot at `VPS_FACE_SAMPLE_FPS` (default 2) → the dominant face count per shot.
3. Decision per shot: **1 face → crop window follows the face** (smooth interpolation between samples); **≥2 faces → scale-to-fit blurred fill** (the full 16:9 frame over an FFmpeg `boxblur` background).
4. Caption burn-in, hook cover, and `crop_x` metadata follow the existing formats.

No speaker diarization: on a two-person shot, blurred fill is chosen automatically — no guessing "who is talking", nobody cut off. Full speaker-aware quality remains the domain of Full mode on a PC.

## 6. Input Validation: Sources Must Be ≥1080p

A two-layer gate, following the existing `validators.py` pattern:

1. **Pre-download** — before downloading, fetch metadata via yt-dlp (`--dump-json`, a few KB). If the maximum available resolution is below 1080p, the job is rejected immediately → no bandwidth wasted on a source that would be rejected anyway.
2. **Post-download** — `ffprobe` re-checks the downloaded file (guards against the case where a 1080p format turns out to be unavailable and yt-dlp falls back to a lower resolution). A failed check → job rejected with an explicit reason in the status API; the agent marks that source failed and moves on.

Resolution rule: `min(width, height) ≥ 1080` (1080p landscape = height ≥ 1080; automatically rejects 720p/480p). Combined with the 1080p cap: **download exactly the 1080p variant** — not 4K, not below. The threshold is configurable (`VPS_MIN_SOURCE_SHORT_SIDE`, default 1080).

## 7. YouTube Draft Auto-Upload

End-to-end flow on the VPS:

```
agent (scan channel) → POST /api/download-video (server) → VPS job pipeline
  → COMPLETED (output/job_<id>/...) → agent picks results + youtube metadata
  → upload private draft to YouTube (OAuth token per profile)
  → reviewing results happens in YouTube Studio
```

- The agent is vendored whole: dedupe (`source_video_id:job_id:final_clip_id`), daily cap (default 3/day), checkpointed scanning, upload-only mode for already-finished output.
- **OAuth bootstrap (once):** run the auth flow on the local PC, copy `tokens/token_<profile>.json` to the `agent-data/` volume on the VPS. No browser needed on the VPS.
- The compose `agent` service runs the scheduler loop (download-only + upload-only, the two-checkpoint parallel mode it already supports).

## 8. Stack & Resource Budget

`vps/requirements.txt` (no torch): `flask`, `flask-cors`, `python-dotenv`, `ffmpeg-python`, `yt-dlp`, `opencv-python-headless`, `mediapipe`, `scenedetect`, `faster-whisper`, `edge-tts`, `requests`, `Pillow`, `numpy`.

| Process | RAM peak |
|---|---|
| Flask + job manager | ~200 MB |
| FFmpeg compose | ~400–600 MB |
| MediaPipe sampling | ~300–400 MB |
| faster-whisper small int8 (fallback only) | ~1–1.2 GB |

A realistic peak is **~2–2.5 GB** out of 4 GB (+ 2 GB swap). Throughput: 1 hour of source ≈ 20–40 minutes. Compose limits: `mem_limit: 3g`, `cpus: 1.8`, serial worker, 1 job at a time (the existing `batch_manager` pattern).

## 9. Guidance (contents of DEPLOYMENT.md & TESTING.md)

**DEPLOYMENT.md:** VPS preparation (2 GB swap, ufw, Docker+Compose install), `.env` setup (LLM API key, yt-dlp cookie), compose build & run, agent OAuth bootstrap (auth on the PC → copy the token to the volume), log rotation & update flow (`git pull` → rebuild → `up -d`), security (bind `127.0.0.1` + a reverse proxy with auth, or public access behind the existing same-origin guard), retrieving results (YouTube drafts / rsync).

**TESTING.md, three layers:**
1. **Unit** — json3 → word-timestamp mapping; hybrid reframe decisions (1-face and 2-face frame fixtures); transcript fallback policy.
2. **Integration (local, Docker Desktop)** — a short fixture video *with* subtitles and *without* subtitles; the LLM mocked; verify clips + captions come out in the `final_clips.json` format.
3. **E2E (on the VPS)** — one real video end-to-end until a private draft appears in YouTube Studio; `docker stats` monitor with RAM peak < 2.5 GB; throughput benchmark; failure scenarios (no subs → whisper fallback; LLM error; full disk).

## 10. Trade-offs & Risks

- **Code duplication**: a bug fixed in root `core/` must be synced manually to `vps/core/`. Mitigation (optional, post-v1): a `scripts/sync_vps.py` script.
- **YouTube auto-subs quality** (id) is below Whisper `medium` — punctuation/names are sometimes messy; LLM scoring is generally tolerant.
- **json3 word timing**: the `transcript_data` schema is pinned from a real job at implementation time; line-level manual subtitles → non-karaoke captions (a controlled degrade).
- **yt-dlp cookies** can expire — an operational item in DEPLOYMENT.md.
- **The 1080p quality gate is decisive**: sources only available below 1080p will simply never be processed (by design, at the user's request) — the rejection list is visible in job status/agent logs.
- **Subtitles are not always present** → the faster-whisper fallback temporarily adds ~1 GB of RAM; accepted because it is rare.

## 11. Acceptance Criteria

1. The `vps/` folder stands alone: copied to an empty VPS, `docker compose up` runs without any file from the repo root.
2. A video with auto-subs: transcript in under 10 seconds, karaoke captions rendered, no torch installed in the image.
3. Sources below 1080p are rejected at the pre-download gate (before bandwidth is spent); files that turn out to fall back below 1080p are rejected at the post-download check.
4. Clip output: 1-face shots are cropped following the face; multi-face shots get blurred fill with nobody cut off.
5. A video without subtitles: the faster-whisper fallback runs and the job still finishes.
6. The agent uploads private drafts; results are visible in YouTube Studio; dedupe and the daily cap are active.
7. `docker stats`: RAM peak < 2.5 GB during a 1-hour job; 1 hour of source within 40 minutes.
8. TESTING.md layers 1–3 pass in order.
