"""
Job Manager Service
Handles job creation, initialization, and directory structure management.

Story 1.1 - AC5: Job Creation
"""

import os
import uuid
from datetime import datetime
from typing import Dict

import config
from utils import save_json, logger


def create_job(source_type: str, source: str) -> Dict:
    """
    Create a new job with proper initialization.

    Args:
        source_type: 'file' or 'url'
        source: Filename or URL

    Returns:
        Job metadata dict with job_id
    """
    job_id = str(uuid.uuid4())

    # Initialize job directory structure
    job_dir = os.path.join(config.TEMP_DIR, job_id)
    os.makedirs(job_dir, exist_ok=True)

    # Create subdirectories
    subdirs = ['clips', 'edits']
    for subdir in subdirs:
        os.makedirs(os.path.join(job_dir, subdir), exist_ok=True)

    # Initialize metadata
    metadata = {
        'job_id': job_id,
        'source_type': source_type,
        'source': source,
        'created_at': datetime.now().isoformat(),
        'status': 'created',
        'progress': 0,
        'message': 'Job created'
    }

    # Save metadata.json
    save_json(os.path.join(job_dir, 'metadata.json'), metadata)

    logger.info(f"Job created: {job_id} ({source_type}: {source})")

    return metadata


def get_job_dir(job_id: str) -> str:
    """Get job directory path."""
    return os.path.join(config.TEMP_DIR, job_id)


def update_job_metadata(job_id: str, updates: Dict) -> None:
    """
    Update job metadata file.

    Args:
        job_id: Job identifier
        updates: Dict of fields to update
    """
    job_dir = get_job_dir(job_id)
    metadata_path = os.path.join(job_dir, 'metadata.json')

    if os.path.exists(metadata_path):
        from utils import load_json
        metadata = load_json(metadata_path)
        metadata.update(updates)
        save_json(metadata_path, metadata)
