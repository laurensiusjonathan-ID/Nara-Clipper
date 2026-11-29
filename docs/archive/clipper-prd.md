# PRD: Video Clipper for Podcast & Interview

**Version:** 1.0  
**Last Updated:** January 6, 2026  
**Status:** Ready for Development  

---

## 1. Executive Summary

**Product Name:** Video Clipper  
**Target Users:** Podcast creators, interview hosts, content creators  
**Core Value:** Auto-generate short viral clips from long-form podcast/interview videos in minutes, fully offline

**Key Differentiator:** 
- 100% free (no API keys needed)
- Runs completely offline after first setup
- Specifically optimized for podcast & interview format
- One-click installer for Windows

---

## 2. Product Overview

### 2.1 What is Video Clipper?

A desktop application that automatically detects key moments in podcast/interview videos and generates optimized short clips ready for social media (TikTok, YouTube Shorts, Instagram Reels).

**Workflow:**
1. User provides video (file path or YouTube/podcast URL)
2. App downloads video if needed
3. Automatic transcription using OpenAI Whisper
4. Intelligent moment detection using ClipsAI algorithm
5. Generate multiple clips with optimized cuts
6. User reviews and exports final clips

### 2.2 Problem Statement

**Current state:**
- Podcast creators spend 2-4 hours manually cutting clips per episode
- OpusClip costs $19-300/month
- Other solutions require API keys or internet connectivity during processing
- No optimal solution for podcast-specific workflow

**Solution:**
- Automated clip generation in 5-10 minutes
- Zero ongoing cost after setup
- Works offline (privacy-first)
- Optimized UX for podcast/interview format

---

## 3. Features & Requirements

### 3.1 Core Features (MVP)

#### Feature 1: Video Input
**Requirement:** Accept video from 2 sources

**Input Method 1: Local File**
- File picker dialog (Windows native)
- Supported formats: MP4, MOV, AVI, MKV, WebM
- Max file size: 5GB (Windows storage limit)
- Display: "Select video file..."

**Input Method 2: URL Download**
- Accept YouTube, Spotify, podcast platform URLs
- Auto-download using yt-dlp library
- Show download progress: % downloaded
- Supported: YouTube, Spotify Podcast, TikTok, Dailymotion, etc.
- Download to: `./downloads/` folder

**UI Component:**
```
┌─────────────────────────────┐
│ 🎬 Video Input              │
│                             │
│ [📁 Choose File]  [🔗 URL]  │
│                             │
│ Or drag & drop video here   │
└─────────────────────────────┘
```

---

#### Feature 2: Automatic Transcription
**Requirement:** Convert video audio to text with timestamps

**Technical Details:**
- Model: OpenAI Whisper (base model - 140MB)
- Language: Auto-detect, with option to set to Indonesian
- Accuracy: ~97%
- Output format: JSON with segments (timestamp + text)
- Processing: Local (fully offline after model download)

**Whisper Output Example:**
```json
{
  "text": "full transcript here",
  "language": "id",
  "segments": [
    {
      "id": 0,
      "seek": 0,
      "start": 0.0,
      "end": 2.5,
      "text": " Halo, selamat datang"
    },
    {
      "id": 1,
      "seek": 0,
      "start": 2.5,
      "end": 5.2,
      "text": " di channel saya"
    }
  ]
}
```

**UI Display:**
```
┌─────────────────────────────────┐
│ 📝 Transcript                   │
├─────────────────────────────────┤
│ [00:00] Halo, selamat datang    │
│ [00:02] di channel saya         │
│ [00:05] hari ini kita akan...   │
│                                 │
│ [Auto-scroll while processing]  │
└─────────────────────────────────┘
```

---

#### Feature 3: Intelligent Moment Detection
**Requirement:** Automatically detect interesting moments from transcript

**Detection Criteria (Podcast-optimized):**
1. **Topic Shifts:** Detect when speaker changes main topic
2. **Emphasis Phrases:** Identify emphatic statements ("This is important", "Listen to this")
3. **Story Segments:** Detect narrative beginnings and endings
4. **Question-Answer Pairs:** Separate Q&A sequences
5. **Call-to-Action:** Identify CTAs at segment ends

