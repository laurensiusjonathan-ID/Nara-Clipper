# AI/ML Service Architecture - Nara Clipper

## Overview

Nara Clipper menggunakan **5-Phase AI/ML Processing Pipeline** yang terintegrasi dalam Flask REST API backend. Pipeline ini menggabungkan multiple AI models untuk menghasilkan viral-worthy clips dari video podcast/interview.

## Service Architecture Pattern

**Pattern**: Service-Oriented AI/ML Pipeline dengan Lazy Loading
**Orchestration**: Flask main.py sebagai orchestrator
**Concurrency**: Threading untuk background processing + parallel AI analysis

---

## AI/ML Service Integration Map

### Service Initialization (Lazy Loading Pattern)

```python
# Location: main.py:44-53
# Pattern: Lazy initialization - models loaded ONLY when first used

transcribe_service = TranscribeService()      # Whisper: Speech-to-text
face_detector = FaceDetector()                # YOLOv8: Face detection
speaker_detector = SpeakerDetector()          # Pyannote: Speaker diarization
ai_clip_detector = AIClipDetector()           # LLM: Clip boundary detection
caption_generator = CaptionGenerator()        # Caption generation
reframer = VideoReframer()                    # Video reframing with face centering
clip_scorer = ClipScorer()                    # Legacy clip scoring (deprecated)
```

**Why Lazy Loading?**
- Whisper, YOLOv8, and Pyannote models are GPU-heavy (500MB-3GB each)
- Loading all at once would consume 4-6GB GPU memory upfront
- Lazy loading defers model loading until `_load_model()` is called
- Memory freed after processing completes

---

## 5-Phase Processing Pipeline

### **Phase 1: Parallel Data Gathering** ⚡ GPU-Accelerated
*Location: `services/pipeline_helpers.py:run_parallel_analysis()`*

```
Input: Video file
Output: transcript_data, face_data, speaker_data

┌─────────────────┐
│  Video Input    │
└────────┬────────┘
         │
         ├──────────────────────────────────┬────────────────────────────┐
         ▼                                  ▼                            ▼
┌────────────────────┐            ┌─────────────────┐          ┌────────────────────┐
│ TranscribeService  │            │  FaceDetector   │          │  SpeakerDetector   │
│   (Whisper)        │            │   (YOLOv8)      │          │   (Pyannote)       │
│                    │            │                 │          │                    │
│ - Lazy load model  │            │ - Lazy load     │          │ - Lazy load        │
│ - Transcribe audio │            │ - Sample 10 fr. │          │ - Extract audio    │
│ - Extract segments │            │ - Detect faces  │          │ - Diarize speakers │
│ - Word timestamps  │            │ - Filter        │          │ - Label segments   │
│   (if caption ON)  │            │   outliers      │          │                    │
└────────┬───────────┘            └────────┬────────┘          └────────┬───────────┘
         │                                 │                            │
         ▼                                 ▼                            ▼
┌────────────────────┐            ┌─────────────────┐          ┌────────────────────┐
│ transcript_data    │            │  face_data      │          │  speaker_data      │
│ {text, language,   │            │  {positions[],  │          │  {speakers[],      │
│  segments[{        │            │   avg_center_x, │          │   segments[{       │
│   id, start, end,  │            │   avg_center_y} │          │    speaker, start, │
│   text, words[]}]} │            │                 │          │    end}]}          │
└────────────────────┘            └─────────────────┘          └────────────────────┘
```

**Parallel Execution Details**:
- Uses `ThreadPoolExecutor` with 3 workers
- Executes `transcribe`, `detect_faces`, `detect_speakers` concurrently
- Reduces total time from ~180s sequential to ~60s parallel (3x speedup)
- GPU context switching handled by CUDA runtime

**Integration Pattern**:
```python
# services/pipeline_helpers.py
with ThreadPoolExecutor(max_workers=3) as executor:
    transcribe_future = executor.submit(transcribe_service.transcribe, video_path)
    face_future = executor.submit(face_detector.detect_positions, video_path, sample_frames=10)
    speaker_future = executor.submit(speaker_detector.detect_speakers, video_path)

    # Gather results
    transcript_data = transcribe_future.result()
    face_data = face_future.result()
    speaker_data = speaker_future.result()
```

