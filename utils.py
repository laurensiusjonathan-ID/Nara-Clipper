"""
Utility functions for Video Clipper
Provides logging, file operations, and helper functions
"""

import os
import json
import logging
from datetime import datetime
from typing import Any, Dict
import config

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
    Save data to JSON file

    Args:
        filepath: Path to save JSON file
        data: Data to save (dict, list, etc.)
    """
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def load_json(filepath: str) -> Any:
    """
    Load data from JSON file

    Args:
        filepath: Path to JSON file

    Returns:
        Loaded data
    """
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