**Algorithm (ClipsAI-based):**
```
Input: Transcript segments
  ↓
1. Tokenize sentences
2. Calculate importance score per sentence:
   - Length (longer = more important)
   - Sentiment (strong emotion = more important)
   - Keyword matching (predefined podcast keywords)
3. Detect topic boundaries:
   - Calculate semantic similarity between consecutive sentences
   - If similarity drop > threshold = topic shift
4. Generate clip candidates:
   - Group consecutive high-importance sentences
   - Enforce min duration (15 seconds) and max duration (120 seconds)
5. Score clips by quality:
   - Topic coherence
   - Engagement potential
   - Length optimization
  ↓
Output: Ranked list of clip candidates
```

**Configuration:**
```python
CLIP_CONFIG = {
    "min_duration": 15,      # minimum 15 seconds
    "max_duration": 120,     # maximum 120 seconds
    "num_clips": None,       # auto-detect, no hard limit
    "language": "id",        # Indonesian optimization
    "topic_shift_threshold": 0.65,  # 0-1 scale
    "importance_threshold": 0.6,    # 0-1 scale
}
```

**Output Example:**
```json
[
  {
    "clip_id": 1,
    "start": 0.0,
    "end": 25.3,
    "duration": 25.3,
    "text": "Halo selamat datang...",
    "quality_score": 0.82,
    "reason": "Intro segment + strong engagement"
  },
  {
    "clip_id": 2,
    "start": 25.3,
    "end": 58.2,
    "duration": 32.9,
    "text": "Hari ini kita membahas...",
    "quality_score": 0.91,
    "reason": "Topic shift + main content"
  }
]
```

---

#### Feature 4: Clip Generation & Export
**Requirement:** Create actual video files from detected moments

**Video Cutting:**
- Tool: FFmpeg
- Method: `ffmpeg -i input.mp4 -ss START -to END -c copy output.mp4`
- Copy codec (no re-encoding, fast)
- Output format: MP4 (H.264 + AAC)
- Output location: `./clips/` folder

**Naming Convention:**
```
{original_name}_clip_{clip_number}_{start_time}_{end_time}.mp4

Example: podcast_ep1_clip_001_00_25_00_52.mp4
```

**Export Options:**
1. **Export All:** Generate all clips at once
2. **Export Selected:** User selects specific clips
3. **Batch Export:** Queue multiple videos for processing

**UI Display:**
```
┌──────────────────────────────────┐
│ ✂️ Generated Clips: 8             │
├──────────────────────────────────┤
│ ☐ Clip 1 (25s) - Quality: 8.2/10│
│ ☐ Clip 2 (33s) - Quality: 9.1/10│
│ ☑ Clip 3 (42s) - Quality: 7.8/10│
│ ☐ Clip 4 (28s) - Quality: 8.5/10│
│                                  │
│ [Export All] [Export Selected]   │
│                                  │
│ Output folder: C:\clips\         │
└──────────────────────────────────┘
```

---

#### Feature 5: Progress Tracking & Status
**Requirement:** Real-time feedback on processing status

**Status States:**
1. `idle` - Waiting for input
2. `downloading` - Downloading video from URL
3. `transcribing` - Running Whisper
4. `analyzing` - Running ClipsAI moment detection
5. `generating` - Creating video clips
6. `complete` - All done
7. `error` - Error occurred

**Progress Display:**
```
Status: Transcribing... [████████░░░░░] 65%
ETA: ~2 minutes remaining
```

**Error Handling:**
- Display user-friendly error message
- Log full error to `./logs/error.log`
- Option to retry or contact support
- Email for support: contact@videoclipper.local

---

### 3.2 Secondary Features (Post-MVP)

#### Feature 6: Transcript Editing
- Allow user to edit transcript text
- Manual clip boundary adjustment (drag-drop timeline)
- Mark text as "skip this" or "highlight this"

