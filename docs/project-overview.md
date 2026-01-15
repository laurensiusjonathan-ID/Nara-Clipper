# Nara Clipper - Project Overview

> **AI-Powered Video Clip Generator for Podcasts and Interviews**
>
> **Version:** 1.0.0
> **Status:** Production Ready ✅
> **Last Updated:** 2026-01-11

---

## 🎯 Project Purpose

Nara Clipper transforms long-form podcasts and interview videos (30-60 minutes) into viral-ready short clips (30-90 seconds) optimized for TikTok, YouTube Shorts, and Instagram Reels.

**Problem Solved:** Content creators spend hours manually identifying and editing viral-worthy moments from long-form videos.

**Solution:** Automated AI/ML pipeline that:
- Transcribes speech with 90-95% accuracy (Indonesian-optimized)
- Detects speakers and labels them (HOST/GUEST)
- Identifies viral-worthy clip boundaries using LLM intelligence
- Centers video on speaker faces using computer vision
- Generates multi-format outputs (9:16, 4:5, 1:1) with CapCut-style captions

**Impact:**
- 30-min video → 15-25 high-quality clips in 20-25 min (CPU) / 6-8 min (GPU)
- Zero manual clip selection or editing required
- Perfect audio preservation across all formats

---

## 📊 Executive Summary

### Project Classification

| Attribute | Value |
|-----------|-------|
| **Repository Type** | Monolith |
| **Project Type** | Backend API + AI/ML Video Processing |
| **Architecture Pattern** | Service-Oriented Monolith with File-Based Storage |
| **Primary Technology** | Flask + PyTorch + AI/ML (Whisper, YOLO, Pyannote, LLM) |
| **Deployment** | Local single-machine (future: cloud-ready) |
| **Data Storage** | File-based JSON (no database) |
| **Processing Model** | Sequential job processing with parallel AI model execution |

### Key Statistics

- **Core Application Files:** 40+ Python/HTML/CSS/JS files
- **Service Layer:** 14 services (~3,500 lines)
- **AI/ML Models:** 5 models (Whisper, YOLOv8, Pyannote, LLM, Caption Generator)
- **Processing Pipeline:** 7 stages (5 AI-powered)
- **API Endpoints:** 14 REST endpoints
- **Data Schemas:** 7 core models
- **Test Coverage:** 5 test files
- **Documentation:** 7 comprehensive guides

---

## 🛠️ Technology Stack Summary

### Core Framework & Runtime

| Component | Version | Purpose | Type |
|-----------|---------|---------|------|
| **Python** | 3.11.9 | Runtime environment | Required |
| **Flask** | 3.0.0 | REST API backend | Framework |
| **PyTorch** | 2.2.0 (CUDA 11.8) | Deep learning runtime | ML Framework |
| **FFmpeg** | System binary | Video/audio processing | Media |
| **OpenCV** | 4.8.0 - 4.10.x | Frame manipulation | Media |

### AI/ML Models Stack

| Model | Purpose | GPU | Model Size |
|-------|---------|-----|------------|
| **OpenAI Whisper** (medium) | Speech-to-text transcription | ✅ CUDA | 1.4 GB |
| **YOLOv8n-Face** | Face detection & centering | ✅ CUDA | 6.9 MB |
| **Pyannote Speaker Diarization** 3.0 | Speaker labeling (HOST/GUEST) | ✅ CUDA | 600 MB |
| **Gemini-3-Flash-Preview** | AI clip boundary detection | ❌ API | - |
| **Caption Generator** (Custom) | CapCut-style subtitles | ❌ - | - |

**Total Model Storage:** ~2 GB (auto-downloaded on first run)

### Supporting Technologies

| Category | Technologies |
|----------|-------------|
| **Video Processing** | ffmpeg-python 0.2.0, yt-dlp (YouTube downloading) |
| **Web Framework** | flask-cors 4.0.0, python-dotenv 1.0.0 |
| **Deep Learning** | torchaudio 2.2.0, torchvision 0.17.0, pytorch-lightning 2.1.4 |
| **Utilities** | rich (terminal output), soundfile (audio I/O) |
| **Testing** | pytest (not in requirements, manual install) |

### Critical Version Constraints

⚠️ **ultralytics MUST be <8.2.0** (YOLOv8n-face compatibility)
⚠️ **Python MUST be 3.11.x** (NOT 3.14 - NumPy build errors)
⚠️ **pyannote.audio 3.3.2** requires torchaudio >= 2.2.0
⚠️ **FFmpeg audio codec MUST use `-c:a copy`** (prevent desync)

---

## 🏗️ Architecture Type

**Pattern:** Service-Oriented Monolith

