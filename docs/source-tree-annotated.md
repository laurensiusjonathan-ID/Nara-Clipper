# Nara Clipper - Annotated Source Tree

> Generated: 2026-01-11
> Project Type: Flask Backend + AI/ML Video Processing Pipeline
> Purpose: Document complete directory structure with annotations

## Overview

This document provides a comprehensive annotated directory tree for the Nara Clipper project, highlighting critical directories, entry points, key files, and integration points across the AI/ML video processing pipeline.

---

## Project Root Structure

```
D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper\
│
├── 🚀 main.py                          # ENTRY POINT - Flask application and 5-phase pipeline orchestrator
├── ⚙️ config.py                        # CRITICAL CONFIG - All AI/ML model settings, feature flags, and paths
├── 🔧 utils.py                         # Utility functions (timestamp formatting, logging helpers)
│
├── 📋 requirements.txt                 # Python dependencies with version constraints (CUDA PyTorch, Whisper, YOLO, Pyannote)
├── 📖 README.md                        # Main project documentation
├── 📖 QUICKSTART.md                   # Quick start guide for developers
├── 📖 SETUP_GUIDE.md                  # Detailed setup instructions
├── 📝 CHANGELOG.md                    # Version history and changes
│
├── 📄 clipper-prd.md                  # Product Requirements Document (existing PRD)
├── 📄 data-flow-architecture.md       # Data flow diagrams and architecture notes
├── 📄 prd-update-reframing-speakers.md # PRD update for speaker-aware reframing
├── 📄 technical-reality-accuracy-filesize.md # Technical constraints documentation
├── 📄 FINAL_TEST_CHECKLIST.md        # Testing checklist
│
├── 🧪 test_caption_final.py          # Caption generation testing script
├── 🧪 test_caption_fix.py            # Caption bug fix testing script
├── 🧪 test_two_stage.py              # Two-stage AI clip detection testing script
├── 🧪 regenerate_test_captions.py    # Caption regeneration utility
│
├── 🤖 yolov8n.pt                      # YOLOv8 base model (fallback if face model unavailable)
│
├── config/                             # 📂 Configuration Files
│   ├── caption_styles.json            # Caption style definitions (simple, capcut)
│   └── engagement_keywords.json       # Keyword hints for LLM clip detection (7 categories)
│
├── services/                           # 📂 AI/ML SERVICE LAYER - Core business logic and AI integrations
│   ├── 🧠 transcribe.py               # Whisper integration - Speech-to-text with word timestamps
│   ├── 👤 face_detector.py            # YOLOv8 integration - Face detection for intelligent reframing
│   ├── 🎤 speaker_detector.py         # Pyannote integration - Speaker diarization for interviews
│   ├── 🤖 ai_clip_detector.py         # LLM integration - AI-powered clip boundary detection (longest file ~1000 lines)
│   ├── ✂️ clip_generator.py            # FFmpeg integration - Clip extraction and cutting
│   ├── 🎬 reframer.py                 # OpenCV+FFmpeg - Multi-format video reframing (9:16, 4:5, 1:1)
│   ├── 📝 caption_generator.py        # ASS subtitle generation (CapCut-style word highlighting)
│   ├── 📝 caption_manager.py          # Caption editing and management
│   ├── ⭐ clip_scorer.py              # Clip quality scoring logic
│   ├── ✂️ clip_extractor.py           # Alternative clip extraction service
│   ├── 📥 downloader.py               # YouTube video downloading (yt-dlp)
│   ├── 🎥 ffmpeg_utils.py             # FFmpeg utility functions (audio extraction, muxing)
│   ├── 🎯 speaker_face_matcher.py     # Speaker-to-face position matching
│   ├── 🔧 pipeline_helpers.py         # Pipeline orchestration helpers
│   ├── ✅ validators.py               # Input validation utilities
│   └── __init__.py                    # Service package initializer
│
├── templates/                          # 📂 HTML Templates (Flask Jinja2)
│   └── index.html                     # Main web UI for video upload and clip management
│
├── static/                             # 📂 Static Assets (CSS, JavaScript)
│   ├── css/
│   │   ├── style.css                  # Main application styles
│   │   ├── clips.css                  # Clip gallery styles
│   │   └── editor.css                 # Caption editor styles
│   └── js/
│       └── app.js                     # Frontend JavaScript (API calls, UI interactions)
│
├── models/                             # 📂 AI/ML Model Files
│   ├── yolov8n-face.pt                # YOLOv8 face detection model (primary, ~6MB)
│   ├── yolov12n-face.pt               # Alternative YOLOv12 face model
│   └── README.md                      # Model download instructions and sources
│
├── docs/                               # 📂 PROJECT DOCUMENTATION (BMM outputs)
│   ├── 📘 ai-ml-service-architecture.md    # COMPREHENSIVE AI/ML integration documentation (1000+ lines)
│   ├── 📘 api-contracts-main.md            # REST API documentation (14 endpoints)
│   ├── 📘 data-models-schemas.md           # Data model schemas (7 core models)
│   ├── 📘 source-tree-annotated.md         # THIS FILE - Annotated directory tree
│   ├── 📊 project-scan-report.json         # Workflow state tracking (document-project progress)
│   └── plans/                              # Design documents and planning artifacts
│       ├── 2025-01-08-clip-caption-editor.md
│       ├── 2026-01-07-ai-clip-scoring-design.md
│       ├── 2026-01-07-ai-first-clip-detection-design.md
│       ├── 2026-01-07-auto-caption-design.md
│       ├── 2026-01-07-caption-duplicate-fix-design.md
│       ├── 2026-01-07-speaker-aware-centering-design.md
│       └── 2026-01-07-word-timestamps-integration-design.md
│
├── tests/                              # 📂 Test Suite
│   ├── test_caption_manager.py        # Caption manager unit tests
│   ├── test_caption_reframe.py        # Caption + reframe integration tests
│   ├── test_caption_standalone.py     # Standalone caption generation tests
│   ├── test_clip_extractor.py         # Clip extraction tests
│   ├── test_reframe.py                # Video reframing tests
│   └── README.md                      # Test documentation
│
├── logs/                               # 📂 Application Logs
│   ├── app_20260107.log
│   ├── app_20260108.log
│   └── app_20260110.log
│
├── temp/                               # 📂 RUNTIME DATA - Job processing artifacts (file-based storage)
│   └── {job_id}/                      # Per-job directory structure:
│       ├── transcript.json            # Whisper output with word timestamps
│       ├── speaker_data.json          # Pyannote speaker segments
│       ├── face_data.json             # YOLOv8 face detection results
│       ├── clips_ai.json              # AI-detected clips with LLM scores
│       ├── clips_raw.json             # Raw extracted clips (16:9)
│       ├── final_clips.json           # Final metadata with all formats
│       ├── clip_{n}.mp4               # Raw clip segments
│       ├── clip_{n}_caption.ass       # ASS subtitle files
│       ├── clip_{n}_9-16.mp4          # Vertical format (TikTok/Reels)
│       ├── clip_{n}_4-5.mp4           # Portrait format (Instagram)
│       └── clip_{n}_1-1.mp4           # Square format (Instagram Posts)
│
├── downloads/                          # 📂 Downloaded Videos (YouTube via yt-dlp)
│   └── {job_id}.mp4
│
├── clips/                              # 📂 Output Clips (unused, may be legacy)
│
├── _bmad/                              # 📂 BMad Method Framework (workflow automation)
│   ├── bmm/                            # BMM (BMad Method) core workflows
│   │   ├── agents/                    # Agent definitions (analyst, architect, dev, pm, etc.)
│   │   ├── workflows/                 # Workflow definitions
│   │   │   ├── document-project/      # Current active workflow
│   │   │   ├── 1-analysis/            # Analysis phase workflows
│   │   │   ├── 2-plan-workflows/      # Planning phase workflows
│   │   │   ├── 3-solutioning/         # Solutioning phase workflows
│   │   │   ├── 4-implementation/      # Implementation phase workflows
│   │   │   ├── testarch/              # Test architecture workflows
│   │   │   └── workflow-status/       # Workflow state management
│   │   ├── data/                      # Documentation standards and templates
│   │   ├── teams/                     # Team configurations
│   │   └── testarch/                  # Test architecture knowledge base
│   └── core/                           # BMad core resources
│       ├── agents/                    # Core agent definitions
│       ├── workflows/                 # Core workflows (brainstorming, party-mode)
│       └── resources/                 # Shared resources (Excalidraw templates)
│
└── _bmad-output/                       # 📂 BMad Workflow Outputs
    ├── planning-artifacts/            # Planning phase outputs
    │   └── bmm-workflow-status.yaml   # BMM workflow state tracker
    └── implementation-artifacts/      # Implementation phase outputs (empty for now)
```

