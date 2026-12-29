"""
Configuration file for Video Clipper
Contains all settings for video processing, AI models, and server configuration
"""

import math
import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# =============================================================================
# LITE MODE TOGGLE
# =============================================================================
# Set to True for lightweight package testing (no GPU, smaller models)
# - Disables speaker detection (no Pyannote)
# - Disables face tracking (no YOLO) - uses center crop + blur instead
# - Uses smaller Whisper model
# - Keeps AI clip detection (core value)
# - Keeps TTS hooks
LITE_MODE = True

# Base paths
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DOWNLOAD_DIR = os.path.join(BASE_DIR, "downloads")
CLIPS_DIR = os.path.join(BASE_DIR, "clips")
TEMP_DIR = os.path.join(BASE_DIR, "temp")
LOGS_DIR = os.path.join(BASE_DIR, "logs")
FONTS_DIR = os.path.join(BASE_DIR, "assets", "fonts")

# yt-dlp settings
# Browser for cookies: "chrome", "firefox", "edge", "brave", or None to disable
# Note: Chrome locks database when running - close Chrome first or use Firefox
COOKIES_BROWSER = None  # Disabled - using cookies.txt instead
COOKIES_FILE = os.path.join(BASE_DIR, "cookies.txt")  # Netscape format cookies file
# Optional YouTube player-client override for yt-dlp (comma-separated, e.g.
# "tv,web"). Empty = yt-dlp's default client set. The pipeline previously
# forced android_vr here ("HD formats without PO token"), but yt-dlp
# >= 2026.08 skips those formats without a GVS PO Token, collapsing format
# selection to 18 (360p) which then fails HTTP 403 — default clients work.
YTDLP_PLAYER_CLIENT = os.getenv("YTDLP_PLAYER_CLIENT", "")

# Video processing settings
MIN_CLIP_DURATION = 30  # seconds (increased from 15 to reduce clip count)
MAX_CLIP_DURATION = 120  # seconds
SUPPORTED_FORMATS = ['mp4', 'mov', 'avi', 'mkv', 'webm']
MAX_FILE_SIZE = 5 * 1024**3  # 5GB

# Thumbnail file names to search for in output folders
THUMBNAIL_NAMES = ["thumbnail.jpg", "thumbnail.png", "cover.jpg", "cover.png"]

# Whisper settings
WHISPER_MODEL = "medium"  # Default fallback: tiny, base, small, medium, large
WHISPER_LANGUAGE = "id"  # Indonesian default, auto-detect available

# Language-specific Whisper models (optimized speed vs accuracy)
# Indonesian needs medium for good accuracy, English works well with small
WHISPER_MODEL_BY_LANGUAGE = {
    "id": "small",
    "en": "base",
    "default": "small",
}

def get_whisper_model(language: str = None) -> str:
    """Get optimal Whisper model for the detected/specified language."""
    lang = language or WHISPER_LANGUAGE or "id"
    lang = lang.split("-")[0].lower()  # Normalize: "en-US" -> "en"
    return WHISPER_MODEL_BY_LANGUAGE.get(lang, WHISPER_MODEL_BY_LANGUAGE["default"])

# Language-specific optimizations
# English videos generate 50%+ more segments → slower diarization
# Skip word timestamps for English to reduce segment count (faster but less precise captions)
DISABLE_WORD_TIMESTAMPS_FOR_ENGLISH = False  # Set True to speed up English videos

# ClipsAI settings
TOPIC_SHIFT_THRESHOLD = 0.75  # 0-1 scale (increased from 0.65 to reduce clip count)
IMPORTANCE_THRESHOLD = 0.6  # 0-1 scale

# Video Reframing settings
REFRAMING_ENABLED = True
TARGET_FORMATS = ["9:16", "4:5", "1:1"]  # Multi-format output
REFRAME_MODE = "crop"  # Options: "crop", "scale_to_fit"
# crop: Traditional crop and zoom (may cut off content)
# scale_to_fit: Fit video with blur background (recommended for pre-zoomed videos)