**Error Handling Strategy**:
- Each service has independent error handling
- Pyannote failure → returns `{speakers: [], segments: [], error: "..."}` (graceful degradation)
- Face detection failure → fallback to video center position
- Whisper failure → **FATAL** (cannot proceed without transcript)

---

### **Phase 2: AI Clip Detection** 🤖 LLM-Powered
*Location: `main.py:detect_clips()` → `services/ai_clip_detector.py`*

```
Input: transcript_data, speaker_data, video_duration
Output: clips[] (clip candidates with scores)

┌─────────────────────────────────────────────┐
│  AIClipDetector                             │
│                                             │
│  Conditional Logic:                         │
│  ┌─────────────────────────────────────┐   │
│  │ IF video_duration > 30 minutes      │   │
│  │ THEN: Two-Stage Approach            │   │
│  │  ┌───────────────────────────────┐  │   │
│  │  │ Stage 1: Chunking (10min/ch)  │  │   │
│  │  │ - Break transcript into chunks │  │   │
│  │  │ - Generate summary per chunk   │  │   │
│  │  │ - Extract viral moments        │  │   │
│  │  └───────────────────────────────┘  │   │
│  │  ┌───────────────────────────────┐  │   │
│  │  │ Stage 2: Targeted Detection   │  │   │
│  │  │ - Analyze summaries            │  │   │
│  │  │ - Select promising chunks      │  │   │
│  │  │ - Detailed clip detection      │  │   │
│  │  └───────────────────────────────┘  │   │
│  │                                     │   │
│  │ ELSE (< 30 minutes)                 │   │
│  │ THEN: Single-Stage Approach         │   │
│  │  - Full transcript analysis         │   │
│  │  - Direct clip detection            │   │
│  └─────────────────────────────────────┘   │
│                                             │
│  Key Features:                              │
│  ✓ Speaker-aware ([HOST] vs [GUEST])       │
│  ✓ Q&A context preservation                │
│  ✓ Token optimization (~70% savings)       │
│  ✓ Scoring: 1-10 scale (≥7 = keep)        │
│  ✓ Duration validation: 30-90s             │
└─────────────────────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────────────┐
│ LLM API Call (VibeDev)                      │
│ Model: gemini-3-flash-preview               │
│ Endpoint: https://api.vibe-dev.web.id       │
│                                             │
│ Request:                                    │
│ - system_prompt: "Expert content strategist│
│   for TikTok/Reels/Shorts..."              │
│ - user_prompt: Formatted transcript with   │
│   [MM:SS] timestamps and [HOST]/[GUEST]    │
│   speaker labels                            │
│                                             │
│ Response Format (JSON):                     │
│ {                                           │
│   "clips": [                                │
│     {                                       │
│       "start": 180.0,  // seconds           │
│       "end": 285.0,                         │
│       "score": 9,      // 1-10 scale        │
│       "hook": "Pertanyaan menarik...",      │
│       "reason": "Culture shock insight..."  │
│     }                                       │
│   ]                                         │
│ }                                           │
└─────────────────────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────────────┐
│ Post-Processing Pipeline:                   │
│ 1. Parse LLM JSON response                  │
│ 2. Filter clips (score >= 7)                │
│ 3. Validate timestamps (0 ≤ t ≤ duration)   │
│ 4. Check duration (30s ≤ d ≤ 90s)           │
│ 5. Deduplicate overlapping clips            │
│ 6. Sort by start time                       │
│ 7. Assign sequential clip_id                │
└─────────────────────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────────────┐
│ clips[] - Array of clip candidates          │
│ [                                           │
│   {                                         │
│     "clip_id": 1,                           │
│     "start": 180.0,                         │
│     "end": 285.0,                           │
│     "duration": 105.0,                      │
│     "quality_score": 0.9,  // normalized    │
│     "text": "Pertanyaan menarik tentang...",│
│     "reason": "Culture shock insight...",   │
│     "llm_score": 9,        // original 1-10 │
│     "llm_reason": "..."                     │
│   }                                         │
│ ]                                           │
└─────────────────────────────────────────────┘
```

