"""
FFmpeg utilities for video processing
Consolidates common FFmpeg command patterns
"""

import subprocess
import os
from typing import List, Optional, Tuple
from core.utils import logger


def run_ffmpeg(cmd: List[str], description: str = "FFmpeg operation") -> subprocess.CompletedProcess:
    """
    Run FFmpeg command with standard error handling.

    Args:
        cmd: FFmpeg command as list of arguments
        description: Description for logging

    Returns:
        CompletedProcess result

    Raises:
        subprocess.CalledProcessError: If FFmpeg fails
    """
    try:
        result = subprocess.run(
            cmd,
            check=True,
            capture_output=True,
            text=True
        )
        logger.info(f"{description} completed successfully")
        return result
    except subprocess.CalledProcessError as e:
        logger.error(f"{description} failed: {e.stderr}")
        raise


def extract_video_segment(
    input_path: str,
    output_path: str,
    start_time: float,
    duration: float,
    reencode: bool = False
) -> str:
    """
    Extract a segment from a video file.

    Args:
        input_path: Source video path
        output_path: Output video path
        start_time: Start time in seconds
        duration: Duration in seconds
        reencode: If True, re-encode for precise cutting

    Returns:
        Path to output file
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    if reencode:
        cmd = [
            "ffmpeg",
            "-ss", str(start_time),
            "-i", input_path,
            "-to", str(duration),
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "23",
            "-c:a", "aac",
            "-b:a", "128k",
            "-avoid_negative_ts", "make_zero",
            "-y",
            output_path
        ]
    else:
        cmd = [
            "ffmpeg",
            "-ss", str(start_time),
            "-i", input_path,
            "-t", str(duration),
            "-c", "copy",
            "-avoid_negative_ts", "1",
            "-y",
            output_path
        ]

    run_ffmpeg(cmd, f"Extract segment {start_time}s to {start_time + duration}s")
    return output_path


def escape_ffmpeg_path(path: str) -> str:
    """
    Escape file path for FFmpeg filter syntax (Windows compatible).

    Args:
        path: File path to escape

    Returns:
        Escaped path string for FFmpeg filters
    """
    return path.replace("\\", "/").replace(":", "\\:")


def build_crop_scale_filter(
    crop_width: int,
    crop_height: int,
    crop_x: int,
    crop_y: int,
    target_width: int,
    target_height: int,
    caption_file: Optional[str] = None
) -> str:
    """
    Build FFmpeg video filter for crop, scale, and optional captions.

    Args:
        crop_width: Width to crop
        crop_height: Height to crop
        crop_x: X position of crop
        crop_y: Y position of crop
        target_width: Target output width
        target_height: Target output height
        caption_file: Optional ASS subtitle file path

    Returns:
        FFmpeg video filter string
    """
    vf_filter = f"crop={crop_width}:{crop_height}:{crop_x}:{crop_y},scale={target_width}:{target_height}"

    if caption_file and os.path.exists(caption_file):
        escaped_caption = escape_ffmpeg_path(caption_file)
        vf_filter += f",ass='{escaped_caption}'"

    return vf_filter


def build_scale_to_fit_filter(
    target_width: int,
    target_height: int,
    caption_file: Optional[str] = None
) -> str:
    """
    Build FFmpeg filter for scale-to-fit with blurred background.

    Args:
        target_width: Target output width
        target_height: Target output height
        caption_file: Optional ASS subtitle file path

    Returns:
        FFmpeg filter_complex string
    """
    base_filter = (
        f"[0:v]scale={target_width}:{target_height}:force_original_aspect_ratio=increase,"
        f"crop={target_width}:{target_height},boxblur=20:5[bg];"
        f"[0:v]scale={target_width}:{target_height}:force_original_aspect_ratio=decrease[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2"
    )

    if caption_file and os.path.exists(caption_file):
        escaped_caption = escape_ffmpeg_path(caption_file)
        base_filter += f",ass='{escaped_caption}'"

    return base_filter


def get_video_info(video_path: str) -> Tuple[int, int, float, int]:
    """
    Get video dimensions, FPS, and frame count using OpenCV.

    Args:
        video_path: Path to video file

    Returns:
        Tuple of (width, height, fps, total_frames)
    """
    import cv2
    cap = cv2.VideoCapture(video_path)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()
    return width, height, fps, total_frames


def _resolve_drawtext_fontfile() -> Optional[str]:
    """Find an installed sans-serif TTF for FFmpeg drawtext across Linux and Windows."""
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ):
        if os.path.isfile(path):
            return path
    return None


def build_source_overlay_filter(
    source_channel: str,
    target_height: int = 1920,
    opacity: float = 0.6,
    font_size: int = 24,
    y_offset: int = None
) -> str:
    """
    Build FFmpeg drawtext filter for source channel overlay.
    Positioned at bottom center, above safe zone for vertical video.

    Args:
        source_channel: Channel name to display
        target_height: Target video height (default 1920 for 9:16)
        opacity: Text opacity 0-1 (default 0.6 for subtle)
        font_size: Font size in pixels
        y_offset: Custom distance from bottom in pixels (default 384)

    Returns:
        FFmpeg drawtext filter string
    """
    if not source_channel:
        return ""

    # Escape special characters for FFmpeg (uppercase for style)
    escaped_channel = source_channel.upper().replace("'", "\\'").replace(":", "\\:")

    # Position: bottom center, y_offset from bottom
    offset = y_offset if y_offset is not None else 346
    y_position = target_height - offset

    fontfile = _resolve_drawtext_fontfile()
    font_part = f"fontfile='{escape_ffmpeg_path(fontfile)}':" if fontfile else ""

    # Semi-transparent white text with black outline
    alpha = opacity
    filter_str = (
        f"drawtext=text='Source\\: {escaped_channel}':"
        f"{font_part}"
        f"fontsize={font_size}:"
        f"fontcolor=white@{alpha}:"
        f"borderw=2:"
        f"bordercolor=black@{alpha}:"
        f"x=(w-text_w)/2:"
        f"y={y_position}"
    )

    return filter_str
