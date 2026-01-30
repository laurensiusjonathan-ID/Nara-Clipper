"""
Nara Clipper - Lite Mode Entry Point
API-first, no GPU required (OpenAI Whisper API, MediaPipe)

Usage:
    python app_lite.py

This entry point uses lightweight services from lite/ module.
For GPU-accelerated local processing, use app_full.py instead.
"""

import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv
load_dotenv()

import config
from core.utils import logger


def check_lite_dependencies():
    """Check if lite mode dependencies are available."""
    missing = []
    warnings = []

    # Check transcription availability (API or local)
    has_api_key = bool(config.OPENAI_API_KEY)
    has_local_whisper = False

    try:
        import whisper
        has_local_whisper = True
    except ImportError:
        pass

    if has_api_key:
        # Check OpenAI package if using API
        try:
            import openai
        except ImportError:
            missing.append("openai (pip install openai)")
    elif has_local_whisper:
        warnings.append("No OPENAI_API_KEY - using local Whisper (small model)")
    else:
        missing.append("Transcription: set OPENAI_API_KEY or install openai-whisper")

    # Optional but recommended: MediaPipe
    try:
        import mediapipe
    except ImportError:
        warnings.append("mediapipe not installed - using Haar cascade (less accurate)")

    # Required: OpenCV
    try:
        import cv2
    except ImportError:
        missing.append("opencv-python (pip install opencv-python-headless)")

    if warnings:
        for w in warnings:
            logger.warning(w)

    if missing:
        logger.error("Missing lite mode dependencies:")
        for m in missing:
            logger.error(f"  - {m}")
        return False

    return True


def show_lite_mode_info():
    """Display lite mode configuration."""
    # Set mode environment variable
    os.environ['NARA_MODE'] = 'lite'

    logger.info("=" * 50)
    logger.info("Nara Clipper - Lite Mode")
    logger.info("=" * 50)
    logger.info("")
    logger.info("Features:")
    if config.OPENAI_API_KEY:
        logger.info("  - Transcription: OpenAI Whisper API (cloud)")
    else:
        logger.info("  - Transcription: Local Whisper (small model)")
    logger.info("  - Face Detection: MediaPipe (CPU)")
    logger.info("  - Speaker Detection: Lip sync correlation")
    logger.info("  - No GPU required")
    logger.info("")
    logger.info("Limitations vs Full Mode:")
    logger.info("  - No speaker diarization (who is speaking)")
    if config.OPENAI_API_KEY:
        logger.info("  - Requires internet for transcription")
        logger.info("  - API costs for Whisper usage")
    logger.info("")


def main():
    """Start Nara Clipper in Lite Mode."""
    show_lite_mode_info()

    # Check dependencies
    if not check_lite_dependencies():
        logger.error("Lite mode dependencies not satisfied. Exiting.")
        sys.exit(1)

    # Log configuration
    logger.info("=== Feature Configuration ===")
    logger.info(f"AI Clip Detection: {'ENABLED' if config.AI_CLIP_DETECTION_ENABLED else 'DISABLED'}")

    if config.CAPTION_ENABLED:
        logger.info(f"Caption Generation: ENABLED (style={config.CAPTION_STYLE})")
    else:
        logger.info("Caption Generation: DISABLED")

    logger.info("=" * 50)

    # Import and run Flask app
    # Note: main.py still uses services/ which imports from full/
    # For now, lite mode shares the same Flask routes but uses lite/ services
    # TODO: Create dedicated lite Flask routes after full migration
    logger.warning("Lite mode Flask integration not yet complete.")
    logger.warning("For now, use the LitePipeline class directly.")
    logger.info("")
    logger.info("Example usage:")
    logger.info("  from lite import LitePipeline")
    logger.info("  pipeline = LitePipeline()")
    logger.info("  transcript, faces, active = pipeline.run_analysis(job_id, video_path, job_dir)")
    logger.info("  clips = pipeline.detect_clips(transcript, duration)")

    # For testing, we can still start the main Flask app
    # but processing will use full mode services
    try:
        from main import app
        logger.info(f"\nStarting server: http://{config.HOST}:{config.PORT}")
        logger.info("Note: Processing will use Full mode until migration complete.")
        app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG)
    except ImportError as e:
        logger.error(f"Cannot import main app: {e}")
        logger.info("Run in standalone mode with LitePipeline class.")


if __name__ == '__main__':
    main()
