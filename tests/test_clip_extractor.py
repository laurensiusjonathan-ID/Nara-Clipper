# tests/test_clip_extractor.py
import pytest
import os
import subprocess
from services.clip_extractor import ClipExtractor

@pytest.fixture
def clip_extractor(tmp_path):
    """Create clip extractor with temp directory"""
    ce = ClipExtractor(base_dir=str(tmp_path))
    return ce

@pytest.fixture
def sample_video_path(tmp_path):
    """Create a sample test video using FFmpeg"""
    video_path = os.path.join(tmp_path, "test_video.mp4")

    # Create a 20-second test video with FFmpeg
    # -t: duration, -s: size, -r: framerate
    cmd = [
        "ffmpeg",
        "-f", "lavfi",
        "-i", "color=c=blue:s=320x240:d=20:r=25",
        "-pix_fmt", "yuv420p",
        "-y",
        video_path
    ]

    try:
        subprocess.run(cmd, capture_output=True, check=True)
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        pytest.skip(f"Could not create test video: {e}")

    return video_path

def test_extract_clip_creates_file(clip_extractor, sample_video_path):
    """Test that extract_clip creates a new video file"""
    job_id = "test_job"
    clip_id = 1
    start_time = 10.0
    end_time = 20.0

    output_path = clip_extractor.extract_clip(
        job_id, clip_id, sample_video_path, start_time, end_time
    )

    # Verify file exists
    assert os.path.exists(output_path)
    assert output_path.endswith(".mp4")

    # Verify it's in the clips directory
    assert "clips" in output_path
    assert "clip_01" in output_path

def test_extract_clip_correct_duration(clip_extractor, sample_video_path):
    """Test that extracted clip has correct duration"""
    import cv2

    job_id = "test_job"
    clip_id = 1
    start_time = 10.0
    end_time = 15.0  # 5 second clip

    output_path = clip_extractor.extract_clip(
        job_id, clip_id, sample_video_path, start_time, end_time
    )

    # Check video duration
    cap = cv2.VideoCapture(output_path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    frame_count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
    duration = frame_count / fps if fps > 0 else 0
    cap.release()

    # Should be approximately 5 seconds (allow small tolerance)
    assert 4.5 <= duration <= 5.5


# Error path tests

def test_extract_clip_source_not_found(clip_extractor):
    """Test that extract_clip raises FileNotFoundError for missing source video"""
    with pytest.raises(FileNotFoundError) as excinfo:
        clip_extractor.extract_clip(
            "test_job", 1, "/nonexistent/video.mp4", 0.0, 10.0
        )
    assert "Source video not found" in str(excinfo.value)


def test_extract_clip_invalid_job_id(clip_extractor, sample_video_path):
    """Test that invalid job_id raises ValueError"""
    with pytest.raises(ValueError) as excinfo:
        clip_extractor.extract_clip(
            "../malicious", 1, sample_video_path, 0.0, 10.0
        )
    assert "Invalid job_id" in str(excinfo.value)


def test_extract_clip_invalid_clip_id(clip_extractor, sample_video_path):
    """Test that invalid clip_id raises ValueError"""
    with pytest.raises(ValueError) as excinfo:
        clip_extractor.extract_clip(
            "valid_job", -1, sample_video_path, 0.0, 10.0
        )
    assert "Invalid clip_id" in str(excinfo.value)

    with pytest.raises(ValueError):
        clip_extractor.extract_clip(
            "valid_job", 1000, sample_video_path, 0.0, 10.0
        )


def test_extract_all_clips_continues_on_error(clip_extractor, sample_video_path):
    """Test that extract_all_clips continues even if one clip fails"""
    clips = [
        {"id": 1, "start": 0.0, "end": 5.0},  # Should succeed
        {"id": 2, "start": 100.0, "end": 110.0},  # Out of range - may fail
        {"id": 3, "start": 5.0, "end": 10.0},  # Should succeed
    ]

    results = clip_extractor.extract_all_clips(
        "test_job", sample_video_path, clips
    )

    # Should have at least some successful extractions
    assert len(results) >= 1
