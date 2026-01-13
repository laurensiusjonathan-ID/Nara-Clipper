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
AI_CLIP_MIN_SCORE = 7                     # Minimum score threshold (1-10 scale) - legacy
AI_CLIP_TARGET_RATIO = 4                  # 1 clip per N minutes of video
AI_CLIP_MIN_COUNT = 8                     # Minimum clips regardless of duration
AI_CLIP_MAX_COUNT = 25                    # Maximum clips regardless of duration
AI_CLIP_MIN_DURATION = 30                 # Minimum clip duration (seconds)
AI_CLIP_MAX_DURATION = 90                 # Maximum clip duration (seconds)

# ============================================================
# VIRAL SCORING DIMENSIONS (Story 1.5)
# ============================================================
# Multi-dimensional viral scoring with platform-specific weights
VIRAL_SCORE_THRESHOLD = 75                # Minimum score (0-100 scale) for output

VIRAL_DIMENSIONS = {
    "hook_strength": {
        "description": "Seberapa kuat opening 3 detik pertama",
        "indicators": ["surprising statement", "bold claim", "question", "controversy"],
        "weight_tiktok": 0.40,
        "weight_shorts": 0.30,
        "weight_reels": 0.35,
    },
    "emotional_intensity": {
        "description": "Seberapa kuat emotional response",
        "indicators": ["humor", "inspiration", "anger", "shock", "relatability"],
        "weight_tiktok": 0.35,
        "weight_shorts": 0.30,
        "weight_reels": 0.40,
    },
    "shareability": {
        "description": "Seberapa besar kemungkinan di-share",
        "indicators": ["quotable", "taggable", "debate-worthy", "life advice"],
        "weight_tiktok": 0.25,
        "weight_shorts": 0.40,
        "weight_reels": 0.25,
    },
}

# Platform names for tagging
VIRAL_PLATFORMS = ["tiktok", "shorts", "reels"]

# Dynamic clip count based on video duration (in minutes)
CLIP_COUNT_BY_DURATION = {
    "short": {"max_minutes": 15, "min_clips": 3, "max_clips": 5},
    "medium": {"max_minutes": 45, "min_clips": 5, "max_clips": 10},
    "long": {"max_minutes": float("inf"), "min_clips": 10, "max_clips": 15},
}

# ============================================================
# HOOK COVER CONFIGURATION (Story 1.6)
# ============================================================
# Hook cover generation for viral clips

HOOK_COVER_CONFIG = {
    "duration_sec": (1.5, 3.0),      # Min, Max duration
    "max_words": 10,                  # Maximum words in hook text
    "font_size": 90,                  # Base font size
    "text_animation": "fade_in",      # Subtle fade animation
    "font_family": "Impact",          # Bold, attention-grabbing font
}

# Hook Type Styling
HOOK_TYPE_STYLES = {
    "quote": {
        "emoji": "💬",
        "text_style": "italic",
        "background": "blur_frame",
        "text_wrapper": '"{text}"',
        "color": "#FFFFFF",
    },
    "reaction": {
        "emoji": "😱",
        "text_style": "bold_caps",
        "background": "dark_overlay_70",
        "text_wrapper": "{text}!",
        "color": "#FFFF00",
    },
    "question": {
        "emoji": "❓",
        "text_style": "normal",
        "background": "gradient_blue",
        "text_wrapper": "{text}?",
        "color": "#FFFFFF",
    },
    "controversial": {
        "emoji": "🔥",
        "text_style": "bold",
        "background": "red_tint_30",
        "text_wrapper": "{text}",
        "color": "#FF4444",
    },
}

# Ken Burns Effect Configuration
KEN_BURNS_CONFIG = {
    "zoom_start": 1.0,
    "zoom_end": 1.15,
    "duration_match": True,  # Match cover duration
}

# ============================================================
# CLIP EXTRACTION SETTINGS (Story 1.7)
# ============================================================
# FFmpeg clip extraction with keyframe snapping and validation

FFMPEG_EXTRACT_CONFIG = {
    "audio_codec": "copy",        # CRITICAL: -c:a copy for sync
    "video_codec": "libx264",
    "video_preset": "fast",
    "video_crf": 23,
    "keyframe_snap": True,
    "snap_threshold_sec": 0.5,
}

PARALLEL_CONFIG = {
    "max_concurrent": 3,
    "timeout_per_clip_sec": 120,
}

VALIDATION_CONFIG = {
    "min_file_size_bytes": 100_000,  # 100KB
    "duration_tolerance_sec": 0.5,
    "verify_playable": True,
}