**Token Optimization Strategy**:
```python
# services/ai_clip_detector.py:_format_transcript()
# EXCLUDES 'words' array from transcript → ~70% token savings

# Before optimization (full transcript):
# {
#   "segments": [
#     {
#       "id": 0,
#       "start": 0.0,
#       "end": 2.5,
#       "text": "Halo selamat datang",
#       "words": [  // ← THIS ARRAY EXCLUDED
#         {"word": "Halo", "start": 0.0, "end": 0.5},
#         {"word": "selamat", "start": 0.5, "end": 1.0},
#         {"word": "datang", "start": 1.0, "end": 1.5}
#       ]
#     }
#   ]
# }

# After optimization (sent to LLM):
# [00:00] [HOST] Halo selamat datang
# [00:03] [GUEST] Terima kasih sudah mengundang
# ...

# Words array preserved in original transcript for caption generation
```

**Q&A Context Preservation Algorithm**:
```
System Prompt Rules:
- If clip starts with [HOST] question → MUST include [GUEST] complete response
- If clip contains [GUEST] interesting answer → MUST include preceding [HOST] question
- NEVER cut mid-answer from [GUEST]
- NEVER start clip from middle of answer without question context
- Better to have 10-15s longer clip than lose Q&A context
```

---

### **Phase 3: Clip Extraction** 🎬 FFmpeg
*Location: `main.py:process_clip_cutting()` → `services/clip_generator.py`*

```
Input: video_path, clips[], transcript_data
Output: Raw clip segments (16:9) in temp/{job_id}/clips/

┌─────────────────────────────────────────────┐
│ For each clip in clips[]:                   │
│   1. Extract segment with FFmpeg            │
│   2. Re-encode for precise sync             │
│   3. Preserve audio stream (copy)           │
│   4. Save as clip_{id:03d}.mp4             │
└─────────────────────────────────────────────┘

FFmpeg Command Pattern:
ffmpeg -ss {start_time} -i {video_path} \
       -t {duration} \
       -c:v libx264 -preset fast -crf 23 \
       -c:a copy \  # ← CRITICAL: No audio re-encoding
       -y clip_001.mp4
```

**Audio Sync Critical Constraint**:
- **MUST use `-c:a copy`** (copy audio codec)
- Re-encoding audio causes drift due to frame alignment
- Identified in: `technical-reality-accuracy-filesize.md`
- Affected services: `clip_generator.py`, `reframer.py`

---

### **Phase 4: Video Reframing** 📱 Multi-Format Output
*Location: `main.py:process_clip_reframing()` → `services/reframer.py`*

```
Input: clips[], face_data, speaker_data
Output: Multi-format videos (9:16, 4:5, 1:1) with face centering

┌─────────────────────────────────────────────┐
│ Reframe Mode Selection:                     │
│                                             │
│ Mode 1: scale_to_fit (Default)             │
│ ┌─────────────────────────────────────────┐ │
│ │ 1. Create blurred background (boxblur)  │ │
│ │ 2. Scale original to fit (maintain AR)  │ │
│ │ 3. Overlay centered on blur             │ │
│ │ 4. Burn captions if enabled             │ │
│ └─────────────────────────────────────────┘ │
│                                             │
│ Mode 2: speaker_center (Advanced)          │
│ ┌─────────────────────────────────────────┐ │
│ │ 1. Match speakers to face positions     │ │
│ │ 2. Build crop timeline per speaker      │ │
│ │ 3. Interpolate smooth panning (OpenCV)  │ │
│ │ 4. Mux audio with FFmpeg                │ │
│ │ 5. Burn captions if enabled             │ │
│ └─────────────────────────────────────────┘ │
└─────────────────────────────────────────────┘
```

**Face Centering Integration**:
```python
# services/reframer.py:reframe_video()

# 1. Calculate crop dimensions for target aspect ratio
crop_width, crop_height = _calculate_crop_dimensions(
    source_width, source_height,
    target_width, target_height
)

# 2. Get face center from Phase 1 face detection
if config.FACE_CENTERING:
    face_center_x = face_positions.get("average_center_x", source_width / 2)
    face_center_y = face_positions.get("average_center_y", source_height / 2)

    # Validate bounds
    if face_center_x < 0 or face_center_x > source_width:
        face_center_x = source_width / 2  # Fallback to center
else:
    face_center_x = source_width / 2

# 3. Calculate crop position (center on face)
crop_left = int(max(0, min(
    face_center_x - crop_width / 2,
    source_width - crop_width
)))

# 4. FFmpeg crop + scale + caption overlay
vf_filter = f"crop={crop_width}:{crop_height}:{crop_left}:{crop_top}"
vf_filter += f",scale={target_width}:{target_height}"
if caption_file:
    vf_filter += f",ass='{escaped_caption}'"
```

