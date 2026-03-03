# Nara Clipper

AI-assisted video clipper for long-form interviews and podcasts.

Generates short clips from one source video and exports social-ready formats.

## Quick Start

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python app_full.py
```

Open: `http://127.0.0.1:5000`

## Run Commands

Core app:

```bash
python app_full.py
```

Automation download-only (example):

```bash
python automation/nara-youtube-agent/run_once.py --download-only --max-source-videos-per-run 1
```

Automation upload-only (example):

```bash
python automation/nara-youtube-agent/run_upload_only.py --since-hours 24 --max-candidates-per-run 3 --upload-profile-id <profile_id>
```

## Core Capabilities

- Local transcription + face-aware reframing
- AI clip scoring and selection
- Caption generation for exported clips
- Batch processing support

## Requirements

- Python 3.11.x
- FFmpeg available in PATH
- NVIDIA GPU recommended for full mode

## Project Docs

- `docs/QUICKSTART.md`
- `docs/SETUP_GUIDE.md`
- `docs/CHANGELOG.md`
- `docs/FINAL_TEST_CHECKLIST.md`

## Runtime Notes

- Main entrypoint for current workflow: `start.bat` -> `app_full.py`
- Environment template: `.env.example`
- Runtime/generated artifacts (`temp/`, `output/`, `downloads/`, logs, tokens) are excluded from git
