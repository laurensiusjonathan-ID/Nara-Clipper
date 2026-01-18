# Batch Processing Design

## Overview

Add batch processing capability to process multiple YouTube/URL links sequentially with optimal resource management.

## Requirements

- Input multiple URLs via Add button (one at a time, builds list)
- Sequential processing with GPU stage overlap
- Display: URL + status + current stage + progress bar
- Error handling: Skip failed tasks, continue to next
- Control: View only (no cancel/pause)
- Local files excluded from batch - single processing only

## UI Changes

### Input Area (replaces existing single URL input)

- Input field + **"Add"** button
- List area showing added URLs
- **"X"** button per item to remove (before processing starts)
- **"Generate"** button to start batch

### Batch List Display (during processing)

```
[youtube.com/watch?v=xxx...]  [COMPOSING ████████░░ 80%]
[youtube.com/watch?v=yyy...]  [DOWNLOADING ██░░░░░░░ 20%]
[youtube.com/watch?v=zzz...]  [QUEUED]
```

Status badges: QUEUED | DOWNLOADING | TRANSCRIBING | ANALYZING | COMPOSING | COMPLETED | FAILED

## Backend Architecture

### BatchManager (new component)

```python
class BatchManager:
    batch_id: str
    jobs: List[str]  # job_ids
    status: str  # PENDING | RUNNING | COMPLETED

    def add_url(url: str) -> str  # returns job_id
    def remove_url(job_id: str)
    def start_batch()
    def get_batch_status() -> dict
```

### Processing Flow with GPU Lock

```
                    ┌─────────────────────────────────────────────┐
                    │              GPU LOCK ZONE                   │
                    │  (only 1 task allowed here)                  │
                    └─────────────────────────────────────────────┘

Task 1: [DOWNLOAD]──→[🔒 TRANSCRIBING]──→[ANALYZING]──→[COMPOSING]──→[DONE]
                           │
                           │ (done)
                           ▼
Task 2: [DOWNLOAD]──→[🔒 TRANSCRIBING]──→[ANALYZING]──→[COMPOSING]
                                              │
Task 3: [DOWNLOAD]──→ waiting...              ▼
                                         [ANALYZING]──→[COMPOSING]
```

- **Download**: Parallel, no lock needed
- **Transcribing**: GPU lock - 1 task at a time
- **Analyzing + Composing**: Can overlap with other tasks

## Data Model

### metadata.json (extended)

```json
{
  "job_id": "abc123",
  "batch_id": "batch_20260117_001",
  "source_url": "https://youtube.com/watch?v=xxx",
  "source_type": "youtube",
  "status": "TRANSCRIBING",
  "stage_progress": 45,
  "created_at": "2026-01-17T10:00:00",
  "started_at": "2026-01-17T10:00:05",
  "completed_at": null
}
```

New fields:
- `batch_id` - null for single job, string for batch member
- `source_url` - original URL from user input
- `source_type` - "youtube" | "tiktok" | "local" | etc
- `stage_progress` - 0-100 progress within current stage

### Batch index file (`temp/batches/{batch_id}.json`)

```json
{
  "batch_id": "batch_20260117_001",
  "created_at": "2026-01-17T10:00:00",
  "jobs": ["job_001", "job_002", "job_003"],
  "status": "RUNNING",
  "current_gpu_job": "job_001"
}
```

## Queue Safety & Reliability

### Principle: Stability over Speed

1. **GPU Lock with Timeout**
   - Lock acquire with 30 second timeout
   - If timeout, wait again (don't force)
   - Explicit lock release after TRANSCRIBING complete

2. **Stage Isolation**
   - Each stage has its own try-catch
   - Failure in 1 stage = job marked FAILED, not crash
   - Next job continues

3. **Resource Cleanup**
   - Before starting new job, check memory/disk
   - If low resource, wait for previous job to finish COMPOSING
   - Prevent memory leak from accumulated jobs

4. **Safe State Transitions**
   ```
   QUEUED → DOWNLOADING → TRANSCRIBING → ANALYZING → COMPOSING → COMPLETED
                ↓              ↓             ↓            ↓
              FAILED         FAILED       FAILED       FAILED
   ```
   - Every transition logged
   - State persists to metadata.json (crash recovery possible)

5. **Overlap Rules**
   - Max 1 job in TRANSCRIBING (GPU lock)
   - Max 2 jobs in ANALYZING (API rate limit safety)
   - Max 2 jobs in COMPOSING (disk I/O safety)
   - DOWNLOAD unlimited (network)

## Implementation Notes

- Use threading.Lock for GPU lock
- Extend existing job_manager.py with batch awareness
- UI uses frontend-design skill for implementation
- Local file upload bypasses batch system entirely
