"""
Utility functions for Video Clipper
Provides logging, file operations, and helper functions
"""

import os
import json
import logging
import threading
from datetime import datetime
from typing import Any, Dict
import config

# Thread lock for JSON file operations to prevent race conditions
_json_file_locks: Dict[str, threading.Lock] = {}
_locks_lock = threading.Lock()


def _get_file_lock(filepath: str) -> threading.Lock:
    """Get or create a lock for a specific file path."""
    with _locks_lock:
        if filepath not in _json_file_locks:
            _json_file_locks[filepath] = threading.Lock()
        return _json_file_locks[filepath]

def setup_logger(name: str = "video_clipper") -> logging.Logger:
    """
    Setup logger with file and console handlers

    Args:
        name: Logger name

    Returns:
        Configured logger instance
    """
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)

    # Avoid duplicate handlers
    if logger.handlers:
        return logger

    # File handler
    log_file = os.path.join(config.LOGS_DIR, f"app_{datetime.now().strftime('%Y%m%d')}.log")
    file_handler = logging.FileHandler(log_file, encoding='utf-8')
    file_handler.setLevel(logging.INFO)

    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)

    # Formatter
    formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    file_handler.setFormatter(formatter)
    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    return logger

def save_json(filepath: str, data: Any) -> None:
    """
    Save data to JSON file (thread-safe)

    Args:
        filepath: Path to save JSON file
        data: Data to save (dict, list, etc.)
    """
    filepath = os.path.abspath(filepath)
    lock = _get_file_lock(filepath)
    with lock:
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

def load_json(filepath: str) -> Any:
    """
    Load data from JSON file (thread-safe)

    Args:
        filepath: Path to JSON file

    Returns:
        Loaded data
    """
    filepath = os.path.abspath(filepath)
    lock = _get_file_lock(filepath)
    with lock:
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)

def format_duration(seconds: float) -> str:
    """
    Format duration in seconds to MM:SS format

    Args:
        seconds: Duration in seconds

    Returns:
        Formatted string (e.g., "02:35")
    """
    minutes = int(seconds // 60)
    secs = int(seconds % 60)
    return f"{minutes:02d}:{secs:02d}"

def validate_video_file(filepath: str) -> bool:
    """
    Validate if file is a supported video format

    Args:
        filepath: Path to video file

    Returns:
        True if valid, False otherwise
    """
    if not os.path.exists(filepath):
        return False

    ext = os.path.splitext(filepath)[1].lower().replace('.', '')
    return ext in config.SUPPORTED_FORMATS

def get_file_size_mb(filepath: str) -> float:
    """
    Get file size in MB

    Args:
        filepath: Path to file

    Returns:
        File size in MB
    """
    size_bytes = os.path.getsize(filepath)
    return size_bytes / (1024 ** 2)

def cleanup_temp_files(job_id: str) -> None:
    """
    Clean up temporary files for a job

    Args:
        job_id: Job ID to clean up
    """
    import shutil
    temp_path = os.path.join(config.TEMP_DIR, job_id)
    if os.path.exists(temp_path):
        shutil.rmtree(temp_path)

# Initialize logger
logger = setup_logger()