#### Feature 7: Custom Captions
- Auto-generated captions with Whisper
- Font customization
- Position adjustment
- Color customization

#### Feature 8: Batch Processing
- Queue multiple videos
- Process in background
- Notification when done

#### Feature 9: Analytics
- Track clips generated per day/week/month
- Most common clip lengths
- Success rate (clips actually used)

---

## 4. Technical Architecture

### 4.1 Technology Stack

```
┌─────────────────────────────────────────────────┐
│                 FRONTEND (UI)                    │
│         Flask + Jinja2 Templates                │
│         (HTML + CSS + Vanilla JS)               │
└────────────────┬────────────────────────────────┘
                 │
┌────────────────┴────────────────────────────────┐
│           BACKEND (Business Logic)              │
│              Flask (Python)                     │
│  - REST API endpoints                           │
│  - Job management & threading                   │
│  - File upload/download handling                │
└────────────────┬────────────────────────────────┘
                 │
┌────────────────┴────────────────────────────────┐
│         PYTHON WORKER PROCESSES                 │
│  ┌────────────────────────────────────────────┐ │
│  │ 1. Transcription (Whisper)                │ │
│  │ 2. Moment Detection (ClipsAI)             │ │
│  │ 3. Video Cutting (FFmpeg)                 │ │
│  │ 4. Download Handler (yt-dlp)             │ │
│  └────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────┘
                 │
┌────────────────┴────────────────────────────────┐
│         LOCAL FILE SYSTEM                       │
│  ├── downloads/          (input videos)         │
│  ├── clips/              (output clips)         │
│  ├── temp/               (temp files)           │
│  ├── logs/               (error logs)           │
│  └── models/             (ML models cache)      │
└─────────────────────────────────────────────────┘
```

### 4.2 Component Breakdown

#### Component 1: Flask Backend (`main.py`)
**Purpose:** HTTP server + job management

**Key Responsibilities:**
- Serve HTML/CSS/JS to browser
- Handle file uploads
- Manage video download requests
- Track job status (processing state)
- Return clips metadata

**Endpoints:**
```
GET  /                        → Serve index.html
POST /api/upload              → Upload video file
POST /api/download-video      → Download video from URL
GET  /api/status/<job_id>     → Get processing status
GET  /api/clips/<job_id>      → Get generated clips
GET  /download/<filename>     → Download clip file
```

**Dependencies:**
```python
flask==3.0.0
flask-cors==4.0.0
python-dotenv==1.0.0
```

---

#### Component 2: Transcription Service (`transcribe.py`)
**Purpose:** Convert audio to text using Whisper

**Key Class:**
```python
class TranscribeService:
    def __init__(self, model_name="base"):
        # Load Whisper model (once, cached)
        
    def transcribe(self, video_path: str) -> dict:
        # Return JSON: {text, segments: [{id, start, end, text}]}
        
    def set_language(self, lang_code: str):
        # Set language (e.g., "id" for Indonesian)
```

**Dependencies:**
```python
openai-whisper==20250106
numpy==1.26.4
```

**Model Sizes:**
```
tiny:   39MB  (fast, low accuracy)
base:   140MB (recommended) → 97% accuracy
small:  466MB
medium: 1.5GB (high accuracy, slow)
large:  2.9GB
```

---

#### Component 3: Clip Generator (`clip_generator.py`)
**Purpose:** Detect moments and generate clips

**Key Classes:**
```python
class ClipGeneratorService:
    def generate(self, video_path: str, transcript: dict) -> list:
        # Analyze transcript
        # Detect interesting moments
        # Generate list of clip candidates
        
    def _detect_moments(self, transcript: dict) -> list:
        # Algorithm: detect topic shifts, emphasis, importance
        
    def _cut_video(self, video_path: str, start: float, end: float, output_path: str):
        # Use FFmpeg to cut video
```

**Dependencies:**
```python
clipsai==0.2.0
ffmpeg-python==0.2.1
```

