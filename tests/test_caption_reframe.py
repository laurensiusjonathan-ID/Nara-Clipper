"""
Test caption + reframe tanpa cv2 dependency
Langsung pake FFmpeg untuk scale-to-fit + caption burn
Run: python test_caption_reframe.py
"""

import os
import sys
import subprocess

# Add project to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config
from services.caption_generator import CaptionGenerator


def test_caption_reframe():
    """Test scale-to-fit reframe dengan caption burning"""

    test_dir = os.path.join(config.TEMP_DIR, "test-reframe")
    output_dir = os.path.join(test_dir, "output")
    os.makedirs(output_dir, exist_ok=True)

    # Find clips
    clips = sorted([f for f in os.listdir(test_dir) if f.endswith("_16x9.mp4")])

    if not clips:
        print("No clips found in temp/test-reframe")
        return

    print(f"Found {len(clips)} clips")

    # Use first clip
    test_clip = clips[0]
    input_path = os.path.join(test_dir, test_clip)

    print(f"\n=== TEST: {test_clip} ===\n")

    # Create mock transcript (simulate 30 second video)
    mock_transcript = {
        "segments": [
            {
                "start": 0.0, "end": 4.0,
                "text": "Halo semuanya selamat datang",
                "words": [
                    {"word": "Halo", "start": 0.0, "end": 0.6},
                    {"word": "semuanya", "start": 0.6, "end": 1.3},
                    {"word": "selamat", "start": 1.3, "end": 2.0},
                    {"word": "datang", "start": 2.0, "end": 2.8}
                ]
            },
            {
                "start": 4.0, "end": 8.0,
                "text": "di channel podcast kita",
                "words": [
                    {"word": "di", "start": 4.0, "end": 4.4},
                    {"word": "channel", "start": 4.4, "end": 5.0},
                    {"word": "podcast", "start": 5.0, "end": 5.8},
                    {"word": "kita", "start": 5.8, "end": 6.5}
                ]
            },
            {
                "start": 8.0, "end": 13.0,
                "text": "Hari ini kita akan membahas",
                "words": [
                    {"word": "Hari", "start": 8.0, "end": 8.4},
                    {"word": "ini", "start": 8.4, "end": 8.8},
                    {"word": "kita", "start": 8.8, "end": 9.3},
                    {"word": "akan", "start": 9.3, "end": 9.8},
                    {"word": "membahas", "start": 9.8, "end": 10.8}
                ]
            },
            {
                "start": 13.0, "end": 18.0,
                "text": "topik yang sangat menarik",
                "words": [
                    {"word": "topik", "start": 13.0, "end": 13.6},
                    {"word": "yang", "start": 13.6, "end": 14.0},
                    {"word": "sangat", "start": 14.0, "end": 14.7},
                    {"word": "menarik", "start": 14.7, "end": 15.5}
                ]
            },
            {
                "start": 18.0, "end": 23.0,
                "text": "tentang pengembangan karir",
                "words": [
                    {"word": "tentang", "start": 18.0, "end": 18.7},
                    {"word": "pengembangan", "start": 18.7, "end": 19.8},
                    {"word": "karir", "start": 19.8, "end": 20.5}
                ]
            },
            {
                "start": 23.0, "end": 28.0,
                "text": "di era digital ini",
                "words": [
                    {"word": "di", "start": 23.0, "end": 23.3},
                    {"word": "era", "start": 23.3, "end": 23.8},
                    {"word": "digital", "start": 23.8, "end": 24.5},
                    {"word": "ini", "start": 24.5, "end": 25.0}
                ]
            }
        ]
    }

    # Generate caption files
    caption_gen = CaptionGenerator()

    # CapCut style caption
    caption_path = os.path.join(output_dir, "test_caption.ass")
    print("1. Generating CapCut-style caption...")
    caption_gen.generate_captions(
        mock_transcript,
        caption_path,
        video_width=1080,
        video_height=1920,
        style="capcut"
    )
    print(f"   Caption: {caption_path}")

    # Target dimensions for 9:16
    target_width, target_height = 1080, 1920

    # Output paths
    output_no_caption = os.path.join(output_dir, test_clip.replace("16x9", "9x16_nocap"))
    output_with_caption = os.path.join(output_dir, test_clip.replace("16x9", "9x16_captioned"))

    # Test 1: Scale-to-fit tanpa caption
    print(f"\n2. Reframing to 9:16 (scale-to-fit, NO caption)...")
    filter_no_cap = (
        f"[0:v]scale={target_width}:{target_height}:force_original_aspect_ratio=increase,"
        f"crop={target_width}:{target_height},boxblur=20:5[bg];"
        f"[0:v]scale={target_width}:{target_height}:force_original_aspect_ratio=decrease[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2"
    )

    cmd1 = [
        "ffmpeg", "-y",
        "-i", input_path,
        "-filter_complex", filter_no_cap,
        "-c:v", "libx264", "-preset", "fast", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k",
        output_no_caption
    ]

    result1 = subprocess.run(cmd1, capture_output=True, text=True)
    if result1.returncode == 0:
        print(f"   Output: {output_no_caption}")
    else:
        print(f"   ERROR: {result1.stderr[-500:]}")
        return

    # Test 2: Scale-to-fit dengan caption
    print(f"\n3. Reframing to 9:16 (scale-to-fit + CAPTION)...")

    # Escape path for FFmpeg on Windows
    escaped_caption = caption_path.replace("\\", "/").replace(":", "\\:")

    filter_with_cap = (
        f"[0:v]scale={target_width}:{target_height}:force_original_aspect_ratio=increase,"
        f"crop={target_width}:{target_height},boxblur=20:5[bg];"
        f"[0:v]scale={target_width}:{target_height}:force_original_aspect_ratio=decrease[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2,ass='{escaped_caption}'"
    )

    cmd2 = [
        "ffmpeg", "-y",
        "-i", input_path,
        "-filter_complex", filter_with_cap,
        "-c:v", "libx264", "-preset", "fast", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k",
        output_with_caption
    ]

    result2 = subprocess.run(cmd2, capture_output=True, text=True)
    if result2.returncode == 0:
        print(f"   Output: {output_with_caption}")
    else:
        print(f"   ERROR: {result2.stderr[-500:]}")
        return

    print("\n=== TEST COMPLETE ===")
    print(f"\nCompare outputs:")
    print(f"  Tanpa caption:  {output_no_caption}")
    print(f"  Dengan caption: {output_with_caption}")
    print("\nCaption style: CapCut (word-by-word yellow highlight)")


if __name__ == "__main__":
    test_caption_reframe()