---

## Critical Directory Annotations

### 🚀 Entry Points

1. **`main.py`** (Lines: ~882)
   - Flask application initialization
   - 14 REST API endpoints definition
   - 5-phase pipeline orchestration:
     - Phase 1: Parallel Data Gathering (Whisper + YOLOv8 + Pyannote)
     - Phase 2: AI Clip Detection (LLM-based)
     - Phase 3: Clip Extraction (FFmpeg)
     - Phase 4: Video Reframing (OpenCV + FFmpeg)
     - Phase 5: Metadata Assembly
   - ThreadPoolExecutor for concurrent AI model execution
   - In-memory job status tracking
   - Error handling and graceful degradation

2. **`config.py`** (Lines: ~110)
   - **CRITICAL**: All AI/ML model configuration
   - Feature flags (CAPTION_ENABLED, SPEAKER_DETECTION_ENABLED, AI_CLIP_DETECTION_ENABLED)
   - Model paths and versions (Whisper, YOLO, Pyannote, LLM)
   - Processing parameters (MIN_CLIP_DURATION, MAX_CLIP_DURATION, AI_CLIP_TARGET_RATIO)
   - FFmpeg codec settings (CRITICAL: `-c:a copy` to prevent audio desync)

### 📂 Services Directory - AI/ML Integration Layer