---

#### Component 4: Video Downloader (`downloader.py`)
**Purpose:** Download videos from URLs

**Key Class:**
```python
class VideoDownloader:
    def download(self, url: str, filename: str = None) -> str:
        # Download video using yt-dlp
        # Return local path
        # Support YouTube, Spotify, TikTok, etc.
```

**Dependencies:**
```python
yt-dlp==2025.01.06
```

---

#### Component 5: Frontend (`templates/index.html` + CSS + JS)
**Purpose:** User interface

**Key Sections:**
1. Video input (file picker + URL input)
2. Processing progress bar
3. Transcript viewer
4. Clips list with preview
5. Export controls

**Technologies:**
- HTML5
- CSS3 (Grid/Flexbox for responsive)
- Vanilla JavaScript (fetch API)
- No React/Vue needed (keep it simple)

---

### 4.3 Data Flow

```
┌─────────────────────────────────────────────────────────────┐
│ USER FLOW                                                   │
└─────────────────────────────────────────────────────────────┘

1. USER OPENS APP
   ↓
   Windows: Start Menu → "Video Clipper"
   ↓
   System: python main.py (auto-start)
   ↓
   Browser: http://localhost:5000 (auto-open)
   ↓
   UI: Shows upload interface

2. USER INPUTS VIDEO
   ↓
   Option A: Click "Choose File"
   │         File dialog → Select MP4
   │         POST /api/upload
   │
   Option B: Paste URL
            Paste YouTube link
            POST /api/download-video
   ↓
   Backend: Create job_id (UUID)
   ↓
   Return: job_id to frontend

3. FRONTEND MONITORS PROGRESS
   ↓
   Loop every 1 second: GET /api/status/{job_id}
   ↓
   Backend returns: {status: "transcribing", progress: 45}
   ↓
   UI updates: Progress bar, status text

4. BACKEND STARTS BACKGROUND TASK
   ↓
   Thread 1: Download (if URL)
   │         downloader.download(url)
   │
   Thread 2: Transcribe
            transcribe.transcribe(video_path)
            → Save to temp/job_id/transcript.json
   │
   Thread 3: Generate clips
            clip_generator.generate(video_path, transcript)
            → Save to temp/job_id/clips.json
   │
   Thread 4: Cut videos
            For each clip:
              ffmpeg -i input -ss START -to END output.mp4
            → Save to clips/clip_001.mp4
   ↓
   Mark status: complete

5. FRONTEND DISPLAYS RESULTS
   ↓
   GET /api/clips/{job_id}
   ↓
   Backend returns: [{id, start, end, duration, text, quality_score}]
   ↓
   UI renders: List of clips with quality badges

6. USER EXPORTS CLIPS
   ↓
   Click "Export All" or "Export Selected"
   ↓
   POST /api/export {selected_clips: [1, 3, 5]}
   ↓
   Backend moves from temp/ to clips/ (permanent)
   ↓
   Show: "✅ 3 clips exported to C:\clips\"
   ↓
   User opens file explorer → Downloads clips

7. USER PLAYS/SHARES CLIPS
   ↓
   Open C:\clips\ folder
   ↓
   Find: clip_001.mp4, clip_002.mp4, etc.
   ↓
   Upload to TikTok / YouTube Shorts / Instagram
```

### 4.4 File Structure

```
VideoClipper/
├── main.py                    # Flask server entry point
├── requirements.txt           # Python dependencies
├── config.py                  # Configuration (paths, timeouts)
├── utils.py                   # Utilities (logging, path handling)
│
├── services/                  # Business logic
│   ├── __init__.py
│   ├── transcribe.py          # Whisper wrapper
│   ├── clip_generator.py      # ClipsAI wrapper
│   └── downloader.py          # yt-dlp wrapper
│
├── templates/                 # Frontend (Jinja2)
│   └── index.html             # Main UI
│
├── static/                    # Static assets
│   ├── css/
│   │   └── style.css          # Main styles
│   └── js/
│       └── app.js             # Frontend logic
│
├── logs/                      # Error logs (auto-created)
│   └── error.log
│
├── downloads/                 # Downloaded videos (auto-created)
├── clips/                     # Output clips (auto-created)
└── temp/                      # Temp processing files (auto-created)
```

