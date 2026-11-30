# Data Flow Architecture: How ClipsAI Consumes Whisper, Face Detection & Speaker Detection

## The Question
"So will ClipsAI consume the output of Whisper, Face Detection and Speaker Detection?"

---

## Answer: **PARTIALLY YES - it only consumes Whisper; the others are independent**

Let me explain the **exact data flow**:

---

## Current Architecture (from PRD)

```
┌─────────────────────────────────────────────────────────┐
│                    VIDEO INPUT                          │
└────────────────┬────────────────────────────────────────┘
                 │
        ┌────────▼────────┐
        │    WHISPER      │ ← Transcribe to text
        │  (Transcribe)   │
        └────────┬────────┘
                 │
         ┌───────▼────────────┐
         │  CLIPSAI (analyze  │ ← Detect moments from the transcript
         │  transcript only)  │
         └───────┬────────────┘
                 │
        ┌────────▼─────────┐
        │ FFmpeg (cut      │ ← Create .mp4 files
        │ video clips)     │
        └──────────────────┘
```

---

## WHAT IS CORRECT: ClipsAI ONLY Consumes WHISPER

```python
# Step 1: WHISPER transcribe
whisper_result = whisper.transcribe(video_path)
transcript = {
    "text": "...",
    "segments": [
        {"start": 0.0, "end": 2.5, "text": "Halo"},
        {"start": 2.5, "end": 5.2, "text": "selamat datang"}
    ]
}

# Step 2: CLIPSAI analyze transcript (ONLY this!)
clips = clip_generator.generate(
    video_path=video_path,
    transcript=transcript  # ← INPUT: Just the transcript!
)
# CLIPSAI NOT aware of:
# - Face positions
# - Speaker detection
# - Reframing needs
```

---

## NEW Architecture: Where Face Detection & Speaker Detection Go

```
┌──────────────────────────────────────────────────────────────┐
│                    VIDEO INPUT                               │
└────┬───────────────────────────────────┬────────────────────┘
     │                                   │
     │                         ┌─────────▼──────────┐
     │                         │  SPEAKER DETECTION │
     │                         │  (Pyannote)        │
     │                         └─────────┬──────────┘
     │                                   │
     │                         ┌─────────▼──────────┐
     │                         │ speaker_segments:  │
     │                         │ [{                 │
     │                         │   "start": 0.0,   │
     │                         │   "end": 15.5,    │
     │                         │   "speaker": "A"  │
     │                         │ }]                │
     │                         └──────────────────┘
     │
     ├─────────────────────────────────────────────┐
     │                                             │
     ▼                                             ▼
┌──────────────┐                         ┌─────────────────┐
│   WHISPER    │                         │ FACE DETECTION  │
│(Transcribe)  │                         │ (YOLOv8)        │
└──────┬───────┘                         └────────┬────────┘
       │                                          │
       │                                  ┌───────▼────────┐
       │                                  │ face_positions:│
       │                                  │ [{             │
       │                                  │   "frame": 0,  │
       │                                  │   "center_x":  │
       │                                  │   960          │
       │                                  │ }]             │
       │                                  └────────────────┘
       │
       ▼
┌──────────────────────┐
│     CLIPSAI          │ ← Consume ONLY transcript
│   (Moment detect)    │
└──────────┬───────────┘
           │
           ├─────────────────────────────────────────────┐
           │                                             │
           ▼                                             ▼
      ┌─────────┐                              ┌────────────────┐
      │FFMPEG   │                              │ VIDEO REFRAMER │
      │(Cut     │                              │ (OpenCV)       │
      │clips)   │                              │                │
      └────┬────┘                              │Input:          │
           │                                   │- Clip file     │
           │                                   │- Face positions│
           │                                   │- Target format │
           │                                   │                │
           │                                   │Output:         │
           │                                   │- 9x16 .mp4    │
           │                                   │- 4x5 .mp4     │
           │                                   │- 1x1 .mp4     │
           │                                   └────────────────┘
           │
           ▼
    ┌────────────────────────┐
    │  METADATA ASSEMBLER    │
    │                        │
    │ Combine:               │
    │ - Clip info (from      │
    │   ClipsAI)             │
    │ - Speaker info (from   │
    │   Pyannote)            │
    │ - Files (from FFmpeg   │
    │   + Reframer)          │
    │                        │
    │ Output JSON:           │
    │ {                      │
    │   "clip_id": 1,       │
    │   "start": 0.0,       │
    │   "end": 25.3,        │
    │   "speakers": ["A"],  │
    │   "files": {          │
    │     "9x16": "...",    │
    │     "4x5": "..."      │
    │   }                   │
    │ }                     │
    └────────────────────────┘
```

