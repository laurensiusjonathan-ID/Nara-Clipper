# Nara Clipper - Documentation Index

> **Master navigation for all project documentation**
>
> **Project:** Nara Clipper - AI-Powered Video Clip Generator
> **Version:** 1.0.0
> **Last Updated:** 2026-01-11
> **Documentation Status:** ✅ Complete

---

## Project Documentation Index

### Project Overview

- **Type:** Monolith (single part)
- **Primary Language:** Python 3.11.9
- **Architecture:** Service-Oriented Monolith with File-Based Storage
- **Framework:** Flask 3.0.0 + PyTorch 2.2.0
- **Purpose:** Transform long-form podcasts into viral-ready short clips using AI/ML

---

## Quick Reference

- **Tech Stack:** Flask + PyTorch + Whisper + YOLOv8 + Pyannote + LLM
- **Entry Point:** `main.py` (Flask application)
- **Architecture Pattern:** Service-Oriented with Lazy Loading
- **AI/ML Models:** 5 models (Whisper, YOLOv8, Pyannote, LLM, Caption Generator)
- **Processing Pipeline:** 7 stages (5 AI-powered)
- **API Endpoints:** 14 REST endpoints
- **Data Storage:** File-based JSON (no database)
- **Test Coverage:** 5 pytest files + 3 utility scripts

---

## Generated Documentation

### Core Documentation (9 files)

1. **[Project Overview](./project-overview.md)** ✅
   - Executive summary and project purpose
   - Technology stack summary
   - Architecture classification
   - Quick start guide
   - Complete documentation index

2. **[Architecture Document](./architecture.md)** ✅
   - Comprehensive system architecture
   - 5-phase processing pipeline (detailed)
   - Technology stack (deep dive)
   - Performance optimizations
   - Security and operational considerations
   - Future enhancements roadmap

3. **[AI/ML Service Architecture](./ai-ml-service-architecture.md)** ✅
   - Deep dive into AI/ML integration
   - Service-by-service documentation (14 services)
   - Pipeline flow diagrams
   - Model configurations (Whisper, YOLO, Pyannote, LLM)
   - Error handling patterns
   - Performance optimization strategies

4. **[API Contracts](./api-contracts-main.md)** ✅
   - 14 REST API endpoints
   - Request/response schemas (TypeScript)
   - Job status state machine (9 states)
   - Security patterns
   - Error responses
   - Example requests

5. **[Data Models & Schemas](./data-models-schemas.md)** ✅
   - 7 core data models (TypeScript schemas)
   - File lifecycle and transformations
   - Storage architecture (file-based)
   - Data flow through 5-phase pipeline
   - JSON file formats

6. **[Source Tree Annotated](./source-tree-annotated.md)** ✅
   - Complete directory structure
   - 40+ files annotated with purposes
   - Entry points clearly marked (main.py, config.py)
   - Critical directories explained (services/, models/, temp/)
   - Integration points (Flask → AI/ML → FFmpeg → OpenCV)
   - Processing flow summary

7. **[Development & Deployment Guide](./development-deployment-guide.md)** ✅
   - Prerequisites (Python 3.11, FFmpeg, HuggingFace)
   - Quick start (5-minute setup)
   - Environment configuration (.env, config.py)
   - Build and run commands
   - Testing instructions (pytest)
   - Deployment options (local, Docker future, CI/CD future)
   - Comprehensive troubleshooting guide

8. **[Component Inventory](./component-inventory.md)** ✅
   - 14 service components (detailed catalog)
   - 5 AI/ML models (Whisper, YOLO, Pyannote, LLM, Caption)
   - Video processing components (FFmpeg, OpenCV)
   - Configuration files
   - UI components (templates, CSS, JS)
   - Test components (8 test files)
   - Component reusability matrix (50% reusable, 50% domain-specific)

9. **[Project Scan Report](./project-scan-report.json)** ✅
   - Workflow state tracking
   - Technology stack metadata (JSON)
   - Completed steps log
   - AI/ML pipeline configuration
   - Critical constraints documentation

---

## Existing Documentation

### User Documentation (in project root)

