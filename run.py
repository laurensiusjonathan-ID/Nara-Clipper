#!/usr/bin/env python
"""
Nara Clipper - Smart Startup Script
Auto-detects available mode (Full or Lite) based on installed dependencies.

Usage:
    python run.py [--full | --lite]

Without arguments, automatically detects the best available mode.
"""

import sys
import os
import argparse

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv
load_dotenv()


def check_full_mode_available():
    """Check if Full mode dependencies are available."""
    try:
        import torch
        if not torch.cuda.is_available():
            return False, "No CUDA GPU detected"

        import whisper
        from pyannote.audio import Pipeline
        from ultralytics import YOLO

        return True, "All Full mode dependencies available"
    except ImportError as e:
        return False, f"Missing dependency: {e.name}"


def check_lite_mode_available():
    """Check if Lite mode dependencies are available."""
    errors = []

    # Check OpenAI API key
    import config
    if not config.OPENAI_API_KEY:
        errors.append("OPENAI_API_KEY not set")

    # Check OpenAI package
    try:
        import openai
    except ImportError:
        errors.append("openai package not installed")

    # Check face detection (MediaPipe or OpenCV)
    try:
        import cv2
    except ImportError:
        errors.append("opencv not installed")

    if errors:
        return False, "; ".join(errors)

    return True, "Lite mode dependencies available"


def print_mode_status():
    """Print status of both modes."""
    print("=" * 50)
    print("Nara Clipper - Mode Detection")
    print("=" * 50)

    full_ok, full_msg = check_full_mode_available()
    lite_ok, lite_msg = check_lite_mode_available()

    print(f"\nFull Mode: {'AVAILABLE' if full_ok else 'NOT AVAILABLE'}")
    print(f"  {full_msg}")

    print(f"\nLite Mode: {'AVAILABLE' if lite_ok else 'NOT AVAILABLE'}")
    print(f"  {lite_msg}")

    print("=" * 50)

    return full_ok, lite_ok


def run_full_mode():
    """Start Full mode."""
    print("\nStarting Full Mode...")
    from app_full import main
    main()


def run_lite_mode():
    """Start Lite mode."""
    print("\nStarting Lite Mode...")
    from app_lite import main
    main()


def main():
    parser = argparse.ArgumentParser(
        description="Nara Clipper - Video Clip Generator",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Modes:
  Full Mode (--full)
    - Local GPU processing (Whisper, Pyannote, YOLO)
    - Requires NVIDIA GPU with 8GB+ VRAM
    - Best quality speaker detection

  Lite Mode (--lite)
    - API-based processing (OpenAI Whisper API)
    - No GPU required
    - Lower cost, works on any device
        """
    )

    group = parser.add_mutually_exclusive_group()
    group.add_argument('--full', action='store_true', help='Force Full mode')
    group.add_argument('--lite', action='store_true', help='Force Lite mode')
    parser.add_argument('--check', action='store_true', help='Check available modes and exit')

    args = parser.parse_args()

    full_ok, lite_ok = print_mode_status()

    if args.check:
        sys.exit(0)

    if args.full:
        if not full_ok:
            print("\nERROR: Full mode not available. Install dependencies:")
            print("  pip install -r requirements/full.txt")
            sys.exit(1)
        run_full_mode()

    elif args.lite:
        if not lite_ok:
            print("\nERROR: Lite mode not available. Install dependencies:")
            print("  pip install -r requirements/lite.txt")
            print("  Set OPENAI_API_KEY environment variable")
            sys.exit(1)
        run_lite_mode()

    else:
        # Auto-detect best available mode
        if full_ok:
            print("\nAuto-detected: Full Mode")
            run_full_mode()
        elif lite_ok:
            print("\nAuto-detected: Lite Mode")
            run_lite_mode()
        else:
            print("\nERROR: No mode available!")
            print("\nInstall Full mode:")
            print("  pip install -r requirements/full.txt")
            print("\nOr install Lite mode:")
            print("  pip install -r requirements/lite.txt")
            print("  Set OPENAI_API_KEY environment variable")
            sys.exit(1)


if __name__ == '__main__':
    main()