**Speaker-Aware Centering** (Advanced Mode):
```
Uses SpeakerFaceMatcher service to:
1. Correlate speaker segments with detected faces
2. Build crop timeline with keyframes per speaker change
3. Apply ease-in-out interpolation for smooth panning
4. Process frame-by-frame with OpenCV
5. Mux audio separately to preserve sync

Algorithm:
- MIN_SPEAK_DURATION = 1.5s (prevents ping-pong between speakers)
- PAN_DURATION = 0.3s (smooth transition time)
- Interpolation: Ease-in-out cubic easing function
```

---

### **Phase 5: Caption Generation & Metadata Assembly** 📝
*Location: `services/caption_generator.py` + `main.py:build_final_clip_metadata()`*

```
Caption Generation Flow:

1. Extract word timestamps from transcript
   ↓
2. Filter words within clip boundaries (clip_start → clip_end)
   ↓
3. Group words (4 words per group for capcut style)
   ↓
4. Generate ASS subtitle file
   ↓
5. Burn captions into video via FFmpeg ass filter

Caption Styles:
- simple: Plain white text, no animation
- capcut: Word-by-word yellow highlight
  {\c&H00FFFFFF&}word1 {\c&H0000FFFF&}word2  ← inline color codes
```

**ASS Subtitle Structure**:
```ass
[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, ...
Style: Default,Arial,60,&H00FFFFFF,&H00000000,1,0,0,0,100,100,0,0,1,2,0,2,10,10,80,1
Style: Highlight,Arial Black,60,&H0000FFFF,&H00000000,1,0,0,0,100,100,0,0,1,4,0,2,10,10,80,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 1,0:00:00.00,0:00:01.50,Highlight,,0,0,0,,{\c&H0000FFFF&}Halo {\c&H00FFFFFF&}selamat datang
Dialogue: 1,0:00:01.50,0:00:03.00,Highlight,,0,0,0,,{\c&H00FFFFFF&}Halo {\c&H0000FFFF&}selamat {\c&H00FFFFFF&}datang
```

**Metadata Assembly**:
```python
# main.py:build_final_clip_metadata()
final_clip = {
    "clip_id": clip["clip_id"],
    "start": clip["start"],
    "end": clip["end"],
    "duration": clip["duration"],
    "text": clip.get("text", ""),
    "quality_score": clip.get("quality_score", 0.0),
    "llm_score": clip.get("llm_score", 0),
    "reason": clip.get("reason", ""),

    # Speaker information (from Phase 1 speaker detection)
    "speakers": get_speakers_for_clip(clip, speaker_segments),
    "speaker_count": len(speakers),

    # File paths for all generated formats
    "files": {
        "9:16": f"clip_{clip_id:03d}_9x16.mp4",
        "4:5": f"clip_{clip_id:03d}_4x5.mp4",
        "1:1": f"clip_{clip_id:03d}_1x1.mp4"
    }
}
```

---

## API Endpoints & AI/ML Integration Points

### POST /api/upload
```
Trigger: User uploads video file
Action: Initiates background thread → process_video()
AI/ML: Full 5-phase pipeline execution
```

### POST /api/download-video
```
Trigger: User provides YouTube URL
Action: Download → Initiates background thread → process_video()
AI/ML: Full 5-phase pipeline execution
```

### GET /api/status/<job_id>
```
Trigger: Frontend polling for progress
Returns: {status, progress, message}
Statuses: uploaded → processing → analyzing → generating_captions
          → generating → reframing → finalizing → complete
```

### GET /api/clips/<job_id>
```
Trigger: User requests detected clips
Returns: Array of clips with metadata (scores, timestamps, speakers)
Source: temp/{job_id}/clip_ai.json (Phase 2 output)
```

### POST /api/reframe/<job_id>
```
Trigger: User selects clips + resolutions for final export
Input: {selected_clips[], resolutions[], reframe_mode, caption_enabled}
Action: Batch reframing with caption overlay
AI/ML: Uses face_data from Phase 1 for centering
```

---

## Error Handling & Fallback Strategies

### AI/ML Service Failures

**1. Whisper Transcription Failure**
```
Strategy: FATAL - Cannot proceed
Reason: Transcript is foundation for all downstream processing
Response: Return 500 error, update job status to 'error'
```

