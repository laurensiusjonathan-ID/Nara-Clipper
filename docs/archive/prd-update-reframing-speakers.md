# PRD Update: Video Reframing & Speaker Detection

## Problem Statement

**Current PRD limitation:**
- Input video: 16:9 landscape (podcast/interview standard)
- Output needed: 9:16 vertical (TikTok, YouTube Shorts, Instagram Reels)
- No mention: How to center speaker's face automatically

**User expectation:**
- Upload 16:9 video → Auto-convert to 9:16 with speaker centered
- No manual cropping needed
- Ready to post langsung

---

## Solution: 2 Features to Add

### Feature A: Intelligent Video Reframing (16:9 → 9:16)

**What it does:**
```
Input: podcast.mp4 (16:9 landscape, 1920x1080)
  ↓
Process:
  1. Detect speaker face position
  2. Calculate optimal crop for 9:16 format
  3. Keep speaker centered (not cut off)
  4. Apply smooth zoom/pan if needed
  5. Maintain audio quality
  ↓
Output: podcast_clip_001_9x16.mp4 (9:16 vertical, 1080x1920)
```

**Technical Implementation:**

Option 1: Using **Face Detection + OpenCV** (Recommended)
```python
from ultralytics import YOLO  # YOLOv8 - face detection
import cv2
import numpy as np

class VideoReframer:
    def __init__(self):
        self.model = YOLO('yolov8n-face.pt')  # Pre-trained face detector
        
    def reframe_video(self, 
                      input_path: str, 
                      output_path: str,
                      target_ratio: str = "9:16") -> str:
        """
        Reframe video from 16:9 to 9:16 with speaker centered
        
        Args:
            input_path: Source video (16:9)
            output_path: Output path (9:16)
            target_ratio: "9:16" or "4:5" (Instagram)
        
        Returns:
            Path to reframed video
        """
        cap = cv2.VideoCapture(input_path)
        fps = cap.get(cv2.CAP_PROP_FPS)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        
        # Get source dimensions
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))   # 1920
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))  # 1080
        
        # Calculate target dimensions (9:16)
        target_width = int(height * 9/16)  # 607px
        target_height = height              # 1080px
        
        # Detect key frames with faces for optimization
        key_face_positions = self._detect_speaker_positions(
            input_path, 
            sample_frames=10  # Sample every 10% of video
        )
        
        # Setup video writer
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        out = cv2.VideoWriter(output_path, fourcc, fps, 
                             (target_width, target_height))
        
        frame_count = 0
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            
            # For each frame, detect face and crop accordingly
            reframed_frame = self._reframe_single_frame(
                frame,
                target_width,
                target_height,
                key_face_positions
            )
            
            out.write(reframed_frame)
            frame_count += 1
            
            # Progress callback
            progress = (frame_count / total_frames) * 100
            print(f"Reframing... {progress:.1f}%")
        
        cap.release()
        out.release()
        
        return output_path
    
    def _detect_speaker_positions(self, video_path: str, 
                                  sample_frames: int = 10) -> dict:
        """
        Detect face positions at key frames
        Returns: {frame_num: (face_x, face_y, face_width, face_height)}
        """
        cap = cv2.VideoCapture(video_path)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        sample_interval = total_frames // sample_frames
        
        face_positions = {}
        frame_count = 0
        
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            
            # Only process sample frames
            if frame_count % sample_interval == 0:
                # Detect faces using YOLOv8
                results = self.model(frame)
                
                if results[0].boxes:
                    # Get largest face (usually the speaker)
                    largest_box = max(results[0].boxes, 
                                    key=lambda x: x.conf)
                    x1, y1, x2, y2 = largest_box.xyxy[0]
                    
                    face_positions[frame_count] = {
                        'x': float(x1),
                        'y': float(y1),
                        'w': float(x2 - x1),
                        'h': float(y2 - y1),
                        'center_x': float((x1 + x2) / 2)
                    }
            
            frame_count += 1
        
        cap.release()
        return face_positions
    
    def _reframe_single_frame(self, frame, 
                             target_width, target_height,
                             face_positions: dict) -> np.ndarray:
        """
        Crop single frame to 9:16 with face centered
        """
        height, width = frame.shape[:2]
        
        # Estimate face center (interpolate if needed)
        face_center_x = self._estimate_face_center(face_positions, width)
        
        # Calculate crop region centered on face
        # Try to keep face center at 50% horizontally
        crop_left = max(0, int(face_center_x - target_width/2))
        crop_left = min(crop_left, width - target_width)
        crop_right = crop_left + target_width
        
        # Vertical: center or adjust based on face position
        crop_top = 0
        crop_bottom = target_height
        
        # Crop
        cropped = frame[crop_top:crop_bottom, crop_left:crop_right]
        
        # Ensure correct size
        if cropped.shape[1] != target_width or cropped.shape[0] != target_height:
            cropped = cv2.resize(cropped, (target_width, target_height))
        
        return cropped
    
    def _estimate_face_center(self, face_positions: dict, 
                             frame_width: int) -> float:
        """
        Estimate average face center from sample positions
        """
        if not face_positions:
            return frame_width / 2  # Default to center
        
        centers = [pos['center_x'] for pos in face_positions.values()]
        return np.mean(centers)
```

