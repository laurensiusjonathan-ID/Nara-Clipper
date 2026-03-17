# History Upload Automation Design

**Date:** 2026-03-03  
**Status:** Planning  
**Goal:** Tambah tombol upload di halaman History (single + bulk), buka modal review, lalu kirim ke pipeline automation existing dengan schedule datetime per video.

---

## 1) Context

Saat ini halaman history hanya punya aksi open folder.

- UI history: `templates/history.html`
- API history: `GET /api/history`, `GET /api/history/<job_id>` di `main.py`
- Pipeline upload existing: `automation/nara-youtube-agent/src/runner.py` dan `automation/nara-youtube-agent/src/youtube_uploader.py`

Target perubahan: menambah alur upload dari History tanpa bikin uploader baru (reuse pipeline logic sebanyak mungkin).

---

## 2) Decisions Locked

1. Pendekatan: **A (Thin UI -> trigger pipeline existing)**.
2. Mode upload: **single + bulk**.
3. Submit mode: **loop per item**.
4. Eligibility: **hanya item status `completed`**.
5. Metadata default: **prefill dari JSON/artifact existing**.
6. Schedule: **datetime per video**.
7. Timezone: **timezone akun/profile dari config**.
8. Upload profile: **fixed otomatis dari route/config** (tidak diubah user di modal).

---

## 3) Scope

### In Scope

1. Tambah tombol `Upload` per item di History.
2. Tambah mode bulk upload dari selection checkbox.
3. Modal review untuk edit metadata + set `publish_at` per video.
4. Endpoint backend prepare + submit upload dari history.
5. Adapter tipis ke pipeline upload existing.
6. Validasi + error handling partial success.
7. Test plan (unit + integration + manual smoke).

### Out of Scope

1. Menambah platform baru di luar pipeline saat ini.
2. Membangun sistem queue/worker baru.
3. Refactor besar arsitektur automation.

---

## 4) UX and UI Design

### 4.1 History List

Tambahan pada card History:

1. Checkbox select (hanya aktif untuk `completed`).
2. Tombol `Upload` per card.
3. Tombol existing `Open Folder` tetap ada.

Behavior:

- Klik body card tetap membuka folder (behavior lama dipertahankan).
- Item non-completed tampil disabled untuk upload/selection dengan tooltip alasan.

### 4.2 Bulk Action Bar

Di atas list:

1. Counter: `Selected N`.
2. Tombol `Bulk Upload`.
3. Tombol `Clear`.

State:

- `Bulk Upload` disabled saat `N=0`.

### 4.3 Upload Review Modal

Isi modal:

1. Daftar item video terpilih.
2. Field editable per item:
   - `title`
   - `description`
   - `hashtags`
   - `publish_at` (datetime local per profile timezone)
3. Badge timezone read-only (diambil dari profile akun).

Footer:

1. `Cancel`
2. `Submit Upload`

Submit result ditampilkan per item:

- `scheduled` / `failed` / `skipped (dedupe)`

---

## 5) Backend Architecture

### 5.1 New Endpoints

1. `POST /api/history/upload/prepare`
2. `POST /api/history/upload/submit`

### 5.2 Prepare Endpoint

Input:

```json
{
  "items": [
    { "job_id": "...", "clip_id": 1 }
  ]
}
```

Responsibilities:

1. Resolve job + clip dari data history.
2. Filter hanya clip eligible (`completed` + file exists).
3. Prefill metadata default dari artifact existing.
4. Resolve upload profile dari config route.
5. Return draft items siap render modal.

Output (contoh):

```json
{
  "items": [
    {
      "job_id": "...",
      "clip_id": 1,
      "video_path": "...",
      "title": "...",
      "description": "...",
      "hashtags": ["#a", "#b"],
      "upload_profile_id": "main-upload",
      "profile_timezone": "Asia/Jakarta",
      "eligible": true
    }
  ]
}
```

### 5.3 Submit Endpoint

Input:

```json
{
  "items": [
    {
      "job_id": "...",
      "clip_id": 1,
      "title": "...",
      "description": "...",
      "hashtags": ["#a"],
      "publish_at": "2026-03-04T09:30"
    }
  ]
}
```

Responsibilities:

1. Loop per item (single engine untuk single/bulk).
2. Validate field + schedule.
3. Convert `publish_at` local profile timezone -> UTC payload.
4. Trigger adapter ke pipeline existing.
5. Return result per item (partial success allowed).

Output (contoh):

