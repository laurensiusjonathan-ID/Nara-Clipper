# 🚀 Video Clipper - Complete Setup Guide

Panduan lengkap untuk install dan menggunakan Video Clipper dari nol sampai siap pakai.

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
- **OS:** Windows 10/11 (64-bit), macOS 10.15+, atau Linux (Ubuntu 20.04+)
- **Python:** 3.11.x (tested on 3.11.9)
- **RAM:** 8GB minimum (16GB recommended for large videos)
- **Storage:** 10GB free space minimum
  - 500 MB untuk aplikasi
  - 3 GB untuk AI models (Whisper, YOLO, Pyannote)
  - 3 GB untuk PyTorch + CUDA
  - 3.5 GB untuk working space
- **Processor:** Intel i5 atau equivalent
- **Internet:** Diperlukan untuk:
  - Install dependencies (first time, ~3 GB download)
  - Download AI models (first time)
  - Download video dari URL (optional)

### Recommended (for 5-10x faster processing):
- **NVIDIA GPU** dengan CUDA support (RTX 3060 atau lebih baik)
  - 5-10x faster transcription (Whisper)
  - 10x faster face detection (YOLO)
  - 5x faster speaker detection (Pyannote)

---

## ✅ Pre-Installation Checklist

Sebelum mulai, pastikan Laure punya akses untuk install software berikut:

- [ ] Python 3.9 atau lebih baru
- [ ] FFmpeg
- [ ] Git (optional, untuk clone repository)
- [ ] HuggingFace account (gratis)
- [ ] Admin/sudo access di komputer

---

## 🔧 Step-by-Step Installation

### **STEP 1: Install Python 3.9+**

#### Windows:
1. Download Python dari: https://www.python.org/downloads/
2. **PENTING:** Centang "Add Python to PATH" saat install
3. Install dengan default settings
4. Verify installation:
   ```bash
   python --version
   ```
   Output harus: `Python 3.9.x` atau lebih baru

#### macOS:
```bash
# Using Homebrew
brew install python@3.9
```

Verify:
```bash
python3 --version
```

#### Linux (Ubuntu/Debian):
```bash
sudo apt update
sudo apt install python3.9 python3.9-venv python3-pip
```

Verify:
```bash
python3 --version
```

---

### **STEP 2: Install FFmpeg**

FFmpeg diperlukan untuk video processing.

#### Windows:

**Option A: Using Chocolatey (Recommended)**
```bash
# Install Chocolatey first (jika belum punya)
# Buka PowerShell as Administrator, jalankan:
Set-ExecutionPolicy Bypass -Scope Process -Force; [System.Net.ServicePointManager]::SecurityProtocol = [System.Net.ServicePointManager]::SecurityProtocol -bor 3072; iex ((New-Object System.Net.WebClient).DownloadString('https://community.chocolatey.org/install.ps1'))

# Install FFmpeg
choco install ffmpeg
```

**Option B: Manual Installation**
1. Download FFmpeg dari: https://www.gyan.dev/ffmpeg/builds/
   - Pilih: **ffmpeg-release-essentials.zip**
2. Extract ke folder, contoh: `C:\ffmpeg`
3. Add FFmpeg ke PATH:
   - Klik kanan "This PC" → Properties
   - Advanced system settings → Environment Variables
   - Cari "Path" di System variables → Edit
   - Add: `C:\ffmpeg\bin`
   - Klik OK semua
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
# Navigate ke folder project
cd "D:\__ 01 Vibe coding\00 PROJECT"

# Clone (jika dari GitHub) atau sudah ada
# Project sudah ada di: "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
```

#### Option B: Manual Download
Jika files sudah ada, skip step ini.

---

### **STEP 4: Setup Python Virtual Environment**

```bash
# Navigate ke project directory
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"

# Create virtual environment
python -m venv venv
```

**Activate virtual environment:**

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
Terminal prompt akan berubah jadi `(venv) ...`

---

### **STEP 5: Install Python Dependencies**

```bash
# Make sure venv is activated!
# Terminal should show (venv) prefix

# Step 5.1: Upgrade pip first
python.exe -m pip install --upgrade pip