**Dependencies for Reframing:**
```python
# Add to requirements.txt
ultralytics==8.0.0  # YOLOv8 for face detection
opencv-python==4.8.0
torch==2.1.1  # Required by ultralytics
```

---

### Feature B: Speaker Detection & Multi-Speaker Support

**Problem:** Interviews may have 2+ speakers. Need to detect who's speaking when.

**Solution: Pyannote Speaker Diarization**

```python
from pyannote.audio import Pipeline
import json

class SpeakerDetector:
    def __init__(self):
        # Requires HuggingFace token (free tier available)
        self.pipeline = Pipeline.from_pretrained(
            "pyannote/speaker-diarization-3.0",
            use_auth_token=os.getenv("HUGGINGFACE_TOKEN")  # Set via environment variable
        )
    
    def detect_speakers(self, video_path: str) -> dict:
        """
        Detect who's speaking when in video
        
        Returns:
        {
            "speakers": ["Speaker 1", "Speaker 2"],
            "segments": [
                {"start": 0.0, "end": 15.5, "speaker": "Speaker 1"},
                {"start": 15.5, "end": 32.2, "speaker": "Speaker 2"},
                ...
            ]
        }
        """
        diarization = self.pipeline(video_path)
        
        speakers = {}
        segments = []
        speaker_mapping = {}
        speaker_count = 0
        
        for turn, _, speaker in diarization.itertracks(yield_label=True):
            if speaker not in speaker_mapping:
                speaker_mapping[speaker] = f"Speaker {speaker_count + 1}"
                speaker_count += 1
            
            segments.append({
                "start": turn.start,
                "end": turn.end,
                "speaker": speaker_mapping[speaker],
                "duration": turn.end - turn.start
            })
        
        return {
            "speakers": list(speaker_mapping.values()),
            "segments": segments
        }
```

**Configuration:**
```python
REFRAMING_CONFIG = {
    "enabled": True,
    "target_formats": ["9:16", "4:5", "1:1"],  # TikTok, Instagram, Square
    "face_detection_model": "yolov8n-face",
    "face_centering": True,
    
    # Speaker detection
    "speaker_detection": True,
    "max_speakers": 2,  # Optimal for interviews
    "diarization_model": "pyannote/speaker-diarization-3.0"
}

# Format dimensions
VIDEO_FORMATS = {
    "9:16": (1080, 1920),   # TikTok, YouTube Shorts, Instagram Reels
    "4:5": (1080, 1350),    # Instagram Feed
    "1:1": (1080, 1080),    # Square
    "16:9": (1920, 1080),   # Source format (podcast)
}
```

---

## Updated Feature 4 (in PRD)

### Feature 4: Clip Generation & Export (UPDATED)

**Video Output Formats:**

```
Input: 16:9 landscape (podcast source)
  ↓
Process:
  1. Detect speaker face + center point
  2. Generate clips in MULTIPLE formats:
     ├─ 9:16 (TikTok, YouTube Shorts) [RECOMMENDED]
     ├─ 4:5 (Instagram Feed)
     └─ 1:1 (Square for other platforms)
  3. Apply smart reframing (face centered)
  4. Maintain audio quality
  5. Add optional captions
  ↓
Output:
  ├─ clip_001_9x16.mp4 (vertical, face centered)
  ├─ clip_001_4x5.mp4  (portrait, face centered)
  └─ clip_001_1x1.mp4  (square, face centered)
```

**Video Cutting (UPDATED):**