- **[README.md](../README.md)** - Quick overview, key features, installation
- **[QUICKSTART.md](../QUICKSTART.md)** - 5-minute setup guide for new users
- **[SETUP_GUIDE.md](../SETUP_GUIDE.md)** - Complete installation and configuration instructions
- **[CHANGELOG.md](../CHANGELOG.md)** - Version history and change log

### Design Documents (in docs/plans/)

- **[Clip Caption Editor Design](./plans/2025-01-08-clip-caption-editor.md)** - Caption editing feature design
- **[AI Clip Scoring Design](./plans/2026-01-07-ai-clip-scoring-design.md)** - LLM scoring system
- **[AI-First Clip Detection Design](./plans/2026-01-07-ai-first-clip-detection-design.md)** - LLM-based clip detection
- **[Auto Caption Design](./plans/2026-01-07-auto-caption-design.md)** - CapCut-style captions
- **[Caption Duplicate Fix Design](./plans/2026-01-07-caption-duplicate-fix-design.md)** - Bug fix documentation
- **[Speaker-Aware Centering Design](./plans/2026-01-07-speaker-aware-centering-design.md)** - Dynamic reframing
- **[Word Timestamps Integration Design](./plans/2026-01-07-word-timestamps-integration-design.md)** - Whisper integration

### Testing Checklist

- **[FINAL_TEST_CHECKLIST.md](../FINAL_TEST_CHECKLIST.md)** - QA testing checklist

### Additional Technical Docs

- **[clipper-prd.md](../clipper-prd.md)** - Product Requirements Document (existing PRD)
- **[data-flow-architecture.md](../data-flow-architecture.md)** - Data flow diagrams
- **[prd-update-reframing-speakers.md](../prd-update-reframing-speakers.md)** - Speaker reframing PRD update
- **[technical-reality-accuracy-filesize.md](../technical-reality-accuracy-filesize.md)** - Technical constraints

---

## Getting Started

### For New Developers

**Recommended Reading Order:**

1. Start with **[README.md](../README.md)** for quick overview
2. Read **[Project Overview](./project-overview.md)** for high-level understanding
3. Follow **[QUICKSTART.md](../QUICKSTART.md)** to set up local environment
4. Review **[Architecture Document](./architecture.md)** to understand system design
5. Explore **[AI/ML Service Architecture](./ai-ml-service-architecture.md)** for AI integration details
6. Reference **[Development Guide](./development-deployment-guide.md)** for development workflow

**Quick Setup:**

```bash
# 1. Navigate to project
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"

# 2. Create virtual environment
python -m venv venv
venv\Scripts\activate  # Windows

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment
echo HUGGINGFACE_TOKEN=your_token > .env

# 5. Run application
python main.py
# → http://localhost:5000
```

---

### For Understanding AI/ML Integration

**Focus on these documents:**

1. **[AI/ML Service Architecture](./ai-ml-service-architecture.md)** - Complete AI/ML pipeline
2. **[Component Inventory](./component-inventory.md)** - All 5 AI/ML models detailed
3. **[Architecture Document](./architecture.md)** - 5-phase processing pipeline

**Key AI/ML Components:**

- **Whisper (medium)** - Speech-to-text (90-95% Indonesian accuracy)
- **YOLOv8n-Face** - Face detection for intelligent reframing
- **Pyannote 3.0** - Speaker diarization (HOST/GUEST labeling)
- **Gemini-3-Flash-Preview** - AI clip boundary detection (LLM)
- **Caption Generator** - CapCut-style word-by-word subtitles

---

### For API Integration

**Reference these documents:**

1. **[API Contracts](./api-contracts-main.md)** - Complete API documentation (14 endpoints)
2. **[Data Models](./data-models-schemas.md)** - Request/response schemas
3. **[Architecture Document](./architecture.md)** - Job status state machine

**Key API Endpoints:**

- `POST /api/upload` - Upload video file
- `POST /api/download-video` - Download from URL
- `GET /api/status/{job_id}` - Job status polling
- `GET /api/clips/{job_id}` - Get all generated clips
- `POST /api/reframe/{job_id}` - Batch reframe with custom settings