# ============================================================
# LEGACY: AI CLIP SCORING SETTINGS (deprecated, kept for fallback)
# ============================================================
# Two-phase scoring: Keyword filter → LLM ranking
CLIP_SCORING_ENABLED = False              # Disabled - use AI_CLIP_DETECTION instead
TARGET_CLIP_COUNT = 15                    # Target number of final clips
KEYWORD_SCORE_THRESHOLD = 5               # Min keyword score to pass filter (0 = keep all)
LLM_SCORE_THRESHOLD = 5                   # Min LLM score to include (1-10 scale)

# LLM API Settings (VibeDev API - OpenAI compatible)
# Models: gemini-3-flash-preview, gemini-3-pro-preview, gemini-2.5-flash, claude-sonnet-4-5
LLM_API_URL = "https://api.vibe-dev.web.id/v1/chat/completions"
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = "gemini-3-flash-preview"  # Gemini 3 Flash via VibeDev

# ============================================================
# AUTO CAPTION SETTINGS
# ============================================================
CAPTION_ENABLED = True                        # Enable auto captions on reframed videos
CAPTION_STYLE = "hormozi"                     # Options: "simple", "capcut", "hormozi"
# simple: Plain white text, no animation
# capcut: Word-by-word highlight with yellow active word
# hormozi: TRUE Alex Hormozi style (1-2 words, hard cut, center position)
#
# NOTE: When CAPTION_ENABLED=True, Whisper will extract word-level timestamps.
# This adds ~15-20% processing time but is REQUIRED for proper caption sync.
# Disabling captions will skip word timestamp extraction for better performance.

# ============================================================
# HORMOZI CAPTION STYLE (Story 1.8)
# ============================================================
# TRUE Alex Hormozi caption style - proven viral format

HORMOZI_CAPTION_STYLE = {
    "font_family": "Bebas Neue",
    "font_size": 110,
    "uppercase": True,
    "primary_color": "&HFFFFFF&",    # White ONLY (ASS BGR format)
    "number_color": "&H00FFFF&",     # Yellow for numbers (ASS BGR format)
    "outline_color": "&H000000&",    # Black outline
    "outline_width": 7,
    "shadow_depth": 0,               # NO shadow
    "alignment": 2,                  # Bottom-center (changed from 5)
    "margin_v": 50,
}

# Caption positioning per reframe mode
# For 1080x1920 (9:16) video:
# - margin_v is distance from bottom edge when alignment=2
CAPTION_POSITION_BY_MODE = {
    "scale_to_fit": {
        "alignment": 2,              # Bottom-center
        "margin_v": 350,             # ~18% from bottom (leaves room for face in center)
    },
    "crop": {
        "alignment": 2,              # Bottom-center
        "margin_v": 200,             # ~10% from bottom (face usually visible, caption lower)
    },
    "default": {
        "alignment": 2,              # Bottom-center
        "margin_v": 280,             # ~15% from bottom (balanced default)
    },
}

# Animation: NONE (Hard Cut)
HORMOZI_ANIMATION_CONFIG = {
    "transition": "none",            # HARD CUT - no fade, no pop
    "words_per_chunk": 2,            # 1-2 words maximum
}

# Indonesian Long Word Handling
HORMOZI_LONG_WORD_CONFIG = {
    "max_word_length": 12,
    "scale_down_threshold": 10,
    "min_font_size": 80,
    "break_strategy": "syllable",    # pe-ngem-bang-an
}

# 3-Level Timestamp Fallback
HORMOZI_TIMESTAMP_FALLBACK = {
    "level_1": {
        "source": "word_timestamps",
        "condition": "whisper word_timestamps available",
    },
    "level_2": {
        "source": "segment_estimation",
        "condition": "estimate from segment duration / word count",
    },
    "level_3": {
        "source": "phrase_display",
        "condition": "show 3-4 words per segment duration",
    },
}

# Silence Handling
HORMOZI_SILENCE_CONFIG = {
    "detection_threshold_ms": 800,
    "fade_strategy": "fade_last_phrase",
    "fade_duration_ms": 300,
    "clear_screen": True,
}

# ============================================================
# CLIP COMPOSITION SETTINGS (Story 1.8.5)
# ============================================================
# Final clip composition: hook cover + main clip + captions

COMPOSITION_PIPELINE = [
    "1_prepare_hook_cover",    # With VO and text
    "2_prepare_main_clip",     # Raw extracted clip
    "3_burn_captions",         # ASS → hardcoded
    "4_concat_segments",       # Hook + Main
    "5_normalize_audio",       # -16 LUFS target
    "6_validate_output",       # Playability check
]

# FFmpeg Concat Config
CONCAT_CONFIG = {
    "method": "concat_demuxer",
    "transition": "none",      # Direct cut
    "audio_normalize": True,
    "target_lufs": -16,
}

