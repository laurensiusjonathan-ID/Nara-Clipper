"""
Export Manager Service (Story 1.10)

Handles export of composed clips to output folder with progress tracking.
"""

import os
import shutil
import subprocess
import json
import uuid
import platform
from datetime import datetime
from typing import List, Dict, Optional, Any

import config


class ExportManager:
    """Manages clip export operations with progress tracking"""

    def __init__(self, job_id: str):
        """
        Initialize export manager for a job.

        Args:
            job_id: The job ID to export clips from
        """
        self.job_id = job_id
        self.job_dir = os.path.join(config.TEMP_DIR, job_id)
        self.clips_dir = os.path.join(self.job_dir, "clips")
        self.output_dir = os.path.join(config.OUTPUT_DIR, job_id)
        self.export_id = None
        self.progress = 0
        self.current_clip = 0
        self.total_clips = 0
        self.status = "pending"
        self.exported_files = []
        self.errors = []

    def get_job_metadata(self) -> Optional[Dict]:
        """Load job metadata from job.json"""
        job_file = os.path.join(self.job_dir, "job.json")
        if os.path.exists(job_file):
            with open(job_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        return None

    def get_clips_metadata(self) -> List[Dict]:
        """Load clips metadata from clips.json"""
        clips_file = os.path.join(self.job_dir, "clips.json")
        if os.path.exists(clips_file):
            with open(clips_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        return []

    def validate_clips(self, clip_ids: List[str]) -> Dict[str, Any]:
        """
        Validate that requested clips exist and are ready for export.

        Args:
            clip_ids: List of clip IDs to validate, or ["all"] for all clips

        Returns:
            Dictionary with validation results
        """
        clips_metadata = self.get_clips_metadata()

        if clip_ids == ["all"] or "all" in clip_ids:
            clip_ids = [clip.get("clip_id", f"clip_{i+1:02d}")
                       for i, clip in enumerate(clips_metadata)]

        valid_clips = []
        missing_clips = []

        for clip_id in clip_ids:
            # Look for composed clip file
            clip_file = os.path.join(self.clips_dir, f"{clip_id}_composed.mp4")
            if not os.path.exists(clip_file):
                # Try alternative naming
                clip_file = os.path.join(self.clips_dir, f"{clip_id}.mp4")

            if os.path.exists(clip_file):
                # Find clip metadata
                clip_meta = None
                for clip in clips_metadata:
                    cid = clip.get("clip_id", "")
                    if cid == clip_id or f"clip_{clips_metadata.index(clip)+1:02d}" == clip_id:
                        clip_meta = clip
                        break

                valid_clips.append({
                    "clip_id": clip_id,
                    "source_file": clip_file,
                    "metadata": clip_meta,
                    "size_bytes": os.path.getsize(clip_file)
                })
            else:
                missing_clips.append(clip_id)

        return {
            "valid": len(missing_clips) == 0,
            "valid_clips": valid_clips,
            "missing_clips": missing_clips,
            "total_valid": len(valid_clips),
            "total_requested": len(clip_ids)
        }

    def generate_filename(self, clip_info: Dict, clip_number: int, job_title: str) -> str:
        """
        Generate output filename based on naming pattern.

        Args:
            clip_info: Clip metadata
            clip_number: Clip sequence number
            job_title: Job title for filename

        Returns:
            Generated filename
        """
        pattern = config.EXPORT_CONFIG.get(
            "naming_pattern",
            "{job_title}_clip{num:02d}_score{score}_{duration}s.mp4"
        )

        metadata = clip_info.get("metadata", {})
        viral_score = metadata.get("viral_score", 0)
        duration = metadata.get("duration", 0)

        # Sanitize job title for filename
        safe_title = "".join(c for c in job_title if c.isalnum() or c in (' ', '-', '_')).strip()
        safe_title = safe_title.replace(' ', '_')[:30]

        if not safe_title:
            safe_title = "Video"

        filename = pattern.format(
            job_title=safe_title,
            num=clip_number,
            score=int(viral_score),
            duration=int(duration)
        )

        return filename

    def verify_playable(self, filepath: str) -> bool:
        """
        Verify that a video file is playable using FFprobe.

        Args:
            filepath: Path to video file

        Returns:
            True if playable, False otherwise
        """
        if not config.FILE_VALIDATION.get("verify_playable", True):
            return True

        try:
            cmd = [
                "ffprobe",
                "-v", "quiet",
                "-print_format", "json",
                "-show_format",
                "-show_streams",
                filepath
            ]
            result = subprocess.run(cmd, capture_output=True, timeout=30)
            return result.returncode == 0
        except Exception:
            return False

    def open_folder(self, folder_path: str) -> bool:
        """
        Open folder in system file explorer.

        Args:
            folder_path: Path to folder to open

        Returns:
            True if successful
        """
        if not config.EXPORT_CONFIG.get("auto_open_folder", True):
            return False

        try:
            system = platform.system()
            if system == "Windows":
                os.startfile(folder_path)
            elif system == "Darwin":  # macOS
                subprocess.run(["open", folder_path])
            else:  # Linux
                subprocess.run(["xdg-open", folder_path])
            return True
        except Exception:
            return False

    def export_clips(self, clip_ids: List[str], open_folder: bool = True) -> Dict[str, Any]:
        """
        Export clips to output folder.

        Args:
            clip_ids: List of clip IDs to export, or ["all"] for all
            open_folder: Whether to auto-open folder after export

        Returns:
            Export result with status and exported files
        """
        self.export_id = f"exp_{uuid.uuid4().hex[:8]}"
        self.status = "in_progress"
        self.exported_files = []
        self.errors = []

        # Step 1: Validate clips
        validation = self.validate_clips(clip_ids)
        if not validation["valid_clips"]:
            self.status = "failed"
            return {
                "export_id": self.export_id,
                "status": "failed",
                "error": "No valid clips found to export",
                "missing_clips": validation["missing_clips"]
            }

        self.total_clips = len(validation["valid_clips"])
        self.current_clip = 0

        # Step 2: Create output folder
        os.makedirs(self.output_dir, exist_ok=True)

        # Get job metadata for title
        job_meta = self.get_job_metadata() or {}
        job_title = job_meta.get("original_filename", "Video")
        job_title = os.path.splitext(job_title)[0]

        # Step 3: Copy and rename files
        for i, clip_info in enumerate(validation["valid_clips"], 1):
            self.current_clip = i
            self.progress = int((i - 1) / self.total_clips * 100)

            try:
                source_file = clip_info["source_file"]
                output_filename = self.generate_filename(clip_info, i, job_title)
                output_path = os.path.join(self.output_dir, output_filename)

                # Check if file exists and overwrite setting
                if os.path.exists(output_path):
                    if not config.EXPORT_CONFIG.get("overwrite_existing", False):
                        # Add timestamp to avoid overwrite
                        name, ext = os.path.splitext(output_filename)
                        timestamp = datetime.now().strftime("%H%M%S")
                        output_filename = f"{name}_{timestamp}{ext}"
                        output_path = os.path.join(self.output_dir, output_filename)

                # Copy file
                shutil.copy2(source_file, output_path)

                # Step 4: Verify playability
                file_size = os.path.getsize(output_path)
                is_valid = True

                # Check minimum size
                min_size = config.FILE_VALIDATION.get("min_size_bytes", 100_000)
                if file_size < min_size:
                    is_valid = False
                    self.errors.append(f"{output_filename}: File too small ({file_size} bytes)")

                # Verify playable
                if is_valid and not self.verify_playable(output_path):
                    is_valid = False
                    self.errors.append(f"{output_filename}: File not playable")

                if is_valid:
                    self.exported_files.append({
                        "name": output_filename,
                        "path": output_path,
                        "size_mb": round(file_size / (1024 * 1024), 2),
                        "clip_id": clip_info["clip_id"]
                    })

            except Exception as e:
                self.errors.append(f"Error exporting {clip_info['clip_id']}: {str(e)}")

        # Update final progress
        self.progress = 100
        self.status = "completed" if self.exported_files else "failed"

        result = {
            "export_id": self.export_id,
            "status": self.status,
            "total_clips": self.total_clips,
            "exported_count": len(self.exported_files),
            "progress_percent": self.progress,
            "output_folder": self.output_dir,
            "files": self.exported_files,
            "errors": self.errors if self.errors else None
        }

        # Step 5: Open folder
        if open_folder and self.status == "completed":
            self.open_folder(self.output_dir)

        # Save export result
        self._save_export_result(result)

        return result

    def _save_export_result(self, result: Dict):
        """Save export result to file for status polling"""
        export_file = os.path.join(self.job_dir, f"{self.export_id}.json")
        with open(export_file, 'w', encoding='utf-8') as f:
            json.dump(result, f, indent=2, ensure_ascii=False)

    def get_export_status(self) -> Dict[str, Any]:
        """Get current export status"""
        return {
            "export_id": self.export_id,
            "status": self.status,
            "current_clip": self.current_clip,
            "total_clips": self.total_clips,
            "progress_percent": self.progress,
            "output_folder": self.output_dir,
            "files": self.exported_files,
            "errors": self.errors if self.errors else None
        }


def export_job_clips(job_id: str, clip_ids: List[str], open_folder: bool = True) -> Dict[str, Any]:
    """
    Convenience function to export clips from a job.

    Args:
        job_id: Job ID to export from
        clip_ids: List of clip IDs or ["all"]
        open_folder: Whether to auto-open folder

    Returns:
        Export result
    """
    manager = ExportManager(job_id)
    return manager.export_clips(clip_ids, open_folder)


def get_export_status(job_id: str, export_id: str) -> Optional[Dict[str, Any]]:
    """
    Get export status from saved file.

    Args:
        job_id: Job ID
        export_id: Export ID

    Returns:
        Export status or None
    """
    job_dir = os.path.join(config.TEMP_DIR, job_id)
    export_file = os.path.join(job_dir, f"{export_id}.json")

    if os.path.exists(export_file):
        with open(export_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    return None
