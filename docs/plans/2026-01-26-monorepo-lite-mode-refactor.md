# Monorepo Refactor: Core + Full + Lite Architecture

**Created:** 2026-01-26
**Status:** Planning
**Branch:** `feat/monorepo-refactor` (not created yet)

---

## Overview

Refactor Nara Clipper into a monorepo architecture with shared core and two distinct modes:
- **Full Mode:** Current functionality, GPU-required, local AI models
- **Lite Mode:** API-first, no GPU required, lightweight dependencies

### Goals

1. ~60% code sharing between modes
2. Lite mode works on any device (no GPU)
3. Separate requirements.txt for each mode
4. Independent entry points (`app_full.py`, `app_lite.py`)

### Key Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| AI Clip Detection in Lite | ✅ Include | LLM adds value, minimal overhead |
| Lip Sync in Lite | ✅ Keep full | Accuracy matters for crop quality |
| Caption Style | ✅ Word-level | Consistent UX between modes |

---

## Target Architecture

```
nara-clipper/
│
├── core/                         # SHARED MODULE (~60%)
│   ├── __init__.py
│   ├── ffmpeg_utils.py
│   ├── validators.py
│   ├── job_manager.py
│   ├── settings_manager.py
│   ├── caption_generator.py
│   ├── caption_manager.py
│   ├── clip_composer.py
│   ├── clip_extractor.py
│   ├── hook_cover_generator.py
│   ├── reframer.py              # Base class
│   ├── export_manager.py
│   ├── history_scanner.py
│   ├── downloader.py
│   └── utils.py
│
├── full/                         # FULL MODE ONLY
│   ├── __init__.py
│   ├── transcribe_local.py      # Whisper local
│   ├── speaker_detector.py      # Pyannote
│   ├── face_detector_yolo.py    # YOLO
│   ├── lip_sync_validator.py
│   ├── speaker_face_matcher.py
│   ├── clip_generator.py        # Smart algorithm
│   ├── ai_clip_detector.py      # LLM refinement
│   └── pipeline.py              # Full orchestration
│
├── lite/                         # LITE MODE ONLY
│   ├── __init__.py
│   ├── transcribe_api.py        # OpenAI Whisper API
│   ├── face_detector_simple.py  # MediaPipe/Haar
│   ├── vad_tracker.py           # Whisper segments as VAD
│   ├── active_speaker.py        # Lip sync without diarization
│   ├── clip_generator.py        # Simplified algorithm
│   ├── ai_clip_detector.py      # LLM refinement (shared logic)
│   └── pipeline.py              # Lite orchestration
│
├── app_full.py                   # Entry point: Full Mode
├── app_lite.py                   # Entry point: Lite Mode
├── config.py                     # Shared config
├── main.py                       # Legacy redirect
│
├── requirements/
│   ├── base.txt                  # Shared dependencies
│   ├── full.txt                  # GPU/heavy dependencies
│   └── lite.txt                  # API/lightweight dependencies
│
└── services/                     # DEPRECATED after migration
```

---

## Component Classification

### Core Module (14 files) - Shared

| File | Source | Description |
|------|--------|-------------|
| `ffmpeg_utils.py` | services/ | FFmpeg command wrapper |
| `validators.py` | services/ | URL/file validation |
| `job_manager.py` | services/ | Job directory handling |
| `settings_manager.py` | services/ | User preferences |
| `caption_generator.py` | services/ | ASS subtitle creation |
| `caption_manager.py` | services/ | Caption timing logic |
| `clip_composer.py` | services/ | Final video assembly |
| `clip_extractor.py` | services/ | Segment extraction |
| `hook_cover_generator.py` | services/ | Hook overlay creation |
| `reframer.py` | services/ | Base reframe logic |
| `export_manager.py` | services/ | Output management |
| `history_scanner.py` | services/ | History browser |
| `downloader.py` | services/ | Video download |
| `utils.py` | root | General utilities |

### Full Module (8 files) - GPU Required

| File | Source | Description |
|------|--------|-------------|
| `transcribe_local.py` | services/transcribe.py | Local Whisper (GPU) |
| `speaker_detector.py` | services/ | Pyannote diarization (GPU) |
| `face_detector_yolo.py` | services/face_detector.py | YOLO face detection |
| `lip_sync_validator.py` | services/ | Lip sync with diarization |
| `speaker_face_matcher.py` | services/ | Speaker-to-face mapping |
| `clip_generator.py` | services/ | Smart clip algorithm |
| `ai_clip_detector.py` | services/ | LLM clip refinement |
| `pipeline.py` | NEW | Full mode orchestrator |

### Lite Module (7 files) - No GPU

| File | Status | Description |
|------|--------|-------------|
| `transcribe_api.py` | NEW | OpenAI Whisper API client |
| `face_detector_simple.py` | NEW | MediaPipe or Haar cascade |
| `vad_tracker.py` | NEW | Whisper segments as VAD |
| `active_speaker.py` | NEW | Lip sync without speaker ID |
| `clip_generator.py` | NEW | Simplified clip algorithm |
| `ai_clip_detector.py` | COPY | LLM refinement (same as full) |
| `pipeline.py` | NEW | Lite mode orchestrator |

