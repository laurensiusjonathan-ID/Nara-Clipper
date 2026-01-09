"""
Test script for reframing clips with optional captions
Run: python test_reframe.py
"""

import os
import sys

# Add project to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config
from services.reframer import VideoReframer
from services.caption_generator import CaptionGenerator
from utils import logger

def test_reframe():
    """Test reframing on clips in temp/test-reframe folder"""

    test_dir = os.path.join(config.TEMP_DIR, "test-reframe")
    output_dir = os.path.join(test_dir, "output")
    os.makedirs(output_dir, exist_ok=True)

    # Find 16x9 clips
    clips = sorted([f for f in os.listdir(test_dir) if f.endswith("_16x9.mp4")])

    if not clips:
        print("No 16x9 clips found in temp/test-reframe")
        return

    print(f"Found {len(clips)} clips to reframe")

    reframer = VideoReframer()

    # Test with second clip (index 1)
    test_clip = clips[1] if len(clips) > 1 else clips[0]
    input_path = os.path.join(test_dir, test_clip)

    print(f"\nTesting with: {test_clip}")

    # Test 1: Scale-to-fit with blur background (NEW - for pre-zoomed videos)
    output_path_scale = os.path.join(output_dir, test_clip.replace("16x9", "9x16_scalefit"))
    print(f"\n1. Reframing to 9:16 (SCALE-TO-FIT with blur background)...")
    reframer.reframe_scale_to_fit(input_path, output_path_scale, "9:16")
    print(f"   Output: {output_path_scale}")

    # Test 2: Static centering (crop-based)
    face_data = {
        "average_center_x": 960,
        "average_center_y": 540
    }
    output_path_static = os.path.join(output_dir, test_clip.replace("16x9", "9x16_static"))
    print(f"\n2. Reframing to 9:16 (static crop centering)...")
    reframer.reframe_video(input_path, output_path_static, face_data, "9:16")
    print(f"   Output: {output_path_static}")

    print("\n=== TEST COMPLETE ===")
    print(f"\nCompare outputs:")
    print(f"  Scale-to-fit (blur bg): {output_path_scale}")
    print(f"  Static crop:            {output_path_static}")
    print("\nScale-to-fit shows full video with blur background")
    print("Static crop cuts the video to fit aspect ratio")


def test_caption():
    """Test caption generation and burning on reframed videos"""

    test_dir = os.path.join(config.TEMP_DIR, "test-reframe")
    output_dir = os.path.join(test_dir, "output")
    os.makedirs(output_dir, exist_ok=True)

    # Find 16x9 clips
    clips = sorted([f for f in os.listdir(test_dir) if f.endswith("_16x9.mp4")])

    if not clips:
        print("No 16x9 clips found in temp/test-reframe")
        return

    # Use first clip for caption test
    test_clip = clips[0]
    input_path = os.path.join(test_dir, test_clip)

    print(f"\n=== CAPTION TEST ===")
    print(f"Testing with: {test_clip}")

    # Create a mock transcript with word-level data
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
                "text": "Hari ini kita akan membahas",
                "words": [
                    {"word": "Hari", "start": 6.0, "end": 6.3},
                    {"word": "ini", "start": 6.3, "end": 6.6},
                    {"word": "kita", "start": 6.6, "end": 7.0},
                    {"word": "akan", "start": 7.0, "end": 7.5},
                    {"word": "membahas", "start": 7.5, "end": 8.5}
                ]
            }
        ]
    }

    # Initialize caption generator
    caption_gen = CaptionGenerator()

    # Test 1: Generate simple style caption
    caption_simple = os.path.join(output_dir, "test_caption_simple.ass")
    print(f"\n1. Generating SIMPLE style caption...")
    caption_gen.generate_captions(
        mock_transcript,
        caption_simple,
        video_width=1080,
        video_height=1920,
        style="simple"
    )
    print(f"   Output: {caption_simple}")

    # Test 2: Generate capcut style caption
    caption_capcut = os.path.join(output_dir, "test_caption_capcut.ass")
    print(f"\n2. Generating CAPCUT style caption...")
    caption_gen.generate_captions(
        mock_transcript,
        caption_capcut,
        video_width=1080,
        video_height=1920,
        style="capcut"
    )
    print(f"   Output: {caption_capcut}")

    # Test 3: Reframe with caption
    reframer = VideoReframer()
    output_with_caption = os.path.join(output_dir, test_clip.replace("16x9", "9x16_captioned"))

    print(f"\n3. Reframing with CAPCUT caption burn...")
    reframer.reframe_scale_to_fit(
        input_path,
        output_with_caption,
        "9:16",
        caption_file=caption_capcut
    )
    print(f"   Output: {output_with_caption}")

    print("\n=== CAPTION TEST COMPLETE ===")
    print(f"\nGenerated files:")
    print(f"  Simple caption:  {caption_simple}")
    print(f"  CapCut caption:  {caption_capcut}")
    print(f"  Video with cap:  {output_with_caption}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Test reframing and caption features")
    parser.add_argument("--caption", action="store_true", help="Run caption test")
    parser.add_argument("--all", action="store_true", help="Run all tests")
    args = parser.parse_args()

    if args.caption or args.all:
        test_caption()
    if not args.caption or args.all:
        test_reframe()
