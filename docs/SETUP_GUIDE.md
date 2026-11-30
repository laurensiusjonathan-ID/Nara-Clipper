# 🚀 Video Clipper - Complete Setup Guide

Complete guide to installing and using the Video Clipper from zero to ready to use.

---

## 📋 Table of Contents

1. [System Requirements](#system-requirements)
2. [Pre-Installation Checklist](#pre-installation-checklist)
3. [Step-by-Step Installation](#step-by-step-installation)
4. [First-Time Configuration](#first-time-configuration)
5. [Running the Application](#running-the-application)
6. [Using the Application](#using-the-application)
7. [Troubleshooting](#troubleshooting)
8. [FAQ](#faq)

---

## 📌 System Requirements

### Minimum Requirements:
- **OS:** Windows 10/11 (64-bit), macOS 10.15+, or Linux (Ubuntu 20.04+)
- **Python:** 3.11.x (tested on 3.11.9)
- **RAM:** 8GB minimum (16GB recommended for large videos)
- **Storage:** 10GB free space minimum
  - 500 MB for the application
  - 3 GB for AI models (Whisper, YOLO, Pyannote)
  - 3 GB for PyTorch + CUDA
  - 3.5 GB for working space
- **Processor:** Intel i5 or equivalent
- **Internet:** Needed for:
  - Installing dependencies (first time, ~3 GB download)
  - Downloading AI models (first time)
  - Downloading videos from URLs (optional)

### Recommended (for 5-10x faster processing):
- **NVIDIA GPU** with CUDA support (RTX 3060 or better)
  - 5-10x faster transcription (Whisper)
  - 10x faster face detection (YOLO)
  - 5x faster speaker detection (Pyannote)

---

## ✅ Pre-Installation Checklist

Before starting, make sure you can install the following software:

- [ ] Python 3.11 or newer
- [ ] FFmpeg
- [ ] Git (optional, for cloning the repository)
- [ ] HuggingFace account (free)
- [ ] Admin/sudo access on the computer

---

## 🔧 Step-by-Step Installation

### **STEP 1: Install Python 3.11+**

#### Windows:
1. Download Python from: https://www.python.org/downloads/
2. **IMPORTANT:** Check "Add Python to PATH" during installation
3. Install with default settings
4. Verify the installation:
   ```bash
   python --version
   ```
   Expected output: `Python 3.11.x` or newer

#### macOS:
```bash
# Using Homebrew
brew install python@3.11
```

Verify:
```bash
python3 --version
```

#### Linux (Ubuntu/Debian):
```bash
sudo apt update
sudo apt install python3.11 python3.11-venv python3-pip
```

Verify:
```bash
python3 --version
```

---

### **STEP 2: Install FFmpeg**

FFmpeg is required for video processing.

#### Windows:

**Option A: Using Chocolatey (Recommended)**
```bash
# Install Chocolatey first (if you don't have it)
# Open PowerShell as Administrator and run:
Set-ExecutionPolicy Bypass -Scope Process -Force; [System.Net.ServicePointManager]::SecurityProtocol = [System.Net.ServicePointManager]::SecurityProtocol -bor 3072; iex ((New-Object System.Net.WebClient).DownloadString('https://community.chocolatey.org/install.ps1'))

# Install FFmpeg
choco install ffmpeg
```

**Option B: Manual Installation**
1. Download FFmpeg from: https://www.gyan.dev/ffmpeg/builds/
   - Choose: **ffmpeg-release-essentials.zip**
2. Extract to a folder, e.g. `C:\ffmpeg`
3. Add FFmpeg to PATH:
   - Right-click "This PC" → Properties
   - Advanced system settings → Environment Variables
   - Find "Path" in System variables → Edit
   - Add: `C:\ffmpeg\bin`
   - Click OK on every dialog
4. **Restart Command Prompt/PowerShell**

Verify:
```bash
ffmpeg -version
```

#### macOS:
```bash
brew install ffmpeg
```

Verify:
```bash
ffmpeg -version
```

#### Linux:
```bash
sudo apt install ffmpeg
```

Verify:
```bash
ffmpeg -version
```

---

### **STEP 3: Download Project Files**

#### Option A: Using Git (Recommended)
```bash
# Navigate to your projects folder
cd "path/to/projects"

# Clone (if from GitHub) — the project path looks like: "path/to/nara-clipper"
```

#### Option B: Manual Download
If you already have the files, skip this step.

---

### **STEP 4: Set Up a Python Virtual Environment**

```bash
# Navigate to the project directory
cd "path/to/nara-clipper"

# Create the virtual environment
python -m venv venv
```

**Activate the virtual environment:**

Windows (CMD):
```bash
venv\Scripts\activate
```

Windows (PowerShell):
```bash
venv\Scripts\Activate.ps1
```

macOS/Linux:
```bash
source venv/bin/activate
```

**Verify activation:**
The terminal prompt changes to `(venv) ...`

---

### **STEP 5: Install Python Dependencies**

```bash
# Make sure the venv is activated!
# The terminal should show the (venv) prefix

# Step 5.1: Upgrade pip first
python.exe -m pip install --upgrade pip

# Step 5.2: Install all requirements (includes PyTorch with CUDA)
pip install -r requirements.txt
```

**⚠️ IMPORTANT:**
- This downloads ~3 GB of data (PyTorch + CUDA libraries)
- Make sure your internet connection is stable
- Estimated time: 5-15 minutes depending on the connection

**If you DON'T have an NVIDIA GPU (CPU-only):**
```bash
# Edit requirements.txt, change the line:
# --extra-index-url https://download.pytorch.org/whl/cu118
# To:
# --extra-index-url https://download.pytorch.org/whl/cpu
```

**Expected progress output:**
```
Downloading torch-2.2.0+cu118... (2.7 GB)
Downloading torchaudio-2.2.0+cu118...
Downloading torchvision-0.17.0+cu118...
...
Successfully installed pyannote.audio-3.3.2 ...
```

**Step 5.3: Verify the Installation**
```bash
python -c "import torch; print('PyTorch:', torch.__version__)"
python -c "print('CUDA:', __import__('torch').cuda.is_available())"
python -c "from pyannote.audio import Pipeline; print('Pyannote OK!')"
python -c "import whisper; print('Whisper OK!')"
python -c "from ultralytics import YOLO; print('YOLO OK!')"
```

**Expected Output:**
```
PyTorch: 2.2.0+cu118
CUDA: True
Pyannote OK!
Whisper OK!
YOLO OK!
```

**If you see errors:**
- `pip: command not found` → Reinstall Python and check "Add to PATH"
- `SSL certificate` error → Upgrade pip: `python -m pip install --upgrade pip`
- `Microsoft Visual C++` error (Windows) → Install from: https://aka.ms/vs/17/release/vc_redist.x64.exe

---

### **STEP 6: Set Up the HuggingFace Token (for Speaker Detection)**

Speaker detection uses the Pyannote models from HuggingFace.

**6.1: Create a HuggingFace Account**
1. Open: https://huggingface.co/join
2. Sign up (free)
3. Verify your email

**6.2: Get an Access Token**
1. Log in to HuggingFace
2. Click profile → Settings
3. Access Tokens: https://huggingface.co/settings/tokens
4. Click "New token"
   - Name: `video-clipper`
   - Type: Read
5. Copy the token (example: `<your_huggingface_token>`)

**6.3: Accept the Pyannote Model License**
1. Open: https://huggingface.co/pyannote/speaker-diarization-3.0
2. Click "Agree and access repository"
3. Fill in the form and submit

**6.4: Set the Token in the Environment**

**Option A: Create a .env file (Recommended)**
```bash
# Copy the template
copy .env.example .env

# Edit the .env file (use Notepad or any text editor)
# Fill in the token:
HUGGINGFACE_TOKEN=<your_huggingface_token>
```

**Option B: Set an Environment Variable**

Windows (CMD):
```bash
set HUGGINGFACE_TOKEN=<your_huggingface_token>
```

Windows (PowerShell):
```bash
$env:HUGGINGFACE_TOKEN="<your_huggingface_token>"
```

macOS/Linux:
```bash
export HUGGINGFACE_TOKEN=<your_huggingface_token>
```

---

## ⚙️ First-Time Configuration

### **Check the Configuration (Optional)**

Edit `config.py` if you want to customize:

```python
# Video settings
MIN_CLIP_DURATION = 15  # Minimum clip length (seconds)
MAX_CLIP_DURATION = 120  # Maximum clip length (seconds)

# Whisper model
WHISPER_MODEL = "medium"  # Options: tiny, base, small, medium, large
# tiny = fastest, lowest accuracy
# base = balanced
# large = slowest, highest accuracy

# Language (per-language overrides live in config.py)
WHISPER_LANGUAGE = "id"  # Indonesian

# Reframing (multi-format output)
REFRAMING_ENABLED = True  # Set False to disable 9:16 conversion
TARGET_FORMATS = ["9:16", "4:5", "1:1"]  # Output formats

# Speaker detection
SPEAKER_DETECTION_ENABLED = True  # Set False to disable
MAX_SPEAKERS = 2  # Max speakers to detect
```

**For quick testing:**
- Set `WHISPER_MODEL = "tiny"` (10x faster)
- Set `REFRAMING_ENABLED = False` (skip reframing)

---

## 🚀 Running the Application

### **STEP 1: Activate the Virtual Environment**

Every time you want to run the app, activate the venv first:

Windows:
```bash
cd "path/to/nara-clipper"
venv\Scripts\activate
```

macOS/Linux:
```bash
cd "/path/to/nara-clipper"
source venv/bin/activate
```

### **STEP 2: Start the Server**

```bash
python app_full.py
```

**Expected output:**
```
2026-01-07 10:30:00 - video_clipper - INFO - Starting Video Clipper application
2026-01-07 10:30:00 - video_clipper - INFO - Server: http://127.0.0.1:5000
 * Serving Flask app 'main'
 * Running on http://127.0.0.1:5000
```

### **STEP 3: Open the Browser**

The browser opens automatically. If not, open manually:
```
http://localhost:5000
```

or

```
http://127.0.0.1:5000
```

### **STEP 4: First-Time Model Downloads**

**IMPORTANT:** The first time you process a video, the AI models auto-download (~2 GB total):

1. **Whisper model** (1.4 GB) - downloads automatically when transcribing
2. **Pyannote model** (600 MB) - downloads automatically during speaker detection
3. **YOLOv8 model** (6.9 MB) - downloads automatically during face detection

**Progress appears in the terminal:**
```
Downloading Whisper model 'base'...
100%|██████████| 1.42G/1.42G [05:30<00:00, ...]

Downloading Pyannote model...
100%|██████████| 600M/600M [02:15<00:00, ...]
```

**⚠️ One-time download only; afterwards the models are cached locally.**

---

## 📖 Using the Application

### **Upload a Video from a Local File**

1. **Click the "Local File" tab**
2. **Click the upload area** or drag & drop a video
3. **Supported formats:** MP4, MOV, AVI, MKV, WebM
4. **Wait for processing:**
   - Status: "Uploading..." → "Transcribing..." → "Analyzing..." → "Complete"
   - The progress bar updates in real time
   - Total time: ~18-20 min (60-min video, CPU)

### **Download a Video from a URL**

1. **Click the "URL" tab**
2. **Paste the URL:**
   - YouTube: `https://youtube.com/watch?v=...`
   - Spotify Podcast: `https://open.spotify.com/episode/...`
   - TikTok, Dailymotion, etc.
3. **Click "Download & Process"**
4. **Wait for download + processing**

### **View Results**

Once processing is complete:

1. **A clips list appears** with:
   - Clip ID
   - Duration
   - Quality score (0-10)
   - Text preview
   - Speakers detected

2. **Download clips:**
   - Click a format button: **9:16**, **4:5**, **1:1**
   - Clips are saved automatically
   - Ready to upload to TikTok/Instagram/YouTube Shorts

---

## 🐛 Troubleshooting

### **Problem: "Python not found"**

**Solution:**
```bash
# Check the Python installation
python --version

# If not found, reinstall Python
# Windows: Download from python.org, check "Add to PATH"
```

---

### **Problem: "FFmpeg not found"**

**Solution:**
```bash
# Check the FFmpeg installation
ffmpeg -version

# If not found:
# Windows: choco install ffmpeg
# macOS: brew install ffmpeg
# Linux: sudo apt install ffmpeg
```

---

### **Problem: "ModuleNotFoundError: No module named 'flask'"**

**Solution:**
```bash
# Make sure the venv is activated
venv\Scripts\activate  # Windows
source venv/bin/activate  # macOS/Linux

# Reinstall the requirements
pip install -r requirements.txt
```

---

### **Problem: "HuggingFace token not set"**

**Solution:**
```bash
# Create a .env file
copy .env.example .env

# Edit .env and add:
HUGGINGFACE_TOKEN=your_token_here
```

Or disable speaker detection:
```python
# Edit config.py
SPEAKER_DETECTION_ENABLED = False
```

---

### **Problem: "AudioDecoder is not defined" or "Speaker detection failed"**

**Cause:** Incompatible pyannote/torchaudio versions, or torchcodec installed.

**Solution - Fresh Install (Recommended):**
```bash
# 1. Delete the old venv and recreate it
rmdir /s /q venv
python -m venv venv
venv\Scripts\activate

# 2. Upgrade pip
python.exe -m pip install --upgrade pip

# 3. Install with requirements.txt
pip install -r requirements.txt

# 4. Verify
python -c "from pyannote.audio import Pipeline; print('Pyannote OK!')"
```

**Solution - Quick Fix (if you don't want a fresh install):**
```bash
# 1. Uninstall the problematic packages
pip uninstall torchcodec pyannote.audio pyannote.core -y

# 2. Install compatible versions
pip install torch==2.2.0 torchaudio==2.2.0 --index-url https://download.pytorch.org/whl/cu118
pip install pyannote.audio==3.3.2

# 3. Verify
python -c "from pyannote.audio import Pipeline; print('Pyannote OK!')"
```

**Explanation:**
- `pyannote.audio 3.3.2` requires `torchaudio >= 2.2.0`
- `pyannote.audio 3.0.0` uses the deprecated `set_audio_backend()` - AVOID
- `torchcodec` causes Windows compatibility issues - DO NOT INSTALL

---

### **Problem: "Out of memory" during processing**

**Solution 1: Use a smaller Whisper model**
```python
# Edit config.py
WHISPER_MODEL = "tiny"  # Faster, uses less RAM
```

**Solution 2: Close other apps**
- Close browser tabs
- Close other heavy applications

**Solution 3: Process shorter videos**
- Test with a video under 10 minutes first

---

### **Problem: "No faces detected"**

**This is OK!**
- Face centering falls back to the video center
- Clips are still generated
- They are just not perfectly centered

**Solution (if needed):**
- Use videos where the speaker is clearly visible
- Good lighting
- The speaker is not too far from the camera

---

### **Problem: "Speaker detection error"**

**Solution 1: Check the HuggingFace token**
```bash
# Verify the token in the .env file
cat .env  # Linux/macOS
type .env  # Windows
```

**Solution 2: Accept the model license**
- Visit: https://huggingface.co/pyannote/speaker-diarization-3.0
- Click "Agree and access repository"

**Solution 3: Disable speaker detection**
```python
# Edit config.py
SPEAKER_DETECTION_ENABLED = False
```

---

### **Problem: Processing is very slow**

**Normal speeds (CPU-only):**
- 60-min video → 18-20 min processing
- 30-min video → 9-10 min processing

**To speed up:**

**Option 1: Use a smaller model**
```python
# Edit config.py
WHISPER_MODEL = "tiny"  # 10x faster
```

**Option 2: Disable reframing (testing only)**
```python
# Edit config.py
REFRAMING_ENABLED = False
```

**Option 3: Use a GPU (if available)**
- Install the CUDA toolkit
- Install PyTorch with CUDA support
- 5-10x speedup

---

### **Problem: "Permission denied" errors**

**Windows:**
- Run Command Prompt as Administrator

**macOS/Linux:**
- Check folder permissions:
  ```bash
  chmod -R 755 nara-clipper
  ```

---

## ❓ FAQ

### **Q: Is internet needed after the first-time setup?**

**A:** NO, except for:
- Downloading videos from URLs
- Updating models (optional)

All processing is offline once the models are downloaded.

---

### **Q: How long does processing a 1-hour podcast take?**

**A:**
- **CPU (Intel i5):** 18-20 minutes
- **GPU (NVIDIA RTX 3060):** 6-8 minutes

---

### **Q: Can it process English videos?**

**A:** YES! It auto-detects the language, or set it manually:
```python
# config.py
WHISPER_LANGUAGE = "en"  # English
WHISPER_LANGUAGE = None  # Auto-detect
```

---

### **Q: Where are the output files saved?**

**A:**
```
nara-clipper/
├── downloads/    ← Downloaded/uploaded videos
├── temp/         ← Processing files (by job ID)
└── clips/        ← (future: permanent clips)
```

Downloaded clips from the UI → saved in `temp/<job_id>/`

---

### **Q: Is my data safe/private?**

**A:** 100% SAFE
- No data is sent to the cloud
- All processing is local
- No telemetry/tracking

---

### **Q: Can I batch process multiple videos?**

**A:** Not in v1.0. Batch processing exists in the current version for jobs on one machine; multi-video queues are on the roadmap.

---

### **Q: Can I edit the transcript before generating clips?**

**A:** Not yet. It is on the roadmap.

---

### **Q: Why do some clips have a low quality score?**

**A:** The detection algorithm is based on:
- Sentence completeness
- Topic coherence
- Duration optimization

Low score = you can skip it, or review it manually.

---

## 📞 Getting Help

**Check the logs:**
```bash
# Logs are stored in:
logs/app_YYYYMMDD.log

# View recent logs:
tail -f logs/app_20260107.log  # macOS/Linux
type logs\app_20260107.log     # Windows
```

**Common log errors:**
- `FileNotFoundError` → Check file paths
- `ModuleNotFoundError` → Reinstall the requirements
- `ConnectionError` → Check your internet
- `RuntimeError: CUDA` → Ignore (GPU is optional)

---

## ✅ Quick Start Checklist

Print this and check items one by one:

- [ ] Python 3.11+ installed (`python --version`)
- [ ] FFmpeg installed (`ffmpeg -version`)
- [ ] Project downloaded
- [ ] Virtual environment created (`python -m venv venv`)
- [ ] Virtual environment activated (prompt shows `(venv)`)
- [ ] Requirements installed (`pip install -r requirements.txt`)
- [ ] HuggingFace account created
- [ ] HuggingFace token obtained
- [ ] Pyannote model license accepted
- [ ] Token set in `.env` file
- [ ] Application started (`python app_full.py`)
- [ ] Browser opened to `http://localhost:5000`
- [ ] First video processed successfully

---

**Last Updated:** November 2026

Congratulations, the environment is ready to run Nara Clipper.

Test with a short video (5-10 min) first to verify everything works.
