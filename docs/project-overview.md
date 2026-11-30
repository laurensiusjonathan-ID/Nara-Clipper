# Nara Clipper - Project Overview

> **Last updated:** 2026-11

## Purpose

Content creators spend hours manually finding and editing short-worthy moments
from long-form videos. Nara Clipper automates that: it transcribes a source
video, uses an LLM to select the best moments, reframes them to vertical
(9:16), burns in captions, and uploads the results to YouTube as **private
drafts** — a human always makes the final publish decision.

It ships as two runnable modes from one repository (see
[`architecture.md`](architecture.md)):

- **VPS pipeline** (`vps/`, flagship) — torch-free, Docker-deployed, runs on a
  2-core / 4 GB VPS. Monitors source channels, processes new uploads, and
  auto-uploads drafts to the target channel.
- **GPU full mode** (root) — local Flask web app for operator-driven jobs with
  heavier AI (Whisper, YOLO face detection, lip-sync speaker matching) and
  multi-format output.

## Proven Results

- **VPS pipeline:** a real 1-hour podcast source produced **17 captioned
  vertical shorts** in a single run (download → transcript → LLM selection →
  reframe → caption; `vps/TESTING.md` — "Live-run evidence"). 192 tests green;
  the Docker image builds from a fresh clone.
- **GPU mode:** a 30-minute video yields 15-25 candidate clips
  (20-25 min CPU / 6-8 min GPU), tuned for Indonesian speech.

## Technology

| Concern | VPS pipeline (`vps/`) | GPU mode (root) |
|---|---|---|
| Transcription | YouTube subtitles first; faster-whisper `small` int8 fallback (CPU) | Whisper `medium` (CUDA) |
| Clip selection | LLM (zai default, env-driven key) + sentence-boundary snapping | LLM ranking + scoring services |
| Reframing | MediaPipe face sampling, hybrid crop/fill per shot → 1080x1920 | YOLO face detection, speaker-aware centering |
| Speaker analysis | — | speaker→face mapping + lip-sync validation (no external diarization model) |
| Captions | libass burned-in captions | CapCut-style word-highlight captions |
| Serving | Flask API + single-file dashboard (Docker) | Flask web app (`app_full.py`) |
| Upload | Auto-upload agent → private drafts (opt-in profile) | `uploader/` client, draft upload from UI |

Both: Python 3.11, FFmpeg, file-based JSON storage, provider-aware LLM
handling (OpenAI vs Anthropic formats), same-origin-guarded APIs.

## Repository Layout

```
vps/          Flagship torch-free pipeline + auto-upload agent + dashboard (Docker)
core/         GPU mode services (download, extraction, composition, captions)
full/         GPU-only services (Whisper, YOLO face, diarization, lip-sync)
uploader/     YouTube draft-upload client used by the GPU mode web app
main.py       Flask app for GPU mode (launched via app_full.py)
docs/         Current docs + docs/archive/ (January 2026 era, historical)
```

## Where to Go Next

- Deploy the flagship: [`vps/README.md`](../vps/README.md) →
  [`vps/DEPLOYMENT.md`](../vps/DEPLOYMENT.md)
- Understand the system: [`architecture.md`](architecture.md)
- Engineering story: [`case-study-clip-pipeline.md`](case-study-clip-pipeline.md)
- Set up GPU mode locally: [`QUICKSTART.md`](QUICKSTART.md) /
  [`SETUP_GUIDE.md`](SETUP_GUIDE.md)
- Everything else: [`index.md`](index.md)
