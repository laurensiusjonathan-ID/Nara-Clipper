# Nara Clipper - System Architecture

> **Project:** Nara Clipper
> **Type:** Monolith Backend + AI/ML Video Processing Pipeline
> **Version:** 1.0.0
> **Last Updated:** 2026-01-11
> **Purpose:** AI-powered video clip generation from podcasts and interviews

---

## Executive Summary

Nara Clipper is a **Flask-based backend application** that transforms long-form podcasts and interview videos (30-60 minutes) into viral-ready short clips (30-90 seconds) for TikTok, YouTube Shorts, and Instagram Reels. The system leverages **5 AI/ML models** across a **7-stage pipeline** to perform speech-to-text transcription, face detection, speaker diarization, intelligent clip boundary detection, and multi-format video reframing.

**Key Capabilities:**
- Whisper-based transcription (90-95% accuracy for Indonesian)
- YOLOv8 face detection for intelligent reframing
- Pyannote speaker diarization (2-speaker optimization)
- LLM-powered clip detection with Q&A context preservation
- Multi-format output (9:16, 4:5, 1:1) with CapCut-style captions
- GPU-accelerated processing (3-5x speedup on NVIDIA RTX)

**Architecture Type:** Service-Oriented Monolith with File-Based Storage

**Processing Performance:**
- 30-min video: 20-25 min (CPU) / 6-8 min (GPU)
- Output: 15-25 high-quality clips per video
- Storage: ~2GB AI models + processing artifacts

---

## Technology Stack

### Core Framework

| Component | Version | Purpose |
|-----------|---------|---------|
| **Flask** | 3.0.0 | REST API backend and web server |
| **Python** | 3.11.9 | Runtime environment |
| **FFmpeg** | System binary | Video/audio manipulation |
| **OpenCV (cv2)** | 4.8.0 - 4.10.x | Frame-by-frame video processing |

### AI/ML Models

| Model | Version | Purpose | GPU Accelerated |
|-------|---------|---------|-----------------|
| **OpenAI Whisper** | medium | Speech-to-text transcription (Indonesian optimized) | Yes (CUDA) |
| **YOLOv8n-Face** | 8.0.0 - 8.1.x | Face detection for intelligent reframing | Yes (CUDA) |
| **Pyannote Speaker Diarization** | 3.3.2 | Speaker labeling (HOST/GUEST identification) | Yes (CUDA) |
| **Gemini-3-Flash-Preview** | LLM API | AI-powered clip boundary detection | No (external API) |
| **Caption Generator** | Custom | CapCut-style word-by-word highlighted captions | No |

### Deep Learning Runtime

| Component | Version | Purpose |
|-----------|---------|---------|
| **PyTorch** | 2.2.0 (CUDA 11.8) | Deep learning framework |
| **torchaudio** | 2.2.0 | Audio processing for Pyannote |
| **torchvision** | 0.17.0 | Computer vision operations |
| **pytorch-lightning** | 2.1.4 | Training framework (used by Pyannote) |

### Critical Constraints

⚠️ **ultralytics MUST be <8.2.0** (YOLOv8n-face.pt compatibility)
⚠️ **FFmpeg MUST copy audio stream** (`-c:a copy` to prevent audio desync)
⚠️ **Whisper word_timestamps adds 15-20% processing time** (required for captions)
⚠️ **pyannote.audio 3.3.2 requires torchaudio >= 2.2.0** (AudioDecoder API)

---

## Architecture Pattern

### Service-Oriented Monolith

```
┌─────────────────────────────────────────────────────────────┐
│                       Flask Application                       │
│                          (main.py)                            │
├─────────────────────────────────────────────────────────────┤
│                     14 REST API Endpoints                     │
│  /api/upload  /api/download-video  /api/status/{job_id}     │
│  /api/clips/{job_id}  /api/reframe/{job_id}  etc.           │
├─────────────────────────────────────────────────────────────┤
│                   Service Layer (services/)                   │
│  ┌──────────┬──────────┬──────────┬──────────┬──────────┐  │
│  │ Whisper  │  YOLO    │ Pyannote │ AI Clip  │ Caption  │  │
│  │ Service  │  Detector│ Detector │ Detector │Generator │  │
│  └────┬─────┴────┬─────┴────┬─────┴────┬─────┴────┬─────┘  │
│       │          │          │          │          │         │
│       ▼          ▼          ▼          ▼          ▼         │
│  ┌──────────┬──────────┬──────────┬──────────┬──────────┐  │
│  │ Whisper  │YOLOv8n   │ Pyannote │ Gemini-3 │   ASS    │  │
│  │  medium  │  Face    │   3.0    │  Flash   │Subtitles │  │
│  └──────────┴──────────┴──────────┴──────────┴──────────┘  │
├─────────────────────────────────────────────────────────────┤
│              Video Processing Layer                          │
│  ┌──────────────┬──────────────┬──────────────┐            │
│  │ClipGenerator │  Reframer    │FFmpeg Utils  │            │
│  │  (FFmpeg)    │(OpenCV+FFmpeg│  (Audio)     │            │
│  └──────────────┴──────────────┴──────────────┘            │
├─────────────────────────────────────────────────────────────┤
│              File-Based Storage (temp/)                      │
│  transcript.json  speaker_data.json  clips_ai.json          │
│  clip_*.mp4  final_clips.json  clip_*_9-16.mp4             │
└─────────────────────────────────────────────────────────────┘
```