---

## 5. Implementation Workflow

### 5.1 Phase 1: Setup & Environment (Day 1)

**Tasks:**
1. Create Python virtual environment
2. Install dependencies
3. Verify FFmpeg installation
4. Verify Whisper model download

**Checklist:**
- [ ] `python -m venv venv` created
- [ ] `pip install -r requirements.txt` successful
- [ ] `ffmpeg -version` works in terminal
- [ ] `python -c "import whisper; whisper.load_model('base')"` downloads model

---

### 5.2 Phase 2: Backend Development (Day 2-3)

**Sprint 1: Core Flask Setup**
- [ ] Create `main.py` with basic Flask app
- [ ] Setup route: `GET /`
- [ ] Setup route: `POST /api/upload`
- [ ] Setup route: `GET /api/status/<job_id>`
- [ ] Test with Postman

**Sprint 2: Python Workers**
- [ ] Create `transcribe.py` with TranscribeService
- [ ] Create `clip_generator.py` with ClipGeneratorService
- [ ] Create `downloader.py` with VideoDownloader
- [ ] Test each independently with sample video

**Sprint 3: Job Management**
- [ ] Implement background threading
- [ ] Implement job state management
- [ ] Setup error handling & logging
- [ ] Test end-to-end with sample video

---

### 5.3 Phase 3: Frontend Development (Day 3-4)

**Sprint 1: HTML Structure**
- [ ] Create `templates/index.html`
- [ ] Layout: upload section, progress, transcript, clips list
- [ ] Add form inputs and buttons

**Sprint 2: Styling**
- [ ] Create `static/css/style.css`
- [ ] Professional, clean UI design
- [ ] Responsive design (works on 1920x1080 minimum)
- [ ] Dark mode support (optional)

**Sprint 3: JavaScript Interactivity**
- [ ] Create `static/js/app.js`
- [ ] File upload handler
- [ ] URL input handler
- [ ] Progress polling
- [ ] Clips display & download

**Sprint 4: Integration Testing**
- [ ] Upload local video → check transcript
- [ ] Paste YouTube URL → check download
- [ ] Verify clip generation
- [ ] Verify file exports

---

### 5.4 Phase 4: Building Installer (Day 5)

**Tasks:**
1. Create `pyinstaller_config.spec`
2. Build executable: `pyinstaller clipper.spec`
3. Create installer script
4. Test on clean Windows machine
5. Package for distribution

**Output:**
```
VideoClipper-Setup.exe (200-300 MB)
├── Includes: All dependencies
├── Includes: FFmpeg binary
├── First run: Auto-download Whisper model (1.4GB)
└── Create: Desktop shortcut + Start Menu entry
```

---

## 6. Installation & Setup Guide (For End User)

### 6.1 System Requirements

**Minimum:**
- Windows 10/11 (64-bit)
- 4GB RAM (8GB recommended)
- 3GB free disk space (for models + temp files)
- Internet (first-time setup only, then fully offline)

**Hardware Acceleration (Optional):**
- NVIDIA GPU: Whisper 5x faster
- But: CPU-only also works fine

### 6.2 Installation Steps

```
1. Download: VideoClipper-Setup.exe
2. Double-click installer
3. Accept terms
4. Choose installation folder (default: C:\Program Files\VideoClipper)
5. Wait for installation (~2 minutes)
6. Finish
7. (First launch only)
   - App opens browser: localhost:5000
   - Shows "Downloading Whisper model..." (~10-15 minutes)
   - "Setup complete!"
8. (Subsequent launches)
   - Click "Video Clipper" in Start Menu
   - Browser opens instantly
   - Ready to use!
```

### 6.3 First-Time Setup Flow