This is the **CORE** of the application where all AI/ML models are integrated:

#### **GPU-Accelerated Services** (PyTorch-based):

1. **`transcribe.py`** (Whisper Integration)
   - Model: OpenAI Whisper (medium model)
   - GPU: CUDA accelerated
   - Output: Transcript with word-level timestamps
   - Performance: +15-20% processing time when word_timestamps enabled
   - Lazy loading pattern

2. **`face_detector.py`** (YOLOv8 Integration)
   - Model: YOLOv8n-Face (ultralytics <8.2.0 required)
   - GPU: CUDA accelerated
   - Sampling: 10 frames across video (99% reduction)
   - Outlier filtering: MAD (Median Absolute Deviation)
   - Output: Average face center position (X, Y)
   - Fallback: Video center if no faces detected

3. **`speaker_detector.py`** (Pyannote Integration)
   - Model: pyannote/speaker-diarization-3.0
   - GPU: CUDA accelerated
   - Authentication: HUGGINGFACE_TOKEN required
   - Audio preprocessing: 16kHz mono WAV
   - Speaker mapping: Speaker 1 = HOST, Speaker 2 = GUEST
   - Graceful fallback on failure

#### **API-Based Services**:

4. **`ai_clip_detector.py`** (LLM Integration) - **LONGEST FILE (~1000 lines)**
   - Model: gemini-3-flash-preview (VibeDev API)
   - Two-stage approach for long videos (>30 min):
     - Stage 1: Chunk transcript + generate summary
     - Stage 2: Targeted clip detection using summary context
   - Single-stage for short videos (<30 min)
   - Token optimization: Excludes 'words' array (~70% savings)
   - Speaker-aware Q&A detection ([HOST] question + [GUEST] answer)
   - Scoring: 1-10 scale (9-10=viral, 7-8=high potential)
   - Engagement keyword hints from `config/engagement_keywords.json`

