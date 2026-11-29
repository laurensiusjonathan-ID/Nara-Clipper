# ⚡ Video Clipper - Quick Start (TL;DR)

> Panduan ini untuk **GPU full mode** (web app lokal). Untuk pipeline VPS
> torch-free (flagship, Docker), lihat [`vps/README.md`](../vps/README.md).

Untuk yang sudah familiar dengan Python/dev tools. Butuh detail? Lihat [SETUP_GUIDE.md](SETUP_GUIDE.md)

---

## 🔥 5-Minute Setup

### 1. Prerequisites
```bash
# Check yang sudah installed
python --version  # Need 3.11+ (NOT 3.14!)
ffmpeg -version   # Need any version
```

**Belum punya?**
- **Python 3.11.9**: https://www.python.org/downloads/release/python-3119/
  - ⚠️ **IMPORTANT:** Use Python 3.11, NOT 3.14 (NumPy compatibility issues)
- **FFmpeg**: `choco install ffmpeg` (Windows) atau `brew install ffmpeg` (macOS)

---

### 2. Install Dependencies
```bash
cd "path/to/Nara Clipper"

# Create & activate venv
python -m venv venv
venv\Scripts\activate  # Windows
# source venv/bin/activate  # macOS/Linux

# Install requirements
pip install -r requirements.txt
```

---

### 3. Setup HuggingFace Token (Optional - for Speaker Detection)

**Get token:** https://huggingface.co/settings/tokens

**Accept model licenses (required for speaker detection):**
1. https://huggingface.co/pyannote/speaker-diarization-3.0
2. https://huggingface.co/pyannote/segmentation-3.0
3. https://huggingface.co/pyannote/speaker-diarization-community-1

**Create .env:**
```bash
copy .env.example .env
# Edit .env, isi:
HUGGINGFACE_TOKEN=<your_huggingface_token>
```

---

### 4. (Optional) Add Face Detection Model

**Download YOLOv12n-face.pt** dan simpan ke:
```
Nara Clipper/models/yolov12n-face.pt
```

**Source:** https://github.com/akanametov/yolov12-face

**If skipped:** App will auto-fallback ke YOLOv8n (still works for faces)

---

### 5. Run
```bash
python app_full.py
```

Browser auto-open: http://localhost:5000

---

## 🎯 First Use

1. **Upload video** (MP4, MOV, dll.) atau **paste URL** (YouTube, Spotify)
2. **Wait 20-25 min** (30-min video, CPU) atau **8-10 min** (GPU)
3. **Download clips** dalam format 9:16, 4:5, 1:1

**First run:** Models download otomatis (~250MB). Sekali saja.

---

## ⚡ Optimized Settings (Already Configured)

```python
# config.py - Current defaults (see config.py for the live values)
WHISPER_MODEL = "medium"           # Default fallback: tiny..large (per-language overrides in config)
FACE_CENTERING = True             # Smart outlier filtering
SPEAKER_AWARE_CENTERING = True     # Requires GPU full mode
TARGET_FORMATS = ["9:16", "4:5", "1:1"]  # Multi-format output
```

---

## 🐛 Common Issues

| Error | Fix |
|-------|-----|
| `python: command not found` | Install Python 3.11, add to PATH |
| `NumPy build error` | Use Python 3.11 (NOT 3.14!) |
| `ffmpeg: command not found` | Install FFmpeg |
| `ModuleNotFoundError` | `pip install -r requirements.txt` |
| `HuggingFace 403 error` | Accept ALL 3 model licenses above |
| `Out of memory` | Use `WHISPER_MODEL = "tiny"` |

---

## 📁 Output Location

```
Nara Clipper/
└── temp/
    └── <job_id>/
        ├── transcript.json        ← Whisper transcription
        ├── face_positions.json    ← Face detection data
        ├── speaker_data.json      ← Speaker diarization
        ├── clips.json             ← Clip metadata
        ├── clip_001_16x9.mp4      ← Source format
        ├── clip_001_9x16.mp4      ← TikTok/Shorts
        ├── clip_001_4x5.mp4       ← Instagram
        └── clip_001_1x1.mp4       ← Square
```

Download dari UI, clips disimpan di `temp/<job_id>/`

---

## 🚀 Performance

| Video Length | CPU (i5) | GPU (RTX 3060) |
|--------------|----------|----------------|
| 10 min | 8-10 min | 3-4 min |
| 30 min | 20-25 min | 8-10 min |
| 60 min | 40-50 min | 15-20 min |

**Smart Algorithm:** Generates 15-25 clips (30-60s each) for 30-min video

---

## ✅ Verification Checklist

- [ ] `python --version` → 3.11.x (NOT 3.14!)
- [ ] `ffmpeg -version` → works
- [ ] `venv\Scripts\activate` → (venv) appears
- [ ] `pip list` → flask, whisper, ultralytics installed
- [ ] `.env` file → token set (optional)
- [ ] `python app_full.py` → server starts
- [ ] Browser → http://localhost:5000 opens
- [ ] Upload test video → clips generated with AUDIO

---

## 🔧 Advanced Configuration

Edit `config.py`:

```python
# Transcription quality (higher = slower but more accurate)
WHISPER_MODEL = "medium"   # Default fallback; per-language overrides in config.py
# Options: tiny, base, small, medium, large

# Clip length preferences
MIN_CLIP_DURATION = 15    # Minimum seconds
MAX_CLIP_DURATION = 120   # Maximum seconds

# Face centering (requires YOLOv12n-face.pt in models/)
FACE_CENTERING = True     # Smart centering with outlier filtering

# Speaker detection (requires HuggingFace setup)
SPEAKER_DETECTION_ENABLED = True
```

---

## 🎯 What Makes This Version Special

✅ **Smart Clip Algorithm** - 30-60s clips (not 100+ short clips)
✅ **Audio Preserved** - FFmpeg with `-c:a copy` (no degradation)
✅ **Indonesian Optimized** - per-language Whisper overrides in `config.py`
✅ **Face Centering** - Outlier filtering for stable positioning
✅ **No Duplicates** - Smart upload detection
✅ **Multi-format** - 9:16, 4:5, 1:1 in one process

---

**Need help?** Read full guide: [SETUP_GUIDE.md](SETUP_GUIDE.md)

Generated by project maintainers.