---

## Requirements Split

### base.txt (Shared)

```txt
# Core
gradio>=4.0.0
python-dotenv>=1.0.0

# Video processing
ffmpeg-python>=0.2.0
Pillow>=10.0.0
numpy>=1.24.0

# Download
yt-dlp>=2024.0.0
requests>=2.31.0
```

### full.txt

```txt
-r base.txt

# PyTorch
torch>=2.0.0
torchaudio>=2.0.0

# AI Models
openai-whisper>=20231117
pyannote.audio>=3.1.0
ultralytics>=8.0.0

# Computer Vision
opencv-python>=4.8.0

# LLM
google-generativeai>=0.3.0
openai>=1.0.0
```

### lite.txt

```txt
-r base.txt

# API clients
openai>=1.0.0
google-generativeai>=0.3.0

# Lightweight face detection
mediapipe>=0.10.0
opencv-python-headless>=4.8.0
```

### Size Comparison

| Mode | Install Size | GPU Required |
|------|--------------|--------------|
| Full | ~3 GB | Yes (4-8GB VRAM) |
| Lite | ~200 MB | No |

---

## Pipeline Comparison

### Full Mode Pipeline

```
1. DOWNLOAD
   └─→ yt-dlp → source.mp4

2. PARALLEL ANALYSIS
   ├─→ Whisper Local → transcript + word timestamps
   ├─→ Pyannote → speaker segments (who spoke when)
   └─→ YOLO → face positions

3. SPEAKER-FACE MAPPING
   └─→ Diarization + Face + Lip Sync → Speaker = Position

4. CLIP DETECTION
   └─→ Smart algorithm + LLM refinement

5. REFRAME
   └─→ Speaker-aware cropping (follow speaker ID)

6. COMPOSE
   └─→ Hook cover + Captions + Final render
```

### Lite Mode Pipeline

```
1. DOWNLOAD
   └─→ yt-dlp → source.mp4

2. PARALLEL ANALYSIS
   ├─→ Whisper API → transcript + segments (= VAD)
   └─→ MediaPipe → face positions

3. ACTIVE SPEAKER DETECTION
   └─→ For each Whisper segment:
       └─→ Lip sync on detected faces
       └─→ Highest correlation = active face

4. CLIP DETECTION
   └─→ Segment-based algorithm + LLM refinement

5. REFRAME
   └─→ Follow active face (no speaker ID)

6. COMPOSE
   └─→ Hook cover + Captions + Final render
```

---

## Migration Phases

### Phase 1: Create Core Module

**Goal:** Extract shared code without breaking existing functionality

**Tasks:**
- [ ] Create `core/` folder with `__init__.py`
- [ ] Copy 14 shared files from `services/`
- [ ] Create compatibility layer (re-export from services/)
- [ ] Update imports in main.py
- [ ] Test: existing full mode still works

**Files to move:**
```
services/ffmpeg_utils.py      → core/ffmpeg_utils.py
services/validators.py        → core/validators.py
services/job_manager.py       → core/job_manager.py
services/settings_manager.py  → core/settings_manager.py
services/caption_generator.py → core/caption_generator.py
services/caption_manager.py   → core/caption_manager.py
services/clip_composer.py     → core/clip_composer.py
services/clip_extractor.py    → core/clip_extractor.py
services/hook_cover_generator.py → core/hook_cover_generator.py
services/reframer.py          → core/reframer.py
services/export_manager.py    → core/export_manager.py
services/history_scanner.py   → core/history_scanner.py
services/downloader.py        → core/downloader.py
utils.py                      → core/utils.py
```

### Phase 2: Create Full Module

**Goal:** Move GPU-dependent code to full/

**Tasks:**
- [ ] Create `full/` folder with `__init__.py`
- [ ] Move GPU-dependent files
- [ ] Create `full/pipeline.py` orchestrator
- [ ] Create `app_full.py` entry point
- [ ] Update imports
- [ ] Test: full mode works via app_full.py

**Files to move:**
```
services/transcribe.py        → full/transcribe_local.py
services/speaker_detector.py  → full/speaker_detector.py
services/face_detector.py     → full/face_detector_yolo.py
services/lip_sync_validator.py → full/lip_sync_validator.py
services/speaker_face_matcher.py → full/speaker_face_matcher.py
services/clip_generator.py    → full/clip_generator.py
services/ai_clip_detector.py  → full/ai_clip_detector.py
```

### Phase 3: Create Lite Module

**Goal:** Implement new lite-specific services

**Tasks:**
- [ ] Create `lite/` folder with `__init__.py`
- [ ] Implement `transcribe_api.py` (OpenAI Whisper API)
- [ ] Implement `face_detector_simple.py` (MediaPipe)
- [ ] Implement `vad_tracker.py` (Whisper segments)
- [ ] Implement `active_speaker.py` (lip sync only)
- [ ] Implement `clip_generator.py` (simplified)
- [ ] Copy/adapt `ai_clip_detector.py`
- [ ] Create `lite/pipeline.py` orchestrator
- [ ] Create `app_lite.py` entry point
- [ ] Test: lite mode works end-to-end