#### **Video Processing Services**:

5. **`clip_generator.py`** (FFmpeg Clip Extraction)
   - FFmpeg-based precise video segment extraction
   - CRITICAL: `-c:a copy` (no audio re-encoding to prevent desync)
   - Re-encodes video with libx264 (preset=fast, crf=23)
   - Input: Clip boundaries from AI detection
   - Output: Raw 16:9 clip segments

6. **`reframer.py`** (Multi-Format Video Reframing) - **COMPLEX**
   - OpenCV for frame-by-frame processing
   - FFmpeg for final muxing and caption burn-in
   - Three output formats: 9:16 (vertical), 4:5 (portrait), 1:1 (square)
   - Face centering mode: Uses YOLOv8 face positions
   - Speaker-aware mode: Dynamic crop tracking per speaker segment
   - Ease-in-out transitions between speakers
   - Caption burn-in: ASS subtitle overlay
   - CRITICAL: Audio copied (not re-encoded) to prevent desync

7. **`caption_generator.py`** (ASS Subtitle Generation)
   - Two styles:
     - **simple**: Plain white text
     - **capcut**: Word-by-word yellow highlight (`\c&H00FFFF&`)
   - Word grouping: 4 words per group for capcut style
   - Font scaling based on video resolution
   - Extracts word timestamps from Whisper transcript
   - Fallback estimation if word timestamps unavailable
   - Output: `.ass` files burned into video via FFmpeg

#### **Supporting Services**:

8. **`caption_manager.py`** - Caption editing and persistence
9. **`clip_scorer.py`** - Clip quality scoring logic
10. **`downloader.py`** - YouTube video downloading (yt-dlp)
11. **`ffmpeg_utils.py`** - Audio extraction, muxing utilities
12. **`speaker_face_matcher.py`** - Speaker-to-face position matching
13. **`pipeline_helpers.py`** - Pipeline orchestration helpers
14. **`validators.py`** - Input validation

### 📂 Configuration Files

- **`config/caption_styles.json`**: ASS style templates
- **`config/engagement_keywords.json`**: LLM keyword hints (7 categories: high_impact, emotional, questions, story, conclusion, controversy, value)

### 📂 Models Directory

- **`models/yolov8n-face.pt`**: Primary face detection model (~6MB)
- **`models/yolov12n-face.pt`**: Alternative face model
- **CRITICAL**: Must use ultralytics <8.2.0 for compatibility

### 📂 Temp Directory - Runtime Data Storage

**File-based JSON storage** (no database) with per-job directory structure:

```
temp/{job_id}/
├── transcript.json         # Whisper output (text + segments with word timestamps)
├── speaker_data.json       # Pyannote segments (start, end, speaker, duration)
├── face_data.json          # YOLOv8 positions (frame, x, y, width, height, confidence)
├── clips_ai.json           # AI-detected clips (llm_score, llm_reason, quality_score)
├── clips_raw.json          # Raw extracted clips (16:9 segments)
├── final_clips.json        # Final metadata with all formats and paths
├── clip_{n}.mp4            # Raw clip files
├── clip_{n}_caption.ass    # ASS subtitle files
├── clip_{n}_9-16.mp4       # Vertical format (TikTok, Reels, Shorts)
├── clip_{n}_4-5.mp4        # Portrait format (Instagram Stories)
└── clip_{n}_1-1.mp4        # Square format (Instagram Posts)
```

**Data lifecycle**: Created during processing → Read by API → Cleanup on job completion

### 📂 Static Assets

- **`static/css/`**: Web UI styling (main app, clip gallery, caption editor)
- **`static/js/app.js`**: Frontend JavaScript (API polling, clip preview, caption editing)

### 📂 Templates

- **`templates/index.html`**: Main web UI (video upload form, clip gallery, caption editor)

### 📂 Documentation