# Caption Burn-in
BURN_IN_CONFIG = {
    "filter": "ass",
    "fontsdir": "./fonts/",
    "force_style": False,      # Use ASS styling
}

# Output Config
OUTPUT_CONFIG = {
    "format": "mp4",
    "video_codec": "libx264",
    "video_preset": "fast",
    "video_crf": 23,
    "audio_codec": "aac",
    "audio_bitrate": "192k",
}

# ============================================================
# SMART REVIEW UI SETTINGS (Story 1.9)
# ============================================================
# Smart defaults for 1-click export flow

SMART_REVIEW_CONFIG = {
    "auto_select_count": 5,
    "auto_select_criteria": "top_score",
    "default_view": "collapsed",
    "primary_cta": "Export Top 5",
}

# Preview Configuration
PREVIEW_CONFIG = {
    "trigger": "hover",
    "delay_ms": 300,
    "autoplay": True,
    "muted": False,
}

# User Flow Distribution (Expected)
USER_FLOW_DISTRIBUTION = {
    "1_click_export": 0.80,      # 80% just click export
    "customize_selection": 0.15,  # 15% customize
    "export_all": 0.05,          # 5% want everything
}

# ============================================================
# EXPORT & DOWNLOAD SETTINGS (Story 1.10)
# ============================================================
# Export configuration for clip output

OUTPUT_DIR = os.path.join(BASE_DIR, "output")

EXPORT_CONFIG = {
    "output_folder": "output/{job_id}/",
    "naming_pattern": "{job_title}_clip{num:02d}_score{score}_{duration}s.mp4",
    "auto_open_folder": True,
    "overwrite_existing": False,
}

# Export Flow Steps
EXPORT_FLOW = [
    "1_validate",       # Check source files exist
    "2_create_folder",  # Create output folder
    "3_copy_files",     # Copy composed clips
    "4_verify",         # Verify playability
    "5_open_folder",    # Auto-open in explorer
]

# File Validation for Export
FILE_VALIDATION = {
    "min_size_bytes": 100_000,  # 100KB minimum
    "max_size_mb": 500,         # 500MB maximum
    "verify_playable": True,    # FFprobe check
}

# Ensure directories exist
for directory in [DOWNLOAD_DIR, CLIPS_DIR, TEMP_DIR, LOGS_DIR, OUTPUT_DIR]:
    os.makedirs(directory, exist_ok=True)

# ============================================================
# JOB STATE MACHINE (Story 1.2)
# ============================================================
JOB_STATES = {
    'QUEUED': 'QUEUED',
    'TRANSCRIBING': 'TRANSCRIBING',
    'ANALYZING': 'ANALYZING',
    'CLIPPING': 'CLIPPING',
    'COMPOSING': 'COMPOSING',
    'COMPLETED': 'COMPLETED',
    'FAILED': 'FAILED'
}

VALID_TRANSITIONS = {
    'QUEUED': ['TRANSCRIBING', 'FAILED'],
    'TRANSCRIBING': ['ANALYZING', 'FAILED'],
    'ANALYZING': ['CLIPPING', 'FAILED'],
    'CLIPPING': ['COMPOSING', 'FAILED'],
    'COMPOSING': ['COMPLETED', 'FAILED'],
    'FAILED': [],
    'COMPLETED': []
}

# Phase weights for overall progress calculation
PHASE_WEIGHTS = {
    'TRANSCRIBING': 0.30,  # 30%
    'ANALYZING': 0.20,     # 20%
    'CLIPPING': 0.20,      # 20%
    'COMPOSING': 0.30      # 30%
}

# Indonesian status messages for each state
STATUS_MESSAGES = {
    'QUEUED': 'Job dalam antrian...',
    'TRANSCRIBING': 'Mentranskrip audio dengan Whisper...',
    'ANALYZING': 'Menganalisis konten untuk clip detection...',
    'CLIPPING': 'Mengekstrak clip dari video...',
    'COMPOSING': 'Membuat caption dan reframing...',
    'COMPLETED': 'Selesai! Clips siap untuk di-review.',
    'FAILED': 'Processing gagal. Silakan cek error log.'
}

# Error recovery suggestions
ERROR_RECOVERY_SUGGESTIONS = {
    'transcription_error': 'Pastikan file video memiliki audio yang jelas.',
    'analysis_error': 'Coba dengan video yang lebih pendek atau cek koneksi internet.',
    'clipping_error': 'Periksa apakah FFmpeg terinstall dengan benar.',
    'composing_error': 'Pastikan ada space disk yang cukup untuk output files.',
    'generic_error': 'Coba upload ulang video atau hubungi support.'
}
