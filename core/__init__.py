# core/ - Shared module for Nara Clipper (Full Mode & Lite Mode)
# Re-export commonly used utilities for convenience

from core.utils import logger, save_json, load_json, format_duration, validate_video_file
from core.validators import validate_job_id, validate_clip_id, validate_time_range, validate_url
from core.ffmpeg_utils import run_ffmpeg, extract_video_segment, build_crop_scale_filter, build_source_overlay_filter
from core.job_manager import create_job, get_job_dir, update_job_metadata
from core.pipeline_helpers import (
    run_parallel_analysis,
    get_video_properties,
    ensure_video_in_job_dir,
    determine_reframe_mode,
    build_final_clip_metadata
)

__all__ = [
    # Utils
    'logger', 'save_json', 'load_json', 'format_duration', 'validate_video_file',
    # Validators
    'validate_job_id', 'validate_clip_id', 'validate_time_range', 'validate_url',
    # FFmpeg
    'run_ffmpeg', 'extract_video_segment', 'build_crop_scale_filter', 'build_source_overlay_filter',
    # Job Manager
    'create_job', 'get_job_dir', 'update_job_metadata',
    # Pipeline
    'run_parallel_analysis', 'get_video_properties', 'ensure_video_in_job_dir',
    'determine_reframe_mode', 'build_final_clip_metadata',
]