---

## Data Flow Step-by-Step

### Step 1: PARALLEL PROCESSING (Optimization)

**Run these 3 in parallel (threads):**

```python
import threading
import json

def process_video(video_path: str, job_id: str):
    """Main processing function"""
    
    # Thread 1: Whisper (5-10 min)
    def transcribe_thread():
        transcript = whisper_service.transcribe(video_path)
        save_json(f"temp/{job_id}/transcript.json", transcript)
        update_status(job_id, "transcribing", 30)
    
    # Thread 2: Face Detection (2 min)
    def face_detection_thread():
        face_positions = face_detector.detect_positions(video_path)
        save_json(f"temp/{job_id}/face_positions.json", face_positions)
        update_status(job_id, "detecting_faces", 20)
    
    # Thread 3: Speaker Detection (2 min)
    def speaker_detection_thread():
        speaker_data = speaker_detector.detect_speakers(video_path)
        save_json(f"temp/{job_id}/speaker_data.json", speaker_data)
        update_status(job_id, "detecting_speakers", 20)
    
    # Start all threads
    t1 = threading.Thread(target=transcribe_thread)
    t2 = threading.Thread(target=face_detection_thread)
    t3 = threading.Thread(target=speaker_detection_thread)
    
    t1.start()
    t2.start()
    t3.start()
    
    # Wait for all to complete
    t1.join()
    t2.join()
    t3.join()
    
    # All 3 ready, proceed to next step
    return True
```

**Total time: ~10 min (not 10+2+2=14, karena parallel)**

---

### Step 2: ClipsAI ANALYZE (consume ONLY Whisper)

```python
def analyze_clips(video_path: str, job_id: str):
    """ClipsAI only needs transcript, ignores face + speaker data"""
    
    # Load the transcript from the file (from Step 1, Thread 1)
    transcript = load_json(f"temp/{job_id}/transcript.json")
    
    # ClipsAI analyze - ONLY uses transcript
    clips = clip_generator.generate(
        video_path=video_path,
        transcript=transcript  # ← ONLY INPUT
        # Does NOT receive:
        # - face_positions
        # - speaker_data
    )
    
    # Save clip candidates
    save_json(f"temp/{job_id}/clips.json", clips)
    update_status(job_id, "analyzing", 30)
    
    return clips
```

**ClipsAI Input:** 
```
transcript = {
    "segments": [
        {"start": 0.0, "end": 2.5, "text": "Halo"},
        {"start": 2.5, "end": 5.2, "text": "selamat datang"}
    ]
}
```

**ClipsAI Output:**
```json
[
    {
        "clip_id": 1,
        "start": 0.0,
        "end": 25.3,
        "text": "Halo selamat datang...",
        "quality_score": 0.82
    }
]
```

---

### Step 3: FFmpeg CUT (use ClipsAI output ONLY)

```python
def cut_clips(video_path: str, clips: list, job_id: str):
    """Cut video clips - uses ClipsAI output, ignores face + speaker"""
    
    for clip in clips:
        # FFmpeg only needs: video + start + end times
        output_path = f"temp/{job_id}/clip_{clip['clip_id']}_16x9.mp4"
        
        cut_video_ffmpeg(
            video_path=video_path,
            start=clip["start"],
            end=clip["end"],
            output_path=output_path
        )
    
    update_status(job_id, "generating", 30)
```