```json
{
  "results": [
    {
      "job_id": "...",
      "clip_id": 1,
      "status": "scheduled",
      "message": "queued",
      "upload_profile_id": "main-upload"
    },
    {
      "job_id": "...",
      "clip_id": 2,
      "status": "failed",
      "message": "publish_at is in the past"
    }
  ]
}
```

---

## 6) Integration Strategy (Approach A)

Gunakan service adapter baru di app layer untuk reuse logic pipeline existing.

Target reuse:

1. Dedupe logic.
2. Upload profile resolution.
3. Daily quota / upload state.
4. Upload log format.

Tambahan yang diperlukan:

1. Dukungan `publish_at` pada jalur upload agar bisa schedule.
2. Mapping metadata override dari modal ke payload upload.

Catatan teknis:

- Jangan bangun uploader direct baru di endpoint Flask.
- Endpoint hanya orchestration + validation, bukan source of truth logic upload.

---

## 7) Validation and Error Handling

Per item, lakukan validasi berikut:

1. Job/clip ditemukan.
2. Status eligible (`completed`).
3. File video ada dan readable.
4. `title` <= 100, `description` <= 5000.
5. `publish_at` valid datetime.
6. `publish_at` tidak di masa lalu terhadap timezone profile.

Error handling:

1. Gagal satu item tidak membatalkan item lain.
2. Return reason eksplisit per item.
3. UI bisa `Retry failed` tanpa mengulang item sukses.

---

## 8) Implementation Plan (Phased)

### Phase 1 - Backend Prepare Layer

1. Tambah helper resolver untuk history item -> upload candidate.
2. Implement `POST /api/history/upload/prepare`.
3. Uji case single, bulk, item non-eligible.

Deliverable:

- API prepare stabil untuk modal prefill.

### Phase 2 - Backend Submit Layer

1. Implement `POST /api/history/upload/submit` loop per item.
2. Tambah validator schedule + timezone conversion.
3. Integrasi adapter ke pipeline existing.
4. Return result per item.

Deliverable:

- API submit dengan partial success.

### Phase 3 - History UI Changes

1. Update `history.html`:
   - checkbox per item
   - tombol upload per item
   - bulk action bar
2. Tambah modal review upload.
3. Add client-side state management untuk selection + draft items.
4. Integrasi `prepare` dan `submit`.

Deliverable:

- UX single + bulk upload end-to-end.

### Phase 4 - Schedule Support in Upload Path

1. Tambah dukungan `publish_at` di jalur upload existing.
2. Pastikan timezone profile dipakai konsisten.
3. Simpan info schedule ke upload log/state bila relevan.

Deliverable:

- Upload terjadwal per video berjalan dari history modal.

### Phase 5 - Verification and Hardening

1. Unit/integration tests untuk validator dan endpoint.
2. Manual E2E smoke test single + bulk.
3. Cek error states dan retry flow.

Deliverable:

- Fitur siap dipakai dan stabil.

---

## 9) Test Checklist

### API Tests

1. Prepare single item completed -> eligible true.
2. Prepare item non-completed -> eligible false.
3. Submit single valid -> scheduled.
4. Submit bulk mixed -> partial success returned.
5. Submit with past datetime -> failed reason valid.
6. Submit duplicate item -> dedupe status jelas.

### UI Smoke Tests

1. Checkbox hanya aktif untuk completed.
2. Single upload membuka modal prefilled.
3. Bulk upload dari multi-select membuka modal.
4. Edit metadata + publish datetime per item berhasil tersubmit.
5. Result panel menampilkan status per item.

### Manual E2E

1. History -> Upload single -> scheduled success.
2. History -> Bulk upload 3 item dengan waktu berbeda -> mixed result ter-handle.
3. Retry failed item berhasil tanpa mengulang item sukses.

---

## 10) Risks and Mitigation

1. **Risk:** Drift antara endpoint baru dan pipeline logic.
   - **Mitigation:** adapter tipis, reuse fungsi existing, hindari duplicate uploader.

2. **Risk:** Timezone/schedule mismatch.
   - **Mitigation:** standardize conversion local profile -> UTC di satu helper.

3. **Risk:** UX membingungkan saat partial success.
   - **Mitigation:** status per item jelas + retry failed action.

---

## 11) Definition of Done

1. Tombol upload tersedia di history (single + bulk).
2. Modal review muncul dengan prefill metadata default.
3. Hanya item completed bisa disubmit.
4. Schedule datetime per video bekerja dengan timezone akun/profile config.
5. Submit menghasilkan per-item result (success/fail/skipped).
6. Pipeline existing tetap jadi jalur utama upload (approach A).
7. Checklist testing lulus.
