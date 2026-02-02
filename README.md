# 🎬 Nara Clipper

**Turn long-form videos into viral-ready clips — automatically.**

Nara Clipper uses AI to find the best moments in your podcasts, interviews, and long videos, then generates perfectly formatted clips for TikTok, Instagram Reels, and YouTube Shorts.

### Why Nara Clipper?

- **Smart AI Detection**: Automatically identifies engaging moments, topic shifts, and highlights
- **Face-Tracking Reframing**: Keeps the active speaker centered in every clip
- **Multi-Format Output**: One video → multiple aspect ratios (9:16, 4:5, 1:1)
- **Zero Manual Editing**: From YouTube URL to ready-to-post clips in minutes
- **Full Control**: Lite mode for quick testing, Full mode for professional results

### Perfect for:
- 🎙️ Podcast creators repurposing episodes
- 📹 Interview content into bite-sized clips
- 🎓 Educational content highlights
- 🎬 Content agencies managing multiple clients

---

**Quick Start**: Get clips in 3 minutes with Docker, or 10 minutes with manual setup.

---

## ✨ Features

### 🤖 AI-Powered Clip Detection
- Automatically finds engaging moments using semantic analysis
- Detects topic shifts and conversation highlights
- Scores clips by virality potential
- Configurable thresholds for quality control

### 🎯 Smart Video Reframing
- **Face tracking**: Keeps speakers centered using YOLO detection
- **Multi-format**: Generates 9:16 (TikTok/Reels), 4:5 (Instagram), 1:1 (Twitter) simultaneously
- **Smooth transitions**: Professional-quality output
- **Lite mode fallback**: Center-crop for CPU-only systems

### 🗣️ Advanced Audio Processing
- **Speech recognition**: Whisper-powered transcription (supports 50+ languages)
- **Auto-captions**: Generates animated captions with customizable styling
- **Hook detection**: Creates attention-grabbing 3-second intro clips
- **Audio preservation**: Zero quality loss across all formats

### 📥 Flexible Input Sources
- YouTube URLs (public videos)
- Direct video uploads (MP4, MOV, AVI, MKV, WebM)
- Batch processing for multiple videos
- Browser cookie support for private/age-restricted videos

### ⚙️ Two Deployment Modes

**Lite Mode** (CPU-only, fast setup)
- Core AI clip detection
- Basic center-crop reframing
- Perfect for testing and low-resource systems
- 2-5 minute setup time

**Full Mode** (GPU-accelerated, professional)
- All lite features +
- Face tracking with YOLO
- Premium quality output
- Best for production use

---

## 🚀 Quick Start

### Option 1: Docker (Recommended - Easiest)