# ====================
# VPS pipeline settings (2c/4GB, torch-free)
# ====================
VPS_FACE_SAMPLE_FPS = int(os.getenv("VPS_FACE_SAMPLE_FPS", "2"))
VPS_MIN_SOURCE_SHORT_SIDE = int(os.getenv("VPS_MIN_SOURCE_SHORT_SIDE", "1080"))
# Podcast episodes are 20+ min; YouTube Shorts are <= 3 min and would clip into
# garbage. 0 disables the check. Members-only sources are rejected by the gate
# regardless of duration (see gate.pre_gate_url).
VPS_MIN_SOURCE_DURATION = int(os.getenv("VPS_MIN_SOURCE_DURATION", "180"))
VPS_TRANSCRIPT_MODE = os.getenv("VPS_TRANSCRIPT_MODE", "auto")  # auto|force_subs|force_whisper
VPS_JOBS_DIR = os.getenv("VPS_JOBS_DIR", DOWNLOAD_DIR)


def _env_flag(name: str, default: str = "1") -> bool:
    """Truthy env flag, whitespace/case tolerant: " FALSE ", "Off", "no" are
    all off; anything else (incl. unset) is on."""
    return os.getenv(name, default).strip().lower() not in ("", "0", "false", "off", "no")


def _env_float(name: str, default: float) -> float:
    """Positive finite float from env; unparsable, non-finite (nan/inf) or
    non-positive values fall back to the default instead of crashing the
    import or producing nonsense lookbacks."""
    try:
        value = float(os.getenv(name, "").strip())
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) and value > 0 else default


# Boundary snap (job_flow._snap_clip_boundaries): after the detector's
# mathematical clamp, pull clip END backward to the nearest sentence-ending
# word/segment (lookback VPS_SNAP_END_LOOKBACK_S), then START to the nearest
# sentence/word onset (VPS_SNAP_START_LOOKBACK_S), keeping the
# AI_CLIP_MIN/MAX_DURATION contract. Set VPS_BOUNDARY_SNAP=0 to restore the
# old behavior (raw clamp boundaries, no snapping).
VPS_BOUNDARY_SNAP = _env_flag("VPS_BOUNDARY_SNAP", "1")
VPS_SNAP_END_LOOKBACK_S = _env_float("VPS_SNAP_END_LOOKBACK_S", 8.0)
VPS_SNAP_START_LOOKBACK_S = _env_float("VPS_SNAP_START_LOOKBACK_S", 3.0)

FACE_DETECTION_MODEL = "yolov8n-face.pt"  # Face-specific YOLOv8 model (compatible with ultralytics <8.2)
FACE_CENTERING = False if LITE_MODE else True  # Lite: no YOLO, just center crop

# Speaker-Aware Centering (requires both face detection and speaker diarization)
SPEAKER_AWARE_CENTERING = False if LITE_MODE else True  # Lite: disabled
MIN_SPEAK_DURATION = 1.5  # Seconds before switching to new speaker (prevents ping-pong)
PAN_DURATION = 0.3  # Seconds for smooth pan transition between speakers
FALLBACK_TO_CENTER = True  # Use center position if detection fails

# Serialize GPU tasks to prevent memory contention
# When True: Transcription runs first, then remaining analysis tasks
# When False: Both run in parallel (faster but may cause GPU OOM on smaller GPUs)
GPU_SERIALIZE_ANALYSIS = False

# Video format dimensions
VIDEO_FORMATS = {
    "16:9": (1920, 1080),   # Source (podcast)
    "9:16": (1080, 1920),   # TikTok, YouTube Shorts
    "4:5": (1080, 1350),    # Instagram Feed
    "1:1": (1080, 1080),    # Square
}

# Flask server settings
# Vendored edit #4 (Task 10): Docker must bind 0.0.0.0 (root hardcodes HOST/PORT);
# env overrides keep the local 127.0.0.1:5000 default identical to root.
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "5000"))
DEBUG = False  # Set to True for development

# ============================================================
# AI CLIP DETECTION SETTINGS (New - replaces old scoring)
# ============================================================
# AI-First detection: LLM identifies clip boundaries with full context
AI_CLIP_DETECTION_ENABLED = True          # Use AI for clip detection (recommended)
AI_CLIP_MIN_SCORE = 7                     # Minimum score threshold (1-10 scale) - legacy
# Clip supply (docs/plans/2026-12-17-clip-quality-and-content-map-design.md §5.3):
# the scheduler publishes at most 2 clips per episode per day, so 3-6 good clips
# per episode is the right supply. Ranking within an episode is relative; the
# absolute threshold (VIRAL_SCORE_THRESHOLD) is non-binding because LLM scores
# cluster at 85-92. core/settings_manager.py mirrors these three defaults.
AI_CLIP_TARGET_RATIO = 10                 # 1 clip per N minutes of video
AI_CLIP_MIN_COUNT = 3                     # Minimum clips regardless of duration
AI_CLIP_MAX_COUNT = 8                     # Maximum clips regardless of duration
AI_CLIP_MIN_DURATION = 30                 # Minimum clip duration (seconds)
AI_CLIP_MAX_DURATION = 90                 # Maximum clip duration (seconds)
# Long-transcript chunking (core/ai_clip_detector): above this size the
# transcript splits at segment boundaries into per-chunk detect calls,
# merged afterwards — instead of root's 80K hard truncation that silently
# drops the tail of 1h+ episodes.
AI_CLIP_CHUNK_CHARS = int(os.getenv("AI_CLIP_CHUNK_CHARS", "60000"))