**Key Architectural Decisions:**

1. **Lazy Loading Pattern**: AI models loaded only when first used (saves 4-6GB GPU memory)
2. **Parallel Processing**: ThreadPoolExecutor for concurrent Whisper+YOLOv8+Pyannote (3x speedup)
3. **File-Based Storage**: No database - JSON files in `temp/{job_id}/` for job artifacts
4. **Graceful Degradation**: Services fail independently with fallbacks
5. **Token Optimization**: Exclude 'words' array from LLM prompts (~70% token savings)

---

## 5-Phase Processing Pipeline

### Phase 1: Parallel Data Gathering (GPU-Accelerated)

**Duration:** 8-12 min (CPU) / 2-3 min (GPU) for 30-min video

```python
# ThreadPoolExecutor executes 3 AI models concurrently
with ThreadPoolExecutor(max_workers=3) as executor:
    transcript_future = executor.submit(transcribe_service.transcribe, video_path)
    face_future = executor.submit(face_detector.detect_positions, video_path)
    speaker_future = executor.submit(speaker_detector.detect_speakers, video_path)

    transcript_data = transcript_future.result()  # Whisper output
    face_data = face_future.result()              # YOLOv8 positions
    speaker_data = speaker_future.result()        # Pyannote segments
```

**Outputs:**
- `temp/{job_id}/transcript.json` - Whisper transcript with word timestamps
- `temp/{job_id}/face_data.json` - YOLOv8 face positions with outlier filtering
- `temp/{job_id}/speaker_data.json` - Pyannote speaker segments (HOST/GUEST)

**Key Features:**
- Whisper: Indonesian-optimized (medium model), word-level timestamps when CAPTION_ENABLED
- YOLOv8: Samples 10 frames (99% reduction), MAD outlier filtering, fallback to center
- Pyannote: 16kHz mono WAV preprocessing, 2-speaker optimization, graceful failure

---

### Phase 2: AI Clip Detection (LLM-Based)

**Duration:** 1-2 min for 30-min video

**Two-Stage Approach (videos >30 min):**
```
Video > 30 min?
├─ YES → Two-stage approach:
│         1. Chunk transcript into 15-min segments
│         2. Generate summary of each chunk (context preservation)
│         3. Targeted clip detection using summary context
│
└─ NO  → Single-stage: Direct full-transcript analysis
```

**Scoring Criteria (1-10 scale):**
- 9-10: Viral potential (hook strength, emotional impact)
- 7-8: High potential (context completeness, Q&A pairs)
- 5-6: Decent content
- 1-4: Skip

**Speaker-Aware Q&A Detection:**
- Preserves [HOST] question + [GUEST] answer context
- Never cuts mid-answer
- Includes question context for clarity

**Token Optimization:**
- Excludes 'words' array from transcript (~70% token savings)
- Limits transcript to 50K characters
- Keyword hints from `config/engagement_keywords.json`

**Output:**
- `temp/{job_id}/clips_ai.json` - AI-detected clips with llm_score, llm_reason, quality_score

---

### Phase 3: Clip Extraction (FFmpeg)

**Duration:** 2-3 min for 15-25 clips

**FFmpeg Configuration:**
```bash
ffmpeg -i input.mp4
       -ss {start_time} -to {end_time}
       -c:v libx264 -preset fast -crf 23  # Re-encode video
       -c:a copy                           # CRITICAL: Copy audio (no re-encoding)
       -y output.mp4
```

**Why `-c:a copy`?** Prevents audio-video desync in output clips.