**Prerequisites**: Docker Desktop installed ([download here](https://www.docker.com/products/docker-desktop))

```bash
# 1. Clone the repository
git clone https://github.com/yourusername/nara-clipper.git
cd nara-clipper

# 2. Copy environment template
cp .env.example .env

# 3. Add your API keys to .env (see Configuration below)

# 4. Run with Docker
docker-compose up
```

**That's it!** Open `http://localhost:5000` in your browser.

---

### Option 2: Manual Setup (Windows)

**Prerequisites**:
- Python 3.11+ ([download here](https://www.python.org/downloads/))
- FFmpeg ([installation guide](https://ffmpeg.org/download.html))
- (Optional) NVIDIA GPU with CUDA 11.8 for Full mode

#### Lite Mode (CPU-only, 5 min setup)

```bash
# 1. Create virtual environment
python -m venv venv
venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements/requirements-lite.txt

# 3. Copy and configure environment
cp .env.example .env
# Edit .env with your API keys

# 4. Run
start-lite.bat
```

Open `http://localhost:5000` in your browser.

#### Full Mode (GPU-accelerated, 15 min setup)

```bash
# 1. Create virtual environment
python -m venv venv
venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Copy and configure environment
cp .env.example .env
# Edit .env with your API keys

# 4. Run
start.bat
```

**Verify GPU setup**:
```bash
python -c "import torch; print('CUDA available:', torch.cuda.is_available())"
```

---

## ⚙️ Configuration

### Required: API Keys (`.env` file)

Copy `.env.example` to `.env` and add **one** AI provider:

```env
# AI Clip Detection (pilih salah satu)
OPENAI_API_KEY=sk-...              # OpenAI GPT models
ANTHROPIC_API_KEY=sk-ant-...       # Claude models (recommended)
GROQ_API_KEY=gsk_...               # Groq (fast, free tier)
```

**Get API Keys**:
- **Anthropic (recommended)**: https://console.anthropic.com/
- OpenAI: https://platform.openai.com/api-keys
- Groq: https://console.groq.com/

---

### Optional: Application Settings (`config.py`)

Edit `config.py` to customize behavior:

```python
# Mode Selection
LITE_MODE = False  # True = CPU-only, False = GPU-accelerated

# Clip Duration
MIN_CLIP_DURATION = 30   # seconds
MAX_CLIP_DURATION = 120  # seconds

# Output Formats
TARGET_FORMATS = ["9:16", "4:5", "1:1"]  # TikTok, Instagram, Twitter

# Language & Transcription
WHISPER_LANGUAGE = "id"  # "id" (Indonesian), "en" (English), None (auto-detect)

# Face Tracking (Full mode only)
FACE_CENTERING = True  # Keep active speaker centered
```

**Common Adjustments**:
- **Faster processing**: Set `MIN_CLIP_DURATION = 45` (fewer clips)
- **English videos**: Set `WHISPER_LANGUAGE = "en"`
- **CPU-only**: Set `LITE_MODE = True`
- **Single format**: Set `TARGET_FORMATS = ["9:16"]`

---

## 📖 How to Use

### Web Interface (Recommended)

1. **Start the application**
   ```bash
   # Docker
   docker-compose up

   # OR manual
   start.bat          # Full mode
   start-lite.bat     # Lite mode
   ```

2. **Open browser**: Go to `http://localhost:5000`

3. **Process a video**:
   - **Option A**: Paste YouTube URL
   - **Option B**: Upload video file (MP4, MOV, etc.)

4. **Configure settings** (optional):
   - Select output formats (9:16, 4:5, 1:1)
   - Adjust clip duration range
   - Choose language for transcription

5. **Click "Generate Clips"** and wait

6. **Download results**:
   - All clips saved to `output/YYYYMMDD-ChannelName-VideoTitle/`
   - Each clip includes: video file, thumbnail, captions, metadata

---

### Batch Processing

Process multiple videos automatically:

```bash
# Create batch list
echo https://youtube.com/watch?v=VIDEO_ID_1 > batch.txt
echo https://youtube.com/watch?v=VIDEO_ID_2 >> batch.txt

# Run batch processor
python scripts/batch_process.py --input batch.txt
```

---

## 📁 Output Structure

```
output/
└── 20260202-PodcastName-EpisodeTitle-abc123/
    ├── metadata.json              # Video info & processing stats
    ├── transcript.json            # Full transcript with timestamps
    ├── clips/
    │   ├── clip_001_9-16.mp4     # Vertical (TikTok/Reels)
    │   ├── clip_001_4-5.mp4      # Portrait (Instagram)
    │   ├── clip_001_1-1.mp4      # Square (Twitter)
    │   ├── clip_001.srt          # Captions file
    │   ├── thumbnail.jpg         # Clip preview
    │   └── metadata.json         # Clip-specific data
    └── analysis/
        ├── faces.json             # Face detection data
        └── scores.json            # Virality scores
```

Each clip folder contains:
- ✅ Ready-to-upload video files (all formats)
- ✅ SRT caption files
- ✅ Thumbnail images
- ✅ Metadata (timestamps, scores)

---

## ❓ Troubleshooting & FAQ

### Common Issues

**❌ "CUDA not available" / GPU not detected**
```bash
# Check GPU status
python -c "import torch; print('CUDA:', torch.cuda.is_available())"

# Fix: Install CUDA 11.8
# Download: https://developer.nvidia.com/cuda-11-8-0-download-archive
```

**❌ "ffmpeg not found"**
```bash
# Windows: Download from https://ffmpeg.org/download.html
# Extract to C:\ffmpeg and add to PATH

# Verify installation
ffmpeg -version
```

**❌ Processing too slow**
- **Lite mode**: Already optimized for CPU
- **Full mode**:
  - Enable GPU: Ensure CUDA 11.8 installed
  - Reduce quality: Set `WHISPER_MODEL = "small"` in `config.py`
  - Increase min duration: Set `MIN_CLIP_DURATION = 45` (generates fewer clips)

**❌ Too many/few clips generated**
```python
# In config.py:
MIN_CLIP_DURATION = 45        # Increase = fewer clips
TOPIC_SHIFT_THRESHOLD = 0.85  # Increase = stricter detection (fewer clips)
IMPORTANCE_THRESHOLD = 0.7    # Increase = only high-quality clips
```

**❌ "Out of memory" error**
- Close other applications
- Reduce video resolution before upload
- Use Lite mode instead of Full mode
- Process shorter video segments

---

### FAQ

**Q: What video length works best?**
A: 10-60 minutes is optimal. Shorter videos may not have enough content, longer videos take more processing time.

**Q: Can I use private/unlisted YouTube videos?**
A: Yes, add cookies file support:
1. Install browser extension: [Get cookies.txt](https://chrome.google.com/webstore/detail/get-cookiestxt)
2. Export cookies to `cookies.txt` in project root
3. Set `COOKIES_FILE = "cookies.txt"` in `config.py`

**Q: Which AI provider should I use?**
A:
- **Claude (Anthropic)**: Best quality, recommended
- **GPT-4 (OpenAI)**: Good quality, more expensive
- **Groq**: Fastest, free tier available, decent quality

**Q: What's the difference between Lite and Full mode?**
A:
- **Lite**: CPU-only, uses center-crop for reframing (faster setup)
- **Full**: GPU-accelerated, uses face tracking to keep speakers centered (better quality)

**Q: Do I need a GPU?**
A: No. Lite mode works great on CPU-only. Full mode gives better framing with face tracking but requires NVIDIA GPU.

**Q: What languages are supported?**
A: 50+ languages via Whisper. Best results: English, Indonesian, Spanish, French, German.

**Q: Can I customize caption styling?**
A: Yes, edit caption templates in `core/caption_generator.py` or use settings in web UI.

**Q: How much does processing cost?**
A: API costs only:
- Anthropic (Claude): ~$0.05-0.30 per 30min video (recommended)
- OpenAI (GPT-4): ~$0.10-0.50 per 30min video
- Groq: Free tier covers ~50 videos/month

---

## 💻 System Requirements

### Minimum (Lite Mode)
- **OS**: Windows 10/11, Linux, macOS
- **CPU**: 4 cores (Intel i5 / AMD Ryzen 5)
- **RAM**: 8GB
- **Storage**: 10GB free space
- **Features**: AI clip detection, center-crop reframing, captions
- **Processing**: ~3-5 minutes per 30min video

### Recommended (Full Mode)
- **OS**: Windows 10/11, Linux
- **CPU**: 6+ cores (Intel i7 / AMD Ryzen 7)
- **RAM**: 16GB
- **GPU**: NVIDIA RTX 3060 or better (4GB+ VRAM)
- **Storage**: 20GB free space
- **CUDA**: 11.8
- **Features**: All Lite features + face tracking with YOLO
- **Processing**: ~1-3 minutes per 30min video

---

## 🗺️ Roadmap

**Planned Features**:
- [ ] Web UI caption styling customization
- [ ] Batch export to social media (direct upload to TikTok/Instagram)
- [ ] Custom AI prompts for clip detection
- [ ] Video trimming before processing
- [ ] Multi-language caption support
- [ ] Cloud deployment option (AWS/GCP)

**Vote for features**: [Open an issue](../../issues) with `[Feature Request]` tag

---

## 🤝 Contributing

Contributions welcome! Whether you're fixing bugs, adding features, or improving docs:

1. Fork the repository
2. Create feature branch: `git checkout -b feature/amazing-feature`
3. Commit changes: `git commit -m 'feat: add amazing feature'`
4. Push to branch: `git push origin feature/amazing-feature`
5. Open a Pull Request

**Developer docs**: See [docs/](docs/) for architecture and API reference

---

## 📄 License

This project is licensed under the **MIT License** - see [LICENSE](LICENSE) file for details.

**TL;DR**: Free to use, modify, and distribute. Commercial use allowed.

---

## 🙏 Credits & Acknowledgments

Built with amazing open-source projects:

- **[Whisper](https://github.com/openai/whisper)** - OpenAI's speech recognition
- **[YOLOv8](https://github.com/ultralytics/ultralytics)** - Face detection
- **[FFmpeg](https://ffmpeg.org/)** - Video processing
- **[yt-dlp](https://github.com/yt-dlp/yt-dlp)** - Video downloading
- **[Flask](https://flask.palletsprojects.com/)** - Web framework

AI providers:
- **[Anthropic Claude](https://anthropic.com/)** - Semantic analysis
- **[OpenAI GPT](https://openai.com/)** - Alternative AI backend
- **[Groq](https://groq.com/)** - Fast inference

---

## 💬 Support & Community

- **Bug reports**: [Open an issue](../../issues)
- **Feature requests**: [Start a discussion](../../discussions)
- **Questions**: Check [FAQ](#-troubleshooting--faq) first

---

## ⭐ Star History

If Nara Clipper helps your content creation workflow, please star the repo!

[![Star History Chart](https://api.star-history.com/svg?repos=yourusername/nara-clipper&type=Date)](https://star-history.com/#yourusername/nara-clipper&Date)

---

**Made with ❤️ for content creators**
