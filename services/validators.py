"""
Common validation utilities for services
Centralized validation to reduce code duplication
"""

import re
from typing import Optional


def validate_job_id(job_id: str) -> None:
    """
    Validate job_id to prevent path traversal attacks.

    Args:
        job_id: Job identifier to validate

    Raises:
        ValueError: If job_id is invalid
    """
    if not job_id or not re.match(r'^[a-zA-Z0-9_-]+$', job_id):
        raise ValueError(f"Invalid job_id: {job_id}")


def validate_clip_id(clip_id: int) -> None:
    """
    Validate clip_id is within acceptable bounds.

    Args:
        clip_id: Clip ID to validate

    Raises:
        ValueError: If clip_id is invalid
    """
    if not isinstance(clip_id, int) or clip_id < 0 or clip_id > 999:
        raise ValueError(f"Invalid clip_id: {clip_id} (must be 0-999)")


def validate_time_range(start: float, end: float) -> Optional[str]:
    """
    Validate a time range.

    Args:
        start: Start time in seconds
        end: End time in seconds

    Returns:
        Error message if invalid, None if valid
    """
    if start < 0:
        return "Start time cannot be negative"
    if end <= start:
        return "End time must be greater than start time"
    return None
