"""
Standalone test for CaptionGenerator (no cv2 dependency)
Run: python test_caption_standalone.py
"""

import os
import sys

# Add project to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config
from services.caption_generator import CaptionGenerator

def test_caption_generator():
    """Test caption generation without video processing"""

    output_dir = os.path.join(config.TEMP_DIR, "test-caption")
    os.makedirs(output_dir, exist_ok=True)

    print("=== CAPTION GENERATOR TEST ===\n")

    # Create a mock transcript with word-level data (Indonesian)
    mock_transcript = {
        "segments": [
            {
                "start": 0.0,
                "end": 3.0,
                "text": "Halo semuanya selamat datang",
                "words": [
                    {"word": "Halo", "start": 0.0, "end": 0.5},
                    {"word": "semuanya", "start": 0.5, "end": 1.0},
                    {"word": "selamat", "start": 1.0, "end": 1.5},
                    {"word": "datang", "start": 1.5, "end": 2.0}
                ]
            },
            {
                "start": 3.0,
                "end": 6.0,
                "text": "di channel podcast kita",
                "words": [
                    {"word": "di", "start": 3.0, "end": 3.3},
                    {"word": "channel", "start": 3.3, "end": 3.8},
                    {"word": "podcast", "start": 3.8, "end": 4.5},
                    {"word": "kita", "start": 4.5, "end": 5.0}
                ]
            },
            {
                "start": 6.0,
                "end": 10.0,
                "text": "Hari ini kita akan membahas topik menarik",
                "words": [
                    {"word": "Hari", "start": 6.0, "end": 6.3},
                    {"word": "ini", "start": 6.3, "end": 6.6},
                    {"word": "kita", "start": 6.6, "end": 7.0},
                    {"word": "akan", "start": 7.0, "end": 7.5},
                    {"word": "membahas", "start": 7.5, "end": 8.2},
                    {"word": "topik", "start": 8.2, "end": 8.7},
                    {"word": "menarik", "start": 8.7, "end": 9.5}
                ]
            }
        ]
    }

    # Initialize caption generator
    caption_gen = CaptionGenerator()

    # Test 1: Generate simple style caption
    caption_simple = os.path.join(output_dir, "test_simple.ass")
    print("1. Generating SIMPLE style caption...")
    caption_gen.generate_captions(
        mock_transcript,
        caption_simple,
        video_width=1080,
        video_height=1920,
        style="simple"
    )
    print(f"   Output: {caption_simple}")

    # Show sample content
    with open(caption_simple, 'r', encoding='utf-8') as f:
        content = f.read()
    print("\n   --- Simple ASS Preview ---")
    for line in content.split('\n')[-8:]:
        if line.strip():
            print(f"   {line}")
    print("   ---\n")

    # Test 2: Generate capcut style caption
    caption_capcut = os.path.join(output_dir, "test_capcut.ass")
    print("2. Generating CAPCUT style caption...")
    caption_gen.generate_captions(
        mock_transcript,
        caption_capcut,
        video_width=1080,
        video_height=1920,
        style="capcut"
    )
    print(f"   Output: {caption_capcut}")

    # Show sample content
    with open(caption_capcut, 'r', encoding='utf-8') as f:
        content = f.read()
    print("\n   --- CapCut ASS Preview ---")
    lines = content.split('\n')
    # Show header and some events
    for line in lines[:12]:
        if line.strip():
            print(f"   {line}")
    print("   ...")
    for line in lines[-10:]:
        if line.strip():
            print(f"   {line}")
    print("   ---\n")

    # Test 3: Test with clip boundaries (simulate clipping)
    caption_clipped = os.path.join(output_dir, "test_clipped.ass")
    print("3. Generating caption for clip (3s-8s)...")
    caption_gen.generate_captions(
        mock_transcript,
        caption_clipped,
        video_width=1080,
        video_height=1920,
        style="capcut",
        clip_start=3.0,
        clip_end=8.0
    )
    print(f"   Output: {caption_clipped}")

    with open(caption_clipped, 'r', encoding='utf-8') as f:
        content = f.read()
    print("\n   --- Clipped ASS Preview (3s-8s segment) ---")
    for line in content.split('\n')[-8:]:
        if line.strip():
            print(f"   {line}")
    print("   ---\n")

    print("=== TEST COMPLETE ===")
    print(f"\nGenerated files in: {output_dir}")
    print(f"  - test_simple.ass (plain white text)")
    print(f"  - test_capcut.ass (word-by-word highlight)")
    print(f"  - test_clipped.ass (clipped segment 3s-8s)")


if __name__ == "__main__":
    test_caption_generator()