```
App Start
  ↓
Check: Is Whisper model downloaded?
  ├─ YES → Load UI, ready to process
  └─ NO → Show download dialog
         Download whisper/base model (~1.4GB)
         Show progress: [████████░░░░] 65% (800MB / 1.4GB)
         Save to: C:\Users\[username]\AppData\Local\openai-whisper\
         Show "Setup complete! App is ready to use"
         Load UI
```

---

## 7. Testing & QA

### 7.1 Test Cases

**Test 1: File Upload**
```
Input: podcast_ep1.mp4 (60 minutes, 500MB)
Expected Output:
  - File uploaded successfully
  - Transcription starts automatically
  - Shows "Transcribing... 45%"
  - Completes in ~8 minutes (Whisper base)
  - Transcript displays with timestamps
Pass Criteria: Transcript matches audio content ±95%
```

**Test 2: URL Download**
```
Input: https://youtu.be/dQw4w9WgXcQ
Expected Output:
  - Download starts
  - Progress shown: "Downloading... 65%"
  - Video saves to downloads/ folder
  - Transcription starts automatically
Pass Criteria: Video downloads correctly, transcription accurate
```

**Test 3: Clip Generation**
```
Input: 60-minute podcast transcript
Expected Output:
  - Detects 8-12 clip candidates
  - Each clip 15-120 seconds
  - Quality scores displayed
  - FFmpeg creates actual .mp4 files
Pass Criteria:
  - All clips play correctly
  - Audio/video sync maintained
  - No corruption
```

**Test 4: Error Handling**
```
Scenario 1: Invalid video file
Expected: Show "Invalid video format. Supported: MP4, MOV, AVI, MKV"

Scenario 2: Network error during download
Expected: Show "Download failed. Please check internet connection"

Scenario 3: Disk space full
Expected: Show "Not enough disk space. Need 2GB free"
```

### 7.2 Performance Benchmarks

| Task | Machine | Time |
|------|---------|------|
| Whisper (60-min podcast) | CPU (i5) | 8-10 min |
| Whisper (60-min podcast) | GPU (RTX 3060) | 1-2 min |
| ClipsAI (moment detection) | CPU | 30 sec |
| FFmpeg (clip cutting) | Any | 30 sec per clip |
| Total (60-min podcast) | CPU | ~10 minutes |

---

## 8. Dependencies & Libraries

### 8.1 Python Dependencies

```
# requirements.txt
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
```

### 8.2 System Dependencies

```
FFmpeg 7.0+ (auto-bundled with installer)
  - For video cutting/encoding
  - Works on Windows, Mac, Linux
```

### 8.3 License Compliance

```
flask - BSD 3-Clause
whisper - MIT
yt-dlp - Unlicense (public domain)
ffmpeg - LGPL/GPL (check licensing)
clipsai - MIT
```

---

## 9. Deployment & Distribution

### 9.1 Build Process

```bash
# 1. Create standalone executable
pyinstaller --onefile \
    --add-data "templates:templates" \
    --add-data "static:static" \
    --hidden-import whisper \
    --hidden-import clipsai \
    --hidden-import torch \
    --windowed \
    --icon "icon.ico" \
    --name "VideoClipper" \
    main.py

# Output: dist/VideoClipper.exe (~200MB)

# 2. Create installer using NSIS or PyInstaller MSI
# Output: VideoClipper-Setup.exe (~100MB)

# 3. Sign executable with certificate (optional)
# For professional distribution
```

### 9.2 Distribution Channels

```
1. Direct download from website
   - User downloads VideoClipper-Setup.exe
   - Runs installer
   
2. GitHub Releases (optional)
   - Host .exe files on GitHub
   - Easy updates
   
3. Microsoft Store (future)
   - Requires certificate signing
   - Better trust/discoverability
```

---

## 10. Future Roadmap

### Phase 2 (Month 2):
- [ ] Batch processing (multiple videos)
- [ ] Custom caption styling
- [ ] Clip preview player