# Step 5.2: Install all requirements (includes PyTorch with CUDA)
pip install -r requirements.txt
```

**⚠️ PENTING:**
- Proses ini akan download ~3 GB data (PyTorch + CUDA libraries)
- Pastikan koneksi internet stabil
- Estimasi waktu: 5-15 menit tergantung koneksi

**Jika TIDAK punya NVIDIA GPU (CPU-only):**
```bash
# Edit requirements.txt, ganti baris:
# --extra-index-url https://download.pytorch.org/whl/cu118
# Menjadi:
# --extra-index-url https://download.pytorch.org/whl/cpu
```

**Progress yang akan muncul:**
```
Downloading torch-2.2.0+cu118... (2.7 GB)
Downloading torchaudio-2.2.0+cu118...
Downloading torchvision-0.17.0+cu118...
...
Successfully installed pyannote.audio-3.3.2 ...
```

**Step 5.3: Verify Installation**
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

**Jika error muncul:**
- Error `pip: command not found` → Install Python dengan benar, centang "Add to PATH"
- Error `SSL certificate` → Upgrade pip: `python -m pip install --upgrade pip`
- Error `Microsoft Visual C++` (Windows) → Install dari: https://aka.ms/vs/17/release/vc_redist.x64.exe

---

### **STEP 6: Setup HuggingFace Token (for Speaker Detection)**

Speaker detection menggunakan Pyannote model dari HuggingFace.

**6.1: Create HuggingFace Account**
1. Buka: https://huggingface.co/join
2. Sign up (gratis)
3. Verify email

**6.2: Get Access Token**
1. Login ke HuggingFace
2. Klik profile → Settings
3. Access Tokens: https://huggingface.co/settings/tokens
4. Click "New token"
   - Name: `video-clipper`
   - Type: Read
5. Copy token (contoh: `hf_aBcDeFgHiJkLmNoPqRsTuVwXyZ123456`)

**6.3: Accept Pyannote Model License**
1. Buka: https://huggingface.co/pyannote/speaker-diarization-3.0
2. Click "Agree and access repository"
3. Fill form dan submit

**6.4: Set Token di Environment**

**Option A: Create .env file (Recommended)**
```bash
# Copy template
copy .env.example .env

# Edit .env file (gunakan notepad atau text editor)
# Isi dengan token:
HUGGINGFACE_TOKEN=hf_aBcDeFgHiJkLmNoPqRsTuVwXyZ123456
```

**Option B: Set Environment Variable**

Windows (CMD):
```bash
set HUGGINGFACE_TOKEN=hf_aBcDeFgHiJkLmNoPqRsTuVwXyZ123456
```

Windows (PowerShell):
```bash
$env:HUGGINGFACE_TOKEN="hf_aBcDeFgHiJkLmNoPqRsTuVwXyZ123456"
```

macOS/Linux:
```bash
export HUGGINGFACE_TOKEN=hf_aBcDeFgHiJkLmNoPqRsTuVwXyZ123456
```

---

## ⚙️ First-Time Configuration

### **Check Configuration (Optional)**

Edit `config.py` jika ingin customize:

```python
# Video settings
MIN_CLIP_DURATION = 15  # Minimum clip length (seconds)
MAX_CLIP_DURATION = 120  # Maximum clip length (seconds)

# Whisper model
WHISPER_MODEL = "base"  # Options: tiny, base, small, medium, large
# tiny = fastest, lowest accuracy
# base = balanced (RECOMMENDED)
# large = slowest, highest accuracy

# Language
WHISPER_LANGUAGE = "id"  # Indonesian

# Reframing (multi-format output)
REFRAMING_ENABLED = True  # Set False to disable 9:16 conversion
TARGET_FORMATS = ["9:16", "4:5", "1:1"]  # Output formats

# Speaker detection
SPEAKER_DETECTION_ENABLED = True  # Set False to disable
MAX_SPEAKERS = 2  # Max speakers to detect
```

**Untuk testing cepat:**
- Set `WHISPER_MODEL = "tiny"` (10x faster, accuracy 85%)
- Set `REFRAMING_ENABLED = False` (skip reframing)

---

## 🚀 Running the Application

### **STEP 1: Activate Virtual Environment**

Setiap kali mau jalankan aplikasi, activate venv dulu:

Windows:
```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
venv\Scripts\activate
```

macOS/Linux:
```bash
cd "/path/to/Nara Clipper"
source venv/bin/activate
```

### **STEP 2: Start the Server**

```bash
python main.py
```

**Output yang akan muncul:**
```
2026-01-07 10:30:00 - video_clipper - INFO - Starting Video Clipper application
2026-01-07 10:30:00 - video_clipper - INFO - Server: http://127.0.0.1:5000
 * Serving Flask app 'main'
 * Running on http://127.0.0.1:5000