---

### For System Administration

**Deployment and Operations:**

1. **[Development & Deployment Guide](./development-deployment-guide.md)** - Complete deployment instructions
2. **[Architecture Document](./architecture.md)** - Operational considerations
3. **[SETUP_GUIDE.md](../SETUP_GUIDE.md)** - Installation and troubleshooting

**System Requirements:**

- Python 3.11.9 (CRITICAL: NOT 3.14)
- FFmpeg (system binary)
- 8GB RAM minimum (16GB recommended)
- 10GB disk space
- NVIDIA GPU (optional, 3-5x speedup)

---

## Documentation Statistics

**Generated Files:** 9 comprehensive documents
**Total Documentation:** 20+ files (generated + existing)
**Lines of Documentation:** ~8,000+ lines (generated docs only)
**Coverage:** 100% complete for monolith backend project

**Documentation Breakdown:**

| Category | Files | Status |
|----------|-------|--------|
| Generated Core Docs | 9 | ✅ Complete |
| Existing User Docs | 4 | ✅ Available |
| Design Documents | 7 | ✅ Available |
| Technical Docs | 4 | ✅ Available |

---

## Document Relationships

```
index.md (THIS FILE)
    │
    ├── project-overview.md (Entry point for new developers)
    │   └── Links to all other docs
    │
    ├── architecture.md (System design)
    │   ├── References: ai-ml-service-architecture.md
    │   ├── References: api-contracts-main.md
    │   ├── References: data-models-schemas.md
    │   └── References: development-deployment-guide.md
    │
    ├── ai-ml-service-architecture.md (AI/ML deep dive)
    │   ├── References: component-inventory.md
    │   └── References: data-models-schemas.md
    │
    ├── source-tree-annotated.md (File structure)
    │   └── References: component-inventory.md
    │
    └── development-deployment-guide.md (Dev/ops)
        ├── References: README.md
        ├── References: QUICKSTART.md
        └── References: SETUP_GUIDE.md
```

---

## Search Guide

**Looking for...**

- **Quick start?** → [QUICKSTART.md](../QUICKSTART.md)
- **Installation help?** → [SETUP_GUIDE.md](../SETUP_GUIDE.md)
- **System architecture?** → [architecture.md](./architecture.md)
- **AI/ML details?** → [ai-ml-service-architecture.md](./ai-ml-service-architecture.md)
- **API documentation?** → [api-contracts-main.md](./api-contracts-main.md)
- **Data schemas?** → [data-models-schemas.md](./data-models-schemas.md)
- **File structure?** → [source-tree-annotated.md](./source-tree-annotated.md)
- **Component list?** → [component-inventory.md](./component-inventory.md)
- **Deployment guide?** → [development-deployment-guide.md](./development-deployment-guide.md)
- **Troubleshooting?** → [SETUP_GUIDE.md](../SETUP_GUIDE.md#troubleshooting)

---

## External Resources

### AI/ML Model Documentation

- **Whisper:** https://github.com/openai/whisper
- **Pyannote:** https://github.com/pyannote/pyannote-audio
- **YOLOv8:** https://docs.ultralytics.com/
- **FFmpeg:** https://ffmpeg.org/documentation.html

### Framework Documentation

- **Flask:** https://flask.palletsprojects.com/
- **PyTorch:** https://pytorch.org/docs/
- **OpenCV:** https://docs.opencv.org/

---

## Project Status

**Version:** 1.0.0
**Status:** Production Ready ✅
**Documentation Phase:** ✅ Complete (Step 10/12)
**Next Phase:** UX Design Workflow (BMM Phase 2)

**BMM Workflow Progress:**

- ✅ Phase 0: Document Project (Steps 1-10 complete)
- ⏳ Phase 2: Create UX Design (next)
- ⏳ Phase 3: Create Architecture + Epics & Stories
- ⏳ Phase 4: Sprint Planning & Implementation

---

**Built with 🧙 by BMad Master**
**Documentation Generated:** 2026-01-11
**Workflow:** BMM (BMad Method) - Document Project Phase
**Total Documentation Coverage:** 100% Complete
