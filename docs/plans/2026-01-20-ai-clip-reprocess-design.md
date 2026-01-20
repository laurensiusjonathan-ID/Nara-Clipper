# AI Clip Reprocess & Fail-Fast Design

**Date:** 2026-01-20
**Status:** Draft

## Overview

Two changes to AI clip detection:
1. Add `ai_clip` step to reprocess menu for re-detecting clips
2. Remove fallback to rule-based detection - fail fast if AI fails

## Requirements

### 1. Reprocess AI Clip Step

- New step `ai_clip` in reprocess flow
- NOT included in `all` - must be executed separately
- Button placed above clip list in reprocess UI
- Deletes all existing clips before re-detecting

### 2. Fail-Fast Behaviour

- If AI clip detection fails → job FAILED
- No fallback to rule-based detection (generates garbage clips)
- User can retry via reprocess `ai_clip` step

## Design

### Step Structure

```
Regular pipeline: extract → reframe → compose
                  (included in "all")

Separate step:    ai_clip (standalone, NOT in "all")
```

### UI Layout (reprocess.html)

```
┌─────────────────────────────────────────┐
│  Job: abc123...                         │
│  Created: 2026-01-20 10:30              │
├─────────────────────────────────────────┤
│  [🔄 Re-detect AI Clips]                │
│  ─────────────────────────              │
│  Clips (15 total):                      │
│  ┌─────────────────────────────────────┐│
│  │ ☑ Clip 1  00:30 - 01:15  score: 85 ││
│  │ ☑ Clip 2  02:10 - 03:05  score: 78 ││
│  └─────────────────────────────────────┘│
│                                         │
│  Reprocess selected:                    │
│  [Extract] [Reframe] [Compose] [All]    │
└─────────────────────────────────────────┘
```

### Flow: ai_clip Step

1. Load `transcript.json` + `speaker_data.json`
2. Delete `clips/`, `covers/`, `final/` directories
3. Run AI clip detection
4. Save new `clips.json`
5. If failed → job FAILED (no fallback)
6. User must manually run `all` or `extract` to continue

## Implementation

### 1. New Exception Class

**File:** `services/ai_clip_detector.py`

```python
class AIClipDetectionError(Exception):
    """Raised when AI clip detection fails and should not fallback."""
    pass
```

### 2. Remove Fallback

**File:** `services/ai_clip_detector.py`

Replace all fallback calls with exception:

```python
# Line 145-146: No API key
if not self.api_key:
    raise AIClipDetectionError("LLM API key not configured")

# Line 195-196: No response
if not response:
    raise AIClipDetectionError("No response from LLM API")

# Line 198-200: Exception
except Exception as e:
    raise AIClipDetectionError(f"AI clip detection failed: {e}")
```

### 3. Reprocess Handler

**File:** `main.py`

Add `ai_clip` step in `reprocess_job_background()`:

```python
if step == 'ai_clip':
    logger.info(f"Job {job_id}: Re-detecting AI clips...")

    # Delete existing outputs
    shutil.rmtree(clips_dir, ignore_errors=True)
    shutil.rmtree(covers_dir, ignore_errors=True)
    shutil.rmtree(final_dir, ignore_errors=True)
    os.makedirs(clips_dir, exist_ok=True)
    os.makedirs(covers_dir, exist_ok=True)
    os.makedirs(final_dir, exist_ok=True)

    # Run AI clip detection
    try:
        clips = detect_clips(job_id, job_dir, video_path,
                             transcript_data, speaker_data,
                             video_duration, language=language)
        save_json(os.path.join(job_dir, 'clips.json'), clips)
        update_progress(job_id, 'COMPLETED', 100, started_at,
                      f'Re-detected {len(clips)} clips')
    except AIClipDetectionError as e:
        update_progress(job_id, 'FAILED', 0, started_at, str(e))
        return

    return
```

Update `/api/reprocess/<job_id>/info`:

```python
if os.path.exists(os.path.join(job_dir, 'transcript.json')):
    info['available_steps'].append('ai_clip')
```

### 4. Main Pipeline Error Handling

**File:** `main.py`

Catch error in `detect_clips()` caller:

```python
try:
    clips = detect_clips(...)
except AIClipDetectionError as e:
    logger.error(f"AI clip detection failed: {e}")
    update_progress(job_id, 'FAILED', 0, started_at, str(e))
    return
```

### 5. Frontend Changes

**File:** `templates/reprocess.html`

Button HTML:
```html
<div class="ai-clip-section mb-3">
    <button id="btn-redetect-ai" class="btn btn-warning" disabled>
        🔄 Re-detect AI Clips
    </button>
    <small class="text-muted d-block mt-1">
        Re-run AI clip detection (deletes existing clips)
    </small>
</div>
<hr>
```

JavaScript:
```javascript
function updateRedetectButton(jobInfo) {
    const btn = document.getElementById('btn-redetect-ai');
    const hasTranscript = jobInfo.available_steps.includes('ai_clip');
    btn.disabled = !hasTranscript;
}

document.getElementById('btn-redetect-ai').addEventListener('click', async () => {
    if (!confirm('This will DELETE all existing clips and re-detect using AI.\n\nContinue?')) {
        return;
    }
    await reprocessJob('ai_clip');
});
```

## Error Handling Matrix

| Scenario | Behaviour |
|----------|-----------|
| API key missing | FAILED: "LLM API key not configured" |
| API timeout (120s) | FAILED: "LLM API timeout" |
| Invalid JSON response | FAILED: "Failed to parse LLM response" |
| 0 clips detected | FAILED: "AI detected 0 clips" |
| Network error | FAILED: "LLM API request failed: ..." |

## File Changes

| File | Changes |
|------|---------|
| `services/ai_clip_detector.py` | Add `AIClipDetectionError`, remove all fallback calls |
| `main.py` | Add `ai_clip` step handler, catch exception in main pipeline |
| `templates/reprocess.html` | Add re-detect button above clip list |

## Testing Plan

1. Test reprocess `ai_clip` with valid job → should re-detect and save new clips
2. Test reprocess `ai_clip` with no transcript → button should be disabled
3. Test AI detection with invalid API key → should FAILED, no fallback
4. Test AI detection with network error → should FAILED, no fallback
5. Test `all` step → should NOT include ai_clip
