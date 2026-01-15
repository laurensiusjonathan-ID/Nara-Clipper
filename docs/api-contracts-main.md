# API Contracts - Flask Backend

**Document Version**: 1.0
**Service**: Nara Clipper REST API
**Technology**: Flask 3.0.0
**Base URL**: `http://127.0.0.1:5000`

---

## Table of Contents

- [Overview](#overview)
- [Authentication](#authentication)
- [Job Status State Machine](#job-status-state-machine)
- [API Endpoints](#api-endpoints)
  - [Video Upload & Processing](#video-upload--processing)
  - [Job Status Polling](#job-status-polling)
  - [Clip Management](#clip-management)
  - [Caption Editing](#caption-editing)
  - [Batch Reframing](#batch-reframing)
  - [File Downloads](#file-downloads)
- [Error Handling](#error-handling)
- [Data Models](#data-models)

---

## Overview

The Nara Clipper API provides endpoints for:
1. **Video processing**: Upload or download videos for AI-powered clip generation
2. **Status monitoring**: Poll job status during background processing
3. **Clip metadata retrieval**: Access detected clips with AI quality scores
4. **Caption editing**: Edit word-by-word captions for clips
5. **Batch reframing**: Generate multiple aspect ratios with custom caption overlays
6. **File downloads**: Download individual clips or ZIP archives

**Processing Architecture**: All video processing runs asynchronously using Python threading. Clients poll `/api/status/<job_id>` to track progress.

**CORS**: Enabled for all origins (development mode)

---

## Authentication

**Current Status**: No authentication required (development mode)
**Future**: Recommend adding API key authentication via headers for production deployment

---

## Job Status State Machine

Jobs transition through the following states:

```
[UPLOAD FLOW]
uploaded → processing → analyzing → generating_captions → generating → reframing → finalizing → complete

[DOWNLOAD FLOW]
downloading → processing → analyzing → ... → complete

[ERROR STATES]
Any state → error (terminal state)
```

**State Descriptions**:

| State | Description | Progress % |
|-------|-------------|------------|
| `uploaded` | Video uploaded, awaiting processing | 0% |
| `downloading` | Downloading video from URL (YouTube, etc.) | 10% |
| `processing` | Phase 1: Running parallel analysis (Whisper + YOLOv8 + Pyannote) | 10-50% |
| `analyzing` | Phase 2: AI clip detection with LLM | 50% |
| `generating_captions` | Phase 2.5: Generating ASS caption files for all clips | 55% |
| `generating` | Phase 3: FFmpeg clip extraction | 60% |
| `reframing` | Phase 4: Video reframing to target aspect ratios | 70% |
| `finalizing` | Phase 5: Assembling final metadata | 90% |
| `complete` | Processing complete, clips ready for download | 100% |
| `error` | Processing failed (see `message` field for details) | 0% |

---

## API Endpoints

### Video Upload & Processing

#### `POST /api/upload`

Upload a video file for processing.

**Request**:
- **Content-Type**: `multipart/form-data`
- **Form Fields**:
  - `video` (file, required): Video file (MP4, MOV, AVI, MKV, WebM)
  - Max file size: 5GB

**Response** (200 OK):
```json
{
  "job_id": "550e8400-e29b-41d4-a716-446655440000",
  "message": "Upload successful"
}
```

**Error Responses**:
- `400 Bad Request`: No file provided, empty filename, or invalid format
  ```json
  {
    "error": "No video file provided"
  }
  ```
- `500 Internal Server Error`: Server-side processing error

**Processing Behavior**:
- Generates UUID v4 job ID
- Saves file to `downloads/` directory with `{job_id}_{filename}` naming
- Validates video format using FFprobe
- Reuses existing file if duplicate filename detected
- Spawns background thread for async processing
- Immediately returns job_id for status polling

**cURL Example**:
```bash
curl -X POST http://127.0.0.1:5000/api/upload \
  -F "video=@podcast_episode.mp4"
```

---

#### `POST /api/download-video`

Download video from URL (YouTube, etc.) and process.

**Request**:
- **Content-Type**: `application/json`
- **Body**:
  ```json
  {
    "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
  }
  ```

**Response** (200 OK):
```json
{
  "job_id": "660f9511-f2a4-52e5-c827-557756551111",
  "message": "Download started"
}
```

**Error Responses**:
- `400 Bad Request`: Missing URL
- `500 Internal Server Error`: Download or processing error

**Processing Behavior**:
- Uses `yt-dlp` for video downloading
- Downloads to `downloads/{job_id}.mp4`
- Updates job status from `downloading` → `processing` → ...
- Supports YouTube, Vimeo, and other yt-dlp compatible platforms

**cURL Example**:
```bash
curl -X POST http://127.0.0.1:5000/api/download-video \
  -H "Content-Type: application/json" \
  -d '{"url": "https://www.youtube.com/watch?v=VIDEO_ID"}'
```

---

### Job Status Polling

#### `GET /api/status/<job_id>`

Get current job processing status.

**Path Parameters**:
- `job_id` (string, required): UUID returned from upload/download endpoint

**Response** (200 OK):
```json
{
  "status": "analyzing",
  "progress": 50,
  "message": "Detecting viral moments with AI...",
  "video_path": "D:\\downloads\\550e8400_podcast.mp4"
}
```

**Response Fields**:

| Field | Type | Description |
|-------|------|-------------|
| `status` | string | Current state (see [Job Status State Machine](#job-status-state-machine)) |
| `progress` | integer | Completion percentage (0-100) |
| `message` | string | Human-readable status description |
| `video_path` | string | Absolute path to video file (optional, present after upload) |
| `url` | string | Original URL (optional, only for download jobs) |

**Error Responses**:
- `404 Not Found`: Job ID doesn't exist
  ```json
  {
    "error": "Job not found"
  }
  ```

**Polling Strategy**:
- **Recommended interval**: 2-5 seconds
- Poll until `status === "complete"` or `status === "error"`
- For long-running jobs (>30 min videos), use exponential backoff

**cURL Example**:
```bash
curl http://127.0.0.1:5000/api/status/550e8400-e29b-41d4-a716-446655440000
```

---

### Clip Management

#### `GET /api/clips/<job_id>`

Retrieve all detected clips for a completed job.

**Path Parameters**:
- `job_id` (string, required): UUID of completed processing job

**Response** (200 OK):
```json
{
  "clips": [
    {
      "clip_id": 1,
      "start": 125.5,
      "end": 185.2,
      "duration": 59.7,
      "text": "[HOST] Jadi pertanyaan saya, gimana cara lo menangani kritik? [GUEST] Ya jadi gini...",
      "quality_score": 9.2,
      "llm_score": 9,
      "llm_reason": "Powerful hook (menangani kritik) + complete Q&A context + viral potential for self-improvement content",
      "hook": "Cara menangani kritik dari orang lain",
      "speakers": ["HOST", "GUEST"],
      "edited": false,
      "file_16x9": "D:\\temp\\550e8400\\clip_001_16x9.mp4",
      "files": {
        "16:9": "D:\\temp\\550e8400\\clip_001_16x9.mp4",
        "9:16": "D:\\temp\\550e8400\\clip_001_9x16.mp4",
        "4:5": "D:\\temp\\550e8400\\clip_001_4x5.mp4",
        "1:1": "D:\\temp\\550e8400\\clip_001_1x1.mp4"
      },
      "caption_file": "D:\\temp\\550e8400\\clip_001_caption.ass"
    }
  ]
}
```

**Clip Object Fields**:

| Field | Type | Description |
|-------|------|-------------|
| `clip_id` | integer | Unique clip identifier (sequential, starts at 1) |
| `start` | float | Start timestamp in seconds |
| `end` | float | End timestamp in seconds |
| `duration` | float | Clip duration in seconds (30-90s range) |
| `text` | string | Transcript excerpt with speaker labels ([HOST]/[GUEST]) |
| `quality_score` | float | Combined quality score (1-10 scale) |
| `llm_score` | integer | AI-assigned viral potential score (1-10) |
| `llm_reason` | string | LLM's explanation for the score |
| `hook` | string | Short hook/title for the clip |
| `speakers` | array | List of speakers in this clip |
| `edited` | boolean | Whether user has edited captions for this clip |
| `file_16x9` | string | Path to original 16:9 clip file |
| `files` | object | Paths to all reframed formats |
| `caption_file` | string | Path to ASS subtitle file |

**Error Responses**:
- `404 Not Found`: Clips not found (job not complete or failed)
  ```json
  {
    "error": "Clips not found"
  }
  ```
- `500 Internal Server Error`: File read error

**Data Sources**:
- Primary: `temp/{job_id}/clip_ai.json` (AI-detected clips)
- Fallback: `temp/{job_id}/clips.json` (rule-based clips)

**cURL Example**:
```bash
curl http://127.0.0.1:5000/api/clips/550e8400-e29b-41d4-a716-446655440000
```

---

#### `GET /api/clips/<job_id>/<clip_id>`

Get specific clip video and caption for editing interface.

**Path Parameters**:
- `job_id` (string, required): UUID of job
- `clip_id` (integer, required): Clip ID (from clips list)

**Response** (200 OK):
```json
{
  "video_url": "/temp/550e8400/clips/clip_01.mp4",
  "caption": {
    "segments": [
      {
        "start": 0.0,
        "end": 2.5,
        "text": "Jadi pertanyaan saya gimana cara lo menangani kritik"
      },
      {
        "start": 2.5,
        "end": 5.8,
        "text": "Ya jadi gini, kritik itu pasti ada"
      }
    ]
  }
}
```

**Caption Object**:
- `segments`: Array of caption segments
  - `start` (float): Start time relative to clip (0.0 = clip start)
  - `end` (float): End time relative to clip
  - `text` (string): Caption text (word-level timestamps abstracted)

**Preference Logic**:
- Prefers edited caption (`temp/{job_id}/edits/clip_{clip_id:02d}_caption.json`)
- Falls back to original caption if no edits exist

**Error Responses**:
- `404 Not Found`: Caption or video file not found
- `500 Internal Server Error`: File read error

**Use Case**: Frontend editor loads video + caption for user editing

**cURL Example**:
```bash
curl http://127.0.0.1:5000/api/clips/550e8400/1
```

---

### Caption Editing

#### `POST /api/clips/<job_id>/<clip_id>/caption`

Save edited caption for a clip.

**Path Parameters**:
- `job_id` (string, required): UUID of job
- `clip_id` (integer, required): Clip ID

**Request**:
- **Content-Type**: `application/json`
- **Body**:
  ```json
  {
    "segments": [
      {
        "start": 0.0,
        "end": 2.5,
        "text": "Jadi pertanyaan saya gimana cara lo menangani kritik"
      },
      {
        "start": 2.5,
        "end": 5.8,
        "text": "Ya jadi gini, kritik itu pasti ada"
      }
    ]
  }
  ```

**Response** (200 OK):
```json
{
  "success": true,
  "saved_to": "D:\\temp\\550e8400\\edits\\clip_01_caption.json"
}
```

**Error Responses**:
- `400 Bad Request`: No segments provided
  ```json
  {
    "error": "No segments provided"
  }
  ```
- `500 Internal Server Error`: File write error

**Processing Behavior**:
- Saves to `temp/{job_id}/edits/clip_{clip_id:02d}_caption.json`
- Sets `edited=true` flag in clip metadata
- Used by batch reframe endpoint to overlay edited captions

**cURL Example**:
```bash
curl -X POST http://127.0.0.1:5000/api/clips/550e8400/1/caption \
  -H "Content-Type: application/json" \
  -d '{"segments": [{"start": 0.0, "end": 2.5, "text": "Modified caption"}]}'
```

---

### Batch Reframing

#### `POST /api/reframe/<job_id>`

Start batch reframing for selected clips with custom settings.

**Path Parameters**:
- `job_id` (string, required): UUID of job

**Request**:
- **Content-Type**: `application/json`
- **Body**:
  ```json
  {
    "selected_clips": [1, 3, 5, 8],
    "resolutions": ["9:16", "4:5"],
    "reframe_mode": "scale_to_fit",
    "caption_enabled": true
  }
  ```

**Request Fields**:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `selected_clips` | array | Yes | List of clip IDs to process |
| `resolutions` | array | No | Target aspect ratios (default: `["9:16"]`) |
| `reframe_mode` | string | No | `"scale_to_fit"` (blur bg) or `"speaker_center"` (crop + track) |
| `caption_enabled` | boolean | No | Overlay captions (default: `true`) |

**Valid Resolutions**: `"9:16"`, `"4:5"`, `"1:1"`

**Response** (200 OK):
```json
{
  "job_id": "reframe_550e8400_a3f2b1c8",
  "status": "processing",
  "clips_to_process": 8
}
```

**Error Responses**:
- `400 Bad Request`: No clips selected
- `500 Internal Server Error`: Processing error

**Processing Behavior**:
- Creates new reframe job with unique ID: `reframe_{job_id}_{uuid_hex}`
- Spawns background thread for async processing
- Loads edited captions from `temp/{job_id}/edits/` if available
- Generates output files to `temp/{job_id}/final/`
- Naming convention: `clip_{id:02d}_{resolution}_{mode}_{caption_status}.mp4`
  - Example: `clip_01_916_scale_cap.mp4` (9:16, scale-to-fit, with captions)
  - Example: `clip_03_45_speaker_nocap.mp4` (4:5, speaker tracking, no captions)

**Use Case**: User selects clips in UI, customizes output settings, triggers batch export

---

#### `GET /api/reframe/<reframe_job_id>/status`

Get status and results of batch reframe job.

**Path Parameters**:
- `reframe_job_id` (string, required): Reframe job ID (from `/api/reframe/<job_id>` response)

**Response** (200 OK - Processing):
```json
{
  "status": "processing",
  "progress": 62,
  "completed_clips": 5,
  "total_clips": 8,
  "results": []
}
```

**Response** (200 OK - Complete):
```json
{
  "status": "completed",
  "progress": 100,
  "completed_clips": 8,
  "total_clips": 8,
  "results": [
    {
      "clip_id": 1,
      "resolution": "9:16",
      "path": "D:\\temp\\550e8400\\final\\clip_01_916_scale_cap.mp4"
    },
    {
      "clip_id": 1,
      "resolution": "4:5",
      "path": "D:\\temp\\550e8400\\final\\clip_01_45_scale_cap.mp4"
    }
  ]
}
```

**Status States**: `"processing"`, `"completed"`, `"error"`

**Error Responses**:
- `404 Not Found`: Reframe job not found
- `500 Internal Server Error`: Status retrieval error

**Polling Strategy**: Poll every 2-3 seconds until `status === "completed"`

---

### File Downloads

#### `GET /download/<job_id>/<filename>`

Download a specific clip file.

**Path Parameters**:
- `job_id` (string, required): UUID of job
- `filename` (string, required): Filename (sanitized, no path traversal)

**Response** (200 OK):
- **Content-Type**: `video/mp4`
- **Content-Disposition**: `attachment; filename={filename}`
- Binary video file

**Error Responses**:
- `400 Bad Request`: Invalid job_id format or filename contains path traversal
  ```json
  {
    "error": "Invalid filename"
  }
  ```
- `403 Forbidden`: Path traversal detected
  ```json
  {
    "error": "Access denied"
  }
  ```
- `404 Not Found`: File doesn't exist

**Security Features**:
- Job ID validation (UUID format)
- Filename sanitization (blocks `..`, `/`, `\`)
- Path traversal prevention (ensures resolved path stays in `temp/{job_id}/`)
- Absolute path resolution with prefix checking

**Example URLs**:
```
http://127.0.0.1:5000/download/550e8400/clip_01_916_scale_cap.mp4
http://127.0.0.1:5000/download/550e8400/final/clip_03_45_speaker_nocap.mp4
```

---

#### `GET /temp/<job_id>/<filepath>`

Serve static files from temp directory (for video playback in browser).

**Path Parameters**:
- `job_id` (string, required): UUID of job
- `filepath` (path, required): Relative file path within job directory

**Response** (200 OK):
- **Content-Type**: Auto-detected (e.g., `video/mp4`, `application/json`)
- File content (NOT as attachment, for browser playback)

**Error Responses**:
- `400 Bad Request`: Invalid job_id or path traversal detected
- `403 Forbidden`: Path traversal attempt
- `404 Not Found`: File doesn't exist

**Use Case**: Frontend video player loads clips for preview without triggering download

**Example URLs**:
```
http://127.0.0.1:5000/temp/550e8400/clips/clip_01.mp4
http://127.0.0.1:5000/temp/550e8400/final/clip_03_916_scale_cap.mp4
```

**Security**: Same sanitization and path traversal protection as `/download/` endpoint

---

#### `GET /api/download/<job_id>`

Download all reframed clips as a ZIP archive.

**Path Parameters**:
- `job_id` (string, required): UUID of job

**Response** (200 OK):
- **Content-Type**: `application/zip`
- **Content-Disposition**: `attachment; filename=clips_{job_id}.zip`
- ZIP archive containing all MP4 files from `temp/{job_id}/final/`

**Error Responses**:
- `404 Not Found`: No reframed clips found
  ```json
  {
    "error": "No reframed clips found"
  }
  ```
- `500 Internal Server Error`: ZIP creation error

**Processing Behavior**:
- Creates ZIP file in-memory using `zipfile` library
- Recursively walks `temp/{job_id}/final/` directory
- Includes only `.mp4` files
- Flattens directory structure (all files at ZIP root)

**Use Case**: User downloads all reframed clips in one action

**cURL Example**:
```bash
curl -O -J http://127.0.0.1:5000/api/download/550e8400
# Output: clips_550e8400.zip
```

---

## Error Handling

### Error Response Format

All error responses follow this JSON structure:

```json
{
  "error": "Human-readable error message"
}
```

### HTTP Status Codes

| Code | Description | Common Causes |
|------|-------------|---------------|
| `200 OK` | Request successful | Normal operation |
| `400 Bad Request` | Invalid request parameters | Missing fields, invalid format, path traversal |
| `403 Forbidden` | Access denied | Path traversal detected |
| `404 Not Found` | Resource not found | Invalid job_id, file doesn't exist |
| `500 Internal Server Error` | Server-side error | Processing failure, file I/O error |

### Job Error States

When a job enters `"error"` status, the `message` field contains details:

```json
{
  "status": "error",
  "progress": 0,
  "message": "Error: Whisper transcription failed - CUDA out of memory"
}
```

**Common Error Messages**:
- `"Error: Invalid video format"` - Video file validation failed
- `"Error: CUDA out of memory"` - GPU memory exhausted (try smaller model or CPU mode)
- `"Error: Whisper transcription failed"` - Transcription service error
- `"Error: AI clip detection failed"` - LLM API error or timeout
- `"Error: FFmpeg extraction failed"` - Video processing error

---

## Data Models

### Job Object

In-memory dictionary stored in `jobs: Dict[str, Dict]`

```python
{
  "status": str,           # Current state (see state machine)
  "progress": int,         # 0-100
  "message": str,          # Human-readable status
  "video_path": str,       # Path to video file (optional)
  "url": str               # Original URL (download jobs only)
}
```

### Reframe Job Object

Extended job object for batch reframing:

```python
{
  "type": "reframe",              # Job type identifier
  "status": str,                  # "processing", "completed", "error"
  "job_id": str,                  # Original job UUID
  "selected_clips": List[int],    # Clip IDs to process
  "resolutions": List[str],       # Target aspect ratios
  "reframe_mode": str,            # Reframing algorithm
  "caption_enabled": bool,        # Caption overlay toggle
  "progress": int,                # 0-100
  "completed_clips": int,         # Clips finished
  "total_clips": int,             # Total tasks (clips × resolutions)
  "results": List[Dict]           # Output file paths
}
```

### Clip Metadata (JSON Files)

#### `temp/{job_id}/clips.json`

Raw clip list without metadata assembly:

```json
[
  {
    "clip_id": 1,
    "start": 125.5,
    "end": 185.2,
    "duration": 59.7,
    "text": "Transcript excerpt...",
    "quality_score": 9.2,
    "file_16x9": "path/to/clip_001_16x9.mp4",
    "files": { /* format paths */ }
  }
]
```

#### `temp/{job_id}/clip_ai.json`

AI-detected clips with LLM scoring:

```json
[
  {
    "clip_id": 1,
    "start": 125.5,
    "end": 185.2,
    "duration": 59.7,
    "quality_score": 9.2,
    "llm_score": 9,
    "llm_reason": "Strong hook + complete Q&A context",
    "hook": "Cara menangani kritik",
    "text": "[HOST] Pertanyaan saya... [GUEST] Ya jadi...",
    "reason": "Powerful opening question with valuable insight"
  }
]
```

#### `temp/{job_id}/final_clips.json`

Complete metadata with speaker analysis:

```json
[
  {
    "clip_id": 1,
    "start": 125.5,
    "end": 185.2,
    "duration": 59.7,
    "text": "[HOST] Question... [GUEST] Answer...",
    "quality_score": 9.2,
    "llm_score": 9,
    "llm_reason": "Analysis...",
    "hook": "Hook text",
    "speakers": ["HOST", "GUEST"],
    "dominant_speaker": "GUEST",
    "speaker_distribution": {
      "HOST": 15.2,
      "GUEST": 44.5
    },
    "files": {
      "16:9": "path/16x9.mp4",
      "9:16": "path/9x16.mp4",
      "4:5": "path/4x5.mp4",
      "1:1": "path/1x1.mp4"
    }
  }
]
```

### Caption Metadata

#### `temp/{job_id}/edits/clip_{id:02d}_caption.json`

Edited caption segments:

```json
{
  "segments": [
    {
      "start": 0.0,
      "end": 2.5,
      "text": "Caption text segment 1"
    },
    {
      "start": 2.5,
      "end": 5.8,
      "text": "Caption text segment 2"
    }
  ]
}
```

**Note**: Times are relative to clip start (0.0 = clip start time)

---

## Frontend Integration Example

### Complete Upload-to-Download Workflow

```javascript
// 1. Upload video
const formData = new FormData();
formData.append('video', videoFile);

const uploadRes = await fetch('http://127.0.0.1:5000/api/upload', {
  method: 'POST',
  body: formData
});
const { job_id } = await uploadRes.json();

// 2. Poll status
const pollStatus = async () => {
  const res = await fetch(`http://127.0.0.1:5000/api/status/${job_id}`);
  const status = await res.json();

  if (status.status === 'complete') {
    return true; // Done
  } else if (status.status === 'error') {
    throw new Error(status.message);
  }

  // Update progress UI
  updateProgress(status.progress, status.message);

  // Continue polling
  setTimeout(pollStatus, 3000);
};
await pollStatus();

// 3. Get clips
const clipsRes = await fetch(`http://127.0.0.1:5000/api/clips/${job_id}`);
const { clips } = await clipsRes.json();

// 4. Edit caption
const editedCaption = {
  segments: [
    { start: 0.0, end: 2.5, text: "Modified text" }
  ]
};
await fetch(`http://127.0.0.1:5000/api/clips/${job_id}/1/caption`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(editedCaption)
});

// 5. Batch reframe
const reframeRes = await fetch(`http://127.0.0.1:5000/api/reframe/${job_id}`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    selected_clips: [1, 3, 5],
    resolutions: ["9:16", "4:5"],
    reframe_mode: "scale_to_fit",
    caption_enabled: true
  })
});
const { job_id: reframe_job_id } = await reframeRes.json();

// 6. Poll reframe status
const pollReframe = async () => {
  const res = await fetch(`http://127.0.0.1:5000/api/reframe/${reframe_job_id}/status`);
  const status = await res.json();

  if (status.status === 'completed') {
    // Download all clips
    window.location.href = `http://127.0.0.1:5000/api/download/${job_id}`;
    return;
  }

  updateProgress(status.progress);
  setTimeout(pollReframe, 2000);
};
await pollReframe();
```

---

## Security Considerations

### Path Traversal Protection

Both `/download/` and `/temp/` endpoints implement defense-in-depth:

1. **Input sanitization**: Reject `..`, `/`, `\` in filenames
2. **Absolute path resolution**: Convert all paths to absolute
3. **Prefix validation**: Ensure resolved path starts with `temp/{job_id}/`

**Attack Example (Blocked)**:
```
GET /download/550e8400/../../../etc/passwd
→ 403 Forbidden - Path traversal detected
```

### Job ID Validation

All endpoints validate job IDs using `services/validators.py`:
- Must be valid UUID format
- Prevents injection attacks

### File Upload Validation

- **Format check**: Uses FFprobe to validate video codec
- **Size limit**: 5GB maximum (configurable in `config.MAX_FILE_SIZE`)
- **Extension whitelist**: `.mp4`, `.mov`, `.avi`, `.mkv`, `.webm`

### Future Recommendations

1. **Authentication**: Implement API key or JWT tokens
2. **Rate limiting**: Prevent abuse of download/upload endpoints
3. **CORS whitelist**: Restrict origins in production
4. **HTTPS**: Enforce TLS for all endpoints
5. **Job cleanup**: Implement TTL for temp files (currently unlimited retention)

---

## Appendix: File System Structure

```
project_root/
├── downloads/          # Uploaded/downloaded videos
│   └── {job_id}_{filename}.mp4
├── temp/{job_id}/      # Job working directory
│   ├── video.mp4       # Copied video for processing
│   ├── transcript.json # Whisper output
│   ├── face_data.json  # YOLOv8 face positions
│   ├── speaker_data.json # Pyannote diarization
│   ├── clips_raw.json  # Rule-based clips (if AI disabled)
│   ├── clips_ai.json   # AI-detected clips
│   ├── clips.json      # Final clip list (used by API)
│   ├── final_clips.json # With speaker metadata
│   ├── clip_{id:03d}_16x9.mp4        # Original 16:9 clips
│   ├── clip_{id:03d}_caption.ass     # ASS subtitle files
│   ├── clips/          # Extracted clip videos
│   │   └── clip_{id:02d}.mp4
│   ├── edits/          # User-edited captions
│   │   └── clip_{id:02d}_caption.json
│   └── final/          # Reframed output
│       └── clip_{id:02d}_{resolution}_{mode}_{caption}.mp4
└── logs/               # Application logs
```

---

**Document End**