**FFmpeg Input:**
```
- video_path: /downloads/podcast.mp4
- start: 0.0
- end: 25.3
```

**FFmpeg Output:**
```
/temp/job_id/clip_1_16x9.mp4 (original 16:9)
```

---

### Step 4: VIDEO REFRAMING (use Face Detection ONLY)

```python
def reframe_clips(job_id: str, clips: list):
    """Reframe clips from 16:9 to 9:16 - uses FACE positions, NOT ClipsAI"""
    
    # Load face positions from file (from Step 1, Thread 2)
    face_positions = load_json(f"temp/{job_id}/face_positions.json")
    
    for clip in clips:
        # Load the 16:9 clip from Step 3
        clip_16x9_path = f"temp/{job_id}/clip_{clip['clip_id']}_16x9.mp4"
        
        # Reframe using face positions
        for format_name in ["9x16", "4x5", "1x1"]:
            output_path = f"temp/{job_id}/clip_{clip['clip_id']}_{format_name}.mp4"
            
            reframer.reframe_video(
                input_path=clip_16x9_path,
                output_path=output_path,
                face_positions=face_positions,  # ← INPUT: face data
                target_ratio=format_name
            )
    
    update_status(job_id, "reframing", 20)
```

**Reframer Input:**
```
- clip_file: /temp/job_id/clip_1_16x9.mp4
- face_positions: [{frame: 100, center_x: 960}]
- target_ratio: "9:16"
```

**Reframer Output:**
```
- /temp/job_id/clip_1_9x16.mp4
- /temp/job_id/clip_1_4x5.mp4
- /temp/job_id/clip_1_1x1.mp4
```

---

### Step 5: METADATA ASSEMBLY (combine ALL data)

```python
def assemble_metadata(job_id: str, clips: list):
    """Combine clip info + speaker info + file info into final JSON"""
    
    # Load all data
    clips_data = load_json(f"temp/{job_id}/clips.json")
    speaker_data = load_json(f"temp/{job_id}/speaker_data.json")
    
    # Assemble final output
    final_output = []
    
    for clip in clips_data:
        # Get speakers for this specific clip
        speakers_in_clip = get_speakers_for_clip(
            clip_start=clip["start"],
            clip_end=clip["end"],
            all_speakers=speaker_data["segments"]
        )
        
        # Combine everything
        final_clip = {
            # From ClipsAI
            "clip_id": clip["clip_id"],
            "start": clip["start"],
            "end": clip["end"],
            "text": clip["text"],
            "quality_score": clip["quality_score"],
            
            # From Pyannote
            "speakers": speakers_in_clip,  # ["Host", "Guest"]
            
            # From FFmpeg + Reframer
            "files": {
                "16x9": f"temp/{job_id}/clip_{clip['clip_id']}_16x9.mp4",
                "9x16": f"temp/{job_id}/clip_{clip['clip_id']}_9x16.mp4",
                "4x5": f"temp/{job_id}/clip_{clip['clip_id']}_4x5.mp4",
                "1x1": f"temp/{job_id}/clip_{clip['clip_id']}_1x1.mp4"
            }
        }
        
        final_output.append(final_clip)
    
    save_json(f"temp/{job_id}/final_clips.json", final_output)
    return final_output
```

**Final Output:**
```json
[
    {
        "clip_id": 1,
        "start": 0.0,
        "end": 25.3,
        "text": "Halo selamat datang di podcast...",
        "quality_score": 0.82,
        "speakers": ["Host"],
        "files": {
            "16x9": "...",
            "9x16": "...",
            "4x5": "...",
            "1x1": "..."
        }
    },
    {
        "clip_id": 2,
        "start": 25.3,
        "end": 58.2,
        "text": "Hari ini kita membahas...",
        "quality_score": 0.91,
        "speakers": ["Host", "Guest"],
        "files": { ... }
    }
]
```

