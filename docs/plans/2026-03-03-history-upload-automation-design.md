# History Upload Automation Design

**Date:** 2026-03-03  
**Status:** Planning  
**Goal:** Add an upload action to the History page (single + bulk), open a review modal, then submit to the existing automation pipeline with a schedule datetime per video.

---

## 1) Context

Currently the history page only has an open-folder action.

- History UI: `templates/history.html`
- History API: `GET /api/history`, `GET /api/history/<job_id>` in `main.py`
- Existing upload pipeline: `automation/nara-youtube-agent/src/runner.py` and `automation/nara-youtube-agent/src/youtube_uploader.py`

Target change: add an upload flow from History without building a new uploader (reuse as much of the pipeline logic as possible).

---

## 2) Decisions Locked

1. Approach: **A (thin UI -> trigger the existing pipeline)**.
2. Upload mode: **single + bulk**.
3. Submit mode: **loop per item**.
4. Eligibility: **only items with status `completed`**.
5. Default metadata: **prefilled from the existing JSON/artifacts**.
6. Schedule: **datetime per video**.
7. Timezone: **the account/profile timezone from config**.
8. Upload profile: **fixed automatically from route/config** (not edited by the user in the modal).

---

## 3) Scope

### In Scope

1. Add an `Upload` button per item in History.
2. Add a bulk-upload mode from the selection checkboxes.
3. A review modal for editing metadata + setting `publish_at` per video.
4. Backend prepare + submit endpoints for history uploads.
5. A thin adapter to the existing upload pipeline.
6. Validation + error handling with partial success.
7. Test plan (unit + integration + manual smoke).

### Out of Scope

1. Adding new platforms beyond the current pipeline.
2. Building a new queue/worker system.
3. A major refactor of the automation architecture.

---

## 4) UX and UI Design

### 4.1 History List

Additions to the History card:

1. Selection checkbox (only active for `completed`).
2. An `Upload` button per card.
3. The existing `Open Folder` button stays.

Behavior:

- Clicking the card body still opens the folder (the old behavior is preserved).
- Non-completed items render disabled for upload/selection with a tooltip explaining why.

### 4.2 Bulk Action Bar

Above the list:

1. Counter: `Selected N`.
2. `Bulk Upload` button.
3. `Clear` button.

State:

- `Bulk Upload` disabled when `N=0`.

### 4.3 Upload Review Modal

Modal contents:

1. The list of selected video items.
2. Editable fields per item:
   - `title`
   - `description`
   - `hashtags`
   - `publish_at` (local datetime in the profile timezone)
3. A read-only timezone badge (taken from the account profile).

Footer:

1. `Cancel`
2. `Submit Upload`

The submit result is displayed per item:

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

1. Resolve the job + clip from history data.
2. Filter only eligible clips (`completed` + file exists).
3. Prefill default metadata from existing artifacts.
4. Resolve the upload profile from the config route.
5. Return draft items ready to render the modal.

Output (example):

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

1. Loop per item (a single engine for single/bulk).
2. Validate the fields + schedule.
3. Convert `publish_at` from the profile's local timezone -> UTC payload.
4. Trigger the adapter to the existing pipeline.
5. Return a result per item (partial success allowed).

Output (example):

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

Use a new service adapter in the app layer to reuse the existing pipeline logic.

Reuse targets:

1. Dedupe logic.
2. Upload profile resolution.
3. Daily quota / upload state.
4. Upload log format.

Additional requirements:

1. `publish_at` support in the upload path so scheduling works.
2. Mapping metadata overrides from the modal onto the upload payload.

Technical notes:

- Do not build a new direct uploader in the Flask endpoints.
- The endpoints are orchestration + validation only, not the source of truth for upload logic.

---

## 7) Validation and Error Handling

Per item, perform the following validations:

1. Job/clip found.
2. Eligible status (`completed`).
3. The video file exists and is readable.
4. `title` <= 100, `description` <= 5000.
5. `publish_at` is a valid datetime.
6. `publish_at` is not in the past relative to the profile timezone.

Error handling:

1. One item failing does not cancel the other items.
2. Return an explicit reason per item.
3. The UI can `Retry failed` without resubmitting successful items.

---

## 8) Implementation Plan (Phased)

### Phase 1 - Backend Prepare Layer

1. Add a resolver helper: history item -> upload candidate.
2. Implement `POST /api/history/upload/prepare`.
3. Test the single, bulk and non-eligible item cases.

Deliverable:

- A stable prepare API for the modal prefill.

### Phase 2 - Backend Submit Layer

1. Implement `POST /api/history/upload/submit` looping per item.
2. Add the schedule validator + timezone conversion.
3. Wire the adapter into the existing pipeline.
4. Return a result per item.

Deliverable:

- A submit API with partial success.

### Phase 3 - History UI Changes

1. Update `history.html`:
   - a checkbox per item
   - an upload button per item
   - the bulk action bar
2. Add the upload review modal.
3. Add client-side state management for selection + draft items.
4. Wire up `prepare` and `submit`.

Deliverable:

- The single + bulk upload UX end-to-end.

### Phase 4 - Schedule Support in the Upload Path

1. Add `publish_at` support to the existing upload path.
2. Make sure the profile timezone is used consistently.
3. Store schedule info in the upload log/state where relevant.

Deliverable:

- Scheduled uploads per video working from the history modal.

### Phase 5 - Verification and Hardening

1. Unit/integration tests for the validators and endpoints.
2. Manual E2E smoke tests for single + bulk.
3. Check the error states and the retry flow.

Deliverable:

- A stable, usable feature.

---

## 9) Test Checklist

### API Tests

1. Prepare a single completed item -> eligible true.
2. Prepare a non-completed item -> eligible false.
3. Submit a single valid item -> scheduled.
4. Submit a mixed bulk -> partial success returned.
5. Submit with a past datetime -> a valid failure reason.
6. Submit a duplicate item -> a clear dedupe status.

### UI Smoke Tests

1. Checkboxes only active for completed items.
2. Single upload opens the prefilled modal.
3. Bulk upload from a multi-select opens the modal.
4. Editing metadata + the publish datetime per item submits successfully.
5. The result panel shows a status per item.

### Manual E2E

1. History -> single upload -> scheduled successfully.
2. History -> bulk upload of 3 items with different times -> the mixed result is handled.
3. Retrying failed items works without resubmitting the successful ones.

---

## 10) Risks and Mitigation

1. **Risk:** Drift between the new endpoints and the pipeline logic.
   - **Mitigation:** thin adapter, reuse existing functions, avoid a duplicate uploader.

2. **Risk:** Timezone/schedule mismatch.
   - **Mitigation:** standardize the profile-local -> UTC conversion in one helper.

3. **Risk:** Confusing UX on partial success.
   - **Mitigation:** a clear status per item + a retry-failed action.

---

## 11) Definition of Done

1. Upload buttons available in history (single + bulk).
2. The review modal opens with default metadata prefilled.
3. Only completed items can be submitted.
4. Per-video schedule datetime works with the account/profile timezone from config.
5. Submit yields per-item results (success/fail/skipped).
6. The existing pipeline remains the main upload path (approach A).
7. The testing checklist passes.
