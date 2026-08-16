# Nara Clipper

Nara Clipper is an AI-assisted video clipping system for turning long-form interviews or podcasts into short, social-ready clips.

It combines transcription, clip scoring, reframing, composition, and caption-related processing into a practical end-to-end workflow, with an engineering focus on pipeline reliability and iterative quality improvement.

## What This Project Delivers

- Converts source videos into short clips with an operator-friendly local workflow
- Applies AI-assisted scoring to help identify candidate moments
- Performs reframing and composition tuned for social formats
- Supports caption-oriented output processing
- Includes supporting automation paths for extended workflows

## Engineering Approach

This project is developed as an iterative clip pipeline, with emphasis on:

- explicit stage boundaries across ingestion, analysis, extraction, and output
- validation and guardrails before expensive operations
- provider-aware request handling for LLM/API integrations
- quality hardening through failure-driven iteration
- release hygiene for safer public collaboration

See: `docs/case-study-clip-pipeline.md`

## Reliability Improvements (Commit-Evidenced)

Selected examples from repository history:

- `3121eac` — input validation and job management baseline
- `200d077` — complete clipping pipeline implementation
- `58f2aa7` — batch processing with GPU-aware scheduling
- `60e520f` — stream normalization to reduce composition mismatch failures
- `13c4ff6` — reprocess flow for faster correction loops
- `c0499aa` — lip-sync validation and speaker-side mapping improvements
- `64153d2` — provider-specific request format support
- `0aaf4e3` — same-origin API guards and safer error responses

Detailed mapping: `docs/change-log-evidence.md`

## Current Scope

### Stable for primary use cases

- Core local clipping workflow
- AI-assisted analysis + clip generation path
- Reframing/composition improvements from iterative tuning
- Baseline security and public-readiness hardening

### In progress

- Some agent/automation paths are still evolving
- Additional edge-case quality tuning remains ongoing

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

## Security

See `docs/SECURITY.md` for vulnerability reporting and secret-handling policy.

## Documentation

- `docs/QUICKSTART.md`
- `docs/SETUP_GUIDE.md`
- `docs/CHANGELOG.md`
- `docs/case-study-clip-pipeline.md`
- `docs/change-log-evidence.md`
- `docs/public-readiness-checklist.md`

## Runtime Notes

- Main entrypoint for current workflow: `start.bat` -> `app_full.py`
- Environment template: `.env.example`

## License

This project is licensed under the terms in `LICENSE`.
