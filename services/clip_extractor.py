# services/clip_extractor.py
import os
import subprocess
from typing import Dict, List
from utils import logger
from services.validators import validate_job_id, validate_clip_id


class ClipExtractor:
    """Extracts individual clip videos from source video using FFmpeg"""

    def __init__(self, base_dir: str = None):
        """
        Initialize clip extractor

        Args:
            base_dir: Base directory for temp files
        """
        import config
        self.base_dir = base_dir or config.BASE_DIR
        logger.info("ClipExtractor initialized")

    def extract_clip(
        self,
        job_id: str,
        clip_id: int,
        source_video: str,
        start_time: float,
        end_time: float
    ) -> str:
        """
        Extract clip from source video

        Args:
            job_id: Job identifier
            clip_id: Clip ID (integer)
            source_video: Path to source video file
            start_time: Clip start time in seconds
            end_time: Clip end time in seconds

        Returns:
            Path to extracted clip video

        Raises:
            FileNotFoundError: If source video doesn't exist
            RuntimeError: If FFmpeg fails
        """
        # Validate inputs to prevent path traversal
        validate_job_id(job_id)
        validate_clip_id(clip_id)

        if not os.path.exists(source_video):
            raise FileNotFoundError(f"Source video not found: {source_video}")

        # Create clips directory
        clips_dir = os.path.join(self.base_dir, "temp", job_id, "clips")
        os.makedirs(clips_dir, exist_ok=True)

        # Generate output filename
        output_filename = f"clip_{clip_id:02d}.mp4"
        output_path = os.path.join(clips_dir, output_filename)

        # Calculate duration
        duration = end_time - start_time

        # FFmpeg command to extract clip
        # -ss: start time
        # -t: duration
        # -c copy: copy streams without re-encoding (fast)
        cmd = [
            "ffmpeg",
            "-ss", str(start_time),
            "-i", source_video,
            "-t", str(duration),
            "-c", "copy",
            "-avoid_negative_ts", "1",
            output_path,
            "-y"  # Overwrite if exists
        ]

        logger.info(f"Extracting clip {clip_id}: {start_time}s -> {end_time}s")

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True
            )
            logger.info(f"Clip extracted successfully: {output_path}")
            return output_path

        except subprocess.CalledProcessError as e:
            logger.error(f"FFmpeg failed: {e.stderr}")
            raise RuntimeError(f"Failed to extract clip: {e.stderr}")

    def extract_all_clips(
        self,
        job_id: str,
        source_video: str,
        clips: List[Dict]
    ) -> Dict[int, str]:
        """
        Extract all clips for a job

        Args:
            job_id: Job identifier
            source_video: Path to source video
            clips: List of clip dictionaries with 'id', 'start', 'end'

        Returns:
            Dictionary mapping clip_id to output path
        """
        results = {}

        for clip in clips:
            clip_id = clip["id"]
            start_time = clip["start"]
            end_time = clip["end"]

            try:
                output_path = self.extract_clip(
                    job_id, clip_id, source_video, start_time, end_time
                )
                results[clip_id] = output_path

            except Exception as e:
                logger.error(f"Failed to extract clip {clip_id}: {e}")
                # Continue with other clips

        return results
