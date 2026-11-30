# Simple Public Repo Plan (No Diarization, Minimal Setup)

**Date:** 2026-03-03
**Status:** Planning
**Goal:** Make the repo public-ready with a simple flow: minimal setup, then run.

---

## 1) Objective

- Remove the diarization complexity (Pyannote + HuggingFace token + max_speakers).
- Keep the current behavior flow in diarization-off mode (lip-sync / face-cluster fallback).
- Reduce user settings as much as possible.
- Clean the repo for public release (no account-specific launchers, no sensitive internal files).

---

## 2) Scope

### In Scope

1. Remove the diarization runtime path completely.
2. Remove diarization settings from config/UI/env/docs.
3. Keep the existing full pipeline behavior in non-diarization mode.
4. Remove account-specific `.bat` launchers (automation runs via commands).
5. Rewrite the README as clear step-by-step instructions (core + automation).
6. A final public hygiene pass (secret-safe, docs clean, safe file selection for commit).

### Out of Scope

- Major re-architecture beyond the diarization simplification.
- Changes to clip scoring / AI detection algorithms.
- New automation features beyond docs/config hardening.

---

## 3) Current State Summary

- The non-diarization flow already exists and is used:
  - `core/pipeline_helpers.py` skips diarization when disabled.
  - `main.py` already has a lip-sync fallback + face cluster fallback.
- Diarization dependencies are still attached:
  - `full/speaker_detector.py`
  - `config.py` (`HUGGINGFACE_TOKEN`, `DIARIZATION_*`, `max_speakers`)
  - `core/settings_manager.py` keys & env mapping.
- The automation launchers still carry account/channel-specific naming.
- Several internal/sensitive files still need to stay untracked.

---

## 4) Desired End State

1. Minimal user setup:
   - fill `.env` with only the variables actually used.
   - run the app via commands.
2. No diarization:
   - no `HUGGINGFACE_TOKEN`, `max_speakers`, `SpeakerDetector`.
3. No account-specific launchers in the repo.
4. A command-only, step-by-step README that is easy for new users to follow.
5. A repo safe to publish (no secret/internal leakage).

---

## 5) Execution Plan (Phased)

### Phase A - Freeze the runtime to non-diarization (safe first)

Goal: make sure the pipeline still runs without diarization before the big cleanup.

Actions:

1. Force the analysis stage to always produce:
   - `speaker_data = {"skipped": true, "segments": [], "use_lip_sync": true}`
2. Remove the runtime calls to `detect_speakers(...)`.
3. Make sure the `speaker_data` shape stays compatible downstream.

Risks:

- The reprocess flow could break if it expects specific fields.

Validation:

- app import smoke test
- 1 end-to-end job
- 1 reprocess run

### Phase B - Remove the diarization module wiring

Actions:

1. Remove `SpeakerDetector` initialization/usage from the runtime.
2. Remove `full/speaker_detector.py` once it truly has no references.
3. Clean up exports/imports in `full/__init__.py`, `main.py`, helpers.

Validation:

- grep shows no runtime import of `speaker_detector`
- app boots + processes 1 video

### Phase C - Simplify the config & settings surface

Actions:

1. Remove the diarization-related settings:
   - `HUGGINGFACE_TOKEN`
   - `max_speakers`
   - `SPEAKER_DETECTION_ENABLED`
   - `SKIP_DIARIZATION_FOR_2_SPEAKERS`
   - `DIARIZATION_*`
2. Remove those fields from the settings manager/UI/settings API binding.
3. Clean the HF token out of `.env.example`.

Validation:

- the settings page still works
- saving/loading settings raises no errors
- no missing-key warnings

### Phase D - Dependencies cleanup

Actions:

1. Remove the pyannote-related dependencies from requirements.
2. Make sure the other dependencies still in use are safe.

Validation:

- clean install in a fresh venv
- the app starts successfully

### Phase E - Launcher & docs simplification (public UX)

Actions:

1. Remove all automation `.bat` launchers from the repo.
2. The main README becomes a command-only step-by-step:
   - set up the env
   - run the core app
   - run automation download/upload via commands
3. `automation/nara-youtube-agent/README.md`:
   - generic placeholders (`<profile_id>`, `<source_label>`)
   - no account/channel naming.

Validation:

- every command in the README can be executed manually
- no references to the old launchers remain in docs

### Phase F - Final public hardening

Actions:

1. Make sure internal files stay untracked:
   - `PROVIDER_CONFIG_SUMMARY.md`
   - `Z.AI_INTEGRATION.md`
   - `API_FORMAT_COMPARISON.md`
   - `test_llm_endpoints.py` (if it contains hardcoded keys)
2. Review `.gitignore` and the automation ignore rules.
3. Secret scan + final tracked-files review.

Validation:

- clean `git status`
- no obvious secret patterns in tracked files
- final smoke run done

---

## 6) Verification Checklist (Must Pass)

1. `start.bat` (or the main run command) boots successfully.
2. Upload a file/video URL -> 1 job completes.
3. Output artifacts are produced:
   - `final_clips.json`
   - `captions.md`
   - `summary.json`
4. The reprocess path runs on at least 1 clip.
5. Command-only automation runs:
   - `run_once.py --download-only ...`
   - `run_upload_only.py ...`
6. No diarization dependency/call remains.
7. The README command steps are valid.

---

## 7) Commit Strategy (Safe Rollback)

1. **Commit 1**: non-diarization runtime freeze + speaker module detachment.
2. **Commit 2**: config/settings/env cleanup.
3. **Commit 3**: dependency cleanup.
4. **Commit 4**: launcher removal + README/docs rewrite.
5. **Commit 5**: final public hardening (ignore/secrets/doc polish).

Note: every commit must pass a minimal smoke test before moving on.

---

## 8) Rollback Strategy

- If `start.bat` or the pipeline fails:
  1. stop at the current phase
  2. roll back to the previous phase's commit
  3. apply a small fix
  4. rerun the smoke test
- Do not move to the next phase before the current one is valid.

---

## 9) Public Release Gate (Go/No-Go)

Go if:

- Every verification checklist item passes.
- No internal/sensitive files will be published.
- The onboarding docs are enough for a new user without the launchers.

No-Go if:

- The reprocess or output pipeline regresses.
- Any secret/internal leak risk remains.
- The README steps cannot be followed end-to-end.