### Phase 3 (Month 3):
- [ ] Cloud sync backup (optional)
- [ ] Analytics dashboard
- [ ] Export presets (for TikTok, YouTube Shorts, etc.)

### Phase 4 (Month 4):
- [ ] Upgrade to Tauri (native performance)
- [ ] MacOS version
- [ ] Linux version

### Phase 5+ (Monetization):
- [ ] Pro subscription ($5-10/month)
- [ ] Features: Batch processing, priority queue, white-label
- [ ] API access for integration

---

## 11. Success Metrics

### KPIs:
- **Clip Generation Accuracy:** Target 85%+ quality
- **Processing Speed:** 60-min video in <15 minutes
- **User Satisfaction:** 4.5+ stars on review sites
- **Bug Rate:** <1 critical bug per 100 downloads

### Feedback Loop:
- Collect error logs automatically
- User surveys after first use
- Beta tester feedback (closed group)

---

## 12. Support & Documentation

### 12.1 User Support
- Email: support@videoclipper.local
- FAQ: Built into app
- Video tutorials: (optional) YouTube channel

### 12.2 Documentation
- Setup guide (in-app wizard)
- Troubleshooting guide
- Best practices (podcast vs interview vs other formats)
- FAQ for common issues

### 12.3 Error Reporting
- All errors logged to `./logs/error.log`
- User can share logs with support team
- Automatic crash reports (optional)

---

## 13. Appendix

### A. Configuration Reference

**`config.py`:**
```python
# Video processing
MIN_CLIP_DURATION = 15          # seconds
MAX_CLIP_DURATION = 120         # seconds
SUPPORTED_FORMATS = ['mp4', 'mov', 'avi', 'mkv', 'webm']
MAX_FILE_SIZE = 5 * 1024**3     # 5GB

# Whisper
WHISPER_MODEL = "base"          # tiny, base, small, medium, large
WHISPER_LANGUAGE = "id"         # Indonesian default

# ClipsAI
TOPIC_SHIFT_THRESHOLD = 0.65    # 0-1 scale
IMPORTANCE_THRESHOLD = 0.6      # 0-1 scale

# Paths
DOWNLOAD_DIR = "downloads/"
CLIPS_DIR = "clips/"
TEMP_DIR = "temp/"
LOGS_DIR = "logs/"

# Server
HOST = "127.0.0.1"
PORT = 5000
DEBUG = False                   # False in production
```

### B. Error Codes

```
E001: Invalid video format
E002: Video file not found
E003: Out of disk space
E004: Whisper model download failed
E005: FFmpeg not installed
E006: Network error (download)
E007: Audio encoding error
E008: Memory insufficient
E009: Processing timeout (>30 minutes)
E010: Unknown error (see logs)
```

### C. Sample Command-Line Usage

**For AI builder to test:**
```bash
# Test transcription
python -c "from services.transcribe import TranscribeService; \
    t = TranscribeService(); \
    result = t.transcribe('sample.mp4'); \
    print(result['text'][:100])"

# Test clip generation
python -c "from services.clip_generator import ClipGeneratorService; \
    c = ClipGeneratorService(); \
    clips = c.generate('sample.mp4'); \
    print(f'Generated {len(clips)} clips')"

# Start app
python main.py
# Open browser: http://localhost:5000
```

---

**END OF PRD**

---

## Notes for AI Builder

**Priority Order (Do in this sequence):**
1. Backend: main.py (Flask setup)
2. Services: transcribe.py, clip_generator.py, downloader.py
3. Frontend: index.html, style.css, app.js
4. Integration & testing
5. PyInstaller packaging

**Code Quality:**
- Write type hints (Python 3.9+)
- Add docstrings for all functions
- Handle all exceptions gracefully
- Log errors to file
- Test with 1-hour podcast as reference

**Ready to submit when:**
- ✅ App starts without errors
- ✅ File upload works (local file)
- ✅ URL download works (YouTube link)
- ✅ Transcription completes successfully
- ✅ Clips are generated
- ✅ Clips can be exported and played in media player
- ✅ All errors handled gracefully