# Campaign guardrails appended to the AI clip-selection system prompt
# (rules from the Suara Berkelas clipper campaign doc: no diagnosis/clinical
# advice, no overclaim, no extreme narratives, no group attacks, no drama;
# prefer warm-reflective tone). Override via env for other campaigns;
# empty string disables the block entirely.
CAMPAIGN_CLIP_RULES = os.getenv("CAMPAIGN_CLIP_RULES", """- JANGAN pilih clip yang berisi diagnosis atau saran psikologi personal (bukan pengganti konsultasi profesional)
- JANGAN pilih clip dengan klaim berlebihan atau janji mutlak (contoh: "dijamin sembuh", "pasti berhasil")
- JANGAN pilih clip dengan narasi ekstrem/absolut (contoh: "cut off semua orang", "putus semua hubungan")
- JANGAN pilih clip yang menyerang individu atau kelompok tertentu (gender, profesi, introvert/extrovert, dll)
- JANGAN pilih clip drama, konflik palsu, atau hate-baiting
- UTAMAKAN clip bernada hangat, jujur, reflektif, dan empatik (hook tipe emotional/quote lebih diprioritaskan daripada shocking yang manipulatif)
- Kualitas lebih penting dari kuantitas: lebih baik sedikit clip berkualitas daripada banyak clip biasa""")

# ============================================================
# CLIP MOMENTS + OPENING
# (docs/plans/2026-12-17-clip-quality-and-content-map-design.md)
# ============================================================
# Crop / face focus is NOT touched by any of these flags: only which moments
# are clipped, where a clip starts, and what its first second looks like.
#
# Content map (vps/content_map.py): where an episode's real conversation is.
VPS_CONTENT_MAP = _env_flag("VPS_CONTENT_MAP", "1")          # map montage/intro, sponsor inserts, outro
VPS_CLIP_GATE = _env_flag("VPS_CLIP_GATE", "1")              # drop or shift clips that touch them
VPS_MASK_TRANSCRIPT = _env_flag("VPS_MASK_TRANSCRIPT", "1")  # the LLM only sees the allowed zones
VPS_CONTENT_MAP_LLM = _env_flag("VPS_CONTENT_MAP_LLM", "1")  # LLM fallback when no intro anchor matched
# Opening
VPS_COLD_OPEN = _env_flag("VPS_COLD_OPEN", "1")              # strongest line first; payoff stays at the end
VPS_TOPIC_STICKER = _env_flag("VPS_TOPIC_STICKER", "0")       # optional experiment: fixed-spot question box
HOOK_COVER_ENABLED = _env_flag("VPS_HOOK_COVER", "1")         # TTS hook card in front of the clip (the old hook style)
VPS_FRAME0_CHECK = _env_flag("VPS_FRAME0_CHECK", "1")         # frame 0 shows a face and is not black
VPS_HEAD_TRIM = _env_flag("VPS_HEAD_TRIM", "1")               # start past "ee", "oke", "terima kasih"
# Moment ranking (ordering + scheduling only; viral_score itself is unchanged)
VPS_TOPIC_SCORE = _env_flag("VPS_TOPIC_SCORE", "1")           # order by viral + topic breadth + editor highlight
VPS_MAX_CLIPS = int(os.getenv("VPS_MAX_CLIPS", "0"))            # render only the N best clips per episode (0 = all)
CLIP_RANK_WEIGHTS = {"viral": 0.6, "topic": 0.4, "editor_highlight_bonus": 8.0}

# Cold open: the LLM's strongest self-contained line (3-8 s) plays first.
COLD_OPEN_CONFIG = {
    "min_sec": 3.0,
    "max_sec": 8.0,
    "lead_in_s": 0.10,    # room before the first word so its attack is not clipped
    "tail_s": 0.12,       # room after the last word
}