**Output:**
- `temp/{job_id}/clip_1.mp4`, `clip_2.mp4`, ... (raw 16:9 segments)
- `temp/{job_id}/clips_raw.json` - Metadata for raw clips

---

### Phase 4: Caption Generation

**Duration:** 30-60 sec for 15-25 clips

**Two Styles:**
1. **simple**: Plain white text
2. **capcut**: Word-by-word yellow highlight (`\c&H00FFFF&`)

**ASS Subtitle Format:**
```
[V4+ Styles]
Style: Default,Arial,70,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,2,2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:02.50,Default,,0,0,0,,{\c&H00FFFF&}Hello{\r} everyone welcome
```

**Word Grouping:** 4 words per group for capcut style
**Font Scaling:** Based on video resolution
**Fallback:** Estimates word timestamps if Whisper word_timestamps unavailable

**Output:**
- `temp/{job_id}/clip_1_caption.ass`, `clip_2_caption.ass`, ...

---

### Phase 5: Video Reframing (OpenCV + FFmpeg)

**Duration:** 5-10 min for 15-25 clips × 3 formats

**Three Output Formats:**
1. **9:16** (1080×1920) - TikTok, Reels, Shorts
2. **4:5** (1080×1350) - Instagram Stories
3. **1:1** (1080×1080) - Instagram Posts

**Face Centering Mode:**
- Uses YOLOv8 average face center position
- Dynamic crop following face
- Blurred background for out-of-frame content

**Speaker-Aware Mode:**
- Dynamic crop position interpolation per speaker segment
- Ease-in-out transitions between speakers
- Smooth camera movement (no jarring cuts)

**OpenCV Processing:**
```python
cap = cv2.VideoCapture(input_video)
out = cv2.VideoWriter(temp_video, fourcc, fps, (width, height))

for frame in frames:
    cropped = frame[y1:y2, x1:x2]  # Dynamic crop
    resized = cv2.resize(cropped, (target_width, target_height))
    out.write(resized)
```

**FFmpeg Caption Burn-In:**
```bash
ffmpeg -i temp_video_no_audio.avi -i original_audio.mp4
       -filter_complex "[0:v]ass=caption.ass[v]"
       -map "[v]" -map 1:a
       -c:v libx264 -preset fast -crf 23
       -c:a copy  # CRITICAL: Copy audio
       -y final_output.mp4
```

**Output:**
- `temp/{job_id}/clip_1_9-16.mp4`, `clip_1_4-5.mp4`, `clip_1_1-1.mp4`
- `temp/{job_id}/final_clips.json` - Complete metadata with all format paths

---

## Data Architecture

### File-Based Storage (No Database)

**Storage Location:** `temp/{job_id}/`

**Per-Job Directory Structure:**
```
temp/
└── {job_id}/                       # UUID-based job identifier
    ├── transcript.json              # Whisper output (text + segments + words)
    ├── speaker_data.json            # Pyannote speaker segments
    ├── face_data.json               # YOLOv8 face positions
    ├── clips_ai.json                # AI-detected clips with LLM scores
    ├── clips_raw.json               # Raw extracted clips (16:9)
    ├── final_clips.json             # Final metadata (all formats)
    ├── clip_1.mp4                   # Raw 16:9 clip segments
    ├── clip_1_caption.ass           # ASS subtitle files
    ├── clip_1_9-16.mp4             # Vertical format (TikTok/Reels)
    ├── clip_1_4-5.mp4              # Portrait format (Instagram)
    └── clip_1_1-1.mp4              # Square format (Instagram Posts)
```

### Data Models (7 Core Schemas)

See `docs/data-models-schemas.md` for complete TypeScript schemas:

1. **Job Metadata** (in-memory) - Job status tracking
2. **Transcript Model** - Whisper output with word-level timestamps
3. **Speaker Diarization Model** - Pyannote segments
4. **Face Detection Model** - YOLOv8 positions with outlier filtering
5. **Clip Models** (3 variants):
   - clips_raw.json
   - clips_ai.json
   - final_clips.json
6. **Caption Models** - Original + edited versions
7. **Configuration Models** - Engagement keywords, caption styles

### Data Lifecycle

```
User Upload → Temp Storage → Processing → Final Clips → User Download → Cleanup
```

**Cleanup Policy:** Files in `temp/{job_id}/` deleted after job completion or expiry.

---

## API Design

### REST API Endpoints (14 Total)

See `docs/api-contracts-main.md` for complete API documentation.

**Core Endpoints:**