```python
class ClipGeneratorService:
    def generate(self, video_path: str, transcript: dict) -> list:
        """Generate clips with multi-format output"""
        
        # Step 1: Detect moments (existing logic)
        clips = self._detect_moments(transcript)
        
        # Step 2: Detect speaker faces (NEW)
        speaker_data = self.speaker_detector.detect_speakers(video_path)
        face_positions = self.reframer.detect_speaker_positions(video_path)
        
        # Step 3: Cut video untuk setiap format (UPDATED)
        results = []
        
        for clip in clips:
            # Generate dalam multiple formats
            clip_files = self._cut_video_multi_format(
                video_path,
                clip["start"],
                clip["end"],
                speaker_data=speaker_data,
                face_positions=face_positions
            )
            
            results.append({
                "clip_id": clip["clip_id"],
                "start": clip["start"],
                "end": clip["end"],
                "duration": clip["duration"],
                "text": clip["text"],
                "quality_score": clip["quality_score"],
                "formats": {
                    "9x16": clip_files["9x16"],      # Primary format
                    "4x5": clip_files["4x5"],        # Secondary
                    "1x1": clip_files["1x1"],        # Alternative
                },
                "speakers": speaker_data["speakers"],  # Who's speaking
                "speaker_segments": self._get_clip_speakers(
                    clip["start"], clip["end"], 
                    speaker_data["segments"]
                )
            })
        
        return results
    
    def _cut_video_multi_format(self, video_path: str,
                               start: float, end: float,
                               speaker_data: dict,
                               face_positions: dict) -> dict:
        """Cut video in 16:9 THEN reframe to multiple formats"""
        
        output_files = {}
        
        # Step 1: Cut original 16:9 first (fast)
        temp_16x9 = f"temp_{start}_{end}_16x9.mp4"
        self._cut_video_ffmpeg(video_path, start, end, temp_16x9)
        
        # Step 2: Reframe to different formats
        reframer = VideoReframer()
        
        for format_key, (width, height) in VIDEO_FORMATS.items():
            if format_key == "16:9":
                output_files["16x9"] = temp_16x9
            else:
                output_path = f"clips/clip_{start}_{end}_{format_key}.mp4"
                reframer.reframe_video(
                    temp_16x9,
                    output_path,
                    target_ratio=format_key
                )
                output_files[format_key] = output_path
        
        return output_files
    
    def _cut_video_ffmpeg(self, video_path: str,
                         start: float, end: float,
                         output_path: str):
        """Fast cut using FFmpeg (codec copy, no re-encode)"""
        cmd = [
            "ffmpeg",
            "-i", video_path,
            "-ss", str(start),
            "-to", str(end),
            "-c", "copy",  # No re-encoding = FAST
            "-y",
            output_path
        ]
        subprocess.run(cmd, check=True, capture_output=True)
    
    def _get_clip_speakers(self, clip_start: float, clip_end: float,
                          speaker_segments: list) -> list:
        """Get which speakers appear in this clip"""
        speakers_in_clip = set()
        
        for seg in speaker_segments:
            # Check if segment overlaps with clip
            if seg["start"] < clip_end and seg["end"] > clip_start:
                speakers_in_clip.add(seg["speaker"])
        
        return list(speakers_in_clip)
```

---

## Updated Feature 5: Progress Tracking (UPDATED)

**Status States (UPDATED):**

```
1. `idle` - Waiting for input
2. `downloading` - Downloading video from URL
3. `transcribing` - Running Whisper
4. `detecting_speakers` - Running Pyannote (NEW)
5. `analyzing` - Running ClipsAI moment detection
6. `detecting_faces` - Face detection for reframing (NEW)
7. `generating` - Creating video clips (multi-format) (UPDATED)
8. `reframing` - Converting 16:9 → 9:16 + other formats (NEW)
9. `complete` - All done
10. `error` - Error occurred
```

**Progress Display (UPDATED):**

```
Status: Generating clips... [████████████░░░░░] 72%
  ├─ Detected speakers: 2 (Host, Guest)
  ├─ Face detection: ✅
  ├─ Generating 9:16 format... 45% done
  ├─ Generating 4:5 format... 30% done
  └─ Generating 1:1 format... 15% done
```

---

## Updated UI Display (Feature 4)

**Clips List (UPDATED):**

```
┌────────────────────────────────────────────┐
│ ✂️ Generated Clips: 8                       │
├────────────────────────────────────────────┤
│ Clip 1 (25s) - Quality: 8.2/10             │
│ Speakers: Host, Guest                      │
│                                            │
│ Available Formats:                         │
│ ☑ 9:16 (TikTok)     [1080x1920]           │
│ ☑ 4:5 (Instagram)   [1080x1350]           │
│ ☑ 1:1 (Square)      [1080x1080]           │
│                                            │
│ Face Detection: ✅ Host centered            │
│ [Download All] [Download Selected Formats] │
│                                            │
├────────────────────────────────────────────┤
│ Clip 2 (33s) - Quality: 9.1/10             │
│ Speakers: Host                             │
│ [Same format options]                      │
└────────────────────────────────────────────┘
```

---

## Updated Dependencies

**Add to requirements.txt:**