```

### **STEP 3: Open Browser**

Browser akan auto-open. Jika tidak, manual buka:
```
http://localhost:5000
```

atau

```
http://127.0.0.1:5000
```

### **STEP 4: First-Time Model Downloads**

**PENTING:** Saat pertama kali process video, AI models akan auto-download (~2 GB total):

1. **Whisper model** (1.4 GB) - Download otomatis saat transcribe
2. **Pyannote model** (600 MB) - Download otomatis saat speaker detection
3. **YOLOv8 model** (6.9 MB) - Download otomatis saat face detection

**Progress akan muncul di terminal:**
```
Downloading Whisper model 'base'...
100%|██████████| 1.42G/1.42G [05:30<00:00, ...]

Downloading Pyannote model...
100%|██████████| 600M/600M [02:15<00:00, ...]
```

**⚠️ Download sekali saja, setelah itu models di-cache lokal.**

---

## 📖 Using the Application

### **Upload Video dari Local File**

1. **Click tab "Local File"**
2. **Click area upload** atau drag & drop video
3. **Supported formats:** MP4, MOV, AVI, MKV, WebM
4. **Wait for processing:**
   - Status: "Uploading..." → "Transcribing..." → "Analyzing..." → "Complete"
   - Progress bar updates real-time
   - Total time: ~18-20 min (60-min video, CPU)

### **Download Video dari URL**

1. **Click tab "URL"**
2. **Paste URL:**
   - YouTube: `https://youtube.com/watch?v=...`
   - Spotify Podcast: `https://open.spotify.com/episode/...`
   - TikTok, Dailymotion, dll.
3. **Click "Download & Process"**
4. **Wait for download + processing**

### **View Results**

Setelah processing complete:

1. **Clips list akan muncul** dengan info:
   - Clip ID
   - Duration
   - Quality score (0-10)
   - Text preview
   - Speakers detected

2. **Download clips:**
   - Click format button: **9:16**, **4:5**, **1:1**
   - Clips saved otomatis
   - Ready to upload ke TikTok/Instagram/YouTube Shorts

---

## 🐛 Troubleshooting

### **Problem: "Python not found"**

**Solution:**
```bash
# Check Python installation
python --version

# If not found, reinstall Python
# Windows: Download from python.org, centang "Add to PATH"
```

---

### **Problem: "FFmpeg not found"**

**Solution:**
```bash
# Check FFmpeg installation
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
# Make sure venv is activated
venv\Scripts\activate  # Windows
source venv/bin/activate  # macOS/Linux

# Reinstall requirements
pip install -r requirements.txt
```

---

### **Problem: "HuggingFace token not set"**

**Solution:**
```bash
# Create .env file
copy .env.example .env

# Edit .env, add:
HUGGINGFACE_TOKEN=your_token_here
```

Atau disable speaker detection:
```python
# Edit config.py
SPEAKER_DETECTION_ENABLED = False
```

---

### **Problem: "AudioDecoder is not defined" atau "Speaker detection failed"**

**Penyebab:** Versi pyannote/torchaudio tidak compatible, atau torchcodec terinstall.

**Solution - Fresh Install (Recommended):**
```bash
# 1. Hapus venv lama dan buat ulang
rmdir /s /q venv
python -m venv venv
venv\Scripts\activate

# 2. Upgrade pip
python.exe -m pip install --upgrade pip

# 3. Install dengan requirements.txt yang sudah di-fix
pip install -r requirements.txt

# 4. Verify
python -c "from pyannote.audio import Pipeline; print('Pyannote OK!')"
```

**Solution - Quick Fix (jika tidak mau fresh install):**
```bash
# 1. Uninstall problematic packages
pip uninstall torchcodec pyannote.audio pyannote.core -y

# 2. Install compatible versions
pip install torch==2.2.0 torchaudio==2.2.0 --index-url https://download.pytorch.org/whl/cu118
pip install pyannote.audio==3.3.2

# 3. Verify
python -c "from pyannote.audio import Pipeline; print('Pyannote OK!')"
```

**Penjelasan:**
- `pyannote.audio 3.3.2` requires `torchaudio >= 2.2.0`
- `pyannote.audio 3.0.0` uses deprecated `set_audio_backend()` - AVOID
- `torchcodec` causes Windows compatibility issues - DO NOT INSTALL

---

### **Problem: "Out of memory" during processing**

**Solution 1: Use smaller Whisper model**
```python
# Edit config.py
WHISPER_MODEL = "tiny"  # Faster, uses less RAM
```