| Method | Endpoint | Purpose | Request | Response |
|--------|----------|---------|---------|----------|
| POST | `/api/upload` | Upload video file | multipart/form-data | `{job_id, status}` |
| POST | `/api/download-video` | Download from URL | `{url}` | `{job_id, status}` |
| GET | `/api/status/{job_id}` | Job status polling | - | Job status object |
| GET | `/api/clips/{job_id}` | Get all clips | - | Array of clip objects |
| GET | `/api/clips/{job_id}/{clip_id}` | Get specific clip | - | Clip object |
| POST | `/api/clips/{job_id}/{clip_id}/caption` | Save edited caption | `{caption_text}` | Success status |
| POST | `/api/reframe/{job_id}` | Batch reframe | Reframe settings | `{reframe_job_id}` |

**Job Status State Machine:**

```
┌──────────┐
│  QUEUED  │
└────┬─────┘
     │
     ▼
┌──────────────┐
│ TRANSCRIBING │
└────┬─────────┘
     │
     ▼
┌──────────────┐
│  ANALYZING   │ (Face + Speaker Detection)
└────┬─────────┘
     │
     ▼
┌──────────────┐
│  CLIPPING    │ (AI Clip Detection + Extraction)
└────┬─────────┘
     │
     ▼
┌──────────────┐
│  REFRAMING   │ (Multi-format generation)
└────┬─────────┘
     │
     ▼
┌──────────────┐
│  COMPLETED   │
└──────────────┘
     │
     ├─ ERROR ────► FAILED
     └─ Timeout ─► TIMEOUT
```

---

## Component Overview

### Service Layer (`services/`)

**14 Service Files:**

| Service | Lines | Purpose | Dependencies |
|---------|-------|---------|--------------|
| `transcribe.py` | 131 | Whisper integration | openai-whisper, torch |
| `face_detector.py` | 198 | YOLOv8 integration | ultralytics, cv2 |
| `speaker_detector.py` | 236 | Pyannote integration | pyannote.audio, torchaudio |
| `ai_clip_detector.py` | 1045 | LLM clip detection (longest file) | requests, json |
| `clip_generator.py` | ~250 | FFmpeg clip extraction | ffmpeg-python |
| `reframer.py` | ~400 | Multi-format reframing | cv2, ffmpeg-python |
| `caption_generator.py` | ~300 | ASS subtitle generation | - |
| `caption_manager.py` | ~200 | Caption editing | - |
| `clip_scorer.py` | ~150 | Clip quality scoring | - |
| `downloader.py` | ~100 | YouTube downloading | yt-dlp |
| `ffmpeg_utils.py` | ~150 | FFmpeg utilities | ffmpeg-python |
| `speaker_face_matcher.py` | ~180 | Speaker-face matching | - |
| `pipeline_helpers.py` | ~120 | Pipeline orchestration | - |
| `validators.py` | ~80 | Input validation | - |

**Total Service Layer:** ~3,500 lines of Python

---

## Source Tree

See `docs/source-tree-annotated.md` for complete annotated directory tree.

**Critical Directories:**

```
Nara Clipper/
├── main.py                  # ENTRY POINT - Flask app + pipeline orchestrator
├── config.py                # CRITICAL CONFIG - All AI/ML settings
├── services/                # AI/ML SERVICE LAYER (14 files, ~3500 lines)
│   ├── transcribe.py
│   ├── face_detector.py
│   ├── speaker_detector.py
│   ├── ai_clip_detector.py  # Longest file (~1000 lines)
│   └── ...
├── models/                  # AI/ML model files
│   └── yolov8n-face.pt      # Face detection model (~6MB)
├── config/                  # Configuration files
│   ├── caption_styles.json
│   └── engagement_keywords.json
├── temp/                    # RUNTIME DATA - File-based storage
│   └── {job_id}/           # Per-job artifacts
├── templates/               # HTML templates
│   └── index.html
├── static/                  # CSS, JavaScript
├── tests/                   # Test suite (5 test files)
└── docs/                    # BMM documentation (6 generated files)
```

**File Count:** 40+ core application files (excluding _bmad framework)

---

## Development Workflow

See `docs/development-deployment-guide.md` for complete developer guide.

### Quick Start

```bash
# 1. Create venv
python -m venv venv
venv\Scripts\activate  # Windows

# 2. Install dependencies
pip install -r requirements.txt

# 3. Set HuggingFace token
echo HUGGINGFACE_TOKEN=your_token > .env

# 4. Run application
python main.py
```

### Prerequisites

