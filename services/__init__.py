"""
DEPRECATED: services/ package
==============================
This package is deprecated. Use core/ and full/ modules instead.

Migration guide:
- Core utilities: from core import ...
- Full mode services: from full import ...
- Lite mode services: from lite import ...

This file provides backwards compatibility re-exports.
"""

import warnings

# Issue deprecation warning on import
warnings.warn(
    "The 'services' package is deprecated. "
    "Use 'core' for shared utilities and 'full'/'lite' for mode-specific services.",
    DeprecationWarning,
    stacklevel=2
)

# Re-export from core/ (shared modules)
from core.validators import validate_job_id, validate_clip_id, validate_time_range, validate_url
from core.ffmpeg_utils import (
    run_ffmpeg,
    extract_video_segment,
    build_crop_scale_filter,
    build_source_overlay_filter
)
from core.job_manager import create_job, get_job_dir, update_job_metadata
from core.utils import logger, save_json, load_json
from core.pipeline_helpers import (
    run_parallel_analysis,
    get_video_properties,
    ensure_video_in_job_dir,
    determine_reframe_mode,
    build_final_clip_metadata
)

# Re-export from full/ (GPU services)
from full.transcribe_local import TranscribeService
from full.speaker_detector import SpeakerDetector
from full.face_detector_yolo import FaceDetector
from full.speaker_face_matcher import SpeakerFaceMatcher
from full.clip_generator import ClipGeneratorService
from full.ai_clip_detector import AIClipDetector, AIClipDetectionError

# Services-specific imports (still in services/)
from services.ffmpeg_utils import (
    escape_ffmpeg_path,
    build_scale_to_fit_filter,
    get_video_info
)

__all__ = [
    # Core
    'validate_job_id',
    'validate_clip_id',
    'validate_time_range',
    'validate_url',
    'run_ffmpeg',
    'extract_video_segment',
    'build_crop_scale_filter',
    'build_source_overlay_filter',
    'create_job',
    'get_job_dir',
    'update_job_metadata',
    'logger',
    'save_json',
    'load_json',
    'run_parallel_analysis',
    'get_video_properties',
    'ensure_video_in_job_dir',
    'determine_reframe_mode',
    'build_final_clip_metadata',
    # Full
    'TranscribeService',
    'SpeakerDetector',
    'FaceDetector',
    'SpeakerFaceMatcher',
    'ClipGeneratorService',
    'AIClipDetector',
    'AIClipDetectionError',
    # Services-specific
    'escape_ffmpeg_path',
    'build_scale_to_fit_filter',
    'get_video_info',
]