### Phase 4: Cleanup

**Goal:** Remove deprecated code, finalize structure

**Tasks:**
- [ ] Remove `services/` folder (after confirming all works)
- [ ] Update `main.py` to redirect to appropriate mode
- [ ] Create `requirements/` folder with split files
- [ ] Update README with mode documentation
- [ ] Create install scripts for each mode
- [ ] Performance comparison: Full vs Lite

---

## New File Specifications

### lite/transcribe_api.py

```python
"""
OpenAI Whisper API client for Lite mode.
No local GPU required.
"""

import openai
from pathlib import Path

class TranscribeAPIService:
    def __init__(self, api_key: str):
        self.client = openai.OpenAI(api_key=api_key)

    def transcribe(self, audio_path: Path, language: str = "id") -> dict:
        """
        Transcribe audio using OpenAI Whisper API.

        Returns:
            {
                "text": str,
                "segments": [{"start": float, "end": float, "text": str}],
                "words": [{"word": str, "start": float, "end": float}]
            }
        """
        # Handle 25MB limit by chunking
        # Return word-level timestamps for captions
        pass
```

### lite/face_detector_simple.py

```python
"""
Lightweight face detection using MediaPipe or Haar cascade.
No GPU required.
"""

import mediapipe as mp
import cv2

class SimpleFaceDetector:
    def __init__(self, method: str = "mediapipe"):
        self.method = method
        if method == "mediapipe":
            self.detector = mp.solutions.face_detection.FaceDetection()
        else:
            self.detector = cv2.CascadeClassifier(
                cv2.data.haarcascades + 'haarcascade_frontalface_default.xml'
            )

    def detect_faces(self, video_path: Path, sample_rate: int = 30) -> list:
        """
        Detect faces in video at sample_rate fps.

        Returns:
            [{"frame": int, "faces": [{"x", "y", "w", "h"}]}]
        """
        pass
```

### lite/active_speaker.py

```python
"""
Active speaker detection using lip sync only.
No diarization required.
"""

from core.lip_sync_validator import LipSyncValidator

class ActiveSpeakerDetector:
    def __init__(self):
        self.lip_sync = LipSyncValidator()

    def detect_active(self,
                      segment: dict,
                      face_positions: list,
                      video_path: Path) -> dict:
        """
        For a Whisper segment, determine which face is speaking.

        Args:
            segment: {"start": float, "end": float, "text": str}
            face_positions: faces detected in this timerange
            video_path: source video

        Returns:
            {"active_face": int, "confidence": float}
        """
        # Run lip sync on each face
        # Return face with highest correlation
        pass
```

### lite/pipeline.py

```python
"""
Lite mode orchestrator.
API-first, no GPU required.
"""

from core import (
    downloader, job_manager, clip_composer,
    caption_generator, hook_cover_generator
)
from lite import (
    transcribe_api, face_detector_simple,
    vad_tracker, active_speaker, clip_generator
)

class LitePipeline:
    def __init__(self, config: dict):
        self.config = config
        self.transcriber = transcribe_api.TranscribeAPIService(
            api_key=config["openai_api_key"]
        )
        self.face_detector = face_detector_simple.SimpleFaceDetector()
        self.active_detector = active_speaker.ActiveSpeakerDetector()

    def process(self, video_url: str) -> dict:
        """
        Process video through lite pipeline.

        Returns:
            {"clips": [...], "job_dir": Path}
        """
        # 1. Download
        # 2. Transcribe (API)
        # 3. Face detection (MediaPipe)
        # 4. Active speaker detection
        # 5. Clip detection
        # 6. Reframe + Compose
        pass
```

---

## Testing Plan

### Unit Tests

| Module | Test |
|--------|------|
| `lite/transcribe_api.py` | Mock API, verify chunking logic |
| `lite/face_detector_simple.py` | Test on sample video |
| `lite/active_speaker.py` | Test lip sync correlation |
| `lite/pipeline.py` | Integration test |

### E2E Tests

| Test | Description |
|------|-------------|
| Lite mode basic | Process 5-min video, verify output |
| API error handling | Test with invalid API key |
| Large file | Test 25MB chunking for Whisper API |
| No faces | Test fallback when no faces detected |

### Performance Benchmarks

| Metric | Full Mode | Lite Mode (Target) |
|--------|-----------|-------------------|
| 1 hour video | ~15-20 min | ~8-10 min |
| Install size | ~3 GB | ~200 MB |
| RAM usage | 8-16 GB | 4-8 GB |
| GPU required | Yes | No |

---

## Rollout Plan

1. **Alpha:** Internal testing on 10 videos
2. **Beta:** Share with 3-5 users for feedback
3. **Release:** Update main README, create release notes

---

## References

- Brainstorming session: `_bmad-output/analysis/brainstorming-session-2026-01-26.md`
- Comparison with yt-short-clipper: See brainstorming notes
- OpenAI Whisper API: https://platform.openai.com/docs/guides/speech-to-text
- MediaPipe Face Detection: https://developers.google.com/mediapipe/solutions/vision/face_detector