**2. Pyannote Speaker Detection Failure**
```
Strategy: GRACEFUL DEGRADATION
Fallback: Return empty speaker data {speakers: [], segments: [], error: "..."}
Impact: Clips still generated but without speaker labels
         Speaker-aware centering disabled, falls back to static face centering
Code: services/speaker_detector.py:_load_model() → try/except block
```

**3. YOLOv8 Face Detection Failure**
```
Strategy: FALLBACK TO CENTER
Fallback: Use video center position (width/2, height/2)
Impact: Reframing still works but without intelligent centering
Code: services/face_detector.py:detect_positions() → default center position
```

**4. LLM Clip Detection Failure**
```
Strategy: FALLBACK TO RULE-BASED
Fallback: _fallback_detection() → simple 45-60s clip splitting
Impact: Lower quality clips (no viral moment detection)
Code: services/ai_clip_detector.py:detect_clips() → catch APIException
```

### Audio-Video Desync Prevention

**Critical Constraint**: FFmpeg audio codec must be `copy`
```
Problem: Re-encoding audio causes frame alignment issues
Solution: Always use -c:a copy in all FFmpeg commands
Enforcement: Documented in technical-reality-accuracy-filesize.md
Affected Files:
  - services/ffmpeg_utils.py
  - services/reframer.py:_mux_audio()
  - services/clip_generator.py:cut_video()
```

---

## Performance Optimizations

### 1. Lazy Model Loading
```
Memory Savings: 4-6GB GPU memory not consumed upfront
Pattern: self.model = None initially, loaded in _load_model()
Services: All AI/ML services (Whisper, YOLOv8, Pyannote)
```

### 2. Parallel Analysis (Phase 1)
```
Time Savings: 3x speedup (180s → 60s)
Method: ThreadPoolExecutor with 3 workers
Services: Transcribe, FaceDetector, SpeakerDetector run concurrently
```

### 3. Token Optimization (Phase 2)
```
Cost Savings: ~70% reduction in LLM API tokens
Method: Exclude 'words' array from transcript sent to LLM
Impact: ~15K tokens vs ~50K tokens for 60min video
Tradeoff: Words preserved in original transcript for captions
```

### 4. Two-Stage Clip Detection
```
Time Savings: 50-70% for long videos (>30 min)
Method: Chunking + summary → targeted detection
Tokens: ~25K vs ~100K for full 120min video
Algorithm: services/ai_clip_detector.py:_detect_clips_two_stage()
```

### 5. Frame Sampling for Face Detection
```
Processing Savings: 99% fewer frames analyzed
Method: Sample 10 frames across video instead of all frames
Impact: 0.3s vs 30s for 60min video (30 fps = 108,000 frames)
Accuracy: Sufficient for static camera podcasts
```

---

## Technology Constraints & Dependencies

### Critical Version Constraints

**1. ultralytics < 8.2.0**
```
Reason: YOLOv8n-face.pt model incompatible with v8.2+
Impact: Face detection breaks if upgraded
Enforcement: requirements.txt pinned to <8.2.0
```

**2. pyannote.audio == 3.3.2 requires torchaudio >= 2.2.0**
```
Reason: AudioDecoder API compatibility
Impact: Speaker detection fails with older torchaudio
Solution: Matched PyTorch 2.2.0 + torchaudio 2.2.0
```

**3. Whisper word_timestamps adds 15-20% processing time**
```
Reason: Word-level alignment requires additional Whisper pass
Tradeoff: Required for CapCut-style captions
Control: config.CAPTION_ENABLED flag
Optimization: Only enabled when captions needed
```

### GPU Requirements

**Minimum**: NVIDIA GPU with CUDA 11.8 support
**Tested**: RTX 3060 (12GB VRAM)
**Peak Usage**: ~6GB VRAM during Phase 1 parallel analysis

**VRAM Breakdown**:
- Whisper medium: ~2.5GB
- Pyannote diarization 3.0: ~2.5GB
- YOLOv8n: ~500MB
- Overhead: ~500MB

**CPU Fallback**: All models support CPU mode (10-30x slower)

---

## Data Flow Summary

