# Data Models & Schemas

**Document Version**: 1.0
**Service**: Nara Clipper Data Layer
**Technology**: JSON-based data models for AI/ML pipeline

---

## Table of Contents

- [Overview](#overview)
- [File System Data Storage](#file-system-data-storage)
- [Core Data Models](#core-data-models)
  - [Job Metadata (In-Memory)](#job-metadata-in-memory)
  - [Transcript Model](#transcript-model)
  - [Speaker Diarization Model](#speaker-diarization-model)
  - [Face Detection Model](#face-detection-model)
  - [Clip Models](#clip-models)
  - [Caption Models](#caption-models)
  - [Configuration Models](#configuration-models)
- [Data Flow & Transformations](#data-flow--transformations)
- [Schema Validation](#schema-validation)

---

## Overview

Nara Clipper uses a **file-based data storage system** with JSON serialization for all AI/ML pipeline outputs. No database is used - all data persists to the filesystem under `temp/{job_id}/` directories.

**Key Design Principles**:
1. **Job Isolation**: Each processing job has its own directory (`temp/{job_id}/`)
2. **Immutable Stages**: Each pipeline stage outputs a separate JSON file
3. **Progressive Enhancement**: Data models evolve through pipeline stages (e.g., `clips_raw.json` → `clips_ai.json` → `final_clips.json`)
4. **Human-Readable**: All data stored as formatted JSON for debugging and manual inspection

---

## File System Data Storage

### Directory Structure

```
project_root/
├── downloads/                  # Video uploads/downloads
│   └── {job_id}_{filename}.mp4
│
├── temp/{job_id}/              # Job working directory (all data models stored here)
│   ├── video.mp4                       # Copied video for processing
│   ├── transcript.json                 # Whisper transcription output
│   ├── face_positions.json             # YOLOv8 face detection output
│   ├── speaker_data.json               # Pyannote diarization output
│   ├── clips_raw.json                  # Rule-based clip detection (if AI disabled)
│   ├── clips_ai.json                   # AI-detected clips with LLM scoring
│   ├── clips.json                      # Unified clip list (API response source)
│   ├── final_clips.json                # Complete clips with speaker metadata
│   │
│   ├── clip_{id:03d}_16x9.mp4          # Extracted clips (16:9 format)
│   ├── clip_{id:03d}_9x16.mp4          # Reframed clips (9:16 format)
│   ├── clip_{id:03d}_4x5.mp4           # Reframed clips (4:5 format)
│   ├── clip_{id:03d}_1x1.mp4           # Reframed clips (1:1 format)
│   ├── clip_{id:03d}_caption.ass       # ASS subtitle files
│   │
│   ├── clips/                          # Extracted clip videos
│   │   └── clip_{id:02d}.mp4
│   │
│   ├── edits/                          # User-edited captions
│   │   └── clip_{id:02d}_caption.json
│   │
│   └── final/                          # Batch reframe outputs
│       └── clip_{id:02d}_{res}_{mode}_{caption}.mp4
│
└── config/                     # Static configuration data
    ├── engagement_keywords.json  # LLM scoring keywords
    └── caption_styles.json       # Caption style definitions
```

### File Lifecycle

| Stage | Input Files | Output Files | Description |
|-------|------------|--------------|-------------|
| **Upload** | User upload | `downloads/{job_id}_*.mp4` | Video saved to downloads |
| **Phase 1: Analysis** | `downloads/*.mp4` | `transcript.json`, `face_positions.json`, `speaker_data.json` | Parallel AI/ML analysis |
| **Phase 2: Clip Detection** | `transcript.json`, `speaker_data.json` | `clips_ai.json` or `clips_raw.json` | AI or rule-based clip boundaries |
| **Phase 2.5: Caption Generation** | `transcript.json`, `clips_ai.json` | `edits/clip_{id}_caption.json` (original) | Word-level caption extraction |
| **Phase 3: Extraction** | Source video, `clips.json` | `clip_{id:03d}_16x9.mp4`, `clip_{id:03d}_caption.ass` | FFmpeg video cutting |
| **Phase 4: Reframing** | `clip_*_16x9.mp4`, face/speaker data | `clip_{id:03d}_{format}.mp4` | Multi-format reframing |
| **Phase 5: Finalization** | All clips, `speaker_data.json` | `final_clips.json` | Metadata assembly |

---

## Core Data Models

### Job Metadata (In-Memory)

**Storage**: Python dictionary `jobs: Dict[str, Dict]` (not persisted to disk)
**Lifecycle**: Exists only during Flask server runtime

```python
{
  "status": str,           # Job state (uploaded, processing, analyzing, complete, error)
  "progress": int,         # Completion percentage (0-100)
  "message": str,          # Human-readable status message
  "video_path": str,       # Absolute path to video file (optional)
  "url": str               # Original URL for download jobs (optional)
}
```

**Example**:
```json
{
  "status": "analyzing",
  "progress": 50,
  "message": "Detecting viral moments with AI...",
  "video_path": "D:\\downloads\\550e8400_podcast.mp4"
}
```

**State Machine**: See [API Contracts - Job Status State Machine](api-contracts-main.md#job-status-state-machine)

---

### Transcript Model

**File**: `temp/{job_id}/transcript.json`
**Source**: Whisper API (`services/transcribe.py`)
**Schema**: Whisper JSON output format

```typescript
{
  "text": string,             // Full transcript text
  "language": string,         // Detected/forced language code (e.g., "id" for Indonesian)
  "segments": Segment[]       // Array of segment objects
}

interface Segment {
  "id": number,               // Sequential segment ID (starts at 0)
  "start": number,            // Start timestamp (seconds)
  "end": number,              // End timestamp (seconds)
  "text": string,             // Segment text content
  "words": Word[]             // Word-level timestamps (only if CAPTION_ENABLED = true)
}

interface Word {
  "word": string,             // Word text (includes leading space: " hello")
  "start": number,            // Word start time (seconds)
  "end": number,              // Word end time (seconds)
  "probability": number       // Whisper confidence score (0.0-1.0)
}
```

**Example**:
```json
{
  "text": "Hari ini kita ngobrol bersama Safiera, apa kabar?",
  "language": "id",
  "segments": [
    {
      "id": 0,
      "start": 0.0,
      "end": 4.08,
      "text": "Hari ini kita ngobrol bersama Safiera, apa kabar?",
      "words": [
        {"word": " Hari", "start": 0.0, "end": 0.42, "probability": 0.161},
        {"word": " ini", "start": 0.42, "end": 0.52, "probability": 0.963},
        {"word": " kita", "start": 0.52, "end": 0.72, "probability": 0.995}
      ]
    }
  ]
}
```

**Key Notes**:
- `words` array is **only present** when `config.CAPTION_ENABLED = True`
- Adds ~15-20% processing time to transcription
- Word text includes leading space (Whisper tokenization artifact)
- Used by `CaptionGenerator` for word-by-word highlighting

---

### Speaker Diarization Model

**File**: `temp/{job_id}/speaker_data.json`
**Source**: Pyannote speaker diarization (`services/speaker_detector.py`)
**Schema**: Custom format with speaker mapping

```typescript
{
  "speakers": string[],       // List of detected speaker IDs (e.g., ["Speaker 1", "Speaker 2"])
  "segments": SpeakerSegment[], // Speaker timeline
  "total_speakers": number    // Total unique speakers detected
}

interface SpeakerSegment {
  "start": number,            // Segment start time (seconds)
  "end": number,              // Segment end time (seconds)
  "speaker": string,          // Speaker label ("Speaker 1" = HOST, "Speaker 2" = GUEST)
  "duration": number          // Segment duration (seconds)
}
```

**Example**:
```json
{
  "speakers": ["Speaker 1", "Speaker 2"],
  "segments": [
    {
      "start": 0.132,
      "end": 3.963,
      "speaker": "Speaker 1",
      "duration": 3.831
    },
    {
      "start": 3.625,
      "end": 3.946,
      "speaker": "Speaker 2",
      "duration": 0.321
    }
  ],
  "total_speakers": 2
}
```

**Speaker Mapping Convention**:
- `Speaker 1` → HOST (interviewer, podcast host)
- `Speaker 2` → GUEST (interviewee, guest speaker)
- Mapping is **arbitrary** but consistent within a job
- Used by `AIClipDetector` to preserve Q&A context

**Usage**:
1. **Speaker-Aware Reframing**: Dynamic crop tracking between speakers (requires `SPEAKER_AWARE_CENTERING = True`)
2. **LLM Clip Detection**: Formats transcript with `[HOST]`/`[GUEST]` labels for context
3. **Metadata Enrichment**: Calculates dominant speaker and distribution per clip

---

### Face Detection Model

**File**: `temp/{job_id}/face_positions.json`
**Source**: YOLOv8n-Face detection (`services/face_detector.py`)
**Schema**: Custom format with outlier filtering

```typescript
{
  "positions": FacePosition[],   // Face detections from sampled frames
  "average_center_x": number,    // Average X coordinate after outlier removal (0.0-1.0)
  "average_center_y": number     // Average Y coordinate after outlier removal (0.0-1.0)
}

interface FacePosition {
  "frame": number,               // Frame number (sampled frames, not all frames)
  "x": number,                   // Bounding box top-left X (pixels)
  "y": number,                   // Bounding box top-left Y (pixels)
  "width": number,               // Bounding box width (pixels)
  "height": number,              // Bounding box height (pixels)
  "center_x": number,            // Face center X (pixels)
  "center_y": number,            // Face center Y (pixels)
  "confidence": number           // YOLO detection confidence (0.0-1.0)
}
```

**Example**:
```json
{
  "positions": [
    {
      "frame": 100,
      "x": 450.2,
      "y": 320.8,
      "width": 180.5,
      "height": 240.3,
      "center_x": 540.45,
      "center_y": 440.95,
      "confidence": 0.87
    }
  ],
  "average_center_x": 0.52,
  "average_center_y": 0.41
}
```

**Processing Details**:
- **Sampling Strategy**: 10 frames sampled uniformly across video (99% reduction)
- **Outlier Filtering**: MAD (Median Absolute Deviation) with 2.5× threshold
- **Fallback**: If no faces detected, returns video center (0.5, 0.5)
- **Coordinates**: `average_center_*` normalized to 0.0-1.0 range (percentage of frame width/height)

**Usage**:
- **Crop Center Point**: Used by `VideoReframer` for intelligent reframing (centers crop on face)
- **Speaker-Face Matching**: Combined with speaker data for dynamic speaker tracking

---

### Clip Models

#### Base Clip Schema (clips_raw.json / clips_ai.json)

**Files**:
- `clips_raw.json` - Rule-based detection (if `AI_CLIP_DETECTION_ENABLED = False`)
- `clips_ai.json` - LLM-based detection (if `AI_CLIP_DETECTION_ENABLED = True`)

```typescript
interface BaseClip {
  "clip_id": number,            // Sequential clip ID (starts at 1)
  "start": number,              // Start timestamp (seconds)
  "end": number,                // End timestamp (seconds)
  "duration": number,           // Clip duration (seconds, typically 30-90s)
  "quality_score": number,      // Combined quality score (0.0-1.0)
  "text": string,               // Transcript excerpt or hook
  "reason": string              // Why this clip was selected
}
```

#### AI Clip Schema (clips_ai.json only)

**File**: `temp/{job_id}/clips_ai.json`
**Source**: LLM clip detection (`services/ai_clip_detector.py`)
**Extends**: BaseClip

```typescript
interface AIClip extends BaseClip {
  "llm_score": number,          // LLM-assigned viral potential (1-10 scale)
  "llm_reason": string,         // LLM's detailed explanation for score
  "hook": string                // Short hook/title for clip (optional)
}
```

**Example**:
```json
[
  {
    "clip_id": 5,
    "start": 1158.0,
    "end": 1223.0,
    "duration": 65.0,
    "quality_score": 1.0,
    "text": "Gara-gara gue, satu restoran Jepang di Australia hapus kebijakan nambah nasi gratis!",
    "reason": "Storytelling komedi khas Raditya Dika yang sangat potensial viral karena lucu dan memiliki punchline yang kuat.",
    "llm_score": 10,
    "llm_reason": "Storytelling komedi khas Raditya Dika yang sangat potensial viral karena lucu dan memiliki punchline yang kuat."
  }
]
```

**Scoring Criteria** (LLM Evaluation):
- **9-10**: Viral potential - strong hook, complete context, unique insight
- **7-8**: High potential - engaging content, clear value proposition
- **5-6**: Decent - acceptable but lacks viral elements
- **1-4**: Skip - incomplete context, weak hook, or boring content

**Filtering**:
- Only clips with `llm_score >= AI_CLIP_MIN_SCORE` (default: 7) are retained
- Target clip count: `AI_CLIP_TARGET_RATIO` clips per N minutes (default: 4)

#### Unified Clip Schema (clips.json)

**File**: `temp/{job_id}/clips.json`
**Source**: Merged from either `clips_ai.json` or `clips_raw.json`
**Usage**: **Primary source for API responses** (`GET /api/clips/<job_id>`)

```typescript
interface UnifiedClip extends AIClip {
  "file_16x9": string,          // Path to original 16:9 clip
  "files": {                    // Paths to all reframed formats
    "16:9": string,
    "9:16": string,
    "4:5": string,
    "1:1": string
  },
  "caption_file": string | null // Path to ASS subtitle file (null if CAPTION_ENABLED = false)
}
```

#### Final Clip Schema (final_clips.json)

**File**: `temp/{job_id}/final_clips.json`
**Source**: Metadata assembly after Phase 5 (`main.py::build_final_clip_metadata()`)
**Extends**: UnifiedClip

```typescript
interface FinalClip extends UnifiedClip {
  "speakers": string[],          // Unique speakers in this clip (e.g., ["HOST", "GUEST"])
  "dominant_speaker": string,    // Speaker with most talk time in clip
  "speaker_distribution": {      // Talk time per speaker (seconds)
    "HOST": number,
    "GUEST": number
  },
  "edited": boolean              // Whether user has edited captions (added by API at runtime)
}
```

**Example**:
```json
[
  {
    "clip_id": 1,
    "start": 125.5,
    "end": 185.2,
    "duration": 59.7,
    "text": "[HOST] Jadi pertanyaan saya, gimana cara lo menangani kritik? [GUEST] Ya jadi gini...",
    "quality_score": 9.2,
    "llm_score": 9,
    "llm_reason": "Powerful hook (menangani kritik) + complete Q&A context + viral potential",
    "hook": "Cara menangani kritik dari orang lain",
    "speakers": ["HOST", "GUEST"],
    "dominant_speaker": "GUEST",
    "speaker_distribution": {
      "HOST": 15.2,
      "GUEST": 44.5
    },
    "file_16x9": "D:\\temp\\550e8400\\clip_001_16x9.mp4",
    "files": {
      "16:9": "D:\\temp\\550e8400\\clip_001_16x9.mp4",
      "9:16": "D:\\temp\\550e8400\\clip_001_9x16.mp4",
      "4:5": "D:\\temp\\550e8400\\clip_001_4x5.mp4",
      "1:1": "D:\\temp\\550e8400\\clip_001_1x1.mp4"
    },
    "caption_file": "D:\\temp\\550e8400\\clip_001_caption.ass",
    "edited": false
  }
]
```

**Metadata Calculations**:
- `speakers`: Extracted from speaker segments overlapping clip timeframe
- `dominant_speaker`: Calculated by summing segment durations per speaker
- `speaker_distribution`: Total seconds each speaker talks during clip
- `edited`: Runtime flag (added by API), checks if `edits/clip_{id}_caption.json` exists

---

### Caption Models

#### Original Caption Schema (edits/clip_{id:02d}_caption.json - original)

**File**: `temp/{job_id}/edits/clip_{id:02d}_caption.json` (original, non-edited)
**Source**: Word-level timestamp extraction from Whisper transcript
**Created**: Phase 2.5 (caption generation for all clips)

```typescript
{
  "segments": CaptionSegment[]  // Word-grouped caption segments
}

interface CaptionSegment {
  "start": number,              // Start time relative to clip (0.0 = clip start)
  "end": number,                // End time relative to clip
  "text": string                // Segment text (multiple words)
}
```

**Example**:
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

**Timing Notes**:
- All times are **relative to clip start** (not absolute video time)
- `start: 0.0` = beginning of clip
- Used by frontend editor for caption editing UI

#### Edited Caption Schema (edits/clip_{id:02d}_caption.json - edited)

**File**: `temp/{job_id}/edits/clip_{id:02d}_caption.json` (user-edited version)
**Source**: User edits via `POST /api/clips/<job_id>/<clip_id>/caption`
**Schema**: Same as original caption schema

**Preference Logic**:
- Frontend editor loads edited caption if exists
- Falls back to original caption if no edits
- Batch reframe uses edited captions with `prefer_edited=True`

#### ASS Subtitle Files (clip_{id:03d}_caption.ass)

**File**: `temp/{job_id}/clip_{id:03d}_caption.ass`
**Format**: ASS (Advanced SubStation Alpha)
**Source**: Caption generator (`services/caption_generator.py`)
**Usage**: Burned into video during reframing via FFmpeg `ass` filter

**ASS Structure**:
```
[Script Info]
Title: Video Captions
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, ...
Style: Default,Arial Black,60,&H00FFFFFF,&H00000000,...

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:02.50,Default,,0,0,0,,{\c&H00FFFFFF&}Jadi {\c&H0000FFFF&}pertanyaan ...
```

**Style Variants** (from `config/caption_styles.json`):
1. **Simple Style**: Plain white text, no highlighting
2. **CapCut Style**: Word-by-word yellow highlighting with inline color codes

---

### Configuration Models

#### Engagement Keywords (config/engagement_keywords.json)

**Purpose**: Keyword hints for LLM clip detection (legacy scoring system)
**Usage**: Provides context to LLM about viral content patterns

```typescript
{
  "_description": string,       // File description
  "_usage": string,             // Usage instructions
  [category: string]: KeywordCategory
}

interface KeywordCategory {
  "weight": number,             // Scoring weight (1-3)
  "description": string,        // Category purpose
  "keywords": string[]          // Indonesian keywords
}
```

**Categories**:
- `high_impact` (weight: 3): Hook words (rahasia, ternyata, gila, wow)
- `emotional` (weight: 2): Emotion triggers (sedih, senang, kaget)
- `questions` (weight: 2): question words (kenapa = why, bagaimana = how, apa yang = what)
- `story` (weight: 1): Storytelling hooks (waktu itu, ceritanya, pengalaman)
- `conclusion` (weight: 2): Takeaways (intinya, kesimpulannya, pelajaran)
- `controversy` (weight: 3): Controversial (salah, mitos, unpopular opinion)
- `value` (weight: 2): Value proposition (gratis, mudah, terbukti)

**Example**:
```json
{
  "high_impact": {
    "weight": 3,
    "description": "Hook dan attention grabbers",
    "keywords": ["rahasia", "ternyata", "gila", "wow", "viral"]
  }
}
```

#### Caption Styles (config/caption_styles.json)

**Purpose**: Define caption visual appearance
**Usage**: Referenced by `CaptionGenerator` to generate ASS files

```typescript
{
  "_description": string,
  [style_name: string]: CaptionStyle
}

interface CaptionStyle {
  "font": string,                // Font family (e.g., "Arial Black")
  "font_size": number,           // Base font size (scaled by video resolution)
  "primary_color": string,       // ASS color code (e.g., "&H00FFFFFF" = white)
  "highlight_color": string,     // Active word color (capcut only, "&H0000FFFF" = yellow)
  "outline_color": string,       // Text outline color
  "outline_width": number,       // Outline thickness (pixels)
  "shadow": number,              // Shadow depth (0 = no shadow)
  "margin_v": number,            // Vertical margin from bottom (pixels)
  "alignment": number,           // ASS alignment code (2 = bottom center)
  "words_per_group": number,     // Words to display simultaneously
  "fade_duration": number        // Fade animation duration (ms, capcut only)
}
```

**Example**:
```json
{
  "capcut": {
    "font": "Arial Black",
    "font_size": 60,
    "primary_color": "&H00FFFFFF",
    "highlight_color": "&H0000FFFF",
    "outline_width": 4,
    "words_per_group": 4
  }
}
```

**ASS Color Format**: `&H00BBGGRR` (hex BGR, not RGB)

---

## Data Flow & Transformations

### Pipeline Data Evolution

```
Phase 1: Parallel Analysis
  ┌─────────────────┐
  │  Video Upload   │
  └────────┬────────┘
           │
    ┌──────┴──────────────────────┐
    │                             │
    v                             v
┌─────────┐  ┌──────────────┐  ┌────────────┐
│ Whisper │  │   YOLOv8n    │  │  Pyannote  │
└────┬────┘  └──────┬───────┘  └─────┬──────┘
     │              │                 │
     v              v                 v
transcript.json  face_positions.json  speaker_data.json


Phase 2: Clip Detection
  ┌─────────────┬─────────────┐
  │             │             │
  v             v             v
transcript  speaker_data  engagement_keywords
  │             │             │
  └─────────────┴─────────────┘
                │
                v
        ┌───────────────┐
        │ LLM (Gemini)  │
        └───────┬───────┘
                │
                v
          clips_ai.json


Phase 2.5: Caption Generation
  ┌────────────┬─────────────┐
  │            │             │
  v            v             v
transcript  clips_ai  caption_styles
  │            │             │
  └────────────┴─────────────┘
                │
                v
      edits/clip_*_caption.json (original)


Phase 3: Clip Extraction
  ┌─────────────┬──────────────┐
  │             │              │
  v             v              v
video.mp4  clips_ai.json  captions
  │             │              │
  └─────────────┴──────────────┘
                │
                v
       ┌────────────────┐
       │ FFmpeg Extract │
       └────────┬───────┘
                │
                v
        clip_*_16x9.mp4
        clip_*_caption.ass


Phase 4: Reframing
  ┌───────────┬─────────────┬─────────────┐
  │           │             │             │
  v           v             v             v
clips_16x9  face_data  speaker_data  captions
  │           │             │             │
  └───────────┴─────────────┴─────────────┘
                │
                v
     ┌──────────────────────┐
     │ VideoReframer (FFmpeg│
     │    + OpenCV)         │
     └──────────┬───────────┘
                │
                v
        clip_*_{format}.mp4
        (9:16, 4:5, 1:1)


Phase 5: Metadata Assembly
  ┌─────────────┬──────────────┐
  │             │              │
  v             v              v
clips.json  speaker_data  file_paths
  │             │              │
  └─────────────┴──────────────┘
                │
                v
          final_clips.json
```

### Key Transformations

| Transformation | Input | Output | Logic |
|----------------|-------|--------|-------|
| **Speaker Labeling** | `speaker_data.json` + `transcript.json` | Transcript with `[HOST]`/`[GUEST]` labels | Map speaker segments to transcript timestamps |
| **Outlier Filtering** | `face_positions.json` (all detections) | `average_center_x/y` | MAD-based outlier removal (2.5× threshold) |
| **Token Optimization** | Full transcript with `words[]` | LLM prompt without `words[]` | ~70% token savings for API calls |
| **Caption Time Adjustment** | Absolute Whisper timestamps | Clip-relative timestamps | Subtract `clip.start` from all segment times |
| **Speaker Distribution** | `speaker_data.json` + clip boundaries | `speaker_distribution: {HOST: 15.2, GUEST: 44.5}` | Sum segment durations within clip timeframe |
| **Quality Score Calculation** | `llm_score` (1-10) | `quality_score` (0.0-1.0) | Normalize: `llm_score / 10` |

---

## Schema Validation

### Current State

**No formal schema validation** is implemented. Data integrity relies on:
1. **Type hints** in Python code (not enforced at runtime)
2. **Manual inspection** during development
3. **Try-catch error handling** for JSON parsing

### Recommended Future Enhancements

1. **Pydantic Models**: Add runtime schema validation using Pydantic
   ```python
   from pydantic import BaseModel, Field

   class Clip(BaseModel):
       clip_id: int = Field(ge=1)
       start: float = Field(ge=0.0)
       end: float = Field(gt=0.0)
       duration: float = Field(gt=0.0, le=120.0)
       quality_score: float = Field(ge=0.0, le=1.0)
       llm_score: int = Field(ge=1, le=10)
   ```

2. **JSON Schema Files**: Create `schemas/*.json` for frontend validation
3. **Data Migration Scripts**: Handle schema changes across versions
4. **Unit Tests**: Validate data model serialization/deserialization

---

## Appendix: Common Data Access Patterns

### Load Clips for API Response

```python
# services/clip_loader.py (hypothetical)
def load_clips_for_api(job_id: str) -> List[Dict]:
    # Try AI clips first
    clip_ai_path = os.path.join(config.TEMP_DIR, job_id, 'clip_ai.json')
    if os.path.exists(clip_ai_path):
        return load_json(clip_ai_path)

    # Fallback to clips.json
    clips_path = os.path.join(config.TEMP_DIR, job_id, 'clips.json')
    return load_json(clips_path)
```

### Add Speaker Metadata to Clips

```python
# main.py::build_final_clip_metadata()
def build_final_clip_metadata(clips: List[Dict], speaker_data: Dict, speaker_detector) -> List[Dict]:
    for clip in clips:
        # Get speakers in clip timeframe
        clip_speakers = speaker_detector.get_speakers_in_range(
            speaker_data, clip['start'], clip['end']
        )

        # Calculate distribution
        distribution = {}
        for seg in clip_speakers['segments']:
            speaker = seg['speaker']
            distribution[speaker] = distribution.get(speaker, 0) + seg['duration']

        # Find dominant speaker
        dominant = max(distribution.items(), key=lambda x: x[1])[0] if distribution else None

        clip.update({
            'speakers': clip_speakers['speakers'],
            'dominant_speaker': dominant,
            'speaker_distribution': distribution
        })

    return clips
```

### Load Edited Caption with Fallback

```python
# services/caption_manager.py
def load_caption(job_id: str, clip_id: int, prefer_edited: bool = True) -> Dict:
    if prefer_edited:
        edited_path = os.path.join(config.TEMP_DIR, job_id, 'edits', f'clip_{clip_id:02d}_caption.json')
        if os.path.exists(edited_path):
            return load_json(edited_path)

    # Fallback to original
    original_path = os.path.join(config.TEMP_DIR, job_id, 'edits', f'clip_{clip_id:02d}_caption.json')
    return load_json(original_path)
```

---

**Document End**
