# Nara Clipper - Component Inventory

> **Complete catalog of all components, services, and modules**
>
> **Last Updated:** 2026-01-11
> **Purpose:** Developer reference for understanding system components

---

## Component Categories

1. [Service Components](#service-components) (14 services)
2. [AI/ML Model Components](#aiml-model-components) (5 models)
3. [Video Processing Components](#video-processing-components)
4. [API Components](#api-components) (14 endpoints)
5. [Configuration Components](#configuration-components)
6. [UI Components](#ui-components)
7. [Utility Components](#utility-components)
8. [Test Components](#test-components)

---

## Service Components

### AI/ML Services (GPU-Accelerated)

#### 1. TranscribeService
**File:** `services/transcribe.py` (131 lines)
**Purpose:** Speech-to-text transcription using OpenAI Whisper
**Dependencies:** openai-whisper, torch
**Type:** Reusable AI/ML Service

**Key Features:**
- Lazy loading (model loaded only when first used)
- Word-level timestamps (when CAPTION_ENABLED=True)
- Multi-language support (Indonesian default)
- GPU acceleration (CUDA)

**Methods:**
- `transcribe(video_path, language)` → {text, language, segments[]}
- `_load_model()` → Lazy model initialization

**Configuration:**
- `WHISPER_MODEL` - Model size (tiny, base, small, medium, large)
- `WHISPER_LANGUAGE` - Target language (id, en, None for auto-detect)
- `CAPTION_ENABLED` - Enable word timestamps (adds 15-20% processing time)

**Output:** `temp/{job_id}/transcript.json`

---

#### 2. FaceDetector
**File:** `services/face_detector.py` (198 lines)
**Purpose:** Face detection and centering using YOLOv8n-Face
**Dependencies:** ultralytics (<8.2.0), opencv-python
**Type:** Reusable AI/ML Service

**Key Features:**
- Frame sampling (10 frames across video, 99% reduction)
- Outlier filtering using MAD (Median Absolute Deviation)
- Average face center calculation
- Fallback to video center if no faces detected

**Methods:**
- `detect_positions(video_path, sample_frames=10)` → {positions[], average_center_x, average_center_y}
- `_load_model()` → Lazy YOLO model loading

**Configuration:**
- `FACE_DETECTION_MODEL` - Model path (yolov8n-face.pt)
- `FACE_CENTERING` - Enable face centering

**Output:** `temp/{job_id}/face_data.json`

---

#### 3. SpeakerDetector
**File:** `services/speaker_detector.py` (236 lines)
**Purpose:** Speaker diarization using Pyannote
**Dependencies:** pyannote.audio==3.3.2, torchaudio>=2.2.0
**Type:** Reusable AI/ML Service

**Key Features:**
- Lazy loading with GPU support
- Audio preprocessing (16kHz mono WAV)
- Speaker mapping (Speaker 1 = HOST, Speaker 2 = GUEST)
- Graceful failure handling

**Methods:**
- `detect_speakers(video_path, max_speakers=2)` → {speakers[], segments[], total_speakers}
- `_load_model()` → Lazy pipeline initialization
- `_extract_audio(video_path)` → FFmpeg audio extraction

**Configuration:**
- `SPEAKER_DETECTION_ENABLED` - Enable speaker detection
- `MAX_SPEAKERS` - Maximum speakers to detect (2 optimal for interviews)
- `DIARIZATION_MODEL` - Model name (pyannote/speaker-diarization-3.0)
- `HUGGINGFACE_TOKEN` - Authentication token (environment variable)

**Output:** `temp/{job_id}/speaker_data.json`

---

### LLM Services (API-Based)

#### 4. AIClipDetector
**File:** `services/ai_clip_detector.py` (1045 lines) - **LONGEST FILE**
**Purpose:** AI-powered clip boundary detection using LLM
**Dependencies:** requests, json
**Type:** Domain-Specific Service (unique to video clipping)

**Key Features:**
- Two-stage approach for long videos (>30 min)
- Single-stage for short videos (<30 min)
- Speaker-aware Q&A detection ([HOST] question + [GUEST] answer)
- Token optimization (excludes 'words' array, ~70% savings)
- Engagement keyword hints
- Scoring system (1-10 scale)

**Methods:**
- `detect_clips(transcript, video_duration, speaker_data)` → Array of clips
- `_detect_clips_two_stage()` → For videos >30 min
- `_detect_clips_single_stage()` → For videos <30 min
- `_format_transcript()` → Convert to LLM-friendly format
- `_get_speaker_at_time()` → Speaker label lookup

**Configuration:**
- `AI_CLIP_DETECTION_ENABLED` - Enable AI detection
- `AI_CLIP_MIN_SCORE` - Minimum score threshold (7 = high potential)
- `AI_CLIP_TARGET_RATIO` - Target clips per duration (4 = 1 clip per 4 min)
- `MIN_CLIP_DURATION` - Minimum clip length (30s)
- `MAX_CLIP_DURATION` - Maximum clip length (90s)
- `LLM_API_URL` - API endpoint
- `LLM_MODEL` - Model name (gemini-3-flash-preview)

**Output:** `temp/{job_id}/clips_ai.json`

---

### Caption Services

#### 5. CaptionGenerator
**File:** `services/caption_generator.py` (~300 lines)
**Purpose:** Generate ASS subtitles (CapCut-style word highlighting)
**Dependencies:** None (pure Python)
**Type:** Reusable Utility Service

**Key Features:**
- Two styles: simple (plain white) and capcut (word-by-word yellow)
- Word grouping (4 words per group for capcut)
- Font scaling based on video resolution
- Fallback timestamp estimation

**Methods:**
- `generate_caption(transcript_data, clip_start, clip_end, output_path, style)` → ASS file
- `_extract_words()` → Word-level timestamp extraction
- `_estimate_word_timestamps()` → Fallback estimation

**Configuration:**
- `CAPTION_ENABLED` - Enable caption generation
- `CAPTION_STYLE` - Style (capcut or simple)

**Output:** `temp/{job_id}/clip_{n}_caption.ass`

---

#### 6. CaptionManager
**File:** `services/caption_manager.py` (~200 lines)
**Purpose:** Caption editing and persistence
**Dependencies:** None
**Type:** Domain-Specific Service

**Methods:**
- `save_edited_caption(job_id, clip_id, new_caption_text)` → Success status
- `load_caption(job_id, clip_id)` → Caption text
- `regenerate_caption()` → Regenerate from edited text

---

### Video Processing Services

#### 7. ClipGeneratorService
**File:** `services/clip_generator.py` (~250 lines)
**Purpose:** FFmpeg-based video clip extraction
**Dependencies:** ffmpeg-python
**Type:** Reusable Video Processing Service

**Key Features:**
- Precise segment extraction
- Audio copy codec (prevents desync)
- Video re-encoding (libx264)

**Methods:**
- `generate_clip(video_path, start_time, end_time, output_path)` → Clip file
- `_build_ffmpeg_command()` → FFmpeg command construction

**Configuration:**
- FFmpeg codec: `-c:v libx264 -preset fast -crf 23 -c:a copy`

**Output:** `temp/{job_id}/clip_{n}.mp4`

---

#### 8. VideoReframer
**File:** `services/reframer.py` (~400 lines)
**Purpose:** Multi-format video reframing (9:16, 4:5, 1:1)
**Dependencies:** opencv-python, ffmpeg-python
**Type:** Domain-Specific Service (unique to video clipping)

**Key Features:**
- Face centering mode
- Speaker-aware mode (dynamic crop tracking)
- Three output formats
- Caption burn-in
- Ease-in-out transitions

**Methods:**
- `reframe_clip(input_path, output_path, target_format, face_data, speaker_data)` → Reframed clip
- `_calculate_crop_position()` → Dynamic crop calculation
- `_burn_captions()` → FFmpeg caption overlay

**Configuration:**
- `REFRAME_MODE` - scale_to_fit or crop_only
- `TARGET_FORMATS` - ["9:16", "4:5", "1:1"]

**Output:** `temp/{job_id}/clip_{n}_{format}.mp4`

---

### Supporting Services

#### 9. ClipScorer
**File:** `services/clip_scorer.py` (~150 lines)
**Purpose:** Clip quality scoring logic
**Type:** Reusable Utility Service

**Methods:**
- `score_clip(clip_data)` → Quality score (0-10)

---

#### 10. ClipExtractor
**File:** `services/clip_extractor.py` (~200 lines)
**Purpose:** Alternative clip extraction service
**Type:** Reusable Video Processing Service

---

#### 11. Downloader
**File:** `services/downloader.py` (~100 lines)
**Purpose:** YouTube video downloading
**Dependencies:** yt-dlp
**Type:** Reusable Utility Service

**Methods:**
- `download_video(url, output_path)` → Downloaded video path

---

#### 12. FFmpegUtils
**File:** `services/ffmpeg_utils.py` (~150 lines)
**Purpose:** FFmpeg utility functions
**Dependencies:** ffmpeg-python
**Type:** Reusable Utility Service

**Methods:**
- `extract_audio(video_path, output_audio_path)` → Audio file
- `get_video_info(video_path)` → Video metadata
- `mux_audio_video(video_path, audio_path, output_path)` → Muxed file

---

#### 13. SpeakerFaceMatcher
**File:** `services/speaker_face_matcher.py` (~180 lines)
**Purpose:** Match speakers to face positions
**Type:** Domain-Specific Utility

**Methods:**
- `match_speaker_to_face(speaker_segments, face_positions)` → Speaker-face mapping

---

#### 14. PipelineHelpers
**File:** `services/pipeline_helpers.py` (~120 lines)
**Purpose:** Pipeline orchestration helpers
**Type:** Utility Service

**Methods:**
- `run_parallel_analysis()` → ThreadPoolExecutor wrapper
- `validate_job_data()` → Job data validation

---

#### 15. Validators
**File:** `services/validators.py` (~80 lines)
**Purpose:** Input validation utilities
**Type:** Reusable Utility Service

**Methods:**
- `validate_video_file(file_path)` → Boolean
- `validate_url(url)` → Boolean
- `sanitize_path(path)` → Sanitized path (prevent path traversal)

---

## AI/ML Model Components

### 1. OpenAI Whisper (medium)
**Type:** Pre-trained Transformer Model
**Size:** 1.4 GB
**Purpose:** Speech-to-text transcription
**Language:** Multi-language (Indonesian optimized)
**Accuracy:** 90-95% for Indonesian
**GPU:** CUDA accelerated
**Auto-download:** First run only

**Model Path:** Auto-downloaded to `~/.cache/whisper/`

**Alternatives:**
- tiny (fastest, 85% accuracy)
- base (balanced)
- small (good quality)
- large (highest accuracy, slowest)

---

### 2. YOLOv8n-Face
**Type:** Object Detection Model (Face Detection)
**Size:** 6.9 MB
**Purpose:** Face detection for intelligent reframing
**Accuracy:** 95%
**GPU:** CUDA accelerated
**Critical:** ultralytics MUST be <8.2.0

**Model Path:** `models/yolov8n-face.pt`

**Fallback:** `yolov8n.pt` (base YOLO model)

---

### 3. Pyannote Speaker Diarization 3.0
**Type:** Neural Diarization Model
**Size:** 600 MB
**Purpose:** Speaker detection and labeling
**Language:** Language-agnostic
**GPU:** CUDA accelerated
**Authentication:** Requires HUGGINGFACE_TOKEN

**Model Name:** `pyannote/speaker-diarization-3.0`
**Auto-download:** First run (requires HuggingFace license acceptance)

---

### 4. Gemini-3-Flash-Preview (LLM)
**Type:** Large Language Model (API)
**Size:** N/A (external API)
**Purpose:** AI-powered clip boundary detection
**Provider:** VibeDev API (OpenAI-compatible)
**GPU:** N/A (external)

**API Endpoint:** `https://api.vibe-dev.web.id/v1/chat/completions`

---

### 5. Caption Generator (Custom)
**Type:** Rule-Based System
**Size:** N/A (code-based)
**Purpose:** ASS subtitle generation
**GPU:** No

**Implementation:** Pure Python (no ML model)

---

## Video Processing Components

### FFmpeg Operations

**Binary:** System FFmpeg (external dependency)
**Python Wrapper:** ffmpeg-python 0.2.0

**Operations:**
1. **Video Segment Extraction** - Precise clip cutting
2. **Audio Extraction** - 16kHz mono WAV for Pyannote
3. **Video Reframing** - Crop, scale, blur background
4. **Caption Burn-In** - ASS subtitle overlay
5. **Audio-Video Muxing** - Combine processed video + original audio

**Filters Used:**
- `crop` - Extract region from video
- `scale` - Resize video
- `boxblur` - Create blurred background
- `overlay` - Composite layers
- `ass` - Burn in subtitles

**Codecs:**
- Video: `libx264` (preset=fast, crf=23)
- Audio: `copy` (CRITICAL: no re-encoding to prevent desync)

---

### OpenCV Operations

**Library:** opencv-python 4.8.0 - 4.10.x

**Operations:**
1. **Video Capture** - Frame-by-frame reading
2. **Frame Manipulation** - Crop, resize
3. **Video Writing** - XVID codec for reliable timing
4. **Dynamic Crop Interpolation** - Smooth camera movement
5. **Ease-in-out Transitions** - Between speakers

---

## API Components

### REST Endpoints (14 total)

See `docs/api-contracts-main.md` for complete documentation.

**Upload & Download:**
1. POST `/api/upload` - Upload video file
2. POST `/api/download-video` - Download from URL

**Status & Retrieval:**
3. GET `/api/status/{job_id}` - Job status polling
4. GET `/api/clips/{job_id}` - Get all clips
5. GET `/api/clips/{job_id}/{clip_id}` - Get specific clip

**Editing:**
6. POST `/api/clips/{job_id}/{clip_id}/caption` - Save edited caption

**Reframing:**
7. POST `/api/reframe/{job_id}` - Batch reframe with custom settings
8. GET `/api/reframe/{reframe_job_id}/status` - Reframe status

**File Serving:**
9. GET `/download/{job_id}/{filename}` - Download specific file
10. GET `/temp/{job_id}/{filepath}` - Serve temp files for playback
11. GET `/api/download/{job_id}` - Download all clips as ZIP

**Web UI:**
12. GET `/` - Main web interface
13. GET `/status` - Server status (health check)
14. POST `/shutdown` - Graceful shutdown (dev only)

---

## Configuration Components

### Configuration Files

#### 1. config.py
**Type:** Python Configuration Module
**Purpose:** Central configuration for all AI/ML models and features

**Categories:**
- AI/ML model settings (Whisper, YOLO, Pyannote, LLM)
- Video processing parameters
- Feature flags
- API configuration
- File paths

**Key Settings:** ~30 configuration variables

---

#### 2. config/caption_styles.json
**Type:** JSON Configuration
**Purpose:** Caption style definitions (simple, capcut)

**Schema:**
```json
{
  "simple": {
    "font": "Arial",
    "font_size": 70,
    "primary_color": "&H00FFFFFF",
    "secondary_color": "&H000000FF"
  },
  "capcut": {
    "font": "Arial",
    "font_size": 70,
    "primary_color": "&H00FFFFFF",
    "highlight_color": "&H00FFFF&",
    "word_grouping": 4
  }
}
```

---

#### 3. config/engagement_keywords.json
**Type:** JSON Configuration
**Purpose:** Keyword hints for LLM clip detection

**Schema:** 7 categories with weights
- high_impact (weight: 10)
- emotional (weight: 8)
- questions (weight: 7)
- story (weight: 6)
- conclusion (weight: 5)
- controversy (weight: 9)
- value (weight: 7)

**Total Keywords:** ~100 Indonesian keywords

---

## UI Components

### Web Interface

#### 1. index.html
**File:** `templates/index.html`
**Type:** Jinja2 Template
**Purpose:** Main web UI for video upload and clip management

**Sections:**
- Video upload form (file + URL tabs)
- Processing status display
- Clip gallery with preview
- Caption editor
- Download buttons (multi-format)

---

#### 2. style.css
**File:** `static/css/style.css`
**Purpose:** Main application styles

---

#### 3. clips.css
**File:** `static/css/clips.css`
**Purpose:** Clip gallery styles

---

#### 4. editor.css
**File:** `static/css/editor.css`
**Purpose:** Caption editor styles

---

#### 5. app.js
**File:** `static/js/app.js`
**Purpose:** Frontend JavaScript

**Features:**
- API polling for job status
- Clip preview functionality
- Caption editing
- Multi-format download

---

## Utility Components

### Logging

**File:** `utils.py`
**Functions:**
- `format_timestamp()` - Timestamp formatting
- `setup_logging()` - Logger configuration

**Log Location:** `logs/app_YYYYMMDD.log`

---

### Environment Management

**Library:** python-dotenv 1.0.0
**Purpose:** Load environment variables from `.env` file

**Variables:**
- `HUGGINGFACE_TOKEN` - HuggingFace authentication

---

## Test Components

### Test Suite (5 files)

**Location:** `tests/`

#### 1. test_caption_manager.py
**Purpose:** Caption editing tests
**Framework:** pytest

#### 2. test_caption_reframe.py
**Purpose:** Caption + reframe integration tests

#### 3. test_caption_standalone.py
**Purpose:** Standalone caption generation tests

#### 4. test_clip_extractor.py
**Purpose:** Clip extraction tests

#### 5. test_reframe.py
**Purpose:** Video reframing tests

---

### Test Utilities

#### test_caption_final.py
**Purpose:** Manual caption generation testing

#### test_two_stage.py
**Purpose:** Two-stage AI clip detection testing

#### regenerate_test_captions.py
**Purpose:** Caption regeneration utility

---

## Component Dependency Graph

```
main.py (Flask App)
    ├── TranscribeService → Whisper Model
    ├── FaceDetector → YOLOv8n-Face Model
    ├── SpeakerDetector → Pyannote Model
    ├── AIClipDetector → Gemini-3-Flash API
    ├── CaptionGenerator → caption_styles.json
    ├── ClipGeneratorService → FFmpeg
    ├── VideoReframer → FFmpeg + OpenCV
    ├── Downloader → yt-dlp
    └── Validators → Input validation

config.py
    ├── AI/ML model settings
    ├── Feature flags
    └── API configuration

config/
    ├── caption_styles.json
    └── engagement_keywords.json

utils.py
    ├── Logging
    └── Utilities
```

---

## Component Reusability Matrix

| Component | Reusable | Domain-Specific | Unique to Nara Clipper |
|-----------|----------|-----------------|------------------------|
| TranscribeService | ✅ | ❌ | ❌ |
| FaceDetector | ✅ | ❌ | ❌ |
| SpeakerDetector | ✅ | ❌ | ❌ |
| AIClipDetector | ❌ | ✅ | ✅ |
| CaptionGenerator | ✅ | ❌ | ❌ |
| VideoReframer | ❌ | ✅ | ✅ |
| ClipGeneratorService | ✅ | ❌ | ❌ |
| Downloader | ✅ | ❌ | ❌ |
| FFmpegUtils | ✅ | ❌ | ❌ |
| SpeakerFaceMatcher | ❌ | ✅ | ✅ |

**Reusable Components:** 7/14 (50%) - Can be used in other video processing projects
**Domain-Specific:** 7/14 (50%) - Tailored for video clipping use case

---

## Component Statistics

- **Total Service Files:** 14
- **Total Lines (Services):** ~3,500 lines
- **AI/ML Models:** 5
- **API Endpoints:** 14
- **Configuration Files:** 3
- **UI Components:** 5 (HTML, CSS, JS)
- **Test Files:** 8 (5 pytest + 3 utilities)
- **Reusable Components:** 50%
- **Domain-Specific Components:** 50%

---

**Document Version:** 1.0.0
**Last Updated:** 2026-01-11
**Purpose:** Component reference and inventory