**Characteristics:**
- Single deployable application (monolith)
- Services organized by business capability (service-oriented)
- File-based storage (no database)
- Lazy-loaded AI models (memory optimization)
- Parallel processing for AI tasks (ThreadPoolExecutor)

**Architecture Diagram:**

```
┌───────────────────────────────────────────────┐
│           Flask Application (main.py)          │
├───────────────────────────────────────────────┤
│              14 REST API Endpoints             │
├───────────────────────────────────────────────┤
│          Service Layer (14 services)           │
│  ┌─────────┬─────────┬─────────┬─────────┐   │
│  │ Whisper │  YOLO   │Pyannote │LLM Clip │   │
│  │ Service │Detector │Detector │Detector │   │
│  └────┬────┴────┬────┴────┬────┴────┬────┘   │
│       │         │         │         │         │
│       ▼         ▼         ▼         ▼         │
│  ┌─────────┬─────────┬─────────┬─────────┐   │
│  │Whisper  │YOLOv8n  │Pyannote │Gemini-3 │   │
│  │ medium  │  Face   │   3.0   │  Flash  │   │
│  └─────────┴─────────┴─────────┴─────────┘   │
├───────────────────────────────────────────────┤
│         Video Processing (FFmpeg/OpenCV)       │
├───────────────────────────────────────────────┤
│       File Storage (temp/{job_id}/)            │
└───────────────────────────────────────────────┘
```

**Key Design Decisions:**
1. **Lazy Loading:** AI models loaded only when first used (saves 4-6GB GPU memory)
2. **Parallel Execution:** 3 AI models run concurrently (3x speedup)
3. **Token Optimization:** Exclude 'words' array from LLM prompts (~70% savings)
4. **Frame Sampling:** YOLO samples 10 frames instead of all (99% reduction)
5. **Audio Copy Codec:** FFmpeg copies audio without re-encoding (prevents desync)

---

## 📁 Repository Structure

**Type:** Monolith (single part)

**Organization:**

```
Nara Clipper/
├── main.py                    # Entry point - Flask app + pipeline
├── config.py                  # Configuration management
├── services/                  # Business logic (14 services)
├── models/                    # AI/ML model files
├── config/                    # Configuration JSON files
├── templates/                 # HTML templates (web UI)
├── static/                    # CSS, JavaScript
├── temp/                      # Runtime data (file-based storage)
├── downloads/                 # Uploaded/downloaded videos
├── logs/                      # Application logs
├── tests/                     # Test suite
└── docs/                      # Documentation (7 generated files)
```

**Total Files:** 40+ core application files (excluding _bmad framework)

**Lines of Code:** ~4,000 lines Python (services layer ~3,500 lines)

---

## 🔗 Documentation Index

### Complete Documentation Suite

1. **📘 Project Overview** (this file)
   - High-level project information
   - Technology stack summary
   - Architecture classification

2. **📘 [Architecture Document](architecture.md)**
   - Comprehensive system architecture
   - 5-phase processing pipeline
   - Technology stack details
   - Performance optimizations
   - Security and operational considerations

3. **📘 [AI/ML Service Architecture](ai-ml-service-architecture.md)**
   - Deep dive into AI/ML integration
   - Service-by-service documentation
   - Pipeline flow diagrams
   - Model configurations
   - Error handling patterns

4. **📘 [API Contracts](api-contracts-main.md)**
   - 14 REST API endpoints
   - Request/response schemas
   - Job status state machine
   - Security patterns
   - Error responses

5. **📘 [Data Models & Schemas](data-models-schemas.md)**
   - 7 core data models
   - TypeScript schemas
   - File lifecycle
   - Data transformations
   - Storage architecture

6. **📘 [Source Tree Annotated](source-tree-annotated.md)**
   - Complete directory structure
   - File-by-file annotations
   - Entry points and critical files
   - Integration points
   - Processing flow summary

7. **📘 [Development & Deployment Guide](development-deployment-guide.md)**
   - Prerequisites and setup
   - Environment configuration
   - Build and run commands
   - Testing instructions
   - Deployment options
   - Troubleshooting guide

8. **📘 [Component Inventory](component-inventory.md)**
   - Service components catalog
   - AI/ML models inventory
   - Utility components
   - Configuration files

### User Documentation

- **[README.md](../README.md)** - Quick overview and features
- **[QUICKSTART.md](../QUICKSTART.md)** - 5-minute setup guide
- **[SETUP_GUIDE.md](../SETUP_GUIDE.md)** - Complete installation instructions
- **[CHANGELOG.md](../CHANGELOG.md)** - Version history

### Design Documents

Located in `docs/plans/`:
- AI clip scoring design
- AI-first clip detection design
- Auto-caption design
- Caption duplicate fix design
- Speaker-aware centering design
- Word timestamps integration design