- Python 3.11.9 (NOT 3.14)
- FFmpeg (system binary)
- HuggingFace account + token
- 8GB RAM (16GB recommended)
- NVIDIA GPU (optional, 3-5x speedup)

### Environment Configuration

**`.env` file:**
```bash
HUGGINGFACE_TOKEN=<your_huggingface_token>
```

**`config.py` file:**
```python
WHISPER_MODEL = "medium"  # tiny, base, small, medium, large
WHISPER_LANGUAGE = "id"   # Indonesian
SPEAKER_DETECTION_ENABLED = True
AI_CLIP_DETECTION_ENABLED = True
CAPTION_ENABLED = True
TARGET_FORMATS = ["9:16", "4:5", "1:1"]
```

### Build Commands

**Development:**
```bash
python main.py
```

**Production (Waitress):**
```bash
pip install waitress
waitress-serve --host=0.0.0.0 --port=5000 main:app
```

### Testing

```bash
# Install pytest
pip install pytest

# Run all tests
pytest tests/

# Run specific test
pytest tests/test_caption_manager.py

# With coverage
pytest --cov=services tests/
```

---

## Deployment Architecture

### Current Deployment: Local Single Machine

**Requirements:**
- Python 3.11.9
- FFmpeg
- NVIDIA GPU (optional)
- 10GB disk space

**Deployment Steps:**
1. Clone repository
2. Create venv and install requirements
3. Configure .env with HuggingFace token
4. Run with production server (Waitress/Gunicorn)

**Storage:**
```
temp/{job_id}/    # Processing artifacts
downloads/        # Uploaded/downloaded videos
logs/             # Application logs
models/           # AI models (auto-downloaded on first run)
```

---

### Future Deployment Options

**Docker Deployment (Future):**

No Docker configuration currently exists. Recommended setup:

```dockerfile
FROM python:3.11.9-slim
RUN apt-get update && apt-get install -y ffmpeg
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
EXPOSE 5000
CMD ["waitress-serve", "--host=0.0.0.0", "--port=5000", "main:app"]
```

**CI/CD Pipeline (Future):**

No CI/CD pipeline currently configured. Recommended GitHub Actions workflow for automated testing and deployment.

---

## Testing Strategy

### Test Coverage

**Test Suite Location:** `tests/`

**Test Files:**
- `test_caption_manager.py` - Caption editing tests
- `test_caption_reframe.py` - Caption + reframe integration
- `test_caption_standalone.py` - Standalone caption generation
- `test_clip_extractor.py` - Clip extraction tests
- `test_reframe.py` - Video reframing tests

**Testing Framework:** pytest

**Run Tests:**
```bash
pytest tests/
pytest --cov=services tests/  # With coverage
```

### Testing Utilities

**Standalone Testing Scripts:**
- `test_caption_final.py` - Caption generation testing
- `test_two_stage.py` - Two-stage AI clip detection testing
- `regenerate_test_captions.py` - Caption regeneration utility

---

## Performance Optimizations

### 1. Lazy Loading (Implemented)

**Problem:** All AI models loaded at startup consume 5-6GB GPU memory
**Solution:** Load models only when first used
**Savings:** 4-6GB GPU memory saved

```python
class TranscribeService:
    def __init__(self):
        self.model = None  # Not loaded

    def _load_model(self):
        if self.model is None:
            self.model = whisper.load_model(self.model_name)  # Load on demand
```

---

### 2. Parallel Processing (Implemented)

**Problem:** Sequential AI model execution takes 3x longer
**Solution:** ThreadPoolExecutor for concurrent Whisper+YOLOv8+Pyannote
**Speedup:** 3x faster (8-12 min → 3-4 min)

```python
with ThreadPoolExecutor(max_workers=3) as executor:
    transcript_future = executor.submit(transcribe_service.transcribe, video_path)
    face_future = executor.submit(face_detector.detect_positions, video_path)
    speaker_future = executor.submit(speaker_detector.detect_speakers, video_path)
```

---

### 3. Token Optimization (Implemented)

**Problem:** LLM API costs high due to large transcript payloads
**Solution:** Exclude 'words' array from transcript (~70% token savings)
**Savings:** 50K tokens → 15K tokens per request

```python
# Exclude words array
for seg in segments:
    simplified_seg = {
        'start': seg['start'],
        'end': seg['end'],
        'text': seg['text']
        # 'words' array excluded (~70% token savings)
    }
```

---

### 4. Frame Sampling (Implemented)