**Solution 2: Close other apps**
- Close browser tabs
- Close other heavy applications

**Solution 3: Process shorter videos**
- Test dengan video <10 menit dulu

---

### **Problem: "No faces detected"**

**This is OK!**
- Face centering akan fallback ke video center
- Clips tetap generated
- Just tidak perfectly centered

**Solution (if needed):**
- Use video dengan speaker yang jelas terlihat
- Good lighting
- Speaker tidak terlalu jauh dari camera

---

### **Problem: "Speaker detection error"**

**Solution 1: Check HuggingFace token**
```bash
# Verify token di .env file
cat .env  # Linux/macOS
type .env  # Windows
```

**Solution 2: Accept model license**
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

**Option 1: Use smaller model**
```python
# Edit config.py
WHISPER_MODEL = "tiny"  # 10x faster
```

**Option 2: Disable reframing (testing only)**
```python
# Edit config.py
REFRAMING_ENABLED = False
```

**Option 3: Use GPU (if available)**
- Install CUDA toolkit
- Install PyTorch with CUDA support
- 5-10x speedup

---

### **Problem: "Permission denied" errors**

**Windows:**
- Run Command Prompt as Administrator

**macOS/Linux:**
- Check folder permissions:
  ```bash
  chmod -R 755 "Nara Clipper"
  ```

---

## ❓ FAQ

### **Q: Apakah perlu internet setelah first-time setup?**

**A:** TIDAK, kecuali untuk:
- Download video dari URL
- Update models (optional)

Semua processing offline setelah models downloaded.

---

### **Q: Berapa lama processing 1 jam podcast?**

**A:**
- **CPU (Intel i5):** 18-20 menit
- **GPU (NVIDIA RTX 3060):** 6-8 menit

---

### **Q: Apakah bisa process video bahasa Inggris?**

**A:** BISA! Auto-detect language atau set manual:
```python
# config.py
WHISPER_LANGUAGE = "en"  # English
WHISPER_LANGUAGE = None  # Auto-detect
```

---

### **Q: File output disimpan dimana?**

**A:**
```
Nara Clipper/
├── downloads/    ← Downloaded/uploaded videos
├── temp/         ← Processing files (by job ID)
└── clips/        ← (future: permanent clips)
```

Download clips dari UI → saved di `temp/<job_id>/`

---

### **Q: Apakah data aman/private?**

**A:** 100% AMAN
- No data sent to cloud
- All processing local
- No telemetry/tracking

---

### **Q: Bisa batch process multiple videos?**

**A:** Belum di v1.0. Coming di v2.0.

Workaround: Process satu per satu.

---

### **Q: Bisa edit transcript sebelum generate clips?**

**A:** Belum di v1.0. Coming di v2.0 (Feature 6).

---

### **Q: Kenapa ada clips yang quality score rendah?**

**A:** Algorithm deteksi berdasarkan:
- Sentence completeness
- Topic coherence
- Duration optimization

Low score = bisa skip, atau manual review.

---

## 📞 Getting Help

**Check logs:**
```bash
# Logs tersimpan di:
logs/app_YYYYMMDD.log

# View recent logs:
tail -f logs/app_20260107.log  # macOS/Linux
type logs\app_20260107.log     # Windows
```

**Common log errors:**
- `FileNotFoundError` → Check file paths
- `ModuleNotFoundError` → Reinstall requirements
- `ConnectionError` → Check internet
- `RuntimeError: CUDA` → Ignore (GPU optional)

---

## ✅ Quick Start Checklist

Print this dan check satu per satu:

- [ ] Python 3.9+ installed (`python --version`)
- [ ] FFmpeg installed (`ffmpeg -version`)
- [ ] Project downloaded
- [ ] Virtual environment created (`python -m venv venv`)
- [ ] Virtual environment activated (prompt shows `(venv)`)
- [ ] Requirements installed (`pip install -r requirements.txt`)
- [ ] HuggingFace account created
- [ ] HuggingFace token obtained
- [ ] Pyannote model license accepted
- [ ] Token set in `.env` file
- [ ] Application started (`python main.py`)
- [ ] Browser opened to `http://localhost:5000`
- [ ] First video processed successfully

---

**🎉 Selamat! Laure sekarang siap menggunakan Video Clipper!**

Test dengan video pendek (5-10 min) dulu untuk verify semua working.

---

**Last Updated:** January 7, 2026
**Version:** 1.0.0
**Built by:** BMad Master 🧙