# Topic sticker: question_text as an opaque box on frame 0 (doubles as the
# Shorts thumbnail). Burned in the same libass pass as the captions; the font
# comes from FONTS_DIR via the ass filter's fontsdir option.
TOPIC_STICKER_CONFIG = {
    "font_family": "Poppins Black",
    "font_size": 60,
    "text_color": "&H00202020",     # near-black text (ASS AABBGGRR)
    "box_color": "&H00FFFFFF",      # white box
    "padding": 14,                  # box depth around the text (px)
    "margin_v": 538,                # top edge of the box (28% of 1920)
    "duration_sec": 1.0,
    "fade_out_sec": 0.2,
    "max_chars_per_line": 20,       # real phrases stay < 880 px wide at font 60 (1000 available)
    "max_lines": 3,
}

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
    "max_words": 6,                   # Maximum words in hook text (7 = ~2.5-3.5s TTS)
    "font_size": 90,                  # Base font size
    "text_animation": "fade_in",      # Subtle fade animation
    "font_family": "Impact",          # Bold, attention-grabbing font (legacy, use HOOK_TEXT_STYLE)
    "text_fade_in": False,            # Hook text fade-in animation (False = instant appear for TikTok thumbnail)
    "text_fade_duration": 0.5,        # Fade-in duration in seconds (if text_fade_in=True)
    "tts_max_speedup": 1.15,          # Max TTS speedup if duration > max (1.15 = 15% faster, still natural)
}

# Active Hook Text Style - change this to switch presets (or via dashboard / env)
# Options: "viral_pop", "neon_energy", "clean_pro", "cinematic"
HOOK_TEXT_STYLE = os.getenv("HOOK_TEXT_STYLE", "viral_pop")

