"""
Configuration file for Video Clipper
Contains all settings for video processing, AI models, and server configuration
"""

import os

# Base paths
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DOWNLOAD_DIR = os.path.join(BASE_DIR, "downloads")
CLIPS_DIR = os.path.join(BASE_DIR, "clips")
TEMP_DIR = os.path.join(BASE_DIR, "temp")
LOGS_DIR = os.path.join(BASE_DIR, "logs")

# Video processing settings
MIN_CLIP_DURATION = 30  # seconds (increased from 15 to reduce clip count)
MAX_CLIP_DURATION = 120  # seconds
SUPPORTED_FORMATS = ['mp4', 'mov', 'avi', 'mkv', 'webm']
MAX_FILE_SIZE = 5 * 1024**3  # 5GB

# Whisper settings
WHISPER_MODEL = "medium"  # tiny, base, small, medium, large
# Recommended for Indonesian: "small" (balanced) or "medium" (best quality)
# "base" model has 70-80% accuracy for Indonesian (many errors)
# "small" model has 85-90% accuracy for Indonesian (recommended)
# "medium" model has 90-95% accuracy for Indonesian (production quality)
WHISPER_LANGUAGE = "id"  # Indonesian default, auto-detect available

# ClipsAI settings
TOPIC_SHIFT_THRESHOLD = 0.75  # 0-1 scale (increased from 0.65 to reduce clip count)
IMPORTANCE_THRESHOLD = 0.6  # 0-1 scale

# Video Reframing settings
REFRAMING_ENABLED = True
TARGET_FORMATS = ["9:16", "4:5", "1:1"]  # Multi-format output
REFRAME_MODE = "scale_to_fit"  # Options: "crop", "scale_to_fit"
# crop: Traditional crop and zoom (may cut off content)
# scale_to_fit: Fit video with blur background (recommended for pre-zoomed videos)
FACE_DETECTION_MODEL = "yolov8n-face.pt"  # Face-specific YOLOv8 model (compatible with ultralytics <8.2)
FACE_CENTERING = True  # Smart face centering with outlier filtering

# Speaker-Aware Centering (requires both face detection and speaker diarization)
SPEAKER_AWARE_CENTERING = False  # Follow active speaker instead of average position
MIN_SPEAK_DURATION = 1.5  # Seconds before switching to new speaker (prevents ping-pong)
PAN_DURATION = 0.3  # Seconds for smooth pan transition between speakers
FALLBACK_TO_CENTER = True  # Use center position if detection fails

# Speaker Detection settings
SPEAKER_DETECTION_ENABLED = True  # Disabled: Need to accept pyannote/speaker-diarization-community-1
MAX_SPEAKERS = 2  # Optimal for interviews
DIARIZATION_MODEL = "pyannote/speaker-diarization-3.0"

# Video format dimensions
VIDEO_FORMATS = {
    "16:9": (1920, 1080),   # Source (podcast)
    "9:16": (1080, 1920),   # TikTok, YouTube Shorts
    "4:5": (1080, 1350),    # Instagram Feed
    "1:1": (1080, 1080),    # Square
}

# Flask server settings
HOST = "127.0.0.1"
PORT = 5000
DEBUG = False  # Set to True for development

# HuggingFace token for Pyannote (user needs to set this)
HUGGINGFACE_TOKEN = os.getenv("HUGGINGFACE_TOKEN", "")  # Set via environment variable

# ============================================================
# AI CLIP DETECTION SETTINGS (New - replaces old scoring)
# ============================================================
# AI-First detection: LLM identifies clip boundaries with full context
AI_CLIP_DETECTION_ENABLED = True          # Use AI for clip detection (recommended)
AI_CLIP_MIN_SCORE = 7                     # Minimum score threshold (1-10 scale)
AI_CLIP_TARGET_RATIO = 4                  # 1 clip per N minutes of video
AI_CLIP_MIN_COUNT = 8                     # Minimum clips regardless of duration
AI_CLIP_MAX_COUNT = 25                    # Maximum clips regardless of duration
AI_CLIP_MIN_DURATION = 30                 # Minimum clip duration (seconds)
AI_CLIP_MAX_DURATION = 90                 # Maximum clip duration (seconds)

# ============================================================
# LEGACY: AI CLIP SCORING SETTINGS (deprecated, kept for fallback)
# ============================================================
# Two-phase scoring: Keyword filter → LLM ranking
CLIP_SCORING_ENABLED = False              # Disabled - use AI_CLIP_DETECTION instead
TARGET_CLIP_COUNT = 15                    # Target number of final clips
KEYWORD_SCORE_THRESHOLD = 5               # Min keyword score to pass filter (0 = keep all)
LLM_SCORE_THRESHOLD = 5                   # Min LLM score to include (1-10 scale)

# LLM API Settings (VibeDev API - OpenAI compatible)
LLM_API_URL = "https://api.vibe-dev.web.id/v1/chat/completions"
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = "gemini-3-flash-preview"  # Options: gemini-3-flash-preview, gemini-3-pro-preview

# ============================================================
# AUTO CAPTION SETTINGS
# ============================================================
CAPTION_ENABLED = True                        # Enable auto captions on reframed videos
CAPTION_STYLE = "capcut"                      # Options: "simple", "capcut"
# simple: Plain white text, no animation
# capcut: Word-by-word highlight with yellow active word
#
# NOTE: When CAPTION_ENABLED=True, Whisper will extract word-level timestamps.
# This adds ~15-20% processing time but is REQUIRED for proper caption sync.
# Disabling captions will skip word timestamp extraction for better performance.

# Ensure directories exist
for directory in [DOWNLOAD_DIR, CLIPS_DIR, TEMP_DIR, LOGS_DIR]:
    os.makedirs(directory, exist_ok=True)
