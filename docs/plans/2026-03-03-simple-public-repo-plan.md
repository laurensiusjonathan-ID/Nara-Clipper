# Simple Public Repo Plan (No Diarization, Minimal Setup)

**Date:** 2026-03-03
**Status:** Planning
**Goal:** Jadikan repo public-ready dengan flow sederhana: setup minimal lalu run.

---

## 1) Objective

- Hilangkan kompleksitas diarization (Pyannote + HuggingFace token + max_speakers).
- Pertahankan behavior flow saat ini dalam mode diarization-off (lip-sync / face-cluster fallback).
- Kurangi setting user seminimal mungkin.
- Bersihkan repo untuk publik (tanpa launcher akun-specific, tanpa file internal sensitif).

---

## 2) Scope

### In Scope

1. Remove diarization runtime path completely.
2. Remove diarization settings from config/UI/env/docs.
3. Keep existing full pipeline behavior in non-diarization mode.
4. Remove account-specific `.bat` launchers (automation dijalankan via command).
5. Update README jadi step-by-step yang jelas (core + automation).
6. Final public hygiene pass (secret-safe, docs clean, file selection commit aman).

### Out of Scope

- Re-architecture besar di luar simplifikasi diarization.
- Perubahan algoritma clip scoring/AI detection.
- Feature baru automation di luar hardening docs/config.

---

## 3) Current State Summary

- Flow non-diarization sudah ada dan dipakai:
  - `core/pipeline_helpers.py` skip diarization saat disabled.
  - `main.py` sudah punya lip-sync fallback + face cluster fallback.
- Dependency diarization masih menempel:
  - `full/speaker_detector.py`
  - `config.py` (`HUGGINGFACE_TOKEN`, `DIARIZATION_*`, `max_speakers`)
  - `core/settings_manager.py` key & env mapping.
- Launcher automation masih ada naming akun/channel-specific.
- Beberapa file internal/sensitif masih perlu tetap untracked.

---

## 4) Desired End State

1. User setup minimal:
   - isi `.env` hanya variabel yang benar-benar dipakai.
   - jalankan app via command.
2. Tidak ada diarization:
   - tidak ada `HUGGINGFACE_TOKEN`, `max_speakers`, `SpeakerDetector`.
3. Tidak ada launcher akun-specific di repo.
4. README step-by-step command-only, mudah diikuti user baru.
5. Repo aman dipublish (tanpa secret/internal leakage).

---

## 5) Execution Plan (Phased)

### Phase A - Runtime freeze ke non-diarization (safe first)

Tujuan: pastikan pipeline tetap jalan tanpa diarization sebelum cleanup besar.

Actions:

1. Paksa analysis stage selalu menghasilkan:
   - `speaker_data = {"skipped": true, "segments": [], "use_lip_sync": true}`
2. Hilangkan call runtime ke `detect_speakers(...)`.
3. Pastikan shape `speaker_data` tetap kompatibel downstream.

Risiko:

- Reprocess flow bisa break kalau expect field tertentu.

Validasi:

- import smoke app
- 1 job end-to-end
- 1 reprocess run

### Phase B - Remove diarization module wiring

Actions:

1. Hapus inisialisasi/pemakaian `SpeakerDetector` dari runtime.
2. Remove `full/speaker_detector.py` jika benar-benar no reference.
3. Rapikan export/import di `full/__init__.py`, `main.py`, helpers.

Validasi:

- grep no runtime import `speaker_detector`
- app boot + process 1 video

### Phase C - Simplify config & settings surface

Actions:

1. Hapus setting terkait diarization:
   - `HUGGINGFACE_TOKEN`
   - `max_speakers`
   - `SPEAKER_DETECTION_ENABLED`
   - `SKIP_DIARIZATION_FOR_2_SPEAKERS`
   - `DIARIZATION_*`
2. Hapus field tersebut dari settings manager/UI/settings API binding.
3. `.env.example` dibersihkan dari HF token.

Validasi:

- settings page tetap normal
- save/load settings tidak error
- no missing key warnings

### Phase D - Dependencies cleanup

Actions:

1. Remove pyannote-related dependency dari requirements.
2. Pastikan dependency lain yang masih dipakai tetap aman.

Validasi:

- clean install di venv baru
- app start sukses

### Phase E - Launcher & docs simplification (public UX)

Actions:

1. Hapus seluruh automation launcher `.bat` dari repo.
2. README utama jadi command-only step-by-step:
   - setup env
   - run core app
   - run automation download/upload via command
3. `automation/nara-youtube-agent/README.md`:
   - generic placeholder (`<profile_id>`, `<source_label>`)
   - no akun/channel naming.

Validasi:

- semua command di README bisa dieksekusi manual
- tidak ada referensi launcher lama di docs

### Phase F - Public hardening final

Actions:

1. Pastikan file internal tetap untracked:
   - `PROVIDER_CONFIG_SUMMARY.md`
   - `Z.AI_INTEGRATION.md`
   - `API_FORMAT_COMPARISON.md`
   - `test_llm_endpoints.py` (kalau berisi hardcoded key)
2. Review `.gitignore` dan automation ignore rules.
3. Secret scan + final tracked files review.

Validasi:

- `git status` clean
- no obvious secret pattern in tracked files
- final smoke run done

---

## 6) Verification Checklist (Must Pass)

1. `start.bat` (atau command run utama) boot sukses.
2. Upload file/video URL -> 1 job complete.
3. Output artifacts terbentuk:
   - `final_clips.json`
   - `captions.md`
   - `summary.json`
4. Reprocess path jalan minimal 1 clip.
5. Automation command-only run:
   - `run_once.py --download-only ...`
   - `run_upload_only.py ...`
6. Tidak ada dependency/call diarization tersisa.
7. README command steps valid.

---

## 7) Commit Strategy (Safe Rollback)

1. **Commit 1**: runtime non-diarization freeze + speaker module detachment.
2. **Commit 2**: config/settings/env cleanup.
3. **Commit 3**: dependency cleanup.
4. **Commit 4**: launcher removal + README/docs rewrite.
5. **Commit 5**: final public hardening (ignore/secrets/doc polish).

Catatan: setiap commit harus lolos smoke test minimal sebelum lanjut.

---

## 8) Rollback Strategy

- Jika `start.bat` atau pipeline gagal:
  1. stop di phase berjalan
  2. rollback ke commit phase sebelumnya
  3. patch fix kecil
  4. rerun smoke
- Jangan lanjut phase berikutnya sebelum current phase valid.

---

## 9) Public Release Gate (Go/No-Go)

Go jika:

- Semua checklist verification pass.
- Tidak ada file internal/sensitif yang akan ter-publish.
- Docs onboarding cukup untuk user baru tanpa launcher.

No-Go jika:

- Reprocess atau output pipeline regress.
- Masih ada secret/internal leak risk.
- README steps belum bisa diikuti end-to-end.
