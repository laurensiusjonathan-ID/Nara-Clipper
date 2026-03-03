#!/usr/bin/env python
"""
Nara Clipper - Startup Script (Full Mode)

Usage:
    python run.py [--full]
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
        from ultralytics import YOLO

        return True, "All Full mode dependencies available"
    except ImportError as e:
        return False, f"Missing dependency: {e.name}"


def print_mode_status():
    """Print status of full mode."""
    print("=" * 50)
    print("Nara Clipper - Mode Detection")
    print("=" * 50)

    full_ok, full_msg = check_full_mode_available()
    print(f"\nFull Mode: {'AVAILABLE' if full_ok else 'NOT AVAILABLE'}")
    print(f"  {full_msg}")

    print("=" * 50)

    return full_ok


def run_full_mode():
    """Start Full mode."""
    print("\nStarting Full Mode...")
    from app_full import main
    main()


def main():
    parser = argparse.ArgumentParser(
        description="Nara Clipper - Video Clip Generator (Full mode)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument('--check', action='store_true', help='Check available modes and exit')

    args = parser.parse_args()

    full_ok = print_mode_status()

    if args.check:
        sys.exit(0)

    if not full_ok:
        print("\nERROR: Full mode not available. Install dependencies:")
        print("  pip install -r requirements/full.txt")
        sys.exit(1)

    run_full_mode()


if __name__ == '__main__':
    main()