```
# Existing
flask==3.0.0
flask-cors==4.0.0
openai-whisper==20250106
yt-dlp==2025.01.06
ffmpeg-python==0.2.1
clipsai==0.2.0
numpy==1.26.4
scipy==1.11.4
librosa==0.10.0
torch==2.1.1
torchaudio==2.1.1

# NEW: For reframing & speaker detection
ultralytics==8.0.0           # YOLOv8 face detection
opencv-python==4.8.0        # Video processing
pyannote-audio==3.0.0        # Speaker diarization
huggingface-hub==0.19.0      # For pyannote models
```

---

## Updated Configuration

**`config.py` (UPDATED):**

```python
# Video processing
MIN_CLIP_DURATION = 15          # seconds
MAX_CLIP_DURATION = 120         # seconds
SUPPORTED_FORMATS = ['mp4', 'mov', 'avi', 'mkv', 'webm']
MAX_FILE_SIZE = 5 * 1024**3     # 5GB

# Whisper
WHISPER_MODEL = "base"
WHISPER_LANGUAGE = "id"

# ClipsAI
TOPIC_SHIFT_THRESHOLD = 0.65
IMPORTANCE_THRESHOLD = 0.6

# NEW: Video Reframing
REFRAMING_ENABLED = True
TARGET_FORMATS = ["9:16", "4:5", "1:1"]  # Multi-format output
FACE_DETECTION_MODEL = "yolov8n-face"
FACE_CENTERING = True

# NEW: Speaker Detection
SPEAKER_DETECTION_ENABLED = True
MAX_SPEAKERS = 2  # Optimal for interviews
DIARIZATION_MODEL = "pyannote/speaker-diarization-3.0"

# Video format dimensions
VIDEO_FORMATS = {
    "16:9": (1920, 1080),   # Source (podcast)
    "9:16": (1080, 1920),   # TikTok, YouTube Shorts
    "4:5": (1080, 1350),    # Instagram Feed
    "1:1": (1080, 1080),    # Square
}

# Paths
DOWNLOAD_DIR = "downloads/"
CLIPS_DIR = "clips/"
TEMP_DIR = "temp/"
LOGS_DIR = "logs/"

# Server
HOST = "127.0.0.1"
PORT = 5000
DEBUG = False
```

---

## Implementation Impact (on PRD timeline)

**Phase 2 Backend Development (Day 2-3) - UPDATED:**

Add to Sprint 3:
```
**Sprint 3: Video Processing & Speaker Detection**
- [ ] Integrate VideoReframer class
- [ ] Integrate SpeakerDetector (Pyannote)
- [ ] Update ClipGeneratorService._cut_video_multi_format()
- [ ] Test reframing quality on sample videos
- [ ] Test speaker detection accuracy
```

**Phase 4: Building Installer (Day 5) - UPDATED:**

Add requirement:
```
PyInstaller additional flags:
  --hidden-import ultralytics
  --hidden-import pyannote
  --hidden-import huggingface_hub
```

---

## Performance Considerations

**Processing time addition (for 60-min podcast):**

```
Existing pipeline:
  Whisper: 8-10 min
  ClipsAI: 30 sec
  FFmpeg cutting: 3 min
  TOTAL: ~12 minutes

NEW pipeline (with reframing):
  Whisper: 8-10 min
  Speaker detection: 2 min (runs parallel)
  ClipsAI: 30 sec
  Face detection: 2 min (sampled frames, fast)
  FFmpeg cutting 16:9: 2 min
  Reframing (3 formats): 5 min (CV processing)
  TOTAL: ~18-20 minutes
```

**Optimization:**
- Face detection: Sample every 5 seconds (not every frame)
- Reframing: Use GPU if available (5-10x faster)
- Speaker detection: Run in parallel with transcription

---

## Why This Matters for Your Product

**Without reframing:**
- User uploads 16:9 podcast
- Gets 16:9 clips output
- User must manually crop to 9:16 for TikTok
- Time consuming, not professional

**With reframing (NEW):**
- User uploads 16:9 podcast
- Gets instant 9:16, 4:5, 1:1 outputs
- Face automatically centered
- Ready to post instantly
- **Super competitive vs OpusClip**

---

## Next Steps for Developer

1. Install dependencies: `pip install ultralytics opencv-python pyannote-audio`
2. Download face detection model: `yolo task=detect mode=predict model=yolov8n-face.pt`
3. Get HuggingFace token (free): https://huggingface.co/settings/tokens
4. Implement `VideoReframer` class
5. Implement `SpeakerDetector` class
6. Update `ClipGeneratorService`
7. Test with sample interview video