**BMM-Generated Docs** (Step 4 outputs):
- **`docs/ai-ml-service-architecture.md`**: Comprehensive AI/ML integration guide (1000+ lines)
- **`docs/api-contracts-main.md`**: REST API documentation (14 endpoints)
- **`docs/data-models-schemas.md`**: Data model schemas (7 core models)

**Design Plans** (`docs/plans/`): 7 feature design documents

### 📂 Tests

Unit and integration tests for:
- Caption generation and editing
- Clip extraction
- Video reframing
- Caption + reframe integration

---

## Integration Points

### 1. Flask → Services (main.py → services/)

```python
# main.py orchestrates all AI/ML services
transcribe_service = TranscribeService()
face_detector = FaceDetector()
speaker_detector = SpeakerDetector()
ai_clip_detector = AIClipDetector()
reframer = VideoReframer()
caption_generator = CaptionGenerator()
```

### 2. Services → AI/ML Models

- **transcribe.py** → Whisper (lazy loaded)
- **face_detector.py** → YOLOv8n-Face (lazy loaded)
- **speaker_detector.py** → Pyannote diarization (lazy loaded)
- **ai_clip_detector.py** → Gemini-3-Flash-Preview (REST API)

### 3. Services → FFmpeg

- **clip_generator.py** → FFmpeg CLI (segment extraction)
- **reframer.py** → FFmpeg CLI (caption burn-in, audio muxing)
- **ffmpeg_utils.py** → FFmpeg CLI (audio extraction)

### 4. Services → OpenCV

- **reframer.py** → cv2 (frame-by-frame crop and resize)
- **face_detector.py** → cv2 (video frame reading)

### 5. API → File Storage (main.py → temp/)

```python
# Write outputs
temp/{job_id}/transcript.json
temp/{job_id}/clips_ai.json
temp/{job_id}/final_clips.json

# Read inputs
config/engagement_keywords.json
config/caption_styles.json
```

### 6. Frontend → Backend API (app.js → main.py)

```javascript
// JavaScript polling
GET /api/status/{job_id}
GET /api/clips/{job_id}
POST /api/clips/{job_id}/{clip_id}/caption
POST /api/reframe/{job_id}
```

---

## Key File Locations by Function

### Entry Points
- **Flask Application**: `main.py` (line 1: imports, line 882: app.run())
- **Configuration**: `config.py` (all AI/ML settings)

### AI/ML Model Integration
- **Whisper**: `services/transcribe.py` (class TranscribeService)
- **YOLOv8**: `services/face_detector.py` (class FaceDetector)
- **Pyannote**: `services/speaker_detector.py` (class SpeakerDetector)
- **LLM Clip Detection**: `services/ai_clip_detector.py` (class AIClipDetector)

### Video Processing
- **Clip Extraction**: `services/clip_generator.py` (class ClipGeneratorService)
- **Video Reframing**: `services/reframer.py` (class VideoReframer)
- **Caption Generation**: `services/caption_generator.py` (class CaptionGenerator)

### API Endpoints
- **Upload**: `main.py:handle_upload()` → POST /api/upload
- **Download Video**: `main.py:download_video()` → POST /api/download-video
- **Status**: `main.py:get_status()` → GET /api/status/<job_id>
- **Clips**: `main.py:get_clips()` → GET /api/clips/<job_id>
- **Reframe**: `main.py:reframe_clips()` → POST /api/reframe/<job_id>

### Data Storage
- **Job Artifacts**: `temp/{job_id}/` (all JSON files and video clips)
- **Downloads**: `downloads/{job_id}.mp4` (YouTube downloads)
- **Logs**: `logs/app_{date}.log`

### Documentation
- **AI/ML Architecture**: `docs/ai-ml-service-architecture.md`
- **API Contracts**: `docs/api-contracts-main.md`
- **Data Models**: `docs/data-models-schemas.md`
- **Source Tree**: `docs/source-tree-annotated.md` (this file)

### Configuration
- **Model Settings**: `config.py`
- **Caption Styles**: `config/caption_styles.json`
- **Engagement Keywords**: `config/engagement_keywords.json`