---

## Complete Data Flow Diagram

```
VIDEO INPUT
    │
    ├─► WHISPER (Thread 1)      ► transcript.json
    ├─► FACE DETECT (Thread 2)  ► face_positions.json
    ├─► SPEAKER DETECT (Thread 3) ► speaker_data.json
    │
    ▼
 [WAIT FOR ALL 3]
    │
    ├─► transcript.json ► CLIPSAI ► clips.json
    │
    ├─► clips.json + video ► FFmpeg ► clip_*_16x9.mp4
    │
    ├─► clip_*_16x9.mp4 + face_positions.json ► REFRAMER ► clip_*_9x16.mp4
    │                                                       ► clip_*_4x5.mp4
    │                                                       ► clip_*_1x1.mp4
    │
    └─► clips.json + speaker_data.json + file_list ► METADATA ► final_clips.json
```

---

## What Each Component CONSUMES vs PRODUCES

| Component | Consumes | Produces | Used By |
|-----------|----------|----------|---------|
| **Whisper** | Video file | transcript.json | ClipsAI |
| **Face Detector** | Video file | face_positions.json | Reframer |
| **Speaker Detector** | Video file | speaker_data.json | Metadata Assembler |
| **ClipsAI** | transcript.json | clips.json | FFmpeg, Metadata |
| **FFmpeg** | video + clips.json | clip_*_16x9.mp4 | Reframer |
| **Reframer** | clip files + face_positions | clip_*_9x16.mp4, etc | Metadata Assembler |
| **Metadata Assembler** | All JSONs + files | final_clips.json | Frontend |

---

## ClipsAI Relationship: NOT Direct Consumer of Face/Speaker Data

```python
# ClipsAI ONLY receives this:
clip_generator.generate(
    video_path=video_path,
    transcript=transcript  # ← ONLY THIS
)

# ClipsAI does NOT receive:
# - face_positions (NOT USED BY CLIPSAI)
# - speaker_data (NOT USED BY CLIPSAI)

# Those are used LATER:
# - face_positions → used by Reframer
# - speaker_data → used by Metadata Assembler
```

---

## Summary Answer

**NO, ClipsAI does NOT consume Face Detection or Speaker Detection.**

Instead:
- ✅ **ClipsAI consumes ONLY Whisper output** (transcript)
- ✅ **Face Detection is used BY Reframer** (to center video)
- ✅ **Speaker Detection is used BY Metadata Assembler** (to label speakers)
- ✅ **All 3 (Whisper, Face, Speaker) run in PARALLEL** (faster)

**Data Flow:**
```
Whisper → ClipsAI → FFmpeg → Reframer (+ Face Detection) → Output
                             ↓
                    Speaker Detection → Metadata
```

Not:
```
Whisper → Face + Speaker → ClipsAI (WRONG)
```

---

## Code Architecture Pattern

```python
class VideoProcessingPipeline:
    def process(self, video_path: str, job_id: str):
        # Phase 1: Parallel gathering
        transcript = self._transcribe(video_path)      # Whisper
        face_pos = self._detect_faces(video_path)      # Face Detection
        speakers = self._detect_speakers(video_path)   # Speaker Detection
        
        # Phase 2: Analysis (only uses transcript)
        clips = self._analyze_clips(transcript)        # ClipsAI (NO face/speaker input)
        
        # Phase 3: Cut (only uses clips info)
        cut_files = self._cut_videos(video_path, clips) # FFmpeg (NO face/speaker)
        
        # Phase 4: Reframe (only uses face positions)
        reframed = self._reframe_clips(cut_files, face_pos) # Reframer (NO speaker)
        
        # Phase 5: Combine (all sources)
        final = self._assemble(clips, cut_files, speakers, face_pos) # Metadata
        
        return final
```

**Key:** Each component is INDEPENDENT, uses ONLY what it needs, no unnecessary dependencies.

