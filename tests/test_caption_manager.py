# tests/test_caption_manager.py
import pytest
import os
import json
from services.caption_manager import CaptionManager

@pytest.fixture
def caption_manager(tmp_path):
    """Create caption manager with temp directory"""
    cm = CaptionManager(base_dir=str(tmp_path))
    return cm

@pytest.fixture
def sample_transcript():
    """Sample full transcript with word timestamps"""
    return {
        "text": "Di college kemarin belajar AI",
        "segments": [
            {
                "id": 0,
                "start": 0.0,
                "end": 2.0,
                "text": "Di college kemarin",
                "words": [
                    {"word": "Di", "start": 0.0, "end": 0.3},
                    {"word": "college", "start": 0.3, "end": 0.8},
                    {"word": "kemarin", "start": 0.8, "end": 1.2}
                ]
            },
            {
                "id": 1,
                "start": 2.0,
                "end": 4.0,
                "text": "belajar AI",
                "words": [
                    {"word": "belajar", "start": 2.0, "end": 2.5},
                    {"word": "AI", "start": 2.5, "end": 3.0}
                ]
            }
        ]
    }

def test_extract_caption_for_clip(caption_manager, sample_transcript):
    """Test extracting caption segments within clip boundaries"""
    clip_start = 0.5
    clip_end = 3.0

    result = caption_manager.extract_caption_for_clip(
        sample_transcript, clip_start, clip_end
    )

    # Should include segment 0 (overlaps) and segment 1 (fully inside)
    assert len(result["segments"]) == 2
    assert result["segments"][0]["text"] == "Di college kemarin"
    assert result["segments"][1]["text"] == "belajar AI"

def test_save_caption_original(caption_manager, sample_transcript):
    """Test saving original caption to captions/ directory"""
    job_id = "test_job"
    clip_id = 1

    caption_manager.save_caption(
        job_id, clip_id, sample_transcript["segments"], edited=False
    )

    # Check file exists in captions/ directory
    expected_path = f"{caption_manager.base_dir}/temp/{job_id}/captions/clip_{clip_id:02d}_caption.json"
    assert os.path.exists(expected_path)

    # Verify content
    with open(expected_path, 'r') as f:
        saved = json.load(f)
    assert len(saved["segments"]) == 2
    assert saved["segments"][0]["text"] == "Di college kemarin"

def test_save_caption_edited(caption_manager, sample_transcript):
    """Test saving edited caption to edits/ directory"""
    job_id = "test_job"
    clip_id = 1

    # Modify text (user edited)
    edited_segments = [
        {
            "start": 0.0,
            "end": 2.0,
            "text": "Di kuliah kemarin"  # Changed from "college"
        }
    ]

    caption_manager.save_caption(
        job_id, clip_id, edited_segments, edited=True
    )

    # Check file exists in edits/ directory
    expected_path = f"{caption_manager.base_dir}/temp/{job_id}/edits/clip_{clip_id:02d}_caption.json"
    assert os.path.exists(expected_path)

    # Verify edited content
    with open(expected_path, 'r') as f:
        saved = json.load(f)
    assert saved["segments"][0]["text"] == "Di kuliah kemarin"

def test_load_caption_prefers_edited(caption_manager, sample_transcript):
    """Test that load_caption prefers edited version over original"""
    job_id = "test_job"
    clip_id = 1

    # Save original
    caption_manager.save_caption(
        job_id, clip_id, sample_transcript["segments"], edited=False
    )

    # Save edited version
    edited_segments = [
        {
            "start": 0.0,
            "end": 2.0,
            "text": "Di kuliah kemarin"
        }
    ]
    caption_manager.save_caption(
        job_id, clip_id, edited_segments, edited=True
    )

    # Load should prefer edited
    loaded = caption_manager.load_caption(job_id, clip_id, prefer_edited=True)
    assert loaded["segments"][0]["text"] == "Di kuliah kemarin"

def test_load_caption_falls_back_to_original(caption_manager, sample_transcript):
    """Test fallback to original if edited doesn't exist"""
    job_id = "test_job"
    clip_id = 1

    # Only save original
    caption_manager.save_caption(
        job_id, clip_id, sample_transcript["segments"], edited=False
    )

    # Load should fall back to original
    loaded = caption_manager.load_caption(job_id, clip_id, prefer_edited=True)
    assert loaded["segments"][0]["text"] == "Di college kemarin"


# Error path tests

def test_load_caption_file_not_found(caption_manager):
    """Test that load_caption raises FileNotFoundError when caption doesn't exist"""
    with pytest.raises(FileNotFoundError) as excinfo:
        caption_manager.load_caption("nonexistent_job", 1)
    assert "Caption not found" in str(excinfo.value)


def test_extract_caption_empty_transcript(caption_manager):
    """Test extracting from empty transcript returns empty segments"""
    result = caption_manager.extract_caption_for_clip({}, 0.0, 10.0)
    assert result["segments"] == []


def test_extract_caption_no_overlap(caption_manager, sample_transcript):
    """Test extracting when no segments overlap returns empty"""
    # Clip is outside all segment boundaries
    result = caption_manager.extract_caption_for_clip(
        sample_transcript, 100.0, 110.0
    )
    assert result["segments"] == []


def test_extract_caption_malformed_segment(caption_manager):
    """Test that malformed segments without start/end are skipped"""
    malformed_transcript = {
        "segments": [
            {"text": "Valid segment", "start": 0.0, "end": 2.0},
            {"text": "Missing start"},  # No start/end
            {"start": 3.0, "end": 4.0},  # No text - should still work
        ]
    }
    result = caption_manager.extract_caption_for_clip(malformed_transcript, 0.0, 10.0)
    # Should have 2 segments (first valid, third valid with empty text)
    assert len(result["segments"]) == 2
    assert result["segments"][0]["text"] == "Valid segment"
    assert result["segments"][1]["text"] == ""  # Empty text from .get() default


def test_save_caption_invalid_job_id(caption_manager, sample_transcript):
    """Test that invalid job_id raises ValueError"""
    with pytest.raises(ValueError) as excinfo:
        caption_manager.save_caption(
            "../malicious", 1, sample_transcript["segments"]
        )
    assert "Invalid job_id" in str(excinfo.value)


def test_save_caption_invalid_clip_id(caption_manager, sample_transcript):
    """Test that invalid clip_id raises ValueError"""
    with pytest.raises(ValueError) as excinfo:
        caption_manager.save_caption(
            "valid_job", -1, sample_transcript["segments"]
        )
    assert "Invalid clip_id" in str(excinfo.value)

    with pytest.raises(ValueError):
        caption_manager.save_caption(
            "valid_job", 1000, sample_transcript["segments"]
        )


def test_load_caption_invalid_job_id(caption_manager):
    """Test that invalid job_id in load raises ValueError"""
    with pytest.raises(ValueError) as excinfo:
        caption_manager.load_caption("../../../etc/passwd", 1)
    assert "Invalid job_id" in str(excinfo.value)


def test_caption_exists_invalid_inputs(caption_manager):
    """Test that caption_exists validates inputs"""
    with pytest.raises(ValueError):
        caption_manager.caption_exists("../bad", 1)
    with pytest.raises(ValueError):
        caption_manager.caption_exists("valid", -5)
