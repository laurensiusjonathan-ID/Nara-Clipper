# Nara Clipper

Nara Clipper is an AI-assisted video clipper for long-form interviews and podcasts. It turns one source video into social-ready short clips with transcription, reframing, scoring, and caption support.

## Quick Start

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python app_full.py
```

Open: `http://127.0.0.1:5000`

## Requirements

- Python 3.11.x
- FFmpeg available in PATH
- NVIDIA GPU recommended for full mode

## Configuration

- Copy `.env.example` to `.env` and fill values for your local environment.
- Never commit `.env`, API keys, tokens, or local credentials.
- Keep runtime artifacts untracked (`temp/`, `output/`, `downloads/`, logs, tokens).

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

## Security

See `docs/SECURITY.md` for vulnerability reporting and secret-handling policy.

## Project Docs

- `docs/QUICKSTART.md`
- `docs/SETUP_GUIDE.md`
- `docs/CHANGELOG.md`
- `docs/FINAL_TEST_CHECKLIST.md`
- `docs/PUBLIC_RELEASE_CHECKLIST.md`

## Runtime Notes

- Main entrypoint for current workflow: `start.bat` -> `app_full.py`
- Environment template: `.env.example`

## License

This project is licensed under the terms in `LICENSE`.