**Problem:** YOLOv8 analyzing all frames (1800 frames for 60-sec @ 30fps)
**Solution:** Sample 10 frames across video with outlier filtering
**Reduction:** 99% frame reduction (1800 → 10 frames)

```python
# Sample 10 frames evenly across video
sample_frames = np.linspace(0, total_frames - 1, 10, dtype=int)

# Outlier filtering using MAD (Median Absolute Deviation)
median_x = np.median(centers_x)
mad_x = np.median([abs(x - median_x) for x in centers_x])
threshold = 2.5 * mad_x
```

---

### 5. Audio Copy Codec (Implemented)

**Problem:** Re-encoding audio causes audio-video desync
**Solution:** FFmpeg `-c:a copy` (copy codec without re-encoding)
**Result:** Perfect audio sync across all formats

```bash
ffmpeg -i input.mp4 -c:v libx264 -c:a copy output.mp4
```

---

## Security Considerations

### Data Privacy

- **100% local processing** (no data sent to cloud except LLM API)
- **No telemetry** or tracking
- **User data stays on machine**

### API Security

- CORS enabled (configure allowed origins in production)
- Path traversal protection (input validation)
- No authentication currently (add JWT for production deployment)

### Dependencies

- Regular dependency updates: `pip install --upgrade -r requirements.txt`
- Security audits: `pip install safety && safety check`

---

## Operational Considerations

### Monitoring

**Logging:**
- Application logs: `logs/app_YYYYMMDD.log`
- Log levels: INFO, WARNING, ERROR, DEBUG
- Rotation: Daily log files

**Metrics:**
- Processing times logged per phase
- GPU utilization (if CUDA available)
- Job success/failure rates

### Scaling

**Current Limitations:**
- Single-machine deployment
- Sequential job processing (one video at a time)
- File-based storage (no database)

**Future Scalability:**
- Multi-worker deployment (Celery + Redis queue)
- Database migration (PostgreSQL for job metadata)
- Cloud deployment (AWS/GCP GPU instances)
- Batch processing support

---

## Known Issues and Limitations

### 1. Python Version Constraint

**Issue:** Python 3.14 causes NumPy build errors
**Solution:** Use Python 3.11.9 only
**Impact:** Cannot use latest Python features

### 2. ultralytics Version Lock

**Issue:** ultralytics >=8.2.0 breaks YOLOv8n-face.pt compatibility
**Solution:** Pin to `ultralytics>=8.0.0,<8.2.0`
**Impact:** Cannot use latest YOLO features

### 3. No Batch Processing

**Issue:** Can only process one video at a time
**Solution:** Process videos sequentially
**Future:** Add queue system (Celery + Redis)

### 4. No Database

**Issue:** File-based storage not scalable
**Solution:** Use JSON files in `temp/` directory
**Future:** Migrate to PostgreSQL

### 5. HuggingFace Token Required

**Issue:** Speaker detection requires HuggingFace authentication
**Solution:** Set HUGGINGFACE_TOKEN in .env or disable speaker detection
**Workaround:** `SPEAKER_DETECTION_ENABLED = False`

---

## Future Enhancements

1. **Batch Processing:** Queue system for multiple videos
2. **Database Migration:** PostgreSQL for job metadata
3. **Cloud Deployment:** AWS/GCP GPU instances
4. **Real-time Preview:** WebSocket for live processing updates
5. **Transcript Editing:** Edit transcript before clip generation
6. **Custom Clip Selection:** Manual clip boundary adjustment
7. **Multi-language Support:** Expand beyond Indonesian/English
8. **API Authentication:** JWT-based auth for production

---

## References and Documentation

### Internal Documentation

- **API Contracts:** `docs/api-contracts-main.md`
- **Data Models:** `docs/data-models-schemas.md`
- **AI/ML Architecture:** `docs/ai-ml-service-architecture.md`
- **Source Tree:** `docs/source-tree-annotated.md`
- **Development Guide:** `docs/development-deployment-guide.md`
- **Setup Guide:** `SETUP_GUIDE.md`
- **Quick Start:** `QUICKSTART.md`

### External Resources

- **Whisper:** https://github.com/openai/whisper
- **Pyannote:** https://github.com/pyannote/pyannote-audio
- **YOLOv8:** https://docs.ultralytics.com/
- **FFmpeg:** https://ffmpeg.org/documentation.html
- **Flask:** https://flask.palletsprojects.com/

---

**Document Version:** 1.0.0
**Last Updated:** 2026-01-11
**Architecture Type:** Service-Oriented Monolith
**Status:** Production Ready ✅