---

## Critical Constraints

1. **ultralytics version MUST be <8.2.0** (YOLOv8n-face.pt compatibility)
   - Affects: `services/face_detector.py`
   - Breaking: v8.2+ breaks face detection model

2. **FFmpeg MUST copy audio stream** (not re-encode)
   - Affects: `services/reframer.py`, `services/clip_generator.py`
   - Command: `-c:a copy` in FFmpeg calls
   - Reason: Prevent audio-video desync

3. **Whisper word_timestamps adds 15-20% processing time**
   - Controlled by: `config.CAPTION_ENABLED`
   - Required for: CapCut-style captions
   - Trade-off: Performance vs caption quality

4. **Pyannote requires HUGGINGFACE_TOKEN**
   - Environment variable: `HUGGINGFACE_TOKEN`
   - Required for: Speaker diarization model download

5. **GPU memory requirements**
   - Whisper medium: ~2GB VRAM
   - YOLOv8n: ~500MB VRAM
   - Pyannote: ~2-3GB VRAM
   - Total: ~5-6GB VRAM (lazy loading helps)

---

## File Count Summary

- **Python Services**: 14 files in `services/`
- **AI/ML Models**: 3 model files in `models/`
- **Configuration**: 3 files (config.py + 2 JSON)
- **Documentation**: 4 BMM docs + 7 design plans
- **Templates**: 1 HTML file
- **Static Assets**: 3 CSS + 1 JS
- **Tests**: 5 test files
- **Entry Points**: 1 (main.py)

**Total Core Files**: ~40 application files (excluding _bmad framework)

---

## Processing Flow Summary

```
User Upload → Flask API
    ↓
Video File → temp/{job_id}/
    ↓
[Phase 1: Parallel Data Gathering - ThreadPoolExecutor]
    ↓
    ├── Whisper → transcript.json
    ├── YOLOv8 → face_data.json
    └── Pyannote → speaker_data.json
    ↓
[Phase 2: AI Clip Detection]
    ↓
    LLM (Gemini) → clips_ai.json
    ↓
[Phase 3: Clip Extraction]
    ↓
    FFmpeg → clip_{n}.mp4 (raw 16:9)
    ↓
[Phase 4: Caption Generation]
    ↓
    Caption Generator → clip_{n}_caption.ass
    ↓
[Phase 5: Video Reframing]
    ↓
    OpenCV + FFmpeg → clip_{n}_9-16.mp4
                   → clip_{n}_4-5.mp4
                   → clip_{n}_1-1.mp4
    ↓
final_clips.json → User Download
```

---

## Notes for Developers

1. **Start here**: Read `docs/ai-ml-service-architecture.md` for complete AI/ML integration overview
2. **API reference**: See `docs/api-contracts-main.md` for all 14 REST endpoints
3. **Data structures**: Check `docs/data-models-schemas.md` for JSON schemas
4. **Setup**: Follow `SETUP_GUIDE.md` for environment setup
5. **Quick start**: Use `QUICKSTART.md` for rapid onboarding
6. **Dependencies**: Check `requirements.txt` for exact versions (CRITICAL: ultralytics <8.2.0)
7. **Configuration**: Modify `config.py` for AI/ML model settings
8. **Logs**: Check `logs/app_{date}.log` for debugging

---

## BMM Workflow Context

This document was generated as **Step 5** of the `document-project` workflow (exhaustive scan level).

**Current workflow status** (`_bmad-output/planning-artifacts/bmm-workflow-status.yaml`):
- ✅ Phase 0: document-project (in progress - Step 5 of 12)
- ⏳ Phase 2: create-ux-design (required next)
- ⏳ Phase 3: create-architecture, create-epics-and-stories (required)
- ⏳ Phase 4: sprint-planning (required)

---

**Document Status**: Step 5 Complete
**Next Step**: Step 6 - Generate codebase understanding guide
**Project Type**: Brownfield (existing codebase + PRD)
**AI/ML Focus**: ✅ Completed per user guidance