# Hook Text Style Presets - Viral TikTok/Shorts styles
HOOK_TEXT_STYLE_PRESETS = {
    "viral_pop": {
        "name": "Viral Pop",
        "description": "Classic TikTok hook - bold, pop shadow, high energy",
        "font_family": "Bangers",
        "font_paths": [
            os.path.join(FONTS_DIR, "Bangers-Regular.ttf"),
            "assets/fonts/Bangers-Regular.ttf",
            "C:/Windows/Fonts/Bangers-Regular.ttf",
        ],
        "font_size": 95,
        "text_color": "#FFFFFF",
        "text_transform": "uppercase",
        "effect": "pop_shadow",
        "shadow_color": "#FFE135",      # Yellow pop shadow
        "shadow_offset": (8, 8),
        "outline_color": "#000000",
        "outline_width": 6,
        "overlay_opacity": 0.3,         # Darken background 30%
        "animation": "pop_in",
    },
    "neon_energy": {
        "name": "Neon Energy",
        "description": "Gaming/night vibe - cyan glow effect",
        "font_family": "Fredoka One",
        "font_paths": [
            os.path.join(FONTS_DIR, "FredokaOne-Regular.ttf"),
            "assets/fonts/FredokaOne-Regular.ttf",
            "C:/Windows/Fonts/FredokaOne-Regular.ttf",
        ],
        "font_size": 90,
        "text_color": "#FFFFFF",
        "text_transform": "none",
        "effect": "neon_glow",
        "glow_color": "#00FFFF",        # Cyan glow
        "glow_blur": 15,
        "outline_color": "#000000",
        "outline_width": 4,
        "overlay_opacity": 0.4,         # Darken background 40%
        "animation": "fade_in",
    },
    "clean_pro": {
        "name": "Clean Pro",
        "description": "Professional look - double stroke, versatile",
        "font_family": "Poppins",
        "font_paths": [
            os.path.join(FONTS_DIR, "Poppins-Black.ttf"),
            "assets/fonts/Poppins-Black.ttf",
            "C:/Windows/Fonts/Poppins-Black.ttf",
            "C:/Windows/Fonts/Poppins-Bold.ttf",
        ],
        "font_size": 88,
        "text_color": "#FFFFFF",
        "text_transform": "title",
        "effect": "double_stroke",
        "inner_stroke_color": "#FFFFFF",
        "inner_stroke_width": 2,
        "outer_stroke_color": "#000000",
        "outer_stroke_width": 8,
        "overlay_opacity": 0.2,         # Light darken 20%
        "animation": "slide_up",
    },
    "cinematic": {
        "name": "Cinematic",
        "description": "Premium trailer look - 3D stack shadow",
        "font_family": "Oswald",
        "font_paths": [
            os.path.join(FONTS_DIR, "Oswald-Bold.ttf"),
            "assets/fonts/Oswald-Bold.ttf",
            "C:/Windows/Fonts/Oswald-Bold.ttf",
            "C:/Windows/Fonts/Oswald-Regular.ttf",
        ],
        "font_size": 92,
        "text_color": "#FFFFFF",
        "text_transform": "uppercase",
        "effect": "3d_stack",
        "shadow_layers": [
            {"offset": (3, 3), "color": "#333333"},
            {"offset": (6, 6), "color": "#555555"},
            {"offset": (9, 9), "color": "#777777"},
        ],
        "outline_color": "#000000",
        "outline_width": 3,
        "overlay_opacity": 0.5,         # Strong vignette 50%
        "animation": "typewriter",
    },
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
        "background": "blur_frame",
        "text_wrapper": "{text}!",
        "color": "#FFFF00",
    },
    "question": {
        "emoji": "❓",
        "text_style": "normal",
        "background": "blur_frame",
        "text_wrapper": "{text}?",
        "color": "#FFFFFF",
    },
    "controversial": {
        "emoji": "🔥",
        "text_style": "bold",
        "background": "blur_frame",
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
    "timeout_per_clip_sec": 600,  # a 90 s 1080p AV1 cut takes over 120 s on the 2-core VPS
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

# LLM API Settings
# Default provider: zai (Z.AI Anthropic-compatible endpoint, model glm-4.7).
# vibede's codex.zumy.dev became unreachable (DNS dead 2026-10-05); switch
# back via env if it returns. Key resolution in get_llm_api_key().
LLM_API_PROVIDER = os.getenv("LLM_API_PROVIDER", "zai")  # Options: "zai", "vibede", "clipoxy"

# API Provider configurations
LLM_API_PROVIDERS = {
    "vibede": {
        "name": "VibeDev API",
        "url": "https://codex.zumy.dev/v1/chat/completions",
        "requires_key": True,
        "description": "Cloud API (requires API key)",
        "default_model": "gpt-5.4",
        "available_models": [
            "gpt-5.4",
            "gpt-5.3-codex-spark",
            "gpt-5.3-codex",
            "gpt-5.2-codex",
            "gpt-5.2",
            "gpt-5.1-codex-max",
            "gpt-5.1-codex-mini",
            "gpt-5.1-codex",
            "gpt-5.1",
            "gpt-5-codex-mini",
            "gpt-5-codex",
            "gpt-5"
        ],
    },
    "clipoxy": {
        "name": "Clipoxy (Localhost)",
        "url": "http://localhost:8317/api/provider/anthropic/v1/chat/completions",
        "requires_key": False,
        "default_key": "sk-dummy",
        "description": "Local proxy (no API key needed)",
        "default_model": "gemini-3-pro-preview",
        "available_models": [
            "gemini-3-flash-preview",
            "gemini-3-pro-preview",
            "gemini-2.5-flash",
            "claude-sonnet-4-5"
        ],
    },
    "zai": {
        "name": "Z.AI API",
        "url": "https://api.z.ai/api/anthropic/v1/messages",
        "requires_key": True,
        "description": "Z.AI Anthropic-compatible API (GLM-4.7)",
        "format": "anthropic",  # Use Anthropic request format
        "default_model": "glm-4.7",
        "available_models": ["glm-4.7"],
    },
}

# Dynamic URL based on provider
def get_llm_api_url():
    provider = LLM_API_PROVIDERS.get(LLM_API_PROVIDER, LLM_API_PROVIDERS["vibede"])
    return provider["url"]

def get_llm_api_key():
    provider = LLM_API_PROVIDERS.get(LLM_API_PROVIDER, LLM_API_PROVIDERS["vibede"])
    if not provider.get("requires_key", True):
        return provider.get("default_key", "sk-dummy")
    # Provider-specific var (ZAI_API_KEY / VIBEDE_API_KEY — same names as the
    # full pipeline's .env) wins; LLM_API_KEY is the generic fallback. Specific
    # first: a stale generic key must not shadow the provider's real one.
    return (os.getenv(f"{LLM_API_PROVIDER.upper()}_API_KEY", "")
            or os.getenv("LLM_API_KEY", ""))

def get_llm_model():
    """Get default model for current provider."""
    provider = LLM_API_PROVIDERS.get(LLM_API_PROVIDER, LLM_API_PROVIDERS["vibede"])
    return provider.get("default_model", "gemini-3-pro-preview")

LLM_API_URL = get_llm_api_url()
LLM_API_KEY = get_llm_api_key()
LLM_MODEL = get_llm_model()  # Dynamic model based on provider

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
# - 70% from top (text center) = text bottom at 73% = 518px margin_v — keeps
#   captions below the face zone and above the TikTok/Shorts bottom UI
CAPTION_POSITION_BY_MODE = {
    "scale_to_fit": {
        "alignment": 2,              # Bottom-center
        "margin_v": 518,             # text bottom at 73% from top (center ~70%)
    },
    "crop": {
        "alignment": 2,              # Bottom-center
        "margin_v": 518,             # text bottom at 73% from top (center ~70%)
    },
    "default": {
        "alignment": 2,              # Bottom-center
        "margin_v": 518,             # text bottom at 73% from top (center ~70%)
    },
}

# Animation: NONE (Hard Cut)
HORMOZI_ANIMATION_CONFIG = {
    "transition": "none",            # HARD CUT - no fade, no pop
    "words_per_chunk": 2,            # 1-2 words maximum
}

# Language-Specific Word Handling for Captions
CAPTION_WORD_CONFIG = {
    "id": {
        "description": "Indonesian - syllable-based breaking for long words",
        "max_word_length": 12,
        "scale_down_threshold": 10,
        "min_font_size": 80,
        "break_strategy": "syllable",    # pe-ngem-bang-an
        "words_per_chunk": 2,            # 1-2 words max per frame
    },
    "en": {
        "description": "English - phrase-based chunking for natural rhythm",
        "max_word_length": 15,
        "scale_down_threshold": 12,
        "min_font_size": 85,
        "break_strategy": "phrase",      # Keep words intact, chunk phrases
        "words_per_chunk": 3,            # 2-3 words per frame (faster rhythm)
        "power_words_emphasis": True,    # Emphasize viral trigger words
    },
    "default": {
        "description": "Default fallback - English-style phrase chunking",
        "max_word_length": 15,
        "scale_down_threshold": 12,
        "min_font_size": 85,
        "break_strategy": "phrase",
        "words_per_chunk": 3,
    },
}

# Legacy alias for backward compatibility
HORMOZI_LONG_WORD_CONFIG = CAPTION_WORD_CONFIG["id"]

# ============================================================
# TTS Voice Configuration (Edge TTS)
# ============================================================
# Voice names from Microsoft Edge TTS
# Full list: https://docs.microsoft.com/en-us/azure/cognitive-services/speech-service/language-support
TTS_VOICES = {
    "id": {
        "male": "id-ID-ArdiNeural",
        "female": "id-ID-GadisNeural",
        "default": "male",  # Default gender for Indonesian
    },
    "en": {
        "male": "en-US-GuyNeural",
        "female": "en-US-JennyNeural",
        "default": "male",  # Default gender for English
    },
}

# Active voice selection per language (configurable via settings UI)
TTS_VOICE_SELECTION = {
    "id": "male",  # Options: "male", "female"
    "en": "male",  # Options: "male", "female"
}

def get_tts_voice(language: str = None) -> str:
    """Get TTS voice name based on language and gender selection."""
    lang = language or WHISPER_LANGUAGE or "id"
    # Normalize language code (e.g., "id-ID" -> "id")
    lang = lang.split("-")[0].lower()

    if lang not in TTS_VOICES:
        lang = "id"  # Fallback to Indonesian

    voice_config = TTS_VOICES[lang]
    gender = TTS_VOICE_SELECTION.get(lang, voice_config.get("default", "male"))
    return voice_config.get(gender, voice_config.get("male"))

def get_caption_word_config(language: str = None) -> dict:
    """Get language-specific caption word config."""
    lang = language or WHISPER_LANGUAGE or "id"
    if lang in CAPTION_WORD_CONFIG:
        return CAPTION_WORD_CONFIG[lang]
    # Fallback to English-style for unsupported languages
    return CAPTION_WORD_CONFIG["default"]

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
    'DOWNLOADING': 'DOWNLOADING',
    'TRANSCRIBING': 'TRANSCRIBING',
    'ANALYZING': 'ANALYZING',
    'CLIPPING': 'CLIPPING',
    'COMPOSING': 'COMPOSING',
    'COMPLETED': 'COMPLETED',
    'FAILED': 'FAILED'
}

VALID_TRANSITIONS = {
    'QUEUED': ['DOWNLOADING', 'TRANSCRIBING', 'FAILED'],
    'DOWNLOADING': ['TRANSCRIBING', 'FAILED'],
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
    'DOWNLOADING': 'Mengunduh video...',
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
