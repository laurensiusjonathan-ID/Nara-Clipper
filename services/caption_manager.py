# services/caption_manager.py
import json
import os
from typing import Dict, List
from utils import logger
from services.validators import validate_job_id, validate_clip_id


class CaptionManager:
    """Manages caption files for clips - extraction, saving, loading"""

    def __init__(self, base_dir: str = None):
        """
        Initialize caption manager

        Args:
            base_dir: Base directory for temp files (defaults to config.BASE_DIR)
        """
        import config
        self.base_dir = base_dir or config.BASE_DIR
        logger.info("CaptionManager initialized")

    def extract_caption_for_clip(
        self,
        transcript: Dict,
        clip_start: float,
        clip_end: float
    ) -> Dict:
        """
        Extract caption segments for a clip from full transcript.

        Args:
            transcript: Full transcript with segments
            clip_start: Clip start time in seconds
            clip_end: Clip end time in seconds

        Returns:
            Dictionary with segments that overlap with clip boundaries
        """
        segments = []

        for seg in transcript.get("segments", []):
            seg_start = seg.get("start")
            seg_end = seg.get("end")
            seg_text = seg.get("text", "")

            if seg_start is None or seg_end is None:
                logger.warning(f"Skipping malformed segment: {seg}")
                continue

            if seg_start < clip_end and seg_end > clip_start:
                segments.append({
                    "start": seg_start,
                    "end": seg_end,
                    "text": seg_text.strip() if isinstance(seg_text, str) else "",
                    "words": seg.get("words", [])
                })

        return {"segments": segments}

    def save_caption(
        self,
        job_id: str,
        clip_id: int,
        segments: List[Dict],
        edited: bool = False
    ) -> str:
        """
        Save caption to file (original or edited)

        Args:
            job_id: Job identifier
            clip_id: Clip ID (integer)
            segments: List of segment dictionaries
            edited: True to save to edits/, False to save to captions/

        Returns:
            Path to saved file
        """
        # Validate inputs to prevent path traversal
        validate_job_id(job_id)
        validate_clip_id(clip_id)

        # Determine directory
        subdir = "edits" if edited else "captions"
        save_dir = os.path.join(self.base_dir, "temp", job_id, subdir)
        os.makedirs(save_dir, exist_ok=True)

        # Generate filename
        filename = f"clip_{clip_id:02d}_caption.json"
        filepath = os.path.join(save_dir, filename)

        # Save caption data atomically (write to temp, then rename)
        caption_data = {"segments": segments}
        temp_filepath = filepath + '.tmp'
        with open(temp_filepath, 'w', encoding='utf-8') as f:
            json.dump(caption_data, f, ensure_ascii=False, indent=2)
        os.replace(temp_filepath, filepath)

        logger.info(f"Caption saved to: {filepath} (edited={edited})")
        return filepath

    def load_caption(
        self,
        job_id: str,
        clip_id: int,
        prefer_edited: bool = True
    ) -> Dict:
        """
        Load caption for a clip

        Args:
            job_id: Job identifier
            clip_id: Clip ID (integer)
            prefer_edited: If True, try edits/ first, fall back to captions/

        Returns:
            Dictionary with segments

        Raises:
            FileNotFoundError: If caption file not found
        """
        # Validate inputs to prevent path traversal
        validate_job_id(job_id)
        validate_clip_id(clip_id)

        filename = f"clip_{clip_id:02d}_caption.json"

        # Try to load from preferred location first
        if prefer_edited:
            edited_path = os.path.join(self.base_dir, "temp", job_id, "edits", filename)
            if os.path.exists(edited_path):
                return self._load_caption_file(edited_path)

        # Fall back to original
        original_path = os.path.join(self.base_dir, "temp", job_id, "captions", filename)
        if os.path.exists(original_path):
            return self._load_caption_file(original_path)

        raise FileNotFoundError(
            f"Caption not found for job={job_id}, clip={clip_id}"
        )

    def _load_caption_file(self, filepath: str) -> Dict:
        """Load caption from JSON file"""
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)

    def caption_exists(self, job_id: str, clip_id: int) -> bool:
        """
        Check if caption file exists (original or edited)

        Args:
            job_id: Job identifier
            clip_id: Clip ID (integer)

        Returns:
            True if caption file exists
        """
        # Validate inputs to prevent path traversal
        validate_job_id(job_id)
        validate_clip_id(clip_id)

        filename = f"clip_{clip_id:02d}_caption.json"
        edited_path = os.path.join(self.base_dir, "temp", job_id, "edits", filename)
        original_path = os.path.join(self.base_dir, "temp", job_id, "captions", filename)

        return os.path.exists(edited_path) or os.path.exists(original_path)