```
┌──────────────┐
│ Video Upload │
└──────┬───────┘
       │
       ▼
┌────────────────────────────────────────────────────────────┐
│ Phase 1: PARALLEL AI Analysis (GPU-Accelerated)            │
│ ┌────────────┐  ┌──────────────┐  ┌───────────────────┐   │
│ │  Whisper   │  │   YOLOv8     │  │    Pyannote       │   │
│ │ Transcript │  │ Face Centers │  │ Speaker Segments  │   │
│ └─────┬──────┘  └──────┬───────┘  └─────────┬─────────┘   │
│       └─────────────────┼──────────────────────┘           │
└───────────────────────────────────────────────────────────────┘
                          │
                          ▼
┌──────────────────────────────────────────────────────────┐
│ Phase 2: AI Clip Detection (LLM API)                     │
│ - Input: Transcript + Speaker labels                     │
│ - Process: LLM analysis with context preservation        │
│ - Output: Clip candidates (start, end, score, reason)    │
└────────────────────────────┬─────────────────────────────┘
                             │
                             ▼
┌──────────────────────────────────────────────────────────┐
│ Phase 3: Clip Extraction (FFmpeg)                        │
│ - Input: Video + Clip boundaries                         │
│ - Process: Re-encode with audio copy                     │
│ - Output: Raw clips (16:9)                               │
└────────────────────────────┬─────────────────────────────┘
                             │
                             ▼
┌──────────────────────────────────────────────────────────┐
│ Phase 4: Video Reframing (FFmpeg + OpenCV)               │
│ - Input: Clips + Face positions                          │
│ - Process: Multi-format reframe with face centering      │
│ - Output: 9:16, 4:5, 1:1 formats                         │
└────────────────────────────┬─────────────────────────────┘
                             │
                             ▼
┌──────────────────────────────────────────────────────────┐
│ Phase 5: Caption & Metadata Assembly                     │
│ - Generate ASS captions from word timestamps             │
│ - Burn captions into video                               │
│ - Assemble final metadata with speaker info              │
│ - Save to final_clips.json                               │
└────────────────────────────┬─────────────────────────────┘
                             │
                             ▼
                      ┌──────────────┐
                      │ Final Output │
                      │ - Clips JSON │
                      │ - Videos     │
                      │ - Captions   │
                      └──────────────┘
```

---

## Configuration Flags & Toggles

### AI/ML Feature Toggles

```python
# config.py

# ===== AI Clip Detection =====
AI_CLIP_DETECTION_ENABLED = True      # Use LLM for clip detection
AI_CLIP_MIN_SCORE = 7                 # Threshold (1-10 scale)
AI_CLIP_TARGET_RATIO = 4              # 1 clip per 4 minutes
AI_CLIP_MIN_DURATION = 30             # Min clip length (seconds)
AI_CLIP_MAX_DURATION = 90             # Max clip length (seconds)

# ===== Speaker Detection =====
SPEAKER_DETECTION_ENABLED = True      # Enable Pyannote diarization
MAX_SPEAKERS = 2                      # Optimal for interviews
HUGGINGFACE_TOKEN = env.var           # Required for Pyannote access

# ===== Face Detection =====
FACE_CENTERING = True                 # Use YOLOv8 for intelligent centering
FACE_DETECTION_MODEL = "yolov8n-face.pt"
REFRAME_MODE = "scale_to_fit"         # or "crop" or "speaker_center"

# ===== Whisper Transcription =====
WHISPER_MODEL = "medium"              # tiny, base, small, medium, large
WHISPER_LANGUAGE = "id"               # Indonesian default
# Word timestamps controlled by CAPTION_ENABLED (see below)

# ===== Captions =====
CAPTION_ENABLED = True                # Enable auto captions
CAPTION_STYLE = "capcut"              # "simple" or "capcut"
# IMPORTANT: If True, Whisper extracts word-level timestamps
#            This adds ~15-20% processing time but is REQUIRED
#            for proper caption sync. Disable for faster processing
#            if captions not needed.

# ===== Video Reframing =====
REFRAMING_ENABLED = True
TARGET_FORMATS = ["9:16", "4:5", "1:1"]
SPEAKER_AWARE_CENTERING = False       # Advanced: follow active speaker
```

---

## Files & Directories

