# Clip Pipeline Engineering Case Study

## Summary

Nara Clipper is an AI-assisted clip pipeline for turning long-form source videos into short, social-ready outputs. The engineering effort focused on building a practical harness around multiple unstable steps (download, analysis, selection, reframing, captioning, and export) so output quality stays consistent across different inputs.

This document explains how the system was iteratively hardened through architecture changes and targeted fixes over time.

## Problem Context

Long-form to short-form conversion pipelines are sensitive to:

- varied source video quality and framing
- timing mismatches across media streams
- speaker changes and face tracking drift
- expensive AI operations under batch load
- fragile runtime configuration across providers

The project goal was not just feature breadth, but a workflow that stays reliable when these variables appear in real usage.

## Engineering Goals

1. Keep the core clip flow usable with realistic source variability.
2. Reduce brittle transitions between pipeline stages.
3. Add guardrails for configuration, provider behavior, and runtime safety.
4. Improve quality iteratively without blocking throughput.

## Harness Approach

The engineering approach used a staged harness model:

- **Stage boundaries**: keep explicit boundaries between ingestion, analysis, clip extraction, composition, and output handling.
- **Validation before expensive steps**: catch invalid inputs/config early.
- **Provider-aware interfaces**: adapt model/provider request formats safely.
- **Quality control loops**: iterate on reframing, speaker mapping, and composition behavior using observed failures.
- **Operational hardening**: security and public-readiness checks as part of normal development lifecycle.

## Selected Milestones (Commit-Evidenced)

- `3121eac` — input validation and job management baseline for pipeline entry.
- `200d077` — end-to-end clipping pipeline implementation.
- `b7c3ba3` — history browser + unified output storage for traceability.
- `34834a7` — batch processing with GPU-aware scheduling for throughput control.
- `0340204` — expression-based reframing + diarization config improvements.
- `60e520f` — stream normalization before transitions to reduce composition mismatch failures.
- `691b98c` — close-up centering adjustments for face-position stability.
- `13c4ff6` — reprocess flow for iteration and correction without full reruns.
- `c0499aa` — lip-sync validation and improved speaker-side mapping.
- `64153d2` — provider-specific request formats; `dfab79f` / `e5ab7d6` — history upload workflow (bulk review, scheduling, auth status and reconnect).
- `33f6dd3` / `c2c0080` / `e36bc1d` / `0aaf4e3` — security and public-readiness reinforcement.

## Second Act: The Torch-Free VPS Pipeline

The same product was re-engineered to run on a 2-core / 4 GB VPS with no GPU
and no torch (`vps/`), because that is the infrastructure a real production
deployment can afford. This was a rewrite, not a port: transcription became
subtitle-first (faster-whisper int8 only as CPU fallback), reframing moved
from YOLO to MediaPipe hybrid crop/fill, and an auto-upload agent was added
so clips land as **private drafts** in the target channel's YouTube Studio.

Selected milestones (commit-evidenced):

- `d1c6caa` — switch default LLM provider to zai with env-driven keys.
- `8599847` — handle zai thinking blocks and prefer provider key.
- `329870b` — sentence-boundary clip snapping + adaptive shot detection;
  one live 1-hour podcast source produced 17 captioned shorts in a single run
  (see `vps/TESTING.md`, "Live-run evidence").
- `d239e73` — mtime-based disk retention cleaner for unattended daily operation.
- `97f0cc7` — live-run evidence recorded in testing docs.
- `d359938` — repo consolidated to exactly two modes: the VPS pipeline
  (flagship) and the GPU full mode; the legacy standalone automation agent was
  removed after its upload client was vendored to `uploader/` for the GPU mode.

The VPS pipeline is guarded by 192 unit/integration tests and deploys
standalone via Docker Compose (`vps/docker/`).

A fresh-clone audit before publishing (2026-11-30) caught three defects that
were invisible on the development machine: a protobuf pin that made every
clean `docker build` fail with `ResolutionImpossible` (cached image layers
masked it for eight weeks), a CRLF entrypoint on any Windows checkout, and
three tests that only passed because a real API key was present in the
environment. All three were fixed and re-verified from a clean clone with no
`.env` — the standard this project now holds itself to: evidence must come
from a fresh clone, not from the machine that wrote the code.

## Current Scope

### Stable for primary use case

- VPS pipeline end-to-end: gate → transcript → AI selection → reframe →
  captioned shorts → private draft auto-upload (live-proven)
- Local GPU app workflow for core clipping operations
- transcription, reframing, clip scoring, and caption-related flow
- provider configuration patterns and safer request handling
- baseline public safety posture for repository sharing

### Still evolving

- continued quality tuning is expected for edge-case sources
- optional operational workflows (advanced upload/reconnect scenarios) are in active evolution

## Key Trade-offs

- Prioritized practical reliability over building a fully abstract orchestration framework.
- Chose iterative quality hardening (real bug/failure driven) over one-time large refactor.
- Kept architecture modular enough for future extension while preserving delivery speed.

## Lessons Learned

1. For clip systems, harness quality is mostly about failure handling between stages.
2. Reprocessing support is essential for rapid quality iteration.
3. Public-readiness and security hardening should run in parallel with feature work, not at the very end.
4. Provider-specific behavior should be designed as a first-class concern, not an afterthought.

## Related Docs

- `docs/architecture.md`
- `docs/archive/data-flow-architecture.md` (historical)
- `docs/change-log-evidence.md`
- `docs/public-readiness-checklist.md`
