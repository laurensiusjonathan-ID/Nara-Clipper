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


def validate_video_format(filename: str, supported_formats: list) -> Optional[str]:
    """
    Validate video file format by extension.

    Args:
        filename: Filename to check
        supported_formats: List of supported extensions (without dot)

    Returns:
        Error message if invalid, None if valid
    """
    if not filename:
        return "No filename provided"

    # Extract extension
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''

    if not ext:
        return f"No file extension. Supported formats: {', '.join(supported_formats)}"

    if ext not in supported_formats:
        return f"Unsupported format: .{ext}. Supported formats: {', '.join(supported_formats)}"

    return None


def validate_file_size(content_length: Optional[int], max_size: int) -> Optional[str]:
    """
    Validate file size from Content-Length header.

    Args:
        content_length: Content-Length header value (bytes)
        max_size: Maximum allowed size in bytes

    Returns:
        Error message if invalid, None if valid
    """
    if content_length is None:
        return None  # Can't validate without Content-Length

    if content_length > max_size:
        max_gb = max_size / (1024**3)
        file_gb = content_length / (1024**3)
        return f"File size ({file_gb:.2f}GB) exceeds maximum allowed ({max_gb:.0f}GB)"

    return None


def validate_url(url: str) -> Optional[str]:
    """
    Validate URL format for video download.

    Args:
        url: URL to validate

    Returns:
        Error message if invalid, None if valid
    """
    if not url:
        return "No URL provided"

    url = url.strip()

    # Check URL scheme
    if not url.startswith(('http://', 'https://')):
        return "Invalid URL: must start with http:// or https://"

    # Basic URL pattern check
    url_pattern = re.compile(
        r'^https?://'  # http:// or https://
        r'(?:(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+[A-Z]{2,6}\.?|'  # domain
        r'localhost|'  # localhost
        r'\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})'  # or IP
        r'(?::\d+)?'  # optional port
        r'(?:/?|[/?]\S+)$', re.IGNORECASE)

    if not url_pattern.match(url):
        return "Invalid URL format"

    return None