### Service Layer
```
services/
├── transcribe.py              # Whisper integration (130 lines)
├── face_detector.py           # YOLOv8 integration (198 lines)
├── speaker_detector.py        # Pyannote integration (236 lines)
├── ai_clip_detector.py        # LLM clip detection (1045 lines) ← MOST COMPLEX
├── caption_generator.py       # Caption generation (370 lines)
├── reframer.py                # Video reframing (815 lines)
├── clip_generator.py          # Clip extraction (270 lines)
├── speaker_face_matcher.py    # Speaker-face correlation (170 lines)
├── clip_scorer.py             # Legacy scoring (deprecated)
├── pipeline_helpers.py        # Orchestration utilities
├── ffmpeg_utils.py            # FFmpeg wrappers
└── caption_manager.py         # Caption CRUD operations
```

### Configuration
```
config/
├── engagement_keywords.json   # High-value keywords for LLM hints
└── caption_styles.json        # Caption style definitions
```

### Models (Lazy Downloaded)
```
models/
└── yolov8n-face.pt           # Custom face detection model
```

---

## Integration Testing Checkpoints

### Phase 1 Validation
```
✓ Whisper returns transcript with segments
✓ Face detector returns average_center_x, average_center_y
✓ Speaker detector returns 2 speakers for interview
✓ All 3 services complete in parallel within 60-90s
```

### Phase 2 Validation
```
✓ AI detector returns 8-25 clips (based on video duration)
✓ All clips have score >= 7
✓ All clips have duration 30-90s
✓ No overlapping clips (deduplicated)
✓ Clips sorted by start time
```

### Phase 3 Validation
```
✓ All clips extracted to temp/{job_id}/clips/
✓ Each clip has correct duration (±0.5s tolerance)
✓ Audio sync verified (no drift)
```

### Phase 4 Validation
```
✓ All clips reframed to 3 formats (9:16, 4:5, 1:1)
✓ Face centering applied (crop offset from center)
✓ Video dimensions match target (1080x1920, 1080x1350, 1080x1080)
✓ Audio preserved (codec: copy)
```

### Phase 5 Validation
```
✓ Captions generated for all clips
✓ Captions burned into video (visible on playback)
✓ Metadata includes speaker info
✓ final_clips.json contains all clip metadata
```

---

## Monitoring & Logging

### Job Status Tracking
```python
jobs[job_id] = {
    'status': 'processing',    # uploaded, processing, analyzing, generating_captions,
                                # generating, reframing, finalizing, complete, error
    'progress': 0,              # 0-100
    'message': '...',           # Human-readable status
    'video_path': '...',
    'error': None               # Error message if status == 'error'
}
```

### Service-Level Logging
```python
# All services use utils.logger
logger.info(f"Transcription took {duration:.1f}s (word_timestamps={use_word_timestamps})")
logger.info(f"AI detected {len(clips)} clips (score >= {config.AI_CLIP_MIN_SCORE})")
logger.info(f"Face detection complete. Detected {len(face_positions)} face instances")
logger.info(f"Speaker detection complete. Found {len(speaker_mapping)} speakers")
```

### Error Logging
```python
logger.error(f"Transcription failed: {str(e)}")
logger.error(f"LLM API request failed: {e}")
logger.warning(f"No faces detected, using video center as fallback")
logger.warning(f"Speaker detection failed, returning empty data")
```

---

## Known Limitations

1. **GPU Memory**: Requires ~6GB VRAM for parallel analysis (Phase 1)
2. **Processing Time**: 60-180s for 30-minute video (3-6 minutes real-time)
3. **Speaker Detection**: Limited to 2 speakers (optimal for interviews)
4. **LLM API Dependency**: Phase 2 requires external API (VibeDev)
5. **Token Limits**: Videos >120 minutes may hit LLM context limits
6. **Face Detection**: Static camera assumption (sampled frames)
7. **Audio Codec**: Only works with FFmpeg-supported audio codecs

---

## Future Enhancements

1. **Model Optimization**: Quantization for faster inference (INT8)
2. **Batch Processing**: Process multiple videos concurrently
3. **Streaming**: Real-time processing as video uploads
4. **Custom Models**: Fine-tuned Whisper for Indonesian podcasts
5. **GPU Pooling**: Multi-GPU support for Phase 1 parallelization
6. **Caching**: Cache transcript/speaker data for re-processing
7. **Advanced Centering**: Multi-face tracking with subject priority

---

**Document Version**: 1.0
**Last Updated**: 2026-01-11
**Author**: BMad Method - Document Project Workflow
**Related Docs**:
- `data-flow-architecture.md` - Original architecture design
- `technical-reality-accuracy-filesize.md` - Audio sync constraints
- `clipper-prd.md` - Product requirements