---

## 🚀 Quick Start

### For Developers

```bash
# Clone and setup
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
python -m venv venv
venv\Scripts\activate  # Windows

# Install dependencies
pip install -r requirements.txt

# Configure environment
echo HUGGINGFACE_TOKEN=your_token > .env

# Run application
python main.py
# → http://localhost:5000
```

### For Users

1. Read **[QUICKSTART.md](../QUICKSTART.md)** for 5-minute setup
2. Read **[SETUP_GUIDE.md](../SETUP_GUIDE.md)** for detailed instructions
3. Run `python main.py` and open browser to http://localhost:5000
4. Upload video or paste URL
5. Download generated clips in 9:16, 4:5, or 1:1 formats

---

## 📈 Performance Characteristics

### Processing Times (30-minute video)

| Configuration | Time | Clips Generated |
|---------------|------|-----------------|
| **CPU (Intel i5)** | 20-25 min | 15-25 clips |
| **GPU (RTX 3060)** | 6-8 min | 15-25 clips |

### Storage Requirements

| Component | Size |
|-----------|------|
| Application Code | ~500 MB |
| AI Models (downloaded once) | ~2 GB |
| PyTorch + CUDA | ~3 GB |
| Working Space | ~3.5 GB |
| **Total** | **~10 GB** |

### Accuracy Metrics

| Model | Accuracy | Language |
|-------|----------|----------|
| Whisper (medium) | 90-95% | Indonesian |
| YOLOv8n-Face | 95% | - |
| Pyannote Diarization | High | Language-agnostic |
| LLM Clip Detection | Context-aware scoring (1-10) | Any |

---

## 🎯 Use Cases

1. **Podcast Creators:** Convert 60-min podcasts into 30+ viral clips
2. **Interview Content:** Extract best Q&A moments from interviews
3. **YouTube Creators:** Repurpose long videos for Shorts
4. **Social Media Managers:** Generate multi-format content for TikTok/IG
5. **Content Agencies:** Batch process client videos

**Target Audience:**
- Indonesian podcast creators
- Content creators with limited video editing skills
- Agencies needing automated clip generation

---

## ⚙️ System Requirements

### Minimum (CPU-only)

- Python 3.11.9
- FFmpeg
- 8GB RAM
- 10GB disk space
- Internet (first-time model download only)

### Recommended (GPU-accelerated)

- NVIDIA GPU with CUDA support (RTX 3060+)
- 16GB RAM
- 6GB+ VRAM
- 15GB disk space

**Performance Gain:** 3-5x faster with GPU

---

## 🔐 Security & Privacy

- **100% local processing** (except LLM API calls)
- **No telemetry or tracking**
- **User data stays on machine**
- **No authentication** (add JWT for production)
- **CORS enabled** (configure origins for production)

---

## 🐛 Known Limitations

1. **Single video processing** (no batch queue)
2. **File-based storage** (no database scalability)
3. **Python 3.11.9 only** (3.14+ has compatibility issues)
4. **ultralytics <8.2.0 lock** (face model compatibility)
5. **HuggingFace token required** (for speaker detection)

**Future Enhancements:**
- Batch processing queue
- Database migration (PostgreSQL)
- Cloud deployment support
- Real-time preview
- Transcript editing

---

## 📞 Support & Resources

### Getting Help

- **Logs:** Check `logs/app_YYYYMMDD.log`
- **Documentation:** Read comprehensive guides in `docs/`
- **Troubleshooting:** See [Development Guide](development-deployment-guide.md)

### External Resources

- **Whisper:** https://github.com/openai/whisper
- **Pyannote:** https://github.com/pyannote/pyannote-audio
- **YOLOv8:** https://docs.ultralytics.com/
- **FFmpeg:** https://ffmpeg.org/documentation.html
- **Flask:** https://flask.palletsprojects.com/

---

## 📝 Project Status

**Current Version:** 1.0.0
**Status:** Production Ready ✅
**Last Updated:** 2026-01-11

**Recent Achievements:**
- ✅ Smart clip algorithm (30-60s target)
- ✅ Audio preservation (FFmpeg `-c:a copy`)
- ✅ Indonesian-optimized Whisper model
- ✅ Face centering with outlier filtering
- ✅ Speaker-aware reframing
- ✅ CapCut-style captions
- ✅ Multi-format output (9:16, 4:5, 1:1)

**Next Steps:**
- Phase 2 planning (UX Design workflow)
- Architecture review
- Epics & stories creation
- Implementation sprint planning

---

**Built with 🧙 by BMad Master**
**Documentation Generated:** 2026-01-11
**Workflow:** BMM (BMad Method) - Document Project Phase
