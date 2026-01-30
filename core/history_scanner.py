"""
History Scanner Service
Scans output folder for completed jobs and aggregates metadata.
"""

import os
import json
from typing import List, Dict, Optional
from datetime import datetime

import config
from core.utils import logger, load_json


def scan_output_folder(output_base_path: str = None) -> List[Dict]:
    if output_base_path is None:
        output_base_path = config.OUTPUT_DIR

    if not os.path.exists(output_base_path):
        logger.warning(f"Output folder not found: {output_base_path}")
        return []

    jobs = []

    try:
        # Iterate through lang folders (id, en, etc.)
        for lang_folder in os.listdir(output_base_path):
            lang_path = os.path.join(output_base_path, lang_folder)

            if not os.path.isdir(lang_path):
                continue

            # Iterate through job folders inside each lang folder
            for folder_name in os.listdir(lang_path):
                folder_path = os.path.join(lang_path, folder_name)

                if not os.path.isdir(folder_path):
                    continue

                # Look for metadata.json in the folder
                metadata_path = os.path.join(folder_path, "metadata.json")
                if not os.path.exists(metadata_path):
                    continue

                try:
                    metadata = load_json(metadata_path)

                    if metadata.get('state') != 'COMPLETED':
                        continue

                    job_info = {
                        "job_id": folder_name,
                        "video_title": metadata.get("video_title") or metadata.get("title") or metadata.get("source", "Unknown"),
                        "channel_name": metadata.get("source_channel", ""),
                        "thumbnail_path": _find_thumbnail(folder_path),
                        "output_folder": folder_path,
                        "clips_count": _count_clips(folder_path),
                        "processing_date": metadata.get("processing_completed_at") or metadata.get("created_at"),
                        "processing_duration_seconds": metadata.get("processing_duration_seconds"),
                        "source_type": metadata.get("source_type", "file"),
                        "source_url": metadata.get("source_url", ""),
                        "language": lang_folder
                    }

                    jobs.append(job_info)

                except (json.JSONDecodeError, KeyError, TypeError) as e:
                    logger.warning(f"Failed to load metadata from {metadata_path}: {e}")
                    continue
                except OSError as e:
                    logger.warning(f"File access error for {metadata_path}: {e}")
                    continue

    except OSError as e:
        logger.error(f"Failed to scan output folder {output_base_path}: {e}")
        return []
    except Exception as e:
        logger.error(f"Unexpected error scanning output folder: {e}")
        return []

    # Sort by processing date (newest first)
    jobs.sort(key=lambda x: x.get("processing_date") or "", reverse=True)

    logger.info(f"Scanned {len(jobs)} completed jobs from {output_base_path}")
    return jobs


def _find_thumbnail(folder_path: str) -> Optional[str]:
    """Returns relative web path for Flask static route, or None if not found."""
    # Get relative path from OUTPUT_DIR
    try:
        rel_path = os.path.relpath(folder_path, config.OUTPUT_DIR)
    except ValueError:
        rel_path = os.path.basename(folder_path)

    # Normalize path separators for web URLs
    rel_path = rel_path.replace("\\", "/")

    # Check for thumbnail images
    for name in config.THUMBNAIL_NAMES:
        thumb_path = os.path.join(folder_path, name)
        if os.path.exists(thumb_path):
            return f"/output/{rel_path}/{name}"

    # Check for hook covers
    covers_dir = os.path.join(folder_path, "covers")
    if os.path.exists(covers_dir):
        for file in os.listdir(covers_dir):
            if file.endswith((".jpg", ".png")):
                return f"/output/{rel_path}/covers/{file}"

    return None


def _count_clips(folder_path: str) -> int:
    """Checks final_clips.json, then final/ dir, then clips/ dir, then root folder."""
    # Check for final_clips.json first
    clips_json = os.path.join(folder_path, "final_clips.json")
    if os.path.exists(clips_json):
        try:
            data = load_json(clips_json)
            if isinstance(data, list):
                return len(data)
        except Exception as e:
            logger.warning(f"Failed to load clips.json: {e}")
        pass

    # Count video files in final folder
    final_dir = os.path.join(folder_path, "final")
    if os.path.exists(final_dir):
        count = 0
        for file in os.listdir(final_dir):
            if file.endswith((".mp4", ".mov", ".avi")):
                count += 1
        if count > 0:
            return count

    # Count video files in clips folder
    clips_dir = os.path.join(folder_path, "clips")
    if os.path.exists(clips_dir):
        count = 0
        for file in os.listdir(clips_dir):
            if file.endswith((".mp4", ".mov", ".avi")):
                count += 1
        if count > 0:
            return count

    # Count video files in root folder (new output format)
    count = 0
    for file in os.listdir(folder_path):
        if file.endswith((".mp4", ".mov", ".avi")):
            count += 1
    return count


def get_job_details(job_id: str, output_base_path: str = None) -> Optional[Dict]:
    """
    Get detailed info for a specific job.

    Args:
        job_id: Job ID (folder name)
        output_base_path: Base path to scan (defaults to config.OUTPUT_DIR)

    Returns:
        Job info dict, or None if not found
    """
    if not job_id or not isinstance(job_id, str):
        logger.warning("Invalid job_id provided")
        return None

    if output_base_path is None:
        output_base_path = config.OUTPUT_DIR

    # Search through lang folders for the job
    if not os.path.exists(output_base_path):
        return None

    for lang_folder in os.listdir(output_base_path):
        lang_path = os.path.join(output_base_path, lang_folder)
        if not os.path.isdir(lang_path):
            continue

        folder_path = os.path.join(lang_path, job_id)
        if not os.path.exists(folder_path):
            continue

        metadata_path = os.path.join(folder_path, "metadata.json")
        if not os.path.exists(metadata_path):
            continue

        try:
            metadata = load_json(metadata_path)

            return {
                "job_id": job_id,
                "video_title": metadata.get("title") or metadata.get("source", "Unknown"),
                "channel_name": metadata.get("source_channel", ""),
                "thumbnail_path": _find_thumbnail(folder_path),
                "output_folder": folder_path,
                "clips_count": _count_clips(folder_path),
                "processing_date": metadata.get("processing_completed_at") or metadata.get("created_at"),
                "processing_duration_seconds": metadata.get("processing_duration_seconds"),
                "created_at": metadata.get("created_at"),
                "state": metadata.get("state"),
                "source_type": metadata.get("source_type", "file"),
                "source_url": metadata.get("source_url", ""),
                "error": metadata.get("error"),
                "language": lang_folder
            }
        except (json.JSONDecodeError, KeyError, TypeError) as e:
            logger.error(f"Failed to parse metadata for {job_id}: {e}")
            return None
        except OSError as e:
            logger.error(f"File access error for {job_id}: {e}")
            return None

    return None
