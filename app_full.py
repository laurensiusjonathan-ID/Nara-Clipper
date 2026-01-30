"""
Nara Clipper - Full Mode Entry Point
GPU-required, local AI models (Whisper, Pyannote, YOLO)

Usage:
    python app_full.py

This entry point uses GPU-dependent services from full/ module.
For API-first, no-GPU mode, use app_lite.py instead (coming soon).
"""

import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv
load_dotenv()

import config
from core.utils import logger


def check_gpu_availability():
    """Check if GPU is available for full mode."""
    try:
        import torch
        if torch.cuda.is_available():
            gpu_name = torch.cuda.get_device_name(0)
            gpu_memory = torch.cuda.get_device_properties(0).total_memory / 1024**3
            logger.info(f"GPU detected: {gpu_name} ({gpu_memory:.1f} GB)")
            return True
        else:
            logger.warning("No CUDA GPU detected. Full mode may be slow on CPU.")
            return False
    except ImportError:
        logger.warning("PyTorch not installed. GPU check skipped.")
        return False


def verify_full_mode_dependencies():
    """Verify that full mode dependencies are installed."""
    missing = []

    try:
        import whisper
    except ImportError:
        missing.append("openai-whisper")

    try:
        from pyannote.audio import Pipeline
    except ImportError:
        missing.append("pyannote.audio")

    try:
        from ultralytics import YOLO
    except ImportError:
        missing.append("ultralytics")

    if missing:
        logger.error(f"Missing full mode dependencies: {', '.join(missing)}")
        logger.error("Install with: pip install -r requirements/full.txt")
        return False

    return True


def main():
    """Start Nara Clipper in Full Mode."""
    logger.info("=" * 50)
    logger.info("Nara Clipper - Full Mode")
    logger.info("=" * 50)

    # Set mode environment variable
    os.environ['NARA_MODE'] = 'full'

    # Check GPU
    check_gpu_availability()

    # Verify dependencies
    if not verify_full_mode_dependencies():
        logger.error("Full mode dependencies not satisfied. Exiting.")
        sys.exit(1)

    # Log configuration
    logger.info("=== Feature Configuration ===")
    logger.info(f"AI Clip Detection: {'ENABLED' if config.AI_CLIP_DETECTION_ENABLED else 'DISABLED'}")
    logger.info(f"Speaker-Aware Centering: {'ENABLED' if config.SPEAKER_AWARE_CENTERING else 'DISABLED'}")

    if config.CAPTION_ENABLED:
        logger.info(f"Caption Generation: ENABLED (style={config.CAPTION_STYLE})")
    else:
        logger.info("Caption Generation: DISABLED")

    logger.info("=" * 50)

    # Import and run Flask app
    # During migration, we still use main.py which imports from services/
    # After migration complete, main.py will import from full/ and core/
    from main import app
    logger.info(f"Server: http://{config.HOST}:{config.PORT}")
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG)


if __name__ == '__main__':
    main()
