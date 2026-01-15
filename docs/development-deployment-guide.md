# Nara Clipper - Development & Deployment Guide

> Generated: 2026-01-11
> Purpose: Complete developer onboarding and operational documentation
> Audience: Developers joining the project, DevOps teams

---

## Table of Contents

1. [Prerequisites](#prerequisites)
2. [Quick Start (5 Minutes)](#quick-start-5-minutes)
3. [Development Setup](#development-setup)
4. [Environment Configuration](#environment-configuration)
5. [Build and Run Commands](#build-and-run-commands)
6. [Testing](#testing)
7. [Development Workflow](#development-workflow)
8. [Deployment](#deployment)
9. [Troubleshooting](#troubleshooting)
10. [Performance Optimization](#performance-optimization)

---

## Prerequisites

### Required Software

| Tool | Version | Purpose | Installation |
|------|---------|---------|--------------|
| **Python** | 3.11.9 | Runtime environment | [python.org](https://www.python.org/downloads/) |
| **FFmpeg** | Latest stable | Video/audio processing | Windows: `choco install ffmpeg`<br>macOS: `brew install ffmpeg`<br>Linux: `sudo apt install ffmpeg` |
| **Git** | Latest | Version control | [git-scm.com](https://git-scm.com/) |

**CRITICAL:** Python must be 3.11.x. Python 3.14 is NOT compatible (NumPy build errors).

### System Requirements

**Minimum (CPU-only):**
- RAM: 8GB (16GB recommended)
- Storage: 10GB free space
- Processor: Intel i5 or equivalent

**Recommended (GPU-accelerated):**
- GPU: NVIDIA GPU with CUDA support (RTX 3060 or better)
- VRAM: 6GB+ (for all models loaded simultaneously)
- Performance gain: 3-5x faster processing

---

## Quick Start (5 Minutes)

```bash
# 1. Clone/navigate to project
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"

# 2. Create virtual environment
python -m venv venv

# 3. Activate virtual environment
# Windows (CMD):
venv\Scripts\activate
# Windows (PowerShell):
venv\Scripts\Activate.ps1
# macOS/Linux:
source venv/bin/activate

# 4. Upgrade pip
python -m pip install --upgrade pip

# 5. Install dependencies (includes PyTorch with CUDA)
pip install -r requirements.txt

# 6. Set HuggingFace token (for speaker detection)
# Create .env file:
echo HUGGINGFACE_TOKEN=your_token_here > .env

# 7. Run application
python main.py

# 8. Open browser
# → http://localhost:5000
```

**First-time processing:** AI models will auto-download (~2GB total) on first video processing.

---

## Development Setup

### Step 1: Python Virtual Environment

**Why use venv?**
- Isolates project dependencies
- Prevents version conflicts
- Reproducible development environment

**Create venv:**
```bash
python -m venv venv
```

**Activate venv:**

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

**Verify activation:** Terminal prompt shows `(venv)` prefix.

**Deactivate venv:**
```bash
deactivate
```

---

### Step 2: Install Dependencies

**Install all requirements:**
```bash
pip install -r requirements.txt
```

**Dependency groups:**

1. **Deep Learning (PyTorch with CUDA 11.8):**
   - `torch==2.2.0`
   - `torchaudio==2.2.0`
   - `torchvision==0.17.0`
   - `pytorch-lightning==2.1.4`
   - Total download: ~2.7GB

2. **AI/ML Models:**
   - `openai-whisper` (speech-to-text)
   - `ultralytics>=8.0.0,<8.2.0` (YOLO face detection - CRITICAL: <8.2.0)
   - `pyannote.audio==3.3.2` (speaker diarization)

3. **Video Processing:**
   - `opencv-python>=4.8.0` (frame manipulation)
   - `ffmpeg-python==0.2.0` (video encoding wrapper)

4. **Web Framework:**
   - `flask==3.0.0` (REST API)
   - `flask-cors==4.0.0` (CORS support)

5. **Utilities:**
   - `yt-dlp` (YouTube downloading)
   - `python-dotenv==1.0.0` (environment management)
   - `rich>=12.0.0` (terminal formatting)

**Verify installation:**
```bash
python -c "import torch; print('PyTorch:', torch.__version__)"
python -c "print('CUDA:', __import__('torch').cuda.is_available())"
python -c "from pyannote.audio import Pipeline; print('Pyannote OK!')"
python -c "import whisper; print('Whisper OK!')"
python -c "from ultralytics import YOLO; print('YOLO OK!')"
```

**Expected output:**
```
PyTorch: 2.2.0+cu118
CUDA: True
Pyannote OK!
Whisper OK!
YOLO OK!
```

**CPU-only installation:**
```bash
# Edit requirements.txt, change:
# --extra-index-url https://download.pytorch.org/whl/cu118
# To:
# --extra-index-url https://download.pytorch.org/whl/cpu
```

---

### Step 3: HuggingFace Authentication

Speaker detection requires HuggingFace authentication.

**Get HuggingFace token:**

1. Create account: https://huggingface.co/join
2. Get access token: https://huggingface.co/settings/tokens
3. Accept model license: https://huggingface.co/pyannote/speaker-diarization-3.0

**Set token in environment:**

Option A: Create `.env` file (recommended):
```bash
# Windows:
copy .env.example .env

# macOS/Linux:
cp .env.example .env

# Edit .env file:
HUGGINGFACE_TOKEN=hf_aBcDeFgHiJkLmNoPqRsTuVwXyZ123456
```

Option B: Set environment variable:
```bash
# Windows (CMD):
set HUGGINGFACE_TOKEN=hf_aBcDeFgHiJkLmNoPqRsTuVwXyZ123456

# Windows (PowerShell):
$env:HUGGINGFACE_TOKEN="hf_aBcDeFgHiJkLmNoPqRsTuVwXyZ123456"

# macOS/Linux:
export HUGGINGFACE_TOKEN=hf_aBcDeFgHiJkLmNoPqRsTuVwXyZ123456
```

**Skip speaker detection (optional):**
```python
# Edit config.py:
SPEAKER_DETECTION_ENABLED = False
```

---

## Environment Configuration

### Configuration File: `config.py`

All AI/ML models and feature flags are configured in `config.py`:

```python
# AI/ML Model Configuration
WHISPER_MODEL = "medium"  # tiny, base, small, medium, large
WHISPER_LANGUAGE = "id"   # Indonesian (or "en" for English, None for auto-detect)

FACE_DETECTION_MODEL = "yolov8n-face.pt"
FACE_CENTERING = True
REFRAME_MODE = "scale_to_fit"  # or "crop_only"

SPEAKER_DETECTION_ENABLED = True
MAX_SPEAKERS = 2  # Optimal for interviews
DIARIZATION_MODEL = "pyannote/speaker-diarization-3.0"

AI_CLIP_DETECTION_ENABLED = True
AI_CLIP_MIN_SCORE = 7  # 1-10 scale
AI_CLIP_TARGET_RATIO = 4  # 1 clip per 4 minutes

CAPTION_ENABLED = True
CAPTION_STYLE = "capcut"  # or "simple"

# Video Processing
MIN_CLIP_DURATION = 30
MAX_CLIP_DURATION = 90
TARGET_FORMATS = ["9:16", "4:5", "1:1"]

# LLM API Configuration
LLM_API_URL = "https://api.vibe-dev.web.id/v1/chat/completions"
LLM_MODEL = "gemini-3-flash-preview"
```

### Environment Variables (`.env`)

```bash
# Required for speaker detection
HUGGINGFACE_TOKEN=hf_your_token_here

# Optional: LLM API key (if using external API)
LLM_API_KEY=your_api_key_here
```

---

## Build and Run Commands

### Development Server

**Start Flask development server:**
```bash
# Activate venv first
venv\Scripts\activate  # Windows
source venv/bin/activate  # macOS/Linux

# Run application
python main.py
```

**Server output:**
```
2026-01-11 10:30:00 - video_clipper - INFO - Starting Video Clipper application
2026-01-11 10:30:00 - video_clipper - INFO - Server: http://127.0.0.1:5000
 * Serving Flask app 'main'
 * Debug mode: off
 * Running on http://127.0.0.1:5000
```

**Access application:**
- Local: http://localhost:5000
- Network: http://127.0.0.1:5000

**Stop server:** `Ctrl+C`

---

### Production Deployment

**For production, use a WSGI server (e.g., Gunicorn or Waitress):**

**Install Waitress (Windows-compatible):**
```bash
pip install waitress
```

**Run with Waitress:**
```bash
waitress-serve --host=0.0.0.0 --port=5000 main:app
```

**Or edit `main.py` to use production server:**
```python
if __name__ == "__main__":
    from waitress import serve
    serve(app, host="0.0.0.0", port=5000)
```

---

## Testing

### Test Files

Test suite located in `tests/` directory:

```
tests/
├── test_caption_manager.py       # Caption editing tests
├── test_caption_reframe.py       # Caption + reframe integration
├── test_caption_standalone.py    # Standalone caption generation
├── test_clip_extractor.py        # Clip extraction tests
└── test_reframe.py               # Video reframing tests
```

### Running Tests

**Run all tests:**
```bash
# Install pytest if not already installed
pip install pytest

# Run all tests
pytest tests/

# Run specific test file
pytest tests/test_caption_manager.py

# Run with verbose output
pytest -v tests/

# Run with coverage
pytest --cov=services tests/
```

**Test utilities scripts:**
```bash
# Test caption generation
python test_caption_final.py

# Test two-stage AI clip detection
python test_two_stage.py

# Regenerate test captions
python regenerate_test_captions.py
```

---

## Development Workflow

### Code Organization

```
services/              # AI/ML service layer (business logic)
├── transcribe.py      # Whisper integration
├── face_detector.py   # YOLOv8 integration
├── speaker_detector.py # Pyannote integration
├── ai_clip_detector.py # LLM clip detection
├── clip_generator.py  # FFmpeg clip extraction
├── reframer.py        # Video reframing
└── caption_generator.py # Caption generation

main.py               # Flask application entry point
config.py             # Configuration management
utils.py              # Utility functions

templates/            # HTML templates
static/               # CSS, JavaScript

models/               # AI/ML model files
config/               # Configuration files
temp/                 # Runtime data (file-based storage)
```

### Coding Standards

**Python style:**
- Follow PEP 8
- Use type hints where applicable
- Docstrings for all public functions
- Lazy loading for AI models (memory optimization)

**Error handling:**
- Graceful degradation (services fail independently)
- Comprehensive logging (using Python `logging` module)
- User-friendly error messages in API responses

**Performance best practices:**
- Lazy load AI models (only when first needed)
- Parallel processing (ThreadPoolExecutor for concurrent AI tasks)
- Token optimization (exclude unnecessary data in LLM prompts)
- FFmpeg audio copy codec (prevent audio desync)

---

### Git Workflow

**Branch naming:**
- Feature: `feature/description`
- Bugfix: `bugfix/description`
- Hotfix: `hotfix/description`

**Commit conventions:**
```bash
# Format: <type>: <short description>
# Types: feat, fix, docs, refactor, test, chore

git commit -m "feat: add two-stage clip detection for long videos"
git commit -m "fix: prevent audio desync in reframed clips"
git commit -m "docs: update API documentation"
```

---

## Deployment

### Local Deployment (Single Machine)

**Requirements:**
- Python 3.11.9
- FFmpeg installed system-wide
- NVIDIA GPU (optional, for acceleration)
- HuggingFace token

**Deployment steps:**
1. Clone repository
2. Create venv and install requirements
3. Configure `.env` with HuggingFace token
4. Download AI models (auto-downloaded on first run)
5. Run with production server (Waitress/Gunicorn)

**File storage:**
```
temp/{job_id}/         # Per-job processing artifacts
├── transcript.json
├── clips_ai.json
├── clip_*.mp4
└── final_clips.json

downloads/             # Downloaded/uploaded videos
logs/                  # Application logs
```

---

### Docker Deployment (Future)

**No Docker configuration currently exists.**

**Recommended Docker setup (for future implementation):**

```dockerfile
FROM python:3.11.9-slim

# Install FFmpeg
RUN apt-get update && apt-get install -y ffmpeg

# Copy application
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Expose port
EXPOSE 5000

# Run with Waitress
CMD ["waitress-serve", "--host=0.0.0.0", "--port=5000", "main:app"]
```

**Docker compose (future):**
```yaml
version: '3.8'
services:
  nara-clipper:
    build: .
    ports:
      - "5000:5000"
    volumes:
      - ./temp:/app/temp
      - ./downloads:/app/downloads
      - ./logs:/app/logs
    environment:
      - HUGGINGFACE_TOKEN=${HUGGINGFACE_TOKEN}
```

---

### CI/CD Pipeline (Future)

**No CI/CD pipeline currently configured.**

**Recommended GitHub Actions workflow (for future implementation):**

```yaml
name: CI/CD Pipeline

on:
  push:
    branches: [ main ]
  pull_request:
    branches: [ main ]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v2
      - name: Set up Python
        uses: actions/setup-python@v2
        with:
          python-version: 3.11.9
      - name: Install FFmpeg
        run: sudo apt-get install -y ffmpeg
      - name: Install dependencies
        run: |
          python -m pip install --upgrade pip
          pip install -r requirements.txt
      - name: Run tests
        run: pytest tests/
```

---

## Troubleshooting

### Common Issues

#### 1. "Python not found"
```bash
# Solution: Reinstall Python with "Add to PATH" checked
python --version  # Verify installation
```

#### 2. "FFmpeg not found"
```bash
# Verify FFmpeg is installed
ffmpeg -version

# Windows: Install via Chocolatey
choco install ffmpeg

# macOS:
brew install ffmpeg

# Linux:
sudo apt install ffmpeg
```

#### 3. "ModuleNotFoundError: No module named 'flask'"
```bash
# Ensure venv is activated (prompt shows "(venv)")
venv\Scripts\activate  # Windows
source venv/bin/activate  # macOS/Linux

# Reinstall requirements
pip install -r requirements.txt
```

#### 4. "AudioDecoder is not defined" (Pyannote error)
```bash
# Fresh install (recommended)
rmdir /s /q venv  # Windows
rm -rf venv  # macOS/Linux

python -m venv venv
venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt

# Verify
python -c "from pyannote.audio import Pipeline; print('Pyannote OK!')"
```

#### 5. "Out of memory"
```python
# Solution 1: Use smaller Whisper model
# Edit config.py:
WHISPER_MODEL = "tiny"  # Faster, uses less RAM

# Solution 2: Disable reframing (testing only)
REFRAMING_ENABLED = False

# Solution 3: Process shorter videos
```

#### 6. "HuggingFace token not set"
```bash
# Create .env file with token
echo HUGGINGFACE_TOKEN=your_token_here > .env

# Or disable speaker detection
# Edit config.py:
SPEAKER_DETECTION_ENABLED = False
```

#### 7. "ultralytics version error"
```bash
# CRITICAL: ultralytics MUST be <8.2.0 for YOLOv8n-face compatibility
pip install "ultralytics>=8.0.0,<8.2.0"

# Verify
python -c "import ultralytics; print(ultralytics.__version__)"
```

---

### Performance Tuning

#### Speed Optimization

**1. Use GPU acceleration:**
- Install CUDA Toolkit
- Install PyTorch with CUDA support (already in requirements.txt)
- Verify: `python -c "print(__import__('torch').cuda.is_available())"`
- Speedup: 3-5x faster

**2. Use smaller Whisper model:**
```python
# config.py
WHISPER_MODEL = "tiny"  # 10x faster, 85% accuracy
```

**3. Disable unnecessary features (testing only):**
```python
# config.py
REFRAMING_ENABLED = False  # Skip multi-format generation
SPEAKER_DETECTION_ENABLED = False  # Skip speaker diarization
CAPTION_ENABLED = False  # Skip caption generation
```

**4. Parallel processing:**
- Already implemented in `main.py` using ThreadPoolExecutor
- Whisper, YOLOv8, Pyannote run concurrently (3x speedup)

---

#### Memory Optimization

**1. Lazy loading (already implemented):**
- AI models loaded only when first used
- Saves 4-6GB GPU memory

**2. Token optimization (already implemented):**
- Exclude 'words' array from LLM prompts (~70% token savings)

**3. Frame sampling (already implemented):**
- YOLOv8 samples 10 frames instead of all frames (99% reduction)

---

### Logging

**Log files location:**
```
logs/app_YYYYMMDD.log
```

**View logs:**
```bash
# Latest log
tail -f logs/app_20260111.log  # macOS/Linux
type logs\app_20260111.log     # Windows

# Search for errors
grep ERROR logs/app_20260111.log  # macOS/Linux
findstr ERROR logs\app_20260111.log  # Windows
```

**Log levels:**
- INFO: Normal operation
- WARNING: Non-critical issues
- ERROR: Failed operations
- DEBUG: Detailed diagnostic info (disabled in production)

---

## Performance Benchmarks

### Processing Times (30-minute video)

| Configuration | Transcription | Face Detection | Speaker Detection | Clip Detection | Total |
|---------------|---------------|----------------|-------------------|----------------|-------|
| **CPU-only (Intel i5)** | 8-10 min | 2-3 min | 5-7 min | 1-2 min | **20-25 min** |
| **GPU (RTX 3060)** | 2-3 min | 15-30 sec | 1-2 min | 1-2 min | **6-8 min** |

### Model Sizes

| Model | Size | Download Time (10 Mbps) |
|-------|------|-------------------------|
| Whisper (medium) | 1.4 GB | ~5-6 min |
| Pyannote | 600 MB | ~2-3 min |
| YOLOv8n-Face | 6.9 MB | ~5 sec |
| **Total** | **~2 GB** | **~8-10 min** |

---

## Developer Resources

### Documentation

- **API Contracts:** `docs/api-contracts-main.md` (14 REST endpoints)
- **Data Models:** `docs/data-models-schemas.md` (7 core schemas)
- **AI/ML Architecture:** `docs/ai-ml-service-architecture.md` (comprehensive integration guide)
- **Source Tree:** `docs/source-tree-annotated.md` (project structure)

### External Resources

- **Whisper:** https://github.com/openai/whisper
- **Pyannote:** https://github.com/pyannote/pyannote-audio
- **YOLOv8:** https://docs.ultralytics.com/
- **FFmpeg:** https://ffmpeg.org/documentation.html
- **Flask:** https://flask.palletsprojects.com/

---

## Contribution Guidelines

### Code Style

- Follow PEP 8
- Use type hints
- Write docstrings
- Add unit tests for new features

### Testing Requirements

- All new features must have tests
- Maintain >80% code coverage
- Run tests before committing: `pytest tests/`

### Pull Request Process

1. Create feature branch from `main`
2. Implement changes
3. Add/update tests
4. Update documentation
5. Run `pytest tests/`
6. Submit PR with description

---

## Security Considerations

### Data Privacy

- **100% local processing** (no data sent to cloud except LLM API)
- **No telemetry** or tracking
- **User data stays on machine**

### API Security

- CORS enabled (configure allowed origins in production)
- Path traversal protection (input validation)
- No authentication currently (add JWT for production)

### Dependencies

- Regular dependency updates via `pip install --upgrade -r requirements.txt`
- Security audits: `pip install safety && safety check`

---

**Document Status:** Step 6 Complete
**Next Step:** Step 7 - Multi-part integration architecture (skipped for monolith)
**Last Updated:** 2026-01-11
**Version:** 1.0.0
