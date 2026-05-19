"""
Video Clipper - Main Flask Application
Handles all API endpoints and background processing
"""

from flask import Flask, render_template, request, jsonify, send_file
from dotenv import load_dotenv
import threading
import uuid
import os
import shutil
import cv2
import sys
from typing import Any, Dict, List, Set
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

# Load environment variables BEFORE importing config
load_dotenv()

import config
from core.utils import logger, save_json, load_json, validate_video_file
from core.validators import validate_video_format, validate_file_size, validate_url
from core.job_manager import create_job, get_job_dir, update_job_metadata
from core import job_manager  # Import module for other functions
from full.transcribe_local import TranscribeService
from full.face_detector_yolo import FaceDetector
from full.clip_generator import ClipGeneratorService
from core.clip_extractor import ClipExtractor
from core.reframer import VideoReframer
from core.downloader import VideoDownloader
from full.speaker_face_matcher import SpeakerFaceMatcher
from core.clip_scorer import ClipScorer
from full.ai_clip_detector import AIClipDetector, AIClipDetectionError
from core.caption_generator import CaptionGenerator
from core.hook_cover_generator import HookCoverGenerator
from core.clip_composer import ClipComposer
from core.pipeline_helpers import (
    run_parallel_analysis,
    get_video_properties,
    ensure_video_in_job_dir,
    determine_reframe_mode,
    build_final_clip_metadata
)
from core.batch_manager import batch_manager
from core.history_upload_service import prepare_history_upload_items, submit_history_upload_items

# Initialize Flask app
app = Flask(__name__)

# App mode indicator (set by app_full.py)
APP_MODE = os.environ.get('NARA_MODE', 'full')

@app.context_processor
def inject_app_mode():
    return {'app_mode': APP_MODE}

# Load user settings on startup
from core.settings_manager import load_settings_on_startup
load_settings_on_startup()

# Job status tracking
jobs: Dict[str, Dict] = {}


def _is_allowed_local_host(hostname: str) -> bool:
    return hostname in {'127.0.0.1', 'localhost'}


def _is_local_request_source() -> bool:
    remote_addr = (request.remote_addr or '').strip()
    return remote_addr in {'127.0.0.1', '::1', '::ffff:127.0.0.1'}


def _is_same_origin_request() -> bool:
    """Allow explicit same-origin browser requests and trusted local automation calls."""
    if not _is_local_request_source():
        return False

    expected_origin = request.host_url.rstrip('/')
    expected_host = urlparse(expected_origin).hostname
    if not expected_host or not _is_allowed_local_host(expected_host):
        return False

    origin = (request.headers.get('Origin') or '').rstrip('/')
    referer = (request.headers.get('Referer') or '').rstrip('/')

    if origin:
        parsed_origin = urlparse(origin)
        if not _is_allowed_local_host(parsed_origin.hostname or ''):
            return False
        return origin == expected_origin

    if referer:
        parsed_referer = urlparse(referer)
        if not _is_allowed_local_host(parsed_referer.hostname or ''):
            return False
        referer_origin = f"{parsed_referer.scheme}://{parsed_referer.netloc}".rstrip('/')
        return referer_origin == expected_origin

    return _is_local_request_source()


def _forbidden_origin_response():
    return jsonify({'success': False, 'error': 'Forbidden origin'}), 403


def _internal_error_response(message: str = 'Internal server error'):
    return jsonify({'success': False, 'error': message}), 500


def _require_same_origin():
    if not _is_same_origin_request():
        return _forbidden_origin_response()
    return None


def _load_youtube_automation_modules():
    automation_root = Path(__file__).resolve().parent / "automation" / "nara-youtube-agent"
    automation_root_str = str(automation_root)
    if automation_root_str not in sys.path:
        sys.path.append(automation_root_str)

    from src.settings import build_paths, load_channels_config  # type: ignore
    from src.youtube_uploader import YouTubeUploader  # type: ignore

    return build_paths, load_channels_config, YouTubeUploader


def _load_youtube_paths_and_config() -> tuple[Any, Dict[str, Any]]:
    build_paths, load_channels_config, _ = _load_youtube_automation_modules()
    paths = build_paths()
    channels_config = load_channels_config(paths.config_dir)
    return paths, channels_config


def _list_upload_profiles(channels_config: Dict[str, Any]) -> List[Dict[str, str]]:
    return [
        {
            "profile_id": str(profile.get("profile_id")),
            "label": str(profile.get("label") or profile.get("profile_id") or ""),
        }
        for profile in channels_config.get("upload_profiles", [])
        if profile.get("profile_id")
    ]


def _extract_upload_profile_ids(channels_config: Dict[str, Any]) -> Set[str]:
    return {
        str(profile.get("profile_id"))
        for profile in channels_config.get("upload_profiles", [])
        if profile.get("profile_id")
    }


def _resolve_active_upload_profile() -> Dict[str, Any]:
    from core.settings_manager import get_current_settings

    paths, channels_config = _load_youtube_paths_and_config()
    profiles = channels_config.get("upload_profiles", [])
    profile_map = {str(profile.get("profile_id")): profile for profile in profiles if profile.get("profile_id")}

    settings = get_current_settings()
    selected_profile_id = str(settings.get("YOUTUBE_UPLOAD_PROFILE_ID") or "").strip()
    default_profile_id = str(channels_config.get("default_upload_profile_id") or "").strip()

    active_profile_id = ""
    if selected_profile_id and selected_profile_id in profile_map:
        active_profile_id = selected_profile_id
    elif default_profile_id and default_profile_id in profile_map:
        active_profile_id = default_profile_id
    elif profile_map:
        active_profile_id = next(iter(profile_map.keys()))

    if not active_profile_id:
        raise ValueError("No valid YouTube upload profile configured")

    return {
        "profile_id": active_profile_id,
        "profile": profile_map[active_profile_id],
        "channels_config": channels_config,
        "paths": paths,
    }


# Initialize services (lazy loading)
transcribe_service = TranscribeService()
face_detector = FaceDetector()
clip_generator = ClipGeneratorService()
clip_extractor = ClipExtractor()
clip_scorer = ClipScorer()
ai_clip_detector = AIClipDetector()
caption_generator = CaptionGenerator()
hook_cover_generator = HookCoverGenerator()
clip_composer = ClipComposer()
reframer = VideoReframer()
downloader = VideoDownloader()


def sanitize_channel_name(name: str) -> str:
    """Sanitize channel name for folder/file naming."""
    name = os.path.splitext(name)[0]
    sanitized = ''.join(c for c in name if c.isalnum() or c == ' ')
    sanitized = sanitized.replace(' ', '')
    return sanitized[:30] if sanitized else 'Unknown'


def sanitize_for_id(text: str, max_len: int) -> str:
    """Sanitize text for use in job ID."""
    clean = ''.join(c for c in text if c.isalnum() or c == ' ')
    clean = ''.join(word.capitalize() for word in clean.split())
    return clean[:max_len] if clean else 'Unknown'


def generate_job_id(channel: str = None, title: str = None) -> str:
    """Generate readable job ID: yyyymmdd-channel-title-shortuuid"""
    date_str = datetime.now().strftime('%Y%m%d')
    channel_clean = sanitize_for_id(channel or 'Unknown', max_len=30)
    title_clean = sanitize_for_id(title or 'video', max_len=20)
    short_uuid = uuid.uuid4().hex[:6]
    return f"{date_str}-{channel_clean}-{title_clean}-{short_uuid}"


def get_output_dir_for_job(job_id: str) -> str:
    """Get output directory path for a job based on language."""
    job_dir = get_job_dir(job_id)
    metadata = load_json(os.path.join(job_dir, 'metadata.json'))
    lang = (metadata.get('whisper_language') or 'id').split('-')[0].lower()
    return os.path.join(config.OUTPUT_DIR, lang, job_id)


def write_final_output(job_id: str, final_clips: List[Dict]) -> str:
    """
    Write final videos to output folder, sorted by score.

    Args:
        job_id: Job identifier
        final_clips: List of final clip metadata

    Returns:
        Path to output folder
    """
    job_dir = get_job_dir(job_id)
    metadata = load_json(os.path.join(job_dir, 'metadata.json'))

    # Get output directory
    output_dir = get_output_dir_for_job(job_id)
    os.makedirs(output_dir, exist_ok=True)

    # Sort clips by quality_score DESC
    sorted_clips = sorted(final_clips, key=lambda x: x.get('quality_score', 0), reverse=True)

    # Assign final clip IDs based on score ranking
    for idx, clip in enumerate(sorted_clips, 1):
        clip['final_clip_id'] = idx

    # Save sorted clips back to job dir
    save_json(os.path.join(job_dir, 'final_clips.json'), sorted_clips)

    # Copy metadata.json to output folder for history scanner
    import shutil
    metadata_src = os.path.join(job_dir, 'metadata.json')
    metadata_dst = os.path.join(output_dir, 'metadata.json')
    if os.path.exists(metadata_src):
        shutil.copy2(metadata_src, metadata_dst)

    # Copy thumbnail to output folder
    for thumb_name in ['thumbnail.jpg', 'thumbnail.png']:
        thumb_src = os.path.join(job_dir, thumb_name)
        if os.path.exists(thumb_src):
            shutil.copy2(thumb_src, os.path.join(output_dir, thumb_name))
            break

    # Write summary.json
    generate_summary_json(output_dir, job_id, sorted_clips, metadata)

    logger.info(f"Wrote final output to: {output_dir}")
    return output_dir


def generate_summary_json(output_dir: str, job_id: str, sorted_clips: List[Dict], metadata: Dict):
    """Generate summary.json in output folder."""
    created_at = metadata.get('created_at', '')
    completed_at = metadata.get('processing_completed_at', datetime.now().isoformat())

    # Calculate processing duration
    processing_duration = metadata.get('processing_duration_seconds', 0)

    summary = {
        "job_id": job_id,
        "source": metadata.get('source', ''),
        "source_channel": metadata.get('source_channel', ''),
        "language": (metadata.get('whisper_language') or 'id').split('-')[0].lower(),
        "total_clips": len(sorted_clips),
        "processed_at": completed_at,
        "processing_duration_seconds": processing_duration,
        "clips": []
    }

    for clip in sorted_clips:
        final_id = clip.get('final_clip_id', clip.get('clip_id', 0))
        score = int(clip.get('quality_score', 0) * 100)
        duration = int(clip.get('duration', 0))

        summary["clips"].append({
            "file": f"clip_{final_id:02d}_score{score}_{duration}s.mp4",
            "score": score,
            "duration": duration,
            "start": clip.get('start', 0),
            "end": clip.get('end', 0)
        })

    save_json(os.path.join(output_dir, 'summary.json'), summary)
    logger.info(f"Generated summary.json in {output_dir}")


@app.route('/')
def index():
    """Serve main UI"""
    return render_template('index.html')


@app.route('/settings')
def settings_page():
    return render_template('settings.html')


@app.route('/api/jobs', methods=['GET'])
def list_jobs():
    """List all available jobs with rich metadata."""
    from core.history_scanner import scan_output_folder, get_job_details

    # Get completed jobs from output folder (with thumbnails, titles, etc.)
    completed_jobs = scan_output_folder()

    # Also include jobs from TEMP_DIR (in-progress or newly created)
    jobs_list = []
    try:
        if os.path.exists(config.TEMP_DIR):
            for job_id in os.listdir(config.TEMP_DIR):
                # Skip if already in completed jobs
                if any(j['job_id'] == job_id for j in completed_jobs):
                    continue

                job_dir = os.path.join(config.TEMP_DIR, job_id)
                metadata_path = os.path.join(job_dir, 'metadata.json')
                if os.path.isdir(job_dir) and os.path.exists(metadata_path):
                    metadata = load_json(metadata_path)
                    jobs_list.append({
                        'job_id': job_id,
                        'video_title': metadata.get('title') or metadata.get('source', 'Unknown'),
                        'channel_name': metadata.get('source_channel', ''),
                        'thumbnail_path': None,  # No thumbnail for in-progress jobs
                        'clips_count': 0,  # Will be updated when clips are generated
                        'processing_date': metadata.get('created_at', ''),
                        'processing_duration_seconds': metadata.get('processing_duration_seconds'),
                        'created_at': metadata.get('created_at', ''),
                        'state': metadata.get('state', 'QUEUED'),
                        'source_type': metadata.get('source_type', 'file')
                    })

        # Combine completed and in-progress jobs
        all_jobs = completed_jobs + jobs_list

        # Sort by processing date (newest first)
        all_jobs.sort(key=lambda x: x.get('processing_date') or x.get('created_at') or '', reverse=True)

        return jsonify({'jobs': all_jobs})
    except Exception as e:
        logger.error(f"Error listing jobs: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/settings', methods=['GET'])
def get_settings():
    from core.settings_manager import get_current_settings
    try:
        settings = get_current_settings()

        try:
            resolved = _resolve_active_upload_profile()
            profile = resolved["profile"]
            settings["YOUTUBE_UPLOAD_PROFILE_ID"] = resolved["profile_id"]
            settings["YOUTUBE_UPLOAD_PROFILE_LABEL"] = profile.get("label") or resolved["profile_id"]
            settings["YOUTUBE_UPLOAD_PROFILES"] = _list_upload_profiles(resolved["channels_config"])
        except Exception:
            settings.setdefault("YOUTUBE_UPLOAD_PROFILE_ID", "")
            settings.setdefault("YOUTUBE_UPLOAD_PROFILE_LABEL", "")
            settings.setdefault("YOUTUBE_UPLOAD_PROFILES", [])

        return jsonify({'settings': settings})
    except Exception as e:
        logger.error(f"Error getting settings: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/settings', methods=['POST'])
def save_settings():
    from core.settings_manager import save_user_settings
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        data = request.get_json(silent=True) or {}
        settings = data.get('settings', {})
        if not isinstance(settings, dict):
            return jsonify({'success': False, 'error': 'settings must be an object'}), 400

        profile_id = str(settings.get('YOUTUBE_UPLOAD_PROFILE_ID') or '').strip()
        if profile_id:
            _, channels_config = _load_youtube_paths_and_config()
            profile_ids = _extract_upload_profile_ids(channels_config)
            if profile_id not in profile_ids:
                return jsonify({'success': False, 'error': 'Invalid YouTube upload profile'}), 400

        result = save_user_settings(settings)

        if result['success']:
            return jsonify({'success': True, 'message': 'Settings saved'})
        else:
            return jsonify({'success': False, 'error': result['error']}), 400
    except Exception as e:
        logger.exception(f"Error saving settings: {e}")
        return _internal_error_response('Failed to save settings')


@app.route('/api/settings/reset', methods=['POST'])
def reset_settings():
    from core.settings_manager import reset_to_defaults
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        reset_to_defaults()
        return jsonify({'success': True, 'message': 'Settings reset to defaults'})
    except Exception as e:
        logger.exception(f"Error resetting settings: {e}")
        return _internal_error_response('Failed to reset settings')


@app.route('/api/upload', methods=['POST'])
def upload_video():
    """
    Upload video file

    Returns:
        JSON with job_id
    """
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        if 'video' not in request.files:
            return jsonify({'error': 'No video file provided'}), 400

        video_file = request.files['video']
        if video_file.filename == '':
            return jsonify({'error': 'No file selected'}), 400

        # Validate file format BEFORE saving (AC1, AC4)
        format_error = validate_video_format(video_file.filename, config.SUPPORTED_FORMATS)
        if format_error:
            return jsonify({'error': format_error}), 400

        # Validate file size from Content-Length header (AC1, AC4)
        size_error = validate_file_size(request.content_length, config.MAX_FILE_SIZE)
        if size_error:
            return jsonify({'error': size_error}), 400

        # Create job with proper directory structure (AC5)
        job_metadata = create_job('file', video_file.filename)
        job_id = job_metadata['job_id']
        job_dir = get_job_dir(job_id)

        # Check if file already exists in downloads (to avoid duplication)
        existing_path = os.path.join(config.DOWNLOAD_DIR, video_file.filename)

        if os.path.exists(existing_path):
            # Reuse existing file instead of duplicating
            logger.info(f"Reusing existing file: {video_file.filename}")
            video_path = existing_path
        else:
            # Save uploaded file with job_id prefix
            filename = f"{job_id}_{video_file.filename}"
            video_path = os.path.join(config.DOWNLOAD_DIR, filename)
            video_file.save(video_path)
            logger.info(f"Video uploaded: {job_id} - {video_file.filename}")

        # Validate video file
        if not validate_video_file(video_path):
            if not os.path.exists(existing_path):  # Only delete if we just created it
                os.remove(video_path)
            return jsonify({'error': 'Invalid video format'}), 400

        # Get source channel from form data (optional)
        source_channel = request.form.get('source_channel', '')

        # Get per-video settings
        language = request.form.get('language', config.WHISPER_LANGUAGE)

        # Create job
        jobs[job_id] = {
            'status': 'uploaded',
            'video_path': video_path,
            'progress': 0,
            'message': 'Video uploaded successfully',
            'source_channel': source_channel
        }

        # Save settings to job metadata
        metadata_updates = {}
        if source_channel:
            metadata_updates['source_channel'] = source_channel
        if language:
            metadata_updates['whisper_language'] = language

        if metadata_updates:
            job_manager.update_job_metadata(job_id, metadata_updates)
            logger.info(f"Job settings - language: {language}, source: {source_channel}")

        # Start processing in background
        thread = threading.Thread(target=process_video, args=(job_id, video_path))
        thread.daemon = True
        thread.start()

        return jsonify({'job_id': job_id, 'message': 'Upload successful'}), 200

    except Exception as e:
        logger.exception(f"Upload error: {e}")
        return _internal_error_response('Failed to upload video')


@app.route('/api/download-video', methods=['POST'])
def download_video():
    """
    Download video from URL

    Request JSON:
        {
            "url": "https://youtube.com/...",
            "language": "en"
        }

    Returns:
        JSON with job_id
    """
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        data = request.get_json()
        url = data.get('url') if data else None

        if not url:
            return jsonify({'error': 'No URL provided'}), 400

        # Validate URL format (AC3, AC4)
        url_error = validate_url(url)
        if url_error:
            return jsonify({'error': url_error}), 400

        # Get per-video settings
        language = data.get('language', config.WHISPER_LANGUAGE)

        # Get video info first (for channel/title in job ID)
        video_info = downloader.get_video_info(url)
        source_channel = video_info.get('uploader', '')
        video_title = video_info.get('title', '')

        # Create job with channel/title for readable job ID
        job_metadata = create_job('url', url, channel=source_channel, title=video_title)
        job_id = job_metadata['job_id']

        logger.info(f"Starting download: {job_id} - {url}")

        # Create job in memory tracker
        jobs[job_id] = {
            'status': 'downloading',
            'url': url,
            'progress': 0,
            'message': 'Starting download...'
        }

        # Save per-video settings and source info to job metadata
        job_manager.update_job_metadata(job_id, {
            'whisper_language': language,
            'source_channel': source_channel,
            'video_title': video_title
        })
        logger.info(f"Job settings - language: {language}")

        # Download thumbnail to job folder
        thumbnail_url = video_info.get('thumbnail', '')
        if thumbnail_url:
            job_dir = get_job_dir(job_id)
            thumb_path = downloader.download_thumbnail(thumbnail_url, os.path.join(job_dir, 'thumbnail'))
            if thumb_path:
                job_manager.update_job_metadata(job_id, {'thumbnail_path': thumb_path})

        # Start download and processing in background
        thread = threading.Thread(target=download_and_process, args=(job_id, url))
        thread.daemon = True
        thread.start()

        return jsonify({'job_id': job_id, 'message': 'Download started'}), 200

    except Exception as e:
        logger.exception(f"Download error: {e}")
        return _internal_error_response('Failed to download video')


# ============================================================
# BATCH PROCESSING API ENDPOINTS
# ============================================================

@app.route('/api/batch/add', methods=['POST'])
def batch_add_url():
    """Add URL to batch queue."""
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        data = request.get_json()
        url = data.get('url') if data else None

        if not url:
            return jsonify({'error': 'No URL provided'}), 400

        url_error = validate_url(url)
        if url_error:
            return jsonify({'error': url_error}), 400

        result = batch_manager.add_url(url)
        return jsonify({
            'success': True,
            'entry': result,
            'pending_count': len(batch_manager.get_pending_urls())
        }), 200

    except Exception as e:
        logger.exception(f"Batch add error: {e}")
        return _internal_error_response('Failed to add URL to batch queue')


@app.route('/api/batch/remove', methods=['POST'])
def batch_remove_url():
    """Remove URL from batch queue."""
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        data = request.get_json()
        temp_id = data.get('temp_id') if data else None

        if not temp_id:
            return jsonify({'error': 'No temp_id provided'}), 400

        removed = batch_manager.remove_url(temp_id)
        return jsonify({
            'success': removed,
            'pending_count': len(batch_manager.get_pending_urls())
        }), 200

    except Exception as e:
        logger.exception(f"Batch remove error: {e}")
        return _internal_error_response('Failed to remove URL from batch queue')


@app.route('/api/batch/pending', methods=['GET'])
def batch_get_pending():
    """Get list of pending URLs in batch queue."""
    try:
        pending = batch_manager.get_pending_urls()
        return jsonify({
            'pending': pending,
            'count': len(pending),
            'batch_running': batch_manager.is_batch_running()
        }), 200

    except Exception as e:
        logger.error(f"Batch pending error: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/batch/clear', methods=['POST'])
def batch_clear():
    """Clear all pending URLs."""
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        batch_manager.clear_pending()
        return jsonify({'success': True, 'message': 'Queue cleared'}), 200

    except Exception as e:
        logger.exception(f"Batch clear error: {e}")
        return _internal_error_response('Failed to clear batch queue')


@app.route('/api/batch/start', methods=['POST'])
def batch_start():
    """Start batch processing."""
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        if batch_manager.is_batch_running():
            return jsonify({'error': 'Batch already running'}), 400

        if not batch_manager.get_pending_urls():
            return jsonify({'error': 'No URLs in queue'}), 400

        # Get per-item settings from request
        data = request.get_json() or {}
        item_settings = data.get('items', [])

        result = batch_manager.start_batch(
            create_job_func=create_job,
            download_and_process_func=process_video_batch,  # Use process_video_batch, download handled in batch_manager
            item_settings=item_settings
        )

        if 'error' in result:
            return jsonify(result), 400

        # Register jobs in memory tracker
        for job_id in result.get('job_ids', []):
            jobs[job_id] = {
                'status': 'queued',
                'progress': 0,
                'message': 'Waiting in batch queue...'
            }

        return jsonify(result), 200

    except Exception as e:
        logger.exception(f"Batch start error: {e}")
        return _internal_error_response('Failed to start batch processing')


@app.route('/api/batch/status', methods=['GET'])
def batch_status():
    """Get current batch status."""
    try:
        batch_id = request.args.get('batch_id')
        status = batch_manager.get_batch_status(batch_id)
        return jsonify(status), 200

    except Exception as e:
        logger.error(f"Batch status error: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/status/<job_id>', methods=['GET'])
@app.route('/api/batch/progress/<job_id>', methods=['GET'])
def batch_progress(job_id: str):
    """
    Get job status with full progress tracking information.
    
    AC6: Returns state, phase_progress, overall_progress, message, eta, created_at, updated_at, error

    Returns:
        JSON with comprehensive job status
    """
    # Check in-memory jobs first
    if job_id not in jobs:
        return jsonify({'error': 'Job not found'}), 404
    
    # Load metadata.json for full status details
    job_dir = get_job_dir(job_id)
    metadata_path = os.path.join(job_dir, 'metadata.json')
    
    if os.path.exists(metadata_path):
        from core.utils import load_json
        metadata = load_json(metadata_path)
        
        # Merge in-memory job data with metadata
        status = {
            'job_id': job_id,
            'state': metadata.get('state', jobs[job_id].get('state', 'QUEUED')),
            'phase_progress': metadata.get('phase_progress', 0),
            'overall_progress': metadata.get('overall_progress', 0),
            'message': metadata.get('message', ''),
            'eta': metadata.get('eta'),
            'created_at': metadata.get('created_at', ''),
            'updated_at': metadata.get('updated_at', ''),
            'error': metadata.get('error')
        }
        
        # Add recovery suggestion for FAILED state
        if status['state'] == 'FAILED' and status['error']:
            status['recovery_suggestion'] = config.ERROR_RECOVERY_SUGGESTIONS.get('generic_error', '')
    else:
        # Fallback to in-memory data only
        status = {
            'job_id': job_id,
            'state': jobs[job_id].get('state', 'QUEUED'),
            'phase_progress': jobs[job_id].get('phase_progress', 0),
            'overall_progress': jobs[job_id].get('overall_progress', 0),
            'message': jobs[job_id].get('message', ''),
            'eta': jobs[job_id].get('eta'),
            'created_at': jobs[job_id].get('created_at', ''),
            'updated_at': jobs[job_id].get('updated_at', ''),
            'error': jobs[job_id].get('error')
        }
        
        # Add recovery suggestion for FAILED state
        if status['state'] == 'FAILED' and status['error']:
            status['recovery_suggestion'] = config.ERROR_RECOVERY_SUGGESTIONS.get('generic_error', '')
    
    return jsonify(status), 200


@app.route('/api/clips/<job_id>', methods=['GET'])
def get_clips(job_id: str):
    """
    Get all clips for a job

    Returns clip metadata including edit status
    """
    try:
        from core.caption_manager import CaptionManager

        # Load clip_ai.json
        clip_ai_path = os.path.join(config.TEMP_DIR, job_id, 'clip_ai.json')
        if not os.path.exists(clip_ai_path):
            # Fall back to clips.json
            clip_ai_path = os.path.join(config.TEMP_DIR, job_id, 'clips.json')

        if not os.path.exists(clip_ai_path):
            return jsonify({'error': 'Clips not found'}), 404

        clips = load_json(clip_ai_path)
        caption_manager = CaptionManager()

        # Add edit status for each clip
        for clip in clips:
            clip_id = clip.get('clip_id', clip.get('id'))
            clip['edited'] = os.path.exists(os.path.join(
                config.BASE_DIR, 'temp', job_id, 'edits',
                f'clip_{clip_id:02d}_caption.json'
            ))

        return jsonify({'clips': clips})

    except Exception as e:
        logger.error(f"Error getting clips: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/clips/<job_id>/<int:clip_id>', methods=['GET'])
def get_clip(job_id: str, clip_id: int):
    """
    Get clip video and caption for editing

    Returns video URL and caption segments
    """
    try:
        from core.caption_manager import CaptionManager

        caption_manager = CaptionManager()

        # Load caption (prefer edited to show user's most recent changes)
        try:
            caption = caption_manager.load_caption(job_id, clip_id, prefer_edited=True)
        except FileNotFoundError:
            return jsonify({'error': 'Caption not found'}), 404

        # Get clip video path
        clip_video_path = os.path.join(
            config.BASE_DIR, 'temp', job_id, 'clips', f'clip_{clip_id:02d}.mp4'
        )

        if not os.path.exists(clip_video_path):
            return jsonify({'error': 'Clip video not found'}), 404

        # Return video URL and caption
        return jsonify({
            'video_url': f'/temp/{job_id}/clips/clip_{clip_id:02d}.mp4',
            'caption': caption
        })

    except Exception as e:
        logger.error(f"Error getting clip: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/clips/<job_id>/<int:clip_id>/caption', methods=['POST'])
def save_clip_caption(job_id: str, clip_id: int):
    """
    Save edited caption for a clip

    Expects JSON: {'segments': [{'start': 0.0, 'end': 2.0, 'text': '...'}]}
    """
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        from core.caption_manager import CaptionManager

        data = request.get_json()
        segments = data.get('segments', [])

        if not segments:
            return jsonify({'error': 'No segments provided'}), 400

        caption_manager = CaptionManager()

        # Save edited caption
        saved_path = caption_manager.save_caption(
            job_id, clip_id, segments, edited=True
        )

        return jsonify({
            'success': True,
            'saved_to': saved_path
        })

    except Exception as e:
        logger.exception(f"Error saving caption: {e}")
        return _internal_error_response('Failed to save caption')


@app.route('/api/reframe/<job_id>', methods=['POST'])
def start_reframe(job_id: str):
    """
    Start batch reframe for selected clips

    Expects JSON:
    {
        'selected_clips': [1, 3, 5],
        'resolutions': ['9:16'],
        'reframe_mode': 'scale_to_fit',
        'caption_enabled': true
    }
    """
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        data = request.get_json()
        selected_clips = data.get('selected_clips', [])
        resolutions = data.get('resolutions', ['9:16'])
        reframe_mode = data.get('reframe_mode', 'scale_to_fit')
        caption_enabled = data.get('caption_enabled', True)

        if not selected_clips:
            return jsonify({'error': 'No clips selected'}), 400

        # Create reframe job
        reframe_job_id = f"reframe_{job_id}_{uuid.uuid4().hex[:8]}"

        # Store job config
        jobs[reframe_job_id] = {
            'type': 'reframe',
            'status': 'processing',
            'job_id': job_id,
            'selected_clips': selected_clips,
            'resolutions': resolutions,
            'reframe_mode': reframe_mode,
            'caption_enabled': caption_enabled,
            'progress': 0,
            'completed_clips': 0,
            'total_clips': len(selected_clips) * len(resolutions)
        }

        # Start background processing
        thread = threading.Thread(
            target=process_reframe_job,
            args=(reframe_job_id, job_id, selected_clips, resolutions, reframe_mode, caption_enabled)
        )
        thread.daemon = True
        thread.start()

        return jsonify({
            'job_id': reframe_job_id,
            'status': 'processing',
            'clips_to_process': jobs[reframe_job_id]['total_clips']
        })

    except Exception as e:
        logger.exception(f"Error starting reframe: {e}")
        return _internal_error_response('Failed to start reframe')


@app.route('/api/reframe/<reframe_job_id>/status', methods=['GET'])
def get_reframe_status(reframe_job_id: str):
    """Get reframe job status and results"""
    try:
        if reframe_job_id not in jobs:
            return jsonify({'error': 'Job not found'}), 404

        job = jobs[reframe_job_id]

        return jsonify({
            'status': job['status'],
            'progress': job.get('progress', 0),
            'completed_clips': job.get('completed_clips', 0),
            'total_clips': job.get('total_clips', 0),
            'results': job.get('results', [])
        })

    except Exception as e:
        logger.error(f"Error getting reframe status: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/download/<job_id>/<filename>', methods=['GET'])
def download_clip(job_id: str, filename: str):
    """Download a clip file"""
    from core.validators import validate_job_id

    # Validate job_id
    try:
        validate_job_id(job_id)
    except ValueError:
        return jsonify({'error': 'Invalid job_id'}), 400

    # Sanitize filename - prevent directory traversal
    if '..' in filename or '/' in filename or '\\' in filename:
        return jsonify({'error': 'Invalid filename'}), 400

    # Build and verify path is within temp directory
    temp_base = os.path.abspath(os.path.join(config.TEMP_DIR, job_id))
    file_path = os.path.abspath(os.path.join(temp_base, filename))

    # Security check: ensure resolved path is within temp directory
    if not file_path.startswith(temp_base):
        logger.warning(f"Path traversal attempt: {filename}")
        return jsonify({'error': 'Access denied'}), 403

    if not os.path.exists(file_path):
        return jsonify({'error': 'File not found'}), 404

    return send_file(file_path, as_attachment=True)


@app.route('/temp/<job_id>/<path:filepath>', methods=['GET'])
def serve_temp_file(job_id: str, filepath: str):
    """Serve static files from temp directory (for video playback in editor)"""
    from core.validators import validate_job_id

    # Validate job_id
    try:
        validate_job_id(job_id)
    except ValueError:
        return jsonify({'error': 'Invalid job_id'}), 400

    # Sanitize filepath - prevent directory traversal
    if '..' in filepath or filepath.startswith('/'):
        return jsonify({'error': 'Invalid file path'}), 400

    # Build and verify path is within temp directory
    temp_base = os.path.abspath(os.path.join(config.TEMP_DIR, job_id))
    file_path = os.path.abspath(os.path.join(temp_base, filepath))

    # Security check: ensure resolved path is within temp directory
    if not file_path.startswith(temp_base):
        logger.warning(f"Path traversal attempt: {filepath}")
        return jsonify({'error': 'Access denied'}), 403

    if not os.path.exists(file_path):
        return jsonify({'error': 'File not found'}), 404

    return send_file(file_path)


@app.route('/output/<path:filepath>', methods=['GET'])
def serve_output_file(filepath: str):
    """Serve static files from output directory (for history thumbnails/videos)"""
    if '..' in filepath or filepath.startswith('/'):
        return jsonify({'error': 'Invalid file path'}), 400

    output_base = os.path.abspath(config.OUTPUT_DIR)
    file_path = os.path.abspath(os.path.join(output_base, filepath))

    if not file_path.startswith(output_base):
        logger.warning(f"Path traversal attempt: {filepath}")
        return jsonify({'error': 'Access denied'}), 403

    if not os.path.exists(file_path):
        return jsonify({'error': 'File not found'}), 404

    return send_file(file_path)


@app.route('/api/download/<job_id>', methods=['GET'])
def download_reframed_clips(job_id: str):
    """
    Download all reframed clips as a ZIP file

    Args:
        job_id: Job identifier

    Returns:
        ZIP file containing all videos from temp/{job_id}/final/
    """
    from core.validators import validate_job_id

    try:
        validate_job_id(job_id)
    except ValueError:
        return jsonify({'error': 'Invalid job_id'}), 400

    try:
        import zipfile
        import io

        temp_base = os.path.abspath(config.TEMP_DIR)
        final_dir = os.path.abspath(os.path.join(temp_base, job_id, "final"))

        if not final_dir.startswith(temp_base):
            logger.warning(f"Path traversal attempt in download_reframed_clips: {job_id}")
            return jsonify({'error': 'Access denied'}), 403

        if not os.path.exists(final_dir):
            return jsonify({'error': 'No reframed clips found'}), 404

        # Create ZIP file in memory
        memory_file = io.BytesIO()
        with zipfile.ZipFile(memory_file, 'w', zipfile.ZIP_DEFLATED) as zf:
            for root, dirs, files in os.walk(final_dir):
                for file in files:
                    if file.endswith('.mp4'):
                        file_path = os.path.join(root, file)
                        arcname = os.path.basename(file_path)
                        zf.write(file_path, arcname)

        memory_file.seek(0)

        return send_file(
            memory_file,
            mimetype='application/zip',
            as_attachment=True,
            download_name=f'clips_{job_id}.zip'
        )

    except Exception as e:
        logger.error(f"Error creating download: {e}")
        return jsonify({'error': str(e)}), 500


# ============================================================
# EXPORT API ENDPOINTS (Story 1.10)
# ============================================================

@app.route('/api/jobs/<job_id>/export', methods=['POST'])
def export_clips(job_id: str):
    """
    Export selected clips to output folder (Story 1.10).

    Expects JSON:
    {
        'clip_ids': ['clip_01', 'clip_02'],  // or ['all']
        'open_folder': true  // optional, default true
    }

    Returns:
    {
        'export_id': 'exp_abc123',
        'status': 'completed',
        'total_clips': 3,
        'exported_count': 3,
        'output_folder': 'D:/output/job_xyz/',
        'files': [...]
    }
    """
    from core.export_manager import export_job_clips

    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        data = request.get_json() or {}
        clip_ids = data.get('clip_ids', ['all'])
        open_folder = data.get('open_folder', True)

        if not clip_ids:
            return jsonify({'error': 'No clips specified'}), 400

        # Validate job exists
        job_dir = os.path.join(config.TEMP_DIR, job_id)
        if not os.path.exists(job_dir):
            return jsonify({'error': 'Job not found'}), 404

        # Execute export
        result = export_job_clips(job_id, clip_ids, open_folder)

        if result['status'] == 'failed':
            return jsonify(result), 400

        return jsonify(result)

    except Exception as e:
        logger.exception(f"Error exporting clips: {e}")
        return _internal_error_response('Failed to export clips')


@app.route('/api/exports/<job_id>/<export_id>/status', methods=['GET'])
def get_export_status(job_id: str, export_id: str):
    """
    Get export job status (Story 1.10).

    Returns:
    {
        'status': 'completed',
        'current_clip': 3,
        'total_clips': 3,
        'progress_percent': 100,
        'output_folder': 'D:/output/job_xyz/',
        'files': [...]
    }
    """
    from core.export_manager import get_export_status as get_status

    try:
        result = get_status(job_id, export_id)

        if result is None:
            return jsonify({'error': 'Export not found'}), 404

        return jsonify(result)

    except Exception as e:
        logger.error(f"Error getting export status: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/open-folder/<job_id>', methods=['POST'])
def open_folder(job_id: str):
    """
    Open the output folder in file explorer.

    Args:
        job_id: Job identifier

    Returns:
        {'success': True} on success
    """
    import subprocess
    import platform

    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    job_dir = os.path.join(config.TEMP_DIR, job_id)
    metadata_path = os.path.join(job_dir, 'metadata.json')

    if not os.path.exists(metadata_path):
        return jsonify({'error': 'Job not found'}), 404

    metadata = load_json(metadata_path)
    output_folder = metadata.get('output_folder')

    if not output_folder or not os.path.exists(output_folder):
        return jsonify({'error': 'Output folder not found'}), 404

    try:
        system = platform.system()
        if system == 'Windows':
            os.startfile(output_folder)
        elif system == 'Darwin':  # macOS
            subprocess.run(['open', output_folder], check=True)
        else:  # Linux
            subprocess.run(['xdg-open', output_folder], check=True)

        return jsonify({'success': True, 'path': output_folder})

    except Exception as e:
        logger.exception(f"Error opening folder: {e}")
        return _internal_error_response('Failed to open folder')


@app.route('/reprocess')
def reprocess_page():
    """Serve reprocess UI page"""
    return render_template('reprocess.html')


@app.route('/api/reprocess/<job_id>/info', methods=['GET'])
def get_reprocess_info(job_id: str):
    """
    Get job info for reprocessing - check what data exists.
    """
    job_dir = os.path.join(config.TEMP_DIR, job_id)

    if not os.path.exists(job_dir):
        return jsonify({'error': 'Job not found'}), 404

    info = {
        'job_id': job_id,
        'has_transcript': os.path.exists(os.path.join(job_dir, 'transcript.json')),
        'has_speaker_data': os.path.exists(os.path.join(job_dir, 'speaker_data.json')),
        'has_face_data': os.path.exists(os.path.join(job_dir, 'face_positions.json')),
        'has_clips': os.path.exists(os.path.join(job_dir, 'clips.json')),
        'has_video': os.path.exists(os.path.join(job_dir, 'source.mp4')) or os.path.exists(os.path.join(job_dir, 'video.mp4')),
        'clips': [],
        'available_steps': []
    }

    # Load clips if available
    clips_path = os.path.join(job_dir, 'clips.json')
    if info['has_clips']:
        clips = load_json(clips_path)
        info['clips'] = [{'clip_id': c['clip_id'], 'text': c.get('text', ''), 'start': c['start'], 'end': c['end']} for c in clips]

    # Determine available steps
    if info['has_video']:
        if info['has_transcript']:
            info['available_steps'].append('ai_clip')  # AI clip re-detection
        if info['has_transcript'] and info['has_speaker_data']:
            info['available_steps'].append('compose_clips')  # Scene detection + reframe
        if info['has_clips']:
            info['available_steps'].append('compose_single_clip')

    return jsonify(info)


@app.route('/api/reprocess/<job_id>', methods=['POST'])
def reprocess_job(job_id: str):
    """
    Reprocess a job with selected steps.

    Request body:
    {
        "step": "extract" | "reframe" | "compose" | "all",
        "clip_ids": [15]
    }

    Steps:
    - extract: Extract raw clips from source video
    - reframe: Scene detection + crop timeline + reframe to 9:16
    - compose: Add hook cover + compose final clip
    - all: Run all steps
    """
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    job_dir = os.path.join(config.TEMP_DIR, job_id)

    if not os.path.exists(job_dir):
        return jsonify({'error': 'Job not found'}), 404

    data = request.get_json() or {}
    step = data.get('step', 'all')
    clip_ids = data.get('clip_ids', [])

    # Start reprocessing in background
    thread = threading.Thread(
        target=reprocess_job_background,
        args=(job_id, step, clip_ids)
    )
    thread.start()

    return jsonify({
        'success': True,
        'message': f'Started: {step}',
        'job_id': job_id
    })


# ============================================================
# History Routes
# ============================================================

@app.route('/history')
def history_page():
    """Render history page."""
    return render_template('history.html')


@app.route('/api/youtube/auth/status', methods=['GET'])
def youtube_auth_status():
    """Return YouTube auth status for active upload profile."""
    try:
        _, _, YouTubeUploader = _load_youtube_automation_modules()
        resolved = _resolve_active_upload_profile()
        uploader = YouTubeUploader(tokens_dir=resolved['paths'].tokens_dir, root_dir=resolved['paths'].root)

        status = uploader.get_auth_status(resolved['profile'])
        return jsonify(
            {
                'profile_id': resolved['profile_id'],
                'profile_label': resolved['profile'].get('label') or resolved['profile_id'],
                'configured_channel_name': resolved['profile'].get('label') or resolved['profile_id'],
                'token_status': status.get('token_status'),
                'youtube_channel_name': status.get('youtube_channel_name'),
            }
        )
    except Exception as e:
        logger.exception(f"Failed to get YouTube auth status: {e}")
        return jsonify({'error': 'Failed to get YouTube auth status'}), 500


@app.route('/api/youtube/auth/reconnect', methods=['POST'])
def youtube_auth_reconnect():
    """Run YouTube OAuth flow for active upload profile and return channel info."""
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        _, _, YouTubeUploader = _load_youtube_automation_modules()
        resolved = _resolve_active_upload_profile()
        uploader = YouTubeUploader(tokens_dir=resolved['paths'].tokens_dir, root_dir=resolved['paths'].root)
        channel = uploader.get_authenticated_channel_info(resolved['profile'])

        return jsonify(
            {
                'success': True,
                'profile_id': resolved['profile_id'],
                'profile_label': resolved['profile'].get('label') or resolved['profile_id'],
                'youtube_channel_name': channel.get('title'),
                'youtube_channel_id': channel.get('channel_id'),
            }
        )
    except Exception as e:
        logger.exception(f"Failed to reconnect YouTube auth: {e}")
        return jsonify({'success': False, 'error': 'Failed to reconnect YouTube auth'}), 500


@app.route('/api/history', methods=['GET'])
def get_history():
    """Get list of all completed jobs."""
    from core.history_scanner import scan_output_folder

    jobs = scan_output_folder()
    return jsonify(jobs)


@app.route('/api/history/<job_id>', methods=['GET'])
def get_history_job_details(job_id: str):
    """Get details for a specific job in history."""
    from core.history_scanner import get_job_details

    details = get_job_details(job_id)
    if not details:
        return jsonify({'error': 'Job not found'}), 404

    return jsonify(details)


@app.route('/api/history/upload/prepare', methods=['POST'])
def prepare_history_upload():
    """Prepare completed history clips for upload modal prefill."""
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        data = request.get_json(silent=True) or {}
        items = data.get('items')

        if not isinstance(items, list) or not items:
            return jsonify({'error': 'items must be a non-empty array'}), 400

        normalized: List[Dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                return jsonify({'error': 'each item must be an object'}), 400
            normalized.append({
                'job_id': item.get('job_id'),
                'clip_id': item.get('clip_id'),
            })

        result = prepare_history_upload_items(normalized)
        return jsonify(result), 200
    except Exception as e:
        logger.exception(f"Failed to prepare history upload: {e}")
        return _internal_error_response('Failed to prepare history upload')


@app.route('/api/history/upload/submit', methods=['POST'])
def submit_history_upload():
    """Submit history clips for upload (single/bulk loop per item)."""
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        data = request.get_json(silent=True) or {}
        items = data.get('items')

        if not isinstance(items, list) or not items:
            return jsonify({'error': 'items must be a non-empty array'}), 400

        normalized: List[Dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                return jsonify({'error': 'each item must be an object'}), 400

            normalized.append(
                {
                    'job_id': item.get('job_id'),
                    'clip_id': item.get('clip_id'),
                    'title': item.get('title'),
                    'description': item.get('description'),
                    'hashtags': item.get('hashtags'),
                    'publish_at': item.get('publish_at'),
                }
            )

        result = submit_history_upload_items(normalized)
        return jsonify(result), 200
    except Exception as e:
        logger.exception(f"Failed to submit history upload: {e}")
        return _internal_error_response('Failed to submit history upload')


def reprocess_job_background(job_id: str, step: str, clip_ids: List[int] = None):
    """
    Background task to reprocess a job using existing data.

    Steps:
    - extract: Extract raw clips only
    - reframe: Scene detection + crop timeline + reframe to 9:16
    - compose: Add hook cover + compose final
    - all: Run all steps
    """
    try:
        job_dir = os.path.join(config.TEMP_DIR, job_id)
        video_path = os.path.join(job_dir, 'source.mp4')
        if not os.path.exists(video_path):
            video_path = os.path.join(job_dir, 'video.mp4')
        clips_dir = os.path.join(job_dir, "clips")
        covers_dir = os.path.join(job_dir, "covers")
        final_dir = os.path.join(job_dir, "final")
        os.makedirs(clips_dir, exist_ok=True)
        os.makedirs(covers_dir, exist_ok=True)
        os.makedirs(final_dir, exist_ok=True)

        # Register job in memory for status polling
        if job_id not in jobs:
            jobs[job_id] = {'state': 'COMPOSING', 'message': 'Reprocessing...'}

        from datetime import datetime
        import time
        started_at = datetime.now(timezone.utc)
        processing_start_timestamp = time.time()
        job_manager.update_job_metadata(job_id, {
            'started_at': started_at.isoformat(),
            'processing_started_at': started_at.isoformat()
        })

        logger.info(f"Reprocessing job {job_id}, step: {step}, clips: {clip_ids}")

        # Handle ai_clip step - re-detect clips using AI
        if step == 'ai_clip':
            logger.info(f"Job {job_id}: Re-detecting AI clips...")

            # Load transcript and speaker data
            transcript_data = load_json(os.path.join(job_dir, 'transcript.json'))

            # Load speaker data with fallback (matches main process flow)
            speaker_data_path = os.path.join(job_dir, 'speaker_data.json')
            if os.path.exists(speaker_data_path):
                speaker_data = load_json(speaker_data_path)
            else:
                # Fallback when diarization was disabled (same as pipeline_helpers.py:69)
                logger.info(f"Job {job_id}: speaker_data.json not found, using fallback (diarization was disabled)")
                speaker_data = {'skipped': True, 'segments': [], 'use_lip_sync': True}

            metadata = load_json(os.path.join(job_dir, 'metadata.json'))

            # Resolve language
            language_setting = metadata.get('whisper_language') if metadata else config.WHISPER_LANGUAGE
            if language_setting == 'auto' and transcript_data:
                language = transcript_data.get('language', 'id')
            else:
                language = language_setting

            # Get video duration
            video_duration, video_width, video_fps = get_video_properties(video_path)

            # Run AI clip detection first (before deleting existing data)
            try:
                clips = detect_clips(job_id, job_dir, video_path,
                                    transcript_data, speaker_data,
                                    video_duration, language=language)
            except AIClipDetectionError as e:
                update_progress(job_id, 'FAILED', 0, started_at, str(e))
                logger.error(f"Job {job_id}: AI clip detection failed - {e}")
                return

            # Only delete existing outputs after successful detection
            shutil.rmtree(clips_dir, ignore_errors=True)
            shutil.rmtree(covers_dir, ignore_errors=True)
            shutil.rmtree(final_dir, ignore_errors=True)
            os.makedirs(clips_dir, exist_ok=True)
            os.makedirs(covers_dir, exist_ok=True)
            os.makedirs(final_dir, exist_ok=True)

            save_json(os.path.join(job_dir, 'clips.json'), clips)
            processing_end = datetime.now(timezone.utc)
            processing_duration_seconds = int(processing_end.timestamp() - processing_start_timestamp)
            job_manager.force_job_state(job_id, 'COMPLETED')
            update_job_metadata(job_id, {
                'processing_completed_at': processing_end.isoformat(),
                'processing_duration_seconds': processing_duration_seconds
            })
            update_progress(job_id, 'COMPLETED', 100, started_at,
                          f'Re-detected {len(clips)} clips')
            logger.info(f"Job {job_id}: Re-detected {len(clips)} clips (duration: {processing_duration_seconds}s)")
            return

        # Load existing data
        transcript_data = load_json(os.path.join(job_dir, 'transcript.json'))

        # Load speaker data with fallback (matches main process flow)
        speaker_data_path = os.path.join(job_dir, 'speaker_data.json')
        if os.path.exists(speaker_data_path):
            speaker_data = load_json(speaker_data_path)
        else:
            # Fallback when diarization was disabled (same as pipeline_helpers.py:69)
            logger.info(f"Job {job_id}: speaker_data.json not found, using fallback (diarization was disabled)")
            speaker_data = {'skipped': True, 'segments': [], 'use_lip_sync': True}

        all_clips = load_json(os.path.join(job_dir, 'clips.json'))
        metadata = load_json(os.path.join(job_dir, 'metadata.json'))
        source_channel = metadata.get('source_channel', '') if metadata else ''
        # Resolve language: use detected from transcript if setting is "auto"
        language_setting = metadata.get('whisper_language') if metadata else config.WHISPER_LANGUAGE
        if language_setting == 'auto' and transcript_data:
            language = transcript_data.get('language', 'id')
        else:
            language = language_setting

        if not all_clips:
            logger.error(f"No clips found for job {job_id}")
            job_manager.force_job_state(job_id, 'FAILED')
            return

        # Filter clips if specific clip_ids requested
        clips = [c for c in all_clips if c['clip_id'] in clip_ids] if clip_ids else all_clips
        logger.info(f"Processing {len(clips)} clips")

        # Get video properties
        video_duration, video_width, video_fps = get_video_properties(video_path)

        # Force state for reprocessing (bypass normal state machine)
        job_manager.force_job_state(job_id, 'COMPOSING')

        for i, clip in enumerate(clips):
            clip_id = clip.get('clip_id', 1)
            progress = int((i / len(clips)) * 100)
            update_progress(job_id, 'COMPOSING', progress, started_at, f'Processing clip {clip_id}...')

            raw_clip_path = os.path.join(clips_dir, f"clip_{clip_id:02d}_raw.mp4")
            reframed_path = os.path.join(clips_dir, f"clip_{clip_id:02d}_9x16_crop.mp4")
            caption_path = os.path.join(clips_dir, f"clip_{clip_id:02d}_caption.ass")

            # STEP 1: Extract raw clip
            if step in ['extract', 'all']:
                logger.info(f"Clip {clip_id}: Extracting raw clip...")
                extract_result = clip_extractor.extract_clip(
                    job_id=job_id,
                    clip_id=clip_id,
                    source_video=video_path,
                    start_time=clip['start'],
                    end_time=clip['end']
                )
                if not extract_result['success']:
                    logger.error(f"Clip {clip_id}: Extract failed")
                    continue
                raw_clip_path = extract_result['output_path']
                logger.info(f"Clip {clip_id}: Extracted to {raw_clip_path}")

            # STEP 2: Reframe (scene detection + crop timeline + reframe)
            if step in ['reframe', 'all']:
                if not os.path.exists(raw_clip_path):
                    logger.error(f"Clip {clip_id}: Raw clip not found, run extract first")
                    continue

                # Always regenerate scene detection for accurate results
                scenes_cache_path = os.path.join(clips_dir, f"clip_{clip_id:02d}_scenes.json")
                logger.info(f"Clip {clip_id}: Running scene detection + YOLO face analysis...")
                scenes = face_detector.detect_scene_cuts(raw_clip_path)
                enhanced_scenes = face_detector.detect_faces_per_scene(raw_clip_path, scenes, samples_per_scene=5)
                save_json(scenes_cache_path, enhanced_scenes)
                logger.info(f"Clip {clip_id}: Detected {len(enhanced_scenes)} scenes")

                # Get clip video width
                cap = cv2.VideoCapture(raw_clip_path)
                clip_video_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                cap.release()

                logger.info(f"Clip {clip_id}: Generating crop timeline with speaker data...")
                matcher = SpeakerFaceMatcher(video_width=clip_video_width)

                # Get speaker segments - use lip sync if diarization was skipped
                speaker_segments = []
                if speaker_data:
                    if speaker_data.get('skipped') and speaker_data.get('use_lip_sync'):
                        # Use lip sync fallback
                        logger.info(f"Clip {clip_id}: Using lip sync for speaker detection...")
                        try:
                            from full.active_speaker import ActiveSpeakerDetector
                            active_detector = ActiveSpeakerDetector()

                            # Get speech regions from transcript for this clip
                            clip_segments = [
                                seg for seg in transcript_data.get('segments', [])
                                if seg.get('start', 0) >= clip['start'] and seg.get('end', 0) <= clip['end']
                            ]

                            if clip_segments:
                                # Run lip sync detection
                                cap_temp = cv2.VideoCapture(raw_clip_path)
                                clip_fps = cap_temp.get(cv2.CAP_PROP_FPS)
                                cap_temp.release()

                                active_results = active_detector.get_active_face_per_segment(
                                    video_path=raw_clip_path,
                                    speech_regions=[{
                                        'start': seg['start'] - clip['start'],
                                        'end': seg['end'] - clip['start'],
                                        'text': seg.get('text', '')
                                    } for seg in clip_segments],
                                    face_data={'positions': [
                                        {'timestamp': s.get('start', 0), 'faces': [
                                            {'x': s.get('left_face_x', 0) or 0, 'y': 0, 'w': 200, 'h': 200},
                                            {'x': s.get('right_face_x', 0) or 0, 'y': 0, 'w': 200, 'h': 200}
                                        ] if s.get('left_face_x') or s.get('right_face_x') else []}
                                        for s in enhanced_scenes
                                    ]},
                                    video_fps=clip_fps
                                )

                                # Convert to speaker segments
                                for result in active_results:
                                    if result.get('active_face_index') is not None:
                                        faces = result.get('faces', [])
                                        if result['active_face_index'] < len(faces):
                                            face = faces[result['active_face_index']]
                                            face_x = face.get('x', 0) + face.get('w', 0) / 2
                                            speaker = "SPEAKER_LEFT" if face_x < clip_video_width / 2 else "SPEAKER_RIGHT"
                                            speaker_segments.append({
                                                'start': result['start'] + clip['start'],
                                                'end': result['end'] + clip['start'],
                                                'speaker': speaker
                                            })

                                logger.info(f"Clip {clip_id}: Lip sync generated {len(speaker_segments)} speaker segments")
                        except Exception as e:
                            logger.warning(f"Clip {clip_id}: Lip sync fallback failed: {e}")
                    else:
                        speaker_segments = speaker_data.get('segments', [])

                crop_timeline = matcher.generate_scene_based_crop_timeline(
                    scenes=enhanced_scenes,
                    video_width=clip_video_width,
                    speaker_segments=speaker_segments,
                    clip_start_time=clip['start'],
                    video_path=raw_clip_path
                )
                logger.info(f"Clip {clip_id}: Generated {len(crop_timeline)} keyframes")

                # Generate caption
                target_width, target_height = config.VIDEO_FORMATS["9:16"]
                caption_generator.generate_captions(
                    transcript=transcript_data,
                    output_path=caption_path,
                    video_width=target_width,
                    video_height=target_height,
                    style=config.CAPTION_STYLE,
                    clip_start=clip['start'],
                    clip_end=clip['end'],
                    reframe_mode="crop",
                    language=language
                )

                # Reframe with speaker tracking + burn caption
                logger.info(f"Clip {clip_id}: Reframing to 9:16...")
                reframer.reframe_with_speaker_tracking(
                    input_path=raw_clip_path,
                    output_path=reframed_path,
                    crop_timeline=crop_timeline,
                    target_ratio="9:16",
                    caption_file=caption_path if os.path.exists(caption_path) else None,
                    source_channel=source_channel
                )
                logger.info(f"Clip {clip_id}: Reframed to {reframed_path}")

                # Generate hook cover
                first_crop_x = crop_timeline[0]['x'] if crop_timeline else clip_video_width // 2
                cover_path = hook_cover_generator.generate_cover(
                    video_path=video_path,
                    clip_metadata=clip,
                    output_dir=covers_dir,
                    job_id=job_id,
                    crop_x=first_crop_x,
                    video_width=clip_video_width,
                    reframed_clip_path=reframed_path,
                    source_channel=source_channel,
                    language=language
                )
                clip['cover_path'] = cover_path

            # STEP 3: Compose final clip
            if step in ['compose', 'all']:
                if not os.path.exists(reframed_path):
                    logger.error(f"Clip {clip_id}: Reframed clip not found, run reframe first")
                    continue

                logger.info(f"Clip {clip_id}: Composing final clip...")
                hook_cover_path = clip.get('cover_path')
                if not hook_cover_path:
                    hook_cover_path = os.path.join(covers_dir, f"clip_{clip_id:02d}_hook_cover.mp4")

                result = clip_composer.compose_clip(
                    job_id=job_id,
                    clip_id=clip_id,
                    main_clip_path=reframed_path,
                    hook_cover_path=hook_cover_path if os.path.exists(hook_cover_path) else None,
                    output_dir=final_dir
                )

                if result['success']:
                    clip['final_path'] = result['output_path']
                    logger.info(f"Composed final clip {clip_id}: {result['output_path']}")
                else:
                    logger.warning(f"Composition failed for clip {clip_id}: {result.get('issues')}")

        # Save updated clips metadata
        if step == 'all':
            final_clips = build_final_clip_metadata(clips, speaker_data)

            # Sort clips by quality_score DESC and assign final_clip_id
            sorted_clips = sorted(final_clips, key=lambda x: x.get('quality_score', 0), reverse=True)
            for idx, clip in enumerate(sorted_clips, 1):
                clip['final_clip_id'] = idx

            save_json(os.path.join(job_dir, 'final_clips.json'), sorted_clips)

            # Get output directory
            output_dir = get_output_dir_for_job(job_id)
            os.makedirs(output_dir, exist_ok=True)

            # Move final videos to output folder with new naming
            for clip in sorted_clips:
                original_clip_id = clip.get('clip_id', 0)
                final_id = clip.get('final_clip_id', original_clip_id)
                score = int(clip.get('quality_score', 0) * 100)
                duration = int(clip.get('duration', 0))

                src = os.path.join(final_dir, f"final_{original_clip_id:02d}.mp4")
                dst = os.path.join(output_dir, f"clip_{final_id:02d}_score{score}_{duration}s.mp4")

                if os.path.exists(src):
                    shutil.move(src, dst)
                    clip['final_path'] = dst
                    logger.info(f"Moved clip {original_clip_id} -> clip_{final_id:02d} (score {score})")

            # Generate captions and summary in output folder
            generate_captions_file(job_id, sorted_clips, output_dir=output_dir)
            generate_summary_json(output_dir, job_id, sorted_clips, load_json(os.path.join(job_dir, 'metadata.json')))

            # Copy metadata.json and thumbnail to output folder for history scanner
            metadata_src = os.path.join(job_dir, 'metadata.json')
            if os.path.exists(metadata_src):
                shutil.copy2(metadata_src, os.path.join(output_dir, 'metadata.json'))
            for thumb_name in ['thumbnail.jpg', 'thumbnail.png']:
                thumb_src = os.path.join(job_dir, thumb_name)
                if os.path.exists(thumb_src):
                    shutil.copy2(thumb_src, os.path.join(output_dir, thumb_name))
                    break

            # Save output folder to metadata
            update_job_metadata(job_id, {'output_folder': output_dir})

        # Complete
        processing_end = datetime.now(timezone.utc)
        processing_duration_seconds = int(processing_end.timestamp() - processing_start_timestamp)
        job_manager.transition_job_state(job_id, 'COMPLETED')
        update_job_metadata(job_id, {
            'processing_completed_at': processing_end.isoformat(),
            'processing_duration_seconds': processing_duration_seconds
        })
        update_progress(job_id, 'COMPLETED', 100, started_at, f'Done: {step}')
        logger.info(f"Reprocessing complete for job {job_id}, step: {step} (duration: {processing_duration_seconds}s)")

        # Re-copy metadata.json to output folder with COMPLETED state
        if output_dir and os.path.exists(output_dir):
            metadata_src = os.path.join(job_dir, 'metadata.json')
            if os.path.exists(metadata_src):
                shutil.copy2(metadata_src, os.path.join(output_dir, 'metadata.json'))

    except Exception as e:
        logger.error(f"Error reprocessing job {job_id}: {e}")
        import traceback
        traceback.print_exc()
        job_manager.force_job_state(job_id, 'FAILED')


def generate_captions_for_clips(job_id: str, transcript: Dict, clips: list):
    """
    Generate caption files for all detected clips

    Args:
        job_id: Job identifier
        transcript: Full transcript with word timestamps
        clips: List of detected clips from AI
    """
    from core.caption_manager import CaptionManager
    from core.clip_extractor import ClipExtractor

    caption_manager = CaptionManager()
    clip_extractor = ClipExtractor()

    # Get source video path
    source_video = os.path.join(config.TEMP_DIR, job_id, "source.mp4")

    logger.info(f"Generating captions for {len(clips)} clips")

    for clip in clips:
        clip_id = clip["clip_id"]  # Use clip_id from clip data
        start_time = clip["start"]
        end_time = clip["end"]

        try:
            # Extract caption segments for this clip
            caption_data = caption_manager.extract_caption_for_clip(
                transcript, start_time, end_time
            )

            # Save original caption
            caption_manager.save_caption(
                job_id, clip_id, caption_data["segments"], edited=False
            )

            # Extract clip video
            clip_extractor.extract_clip(
                job_id, clip_id, source_video, start_time, end_time
            )

            logger.info(f"Generated caption for clip {clip_id}")

        except Exception as e:
            logger.error(f"Failed to generate caption for clip {clip_id}: {e}")

    logger.info("Caption generation complete")


def detect_clips(job_id: str, job_dir: str, video_path: str, transcript_data: Dict, speaker_data: Dict, video_duration: float, language: str = None) -> list:
    """
    Detect clips using AI or rule-based methods.

    Args:
        job_id: Job identifier
        job_dir: Job directory path
        video_path: Path to video file
        transcript_data: Transcript data from Whisper
        speaker_data: Speaker diarization data
        video_duration: Video duration in seconds
        language: Language code for AI prompts (id, en, etc.)

    Returns:
        List of detected clips
    """
    if config.AI_CLIP_DETECTION_ENABLED:
        try:
            clips = ai_clip_detector.detect_clips(transcript_data, video_duration, speaker_data, language=language)
            save_json(os.path.join(job_dir, 'clips_ai.json'), clips)
            logger.info(f"AI detected {len(clips)} quality clips")
        except AIClipDetectionError as e:
            logger.error(f"AI clip detection failed: {e}")
            raise
    else:
        clips = clip_generator.generate(video_path, transcript_data)
        save_json(os.path.join(job_dir, 'clips_raw.json'), clips)
        logger.info(f"Generated {len(clips)} raw clips")

        if config.CLIP_SCORING_ENABLED:
            clips = clip_scorer.score_and_filter(clips)
            logger.info(f"After scoring: {len(clips)} clips selected")

    save_json(os.path.join(job_dir, 'clips.json'), clips)
    return clips


def generate_captions_file(job_id: str, clips: List[Dict], source_info: Dict = None, output_dir: str = None):
    """
    Generate captions.md file with platform-specific titles, captions, and hashtags.

    Args:
        job_id: Job identifier
        clips: List of clip dictionaries with platform metadata (should be pre-sorted by score)
        source_info: Optional source video information (title, URL, language)
        output_dir: Output directory (defaults to job's output folder)
    """
    if output_dir is None:
        output_dir = get_output_dir_for_job(job_id)
    os.makedirs(output_dir, exist_ok=True)

    output_path = os.path.join(output_dir, "captions.md")

    # Build markdown content
    lines = []
    lines.append("# Video Captions & Hashtags")
    lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")

    if source_info:
        if source_info.get('title'):
            lines.append(f"Source: {source_info['title']}")
        if source_info.get('url'):
            lines.append(f"URL: {source_info['url']}")
        if source_info.get('language'):
            lines.append(f"Language: {source_info['language']}")

    lines.append("")
    lines.append("---")
    lines.append("")

    # Clips should already be sorted by score, use final_clip_id for display
    for clip in clips:
        final_id = clip.get('final_clip_id', clip.get('clip_id', 0))
        score = int(clip.get('quality_score', 0) * 100)
        duration = int(clip.get('duration', 0))
        lines.append(f"## Clip {final_id:02d} (score: {score}, {duration}s)")
        lines.append("")

        # YouTube Shorts
        youtube = clip.get('youtube', {})
        if youtube:
            lines.append("### YouTube Shorts")
            lines.append(f"**Title:** {youtube.get('title', 'N/A')}")
            lines.append("**Caption:**")
            lines.append(youtube.get('caption', 'N/A'))
            lines.append("")
            hashtags = youtube.get('hashtags', [])
            if hashtags:
                lines.append(f"**Hashtags:** {' '.join(f'`{tag}`' for tag in hashtags)}")
            lines.append("")
            lines.append("---")
            lines.append("")

        # TikTok
        tiktok = clip.get('tiktok', {})
        if tiktok:
            lines.append("### TikTok")
            lines.append(f"**Title:** {tiktok.get('title', 'N/A')}")
            lines.append("**Caption:**")
            lines.append(tiktok.get('caption', 'N/A'))
            lines.append("")
            hashtags = tiktok.get('hashtags', [])
            if hashtags:
                lines.append(f"**Hashtags:** {' '.join(f'`{tag}`' for tag in hashtags)}")
            lines.append("")
            lines.append("---")
            lines.append("")

        # Instagram Reels
        instagram = clip.get('instagram', {})
        if instagram:
            lines.append("### Instagram Reels")
            lines.append(f"**Title:** {instagram.get('title', 'N/A')}")
            lines.append("**Caption:**")
            lines.append(instagram.get('caption', 'N/A'))
            lines.append("")
            hashtags = instagram.get('hashtags', [])
            if hashtags:
                lines.append(f"**Hashtags:** {' '.join(f'`{tag}`' for tag in hashtags)}")
            lines.append("")
            lines.append("---")
            lines.append("")

    # Write to file
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))

    logger.info(f"Generated captions file: {output_path}")
    return output_path


def process_clip_cutting(job_dir: str, video_path: str, clips: list, transcript_data: Dict, language: str = None):
    """
    Cut clips from source video and generate captions.

    Args:
        job_dir: Job directory path
        video_path: Path to source video
        clips: List of clip dictionaries
        transcript_data: Transcript data for captions
        language: Language code for caption word-breaking
    """
    language = language or config.WHISPER_LANGUAGE
    for clip in clips:
        clip_path = os.path.join(job_dir, f"clip_{clip['clip_id']:03d}_16x9.mp4")
        clip_generator.cut_video(video_path, clip['start'], clip['end'], clip_path)
        clip['file_16x9'] = clip_path

        if config.CAPTION_ENABLED:
            clip_transcript = {
                "segments": [
                    seg for seg in transcript_data.get('segments', [])
                    if seg['start'] < clip['end'] and seg['end'] > clip['start']
                ]
            }

            caption_path = os.path.join(job_dir, f"clip_{clip['clip_id']:03d}_caption.ass")
            target_width, target_height = config.VIDEO_FORMATS[config.TARGET_FORMATS[0]]

            caption_generator.generate_captions(
                clip_transcript,
                caption_path,
                video_width=target_width,
                video_height=target_height,
                style=config.CAPTION_STYLE,
                clip_start=clip['start'],
                clip_end=clip['end'],
                reframe_mode=config.REFRAME_MODE,
                language=language
            )
            clip['caption_file'] = caption_path
            logger.info(f"Caption generated for clip {clip['clip_id']}")
        else:
            clip['caption_file'] = None


def process_clip_with_dynamic_crop(
    job_id: str,
    clip: Dict,
    video_path: str,
    transcript_data: Dict,
    job_dir: str,
    video_width: int,
    speaker_data: Dict = None,
    source_channel: str = "",
    language: str = None
) -> Dict:
    """
    Process a single clip with scene-based dynamic crop.

    This is the new flow that uses PySceneDetect for intelligent cropping:
    1. Extract raw clip (16:9)
    2. Detect scene cuts
    3. Analyze faces per scene
    4. Generate scene-based crop timeline
    5. Generate caption for 9:16
    6. Reframe with speaker tracking + burn caption
    7. Generate hook cover with crop_x

    Args:
        job_id: Job identifier
        clip: Clip metadata dict
        video_path: Path to source video
        transcript_data: Full transcript data
        job_dir: Job directory
        video_width: Source video width
        speaker_data: Speaker diarization data for speaker selection in wide shots
        source_channel: Source channel name for overlay

    Returns:
        Updated clip dict with paths
    """
    clip_id = clip.get('clip_id', 1)
    clips_dir = os.path.join(job_dir, "clips")
    covers_dir = os.path.join(job_dir, "covers")
    os.makedirs(clips_dir, exist_ok=True)
    os.makedirs(covers_dir, exist_ok=True)

    logger.info(f"Processing clip {clip_id} with dynamic crop")

    # Step 1: Extract raw clip (16:9)
    extract_result = clip_extractor.extract_clip(
        job_id=job_id,
        clip_id=clip_id,
        source_video=video_path,
        start_time=clip['start'],
        end_time=clip['end']
    )

    if not extract_result['success']:
        logger.error(f"Clip {clip_id}: Extraction failed - {extract_result.get('error')}")
        return clip

    raw_clip_path = extract_result['output_path']
    clip_duration = extract_result['duration']
    clip['file_16x9'] = raw_clip_path

    # Step 2: Detect scene cuts
    scenes = face_detector.detect_scene_cuts(raw_clip_path, threshold=3.0)
    logger.info(f"Clip {clip_id}: Detected {len(scenes)} scenes")

    # Step 3: Analyze faces per scene
    enhanced_scenes = face_detector.detect_faces_per_scene(
        raw_clip_path,
        scenes,
        samples_per_scene=3
    )

    wide_count = sum(1 for s in enhanced_scenes if s.get("is_wide_shot", False))
    logger.info(f"Clip {clip_id}: {wide_count} wide-shots, {len(enhanced_scenes) - wide_count} close-ups")

    # Cache enhanced_scenes for reprocess (skip YOLO next time)
    scenes_cache_path = os.path.join(clips_dir, f"clip_{clip_id:02d}_scenes.json")
    save_json(scenes_cache_path, enhanced_scenes)

    # Step 4: Generate scene-based crop timeline
    cap = cv2.VideoCapture(raw_clip_path)
    if not cap.isOpened():
        logger.error(f"Clip {clip_id}: Failed to open video for crop timeline")
        cap.release()
        return clip
    try:
        clip_video_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        if clip_video_width <= 0:
            logger.error(f"Clip {clip_id}: Invalid video width {clip_video_width}")
            return clip
    finally:
        cap.release()

    matcher = SpeakerFaceMatcher(video_width=clip_video_width)

    # Get speaker segments - use lip sync if diarization was skipped
    speaker_segments = []
    if speaker_data:
        if speaker_data.get('skipped') and speaker_data.get('use_lip_sync'):
            # Use lip sync fallback
            logger.info(f"Clip {clip_id}: Using lip sync for speaker detection...")
            try:
                from full.active_speaker import ActiveSpeakerDetector
                active_detector = ActiveSpeakerDetector()

                # Get speech regions from transcript for this clip
                clip_segments = [
                    seg for seg in transcript_data.get('segments', [])
                    if seg.get('start', 0) >= clip['start'] and seg.get('end', 0) <= clip['end']
                ]

                if clip_segments:
                    # Run lip sync detection
                    cap_temp = cv2.VideoCapture(raw_clip_path)
                    clip_fps = cap_temp.get(cv2.CAP_PROP_FPS)
                    cap_temp.release()

                    active_results = active_detector.get_active_face_per_segment(
                        video_path=raw_clip_path,
                        speech_regions=[{
                            'start': seg['start'] - clip['start'],
                            'end': seg['end'] - clip['start'],
                            'text': seg.get('text', '')
                        } for seg in clip_segments],
                        face_data={'positions': [
                            {'timestamp': s.get('start', 0), 'faces': [
                                {'x': s.get('left_face_x', 0) or 0, 'y': 0, 'w': 200, 'h': 200},
                                {'x': s.get('right_face_x', 0) or 0, 'y': 0, 'w': 200, 'h': 200}
                            ] if s.get('left_face_x') or s.get('right_face_x') else []}
                            for s in enhanced_scenes
                        ]},
                        video_fps=clip_fps
                    )

                    # Convert to speaker segments
                    for result in active_results:
                        if result.get('active_face_index') is not None:
                            faces = result.get('faces', [])
                            if result['active_face_index'] < len(faces):
                                face = faces[result['active_face_index']]
                                face_x = face.get('x', 0) + face.get('w', 0) / 2
                                speaker = "SPEAKER_LEFT" if face_x < clip_video_width / 2 else "SPEAKER_RIGHT"
                                speaker_segments.append({
                                    'start': result['start'] + clip['start'],
                                    'end': result['end'] + clip['start'],
                                    'speaker': speaker
                                })

                    logger.info(f"Clip {clip_id}: Lip sync generated {len(speaker_segments)} speaker segments")
            except Exception as e:
                logger.warning(f"Clip {clip_id}: Lip sync fallback failed: {e}")
        else:
            speaker_segments = speaker_data.get('segments', [])

    crop_timeline = matcher.generate_scene_based_crop_timeline(
        scenes=enhanced_scenes,
        video_width=clip_video_width,
        speaker_segments=speaker_segments,
        clip_start_time=clip['start'],
        video_path=raw_clip_path
    )
    logger.info(f"Clip {clip_id}: Generated {len(crop_timeline)} crop keyframes")

    # Store crop_x from first keyframe for hook cover
    first_crop_x = crop_timeline[0]['x'] if crop_timeline else clip_video_width // 2
    clip['crop_x'] = first_crop_x
    clip['crop_timeline'] = crop_timeline

    # Step 5: Generate caption for 9:16
    target_width, target_height = config.VIDEO_FORMATS["9:16"]
    caption_path = os.path.join(clips_dir, f"clip_{clip_id:02d}_caption.ass")

    caption_generator.generate_captions(
        transcript=transcript_data,
        output_path=caption_path,
        video_width=target_width,
        video_height=target_height,
        style=config.CAPTION_STYLE,
        clip_start=clip['start'],
        clip_end=clip['end'],
        reframe_mode="crop",
        language=language
    )
    clip['caption_file'] = caption_path

    # Step 6: Reframe with speaker tracking + burn caption
    reframed_path = os.path.join(clips_dir, f"clip_{clip_id:02d}_9x16_crop.mp4")

    reframer.reframe_with_speaker_tracking(
        input_path=raw_clip_path,
        output_path=reframed_path,
        crop_timeline=crop_timeline,
        target_ratio="9:16",
        clip_start=0.0,
        clip_duration=clip_duration,
        caption_file=caption_path,
        source_channel=source_channel
    )

    clip['files'] = {'9:16': reframed_path}
    logger.info(f"Clip {clip_id}: Reframed to 9:16 with captions")

    # Step 7: Generate hook cover with crop_x (optimized: use reframed clip)
    cover_path = hook_cover_generator.generate_cover(
        video_path=video_path,
        clip_metadata=clip,
        output_dir=covers_dir,
        job_id=job_id,
        crop_x=first_crop_x,
        video_width=video_width,
        reframed_clip_path=reframed_path,
        source_channel=source_channel,
        language=language
    )
    clip['cover_path'] = cover_path
    logger.info(f"Clip {clip_id}: Generated hook cover with crop_x={first_crop_x}")

    return clip


def process_clip_with_scale_to_fit(
    job_id: str,
    clip: Dict,
    video_path: str,
    transcript_data: Dict,
    job_dir: str,
    source_channel: str = "",
    language: str = None
) -> Dict:
    """
    Process a single clip with scale-to-fit mode (blurred background).

    Args:
        job_id: Job identifier
        clip: Clip metadata dict
        video_path: Path to source video
        transcript_data: Full transcript data
        job_dir: Job directory
        source_channel: Source channel name for overlay
        language: Language code for caption word-breaking

    Returns:
        Updated clip dict with paths
    """
    clip_id = clip.get('clip_id', 1)
    clips_dir = os.path.join(job_dir, "clips")
    covers_dir = os.path.join(job_dir, "covers")
    os.makedirs(clips_dir, exist_ok=True)
    os.makedirs(covers_dir, exist_ok=True)

    logger.info(f"Processing clip {clip_id} with scale-to-fit")

    # Extract raw clip
    extract_result = clip_extractor.extract_clip(
        job_id=job_id,
        clip_id=clip_id,
        source_video=video_path,
        start_time=clip['start'],
        end_time=clip['end']
    )

    if not extract_result['success']:
        logger.error(f"Clip {clip_id}: Extraction failed")
        return clip

    raw_clip_path = extract_result['output_path']
    clip['file_16x9'] = raw_clip_path

    # Generate caption
    target_width, target_height = config.VIDEO_FORMATS["9:16"]
    caption_path = os.path.join(clips_dir, f"clip_{clip_id:02d}_caption.ass")

    caption_generator.generate_captions(
        transcript=transcript_data,
        output_path=caption_path,
        video_width=target_width,
        video_height=target_height,
        style=config.CAPTION_STYLE,
        clip_start=clip['start'],
        clip_end=clip['end'],
        reframe_mode="scale_to_fit",
        language=language
    )
    clip['caption_file'] = caption_path

    # Reframe with scale-to-fit
    reframed_path = os.path.join(clips_dir, f"clip_{clip_id:02d}_9x16_scale.mp4")
    reframer.reframe_scale_to_fit(
        input_path=raw_clip_path,
        output_path=reframed_path,
        target_ratio="9:16",
        caption_file=caption_path,
        source_channel=source_channel
    )

    clip['files'] = {'9:16': reframed_path}

    # Generate hook cover (optimized: use reframed clip)
    cover_path = hook_cover_generator.generate_cover(
        video_path=video_path,
        clip_metadata=clip,
        output_dir=covers_dir,
        job_id=job_id,
        reframed_clip_path=reframed_path,
        source_channel=source_channel,
        language=language
    )
    clip['cover_path'] = cover_path

    return clip


def process_all_clips(
    job_id: str,
    clips: List[Dict],
    video_path: str,
    transcript_data: Dict,
    job_dir: str,
    video_width: int,
    speaker_data: Dict = None,
    source_channel: str = "",
    language: str = None
) -> List[Dict]:
    """
    Process all clips with appropriate reframe mode.

    Args:
        job_id: Job identifier
        clips: List of clip metadata
        video_path: Source video path
        transcript_data: Full transcript
        job_dir: Job directory
        video_width: Source video width
        speaker_data: Speaker diarization data for speaker selection in wide shots
        source_channel: Source channel name for overlay
        language: Language code for caption word-breaking

    Returns:
        List of processed clips with updated paths
    """
    processed_clips = []

    for i, clip in enumerate(clips):
        logger.info(f"Processing clip {i+1}/{len(clips)}")

        if config.REFRAME_MODE == "crop":
            processed_clip = process_clip_with_dynamic_crop(
                job_id=job_id,
                clip=clip,
                video_path=video_path,
                transcript_data=transcript_data,
                job_dir=job_dir,
                video_width=video_width,
                speaker_data=speaker_data,
                source_channel=source_channel,
                language=language
            )
        else:
            processed_clip = process_clip_with_scale_to_fit(
                job_id=job_id,
                clip=clip,
                video_path=video_path,
                transcript_data=transcript_data,
                job_dir=job_dir,
                source_channel=source_channel,
                language=language
            )

        processed_clips.append(processed_clip)

    return processed_clips


def download_and_process(job_id: str, url: str):
    """
    Download video from URL and process it

    Args:
        job_id: Job ID
        url: Video URL
    """
    try:
        # Update message while staying in QUEUED state
        job_manager.update_job_metadata(job_id, {
            'message': 'Downloading video...',
            'progress': 5
        })

        if job_id in jobs:
            jobs[job_id].update({
                'message': 'Downloading video...',
                'progress': 5
            })

        # Download video directly to temp/{job_id}/source.mp4
        job_dir = os.path.join(config.TEMP_DIR, job_id)
        video_path = downloader.download(url, output_dir=job_dir, filename='source')

        # Update job with video path
        if job_id in jobs:
            jobs[job_id]['video_path'] = video_path

        # Start processing (will transition to TRANSCRIBING)
        process_video(job_id, video_path)

    except Exception as e:
        logger.error(f"Download and process error: {str(e)}")

        # Transition to FAILED state
        job_manager.transition_job_state(job_id, 'FAILED', error=str(e))

        if job_id in jobs:
            jobs[job_id].update({
                'state': 'FAILED',
                'message': f'Error: {str(e)}',
                'error': str(e)
            })


def batch_download_and_process(job_id: str, url: str, gpu_lock_callback=None):
    """
    Download and process video for batch mode with GPU lock awareness.

    Args:
        job_id: Job ID
        url: Video URL
        gpu_lock_callback: Callback to release GPU lock after TRANSCRIBING
    """
    try:
        # Update state to DOWNLOADING
        job_manager.update_job_metadata(job_id, {
            'state': 'DOWNLOADING',
            'message': 'Mengunduh video...',
            'stage_progress': 0
        })

        if job_id in jobs:
            jobs[job_id].update({
                'state': 'DOWNLOADING',
                'message': 'Mengunduh video...',
                'progress': 5
            })

        # Download video directly to temp/{job_id}/source.mp4
        job_dir = os.path.join(config.TEMP_DIR, job_id)
        video_path = downloader.download(url, output_dir=job_dir, filename='source')

        # Update job with video path
        if job_id in jobs:
            jobs[job_id]['video_path'] = video_path

        job_manager.update_job_metadata(job_id, {
            'stage_progress': 100
        })

        # Process video with GPU lock callback
        process_video_batch(job_id, video_path, gpu_lock_callback)

    except Exception as e:
        logger.error(f"Batch download and process error: {str(e)}")

        try:
            job_manager.transition_job_state(job_id, 'FAILED', error=str(e))
        except ValueError:
            job_manager.update_job_metadata(job_id, {
                'state': 'FAILED',
                'error': str(e)
            })

        if job_id in jobs:
            jobs[job_id].update({
                'state': 'FAILED',
                'message': f'Error: {str(e)}',
                'error': str(e)
            })


def process_video_batch(job_id: str, video_path: str, gpu_lock_callback=None):
    """
    Process video for batch mode with GPU lock release after TRANSCRIBING.
    Implements stage isolation with try-catch per stage.

    Args:
        job_id: Job ID
        video_path: Path to video file
        gpu_lock_callback: Callback to release GPU lock after TRANSCRIBING
    """
    from core.batch_manager import batch_manager

    logger.info(f"Starting batch processing for job: {job_id}")
    job_dir = os.path.join(config.TEMP_DIR, job_id)
    os.makedirs(job_dir, exist_ok=True)

    # Get per-job settings from metadata (including source_channel from download)
    job_metadata = job_manager.get_job_metadata(job_id)
    source_channel = job_metadata.get('source_channel', jobs.get(job_id, {}).get('source_channel', ''))
    whisper_language = job_metadata.get('whisper_language')

    from datetime import datetime
    started_at = datetime.now(timezone.utc)
    processing_start_timestamp = started_at.timestamp()
    job_manager.update_job_metadata(job_id, {
        'started_at': started_at.isoformat(),
        'processing_started_at': started_at.isoformat()
    })

    transcript_data = None
    face_data = None
    speaker_data = None
    clips = []

    # ============================================================
    # Phase 1: TRANSCRIBING (GPU intensive - under lock)
    # ============================================================
    try:
        job_manager.transition_job_state(job_id, 'TRANSCRIBING')
        update_progress(job_id, 'TRANSCRIBING', 0, started_at)

        transcript_data, face_data, speaker_data = run_parallel_analysis(
            job_id=job_id,
            video_path=video_path,
            job_dir=job_dir,
            transcribe_service=transcribe_service,
            face_detector=face_detector,
            update_status_fn=lambda jid, status, prog, msg: update_progress(jid, 'TRANSCRIBING', prog, started_at, msg),
            whisper_language=whisper_language
        )

        save_json(os.path.join(job_dir, 'transcript.json'), transcript_data)
        if speaker_data:
            save_json(os.path.join(job_dir, 'speaker_data.json'), speaker_data)

        update_progress(job_id, 'TRANSCRIBING', 100, started_at)

    except Exception as e:
        logger.error(f"Job {job_id} TRANSCRIBING failed: {e}")
        job_manager.update_job_metadata(job_id, {'state': 'FAILED', 'error': f'Transcribing failed: {e}'})
        if gpu_lock_callback:
            gpu_lock_callback(job_id)
        raise

    # RELEASE GPU LOCK - next job can start TRANSCRIBING now
    if gpu_lock_callback:
        gpu_lock_callback(job_id)
        logger.info(f"Job {job_id}: GPU lock released, continuing with ANALYZING")

    # ============================================================
    # Phase 2: ANALYZING (with semaphore - max 2 concurrent)
    # ============================================================
    try:
        batch_manager.acquire_analyzing_slot()
        try:
            job_manager.transition_job_state(job_id, 'ANALYZING')
            update_progress(job_id, 'ANALYZING', 0, started_at)

            # get_video_properties returns (duration, width, fps)
            video_duration, _, _ = get_video_properties(video_path)

            clips = ai_clip_detector.detect_clips(
                transcript=transcript_data,
                video_duration_seconds=video_duration,
                speaker_data=speaker_data,
                language=whisper_language
            )

            save_json(os.path.join(job_dir, 'clips.json'), clips)
            update_progress(job_id, 'ANALYZING', 100, started_at)
        finally:
            batch_manager.release_analyzing_slot()

    except Exception as e:
        logger.error(f"Job {job_id} ANALYZING failed: {e}")
        job_manager.update_job_metadata(job_id, {'state': 'FAILED', 'error': f'Analyzing failed: {e}'})
        raise

    # ============================================================
    # Phase 3: CLIPPING (prepare video in job dir)
    # ============================================================
    try:
        job_manager.transition_job_state(job_id, 'CLIPPING')
        update_progress(job_id, 'CLIPPING', 0, started_at)

        ensure_video_in_job_dir(video_path, job_dir)
        update_progress(job_id, 'CLIPPING', 50, started_at, 'Preparing clips...')
        update_progress(job_id, 'CLIPPING', 100, started_at)

    except Exception as e:
        logger.error(f"Job {job_id} CLIPPING failed: {e}")
        job_manager.update_job_metadata(job_id, {'state': 'FAILED', 'error': f'Clipping failed: {e}'})
        raise

    # ============================================================
    # Phase 4: COMPOSING (with semaphore - max 2 concurrent)
    # ============================================================
    try:
        batch_manager.acquire_composing_slot()
        try:
            job_manager.transition_job_state(job_id, 'COMPOSING')
            update_progress(job_id, 'COMPOSING', 0, started_at)

            # Get video width for reframe mode
            _, video_width, _ = get_video_properties(video_path)

            # Process all clips with appropriate mode (crop or scale_to_fit)
            update_progress(job_id, 'COMPOSING', 10, started_at, f'Processing {len(clips)} clips...')

            clips = process_all_clips(
                job_id=job_id,
                clips=clips,
                video_path=video_path,
                transcript_data=transcript_data,
                job_dir=job_dir,
                video_width=video_width,
                speaker_data=speaker_data,
                source_channel=source_channel,
                language=whisper_language
            )

            update_progress(job_id, 'COMPOSING', 60, started_at, 'Composing final clips...')

            # Compose final clips (hook cover + main clip with captions)
            final_dir = os.path.join(job_dir, "final")
            os.makedirs(final_dir, exist_ok=True)

            for clip in clips:
                clip_id = clip.get('clip_id', 1)
                reframed_path = clip.get('files', {}).get('9:16')
                if not reframed_path:
                    reframed_path = os.path.join(job_dir, "clips", f"clip_{clip_id:02d}_9x16_crop.mp4")

                if reframed_path and os.path.exists(reframed_path):
                    hook_cover_path = clip.get('cover_path')
                    result = clip_composer.compose_clip(
                        job_id=job_id,
                        clip_id=clip_id,
                        main_clip_path=reframed_path,
                        hook_cover_path=hook_cover_path if os.path.exists(hook_cover_path) else None,
                        output_dir=final_dir
                    )

                    if result['success']:
                        clip['final_path'] = result['output_path']
                        logger.info(f"Composed final clip {clip_id}: {result['output_path']}")
                    else:
                        logger.warning(f"Composition failed for clip {clip_id}: {result.get('issues')}")

            update_progress(job_id, 'COMPOSING', 90, started_at, 'Finalizing clips...')

            # Build final metadata
            final_clips = build_final_clip_metadata(clips, speaker_data)

            # Sort clips by quality_score DESC and assign final_clip_id
            sorted_clips = sorted(final_clips, key=lambda x: x.get('quality_score', 0), reverse=True)
            for idx, clip in enumerate(sorted_clips, 1):
                clip['final_clip_id'] = idx

            save_json(os.path.join(job_dir, 'final_clips.json'), sorted_clips)

            # Get output directory
            output_dir = get_output_dir_for_job(job_id)
            os.makedirs(output_dir, exist_ok=True)

            # Move final videos to output folder with new naming
            for clip in sorted_clips:
                original_clip_id = clip.get('clip_id', 0)
                final_id = clip.get('final_clip_id', original_clip_id)
                score = int(clip.get('quality_score', 0) * 100)
                duration = int(clip.get('duration', 0))

                src = os.path.join(final_dir, f"final_{original_clip_id:02d}.mp4")
                dst = os.path.join(output_dir, f"clip_{final_id:02d}_score{score}_{duration}s.mp4")

                if os.path.exists(src):
                    shutil.move(src, dst)
                    clip['final_path'] = dst
                    logger.info(f"Moved clip {original_clip_id} -> clip_{final_id:02d} (score {score})")

            # Generate captions and summary in output folder
            generate_captions_file(job_id, sorted_clips, output_dir=output_dir)
            generate_summary_json(output_dir, job_id, sorted_clips, load_json(os.path.join(job_dir, 'metadata.json')))

            # Copy metadata.json and thumbnail to output folder for history scanner
            metadata_src = os.path.join(job_dir, 'metadata.json')
            if os.path.exists(metadata_src):
                shutil.copy2(metadata_src, os.path.join(output_dir, 'metadata.json'))
            for thumb_name in ['thumbnail.jpg', 'thumbnail.png']:
                thumb_src = os.path.join(job_dir, thumb_name)
                if os.path.exists(thumb_src):
                    shutil.copy2(thumb_src, os.path.join(output_dir, thumb_name))
                    break

            # Save output folder to metadata
            update_job_metadata(job_id, {'output_folder': output_dir})

            update_progress(job_id, 'COMPOSING', 100, started_at)
        finally:
            batch_manager.release_composing_slot()

    except Exception as e:
        logger.error(f"Job {job_id} COMPOSING failed: {e}")
        job_manager.update_job_metadata(job_id, {'state': 'FAILED', 'error': f'Composing failed: {e}'})
        raise

    # ============================================================
    # Complete
    # ============================================================
    # Calculate processing duration
    processing_end = datetime.now(timezone.utc)
    processing_duration_seconds = int(processing_end.timestamp() - processing_start_timestamp)

    job_manager.transition_job_state(job_id, 'COMPLETED')
    update_job_metadata(job_id, {
        'processing_completed_at': processing_end.isoformat(),
        'processing_duration_seconds': processing_duration_seconds
    })
    update_progress(job_id, 'COMPLETED', 100, started_at)
    logger.info(f"Batch job {job_id} completed with {len(final_clips)} clips (duration: {processing_duration_seconds}s)")

    # Re-copy metadata.json to output folder with COMPLETED state
    if output_dir and os.path.exists(output_dir):
        metadata_src = os.path.join(job_dir, 'metadata.json')
        if os.path.exists(metadata_src):
            shutil.copy2(metadata_src, os.path.join(output_dir, 'metadata.json'))

    if job_id in jobs:
        jobs[job_id].update({
            'state': 'COMPLETED',
            'message': 'Selesai! Clips siap untuk di-review.',
            'clips': final_clips
        })

    logger.info(f"Batch job {job_id} completed with {len(final_clips)} clips")


def process_video(job_id: str, video_path: str):
    """
    Main video processing pipeline.
    Implements the 5-phase architecture with state machine tracking.

    Args:
        job_id: Job ID
        video_path: Path to video file
    """
    try:
        logger.info(f"Starting processing for job: {job_id}")
        job_dir = os.path.join(config.TEMP_DIR, job_id)
        os.makedirs(job_dir, exist_ok=True)

        # Store start time for ETA calculation and processing duration
        from datetime import datetime
        import time
        started_at = datetime.now(timezone.utc)
        processing_start_timestamp = time.time()
        job_manager.update_job_metadata(job_id, {
            'started_at': started_at.isoformat(),
            'processing_started_at': started_at.isoformat()
        })

        # Get per-job settings from metadata (source of truth)
        job_metadata = job_manager.get_job_metadata(job_id)
        source_channel = job_metadata.get('source_channel', '')
        whisper_language = job_metadata.get('whisper_language')

        # Phase 1: TRANSCRIBING (Parallel Data Gathering)
        job_manager.transition_job_state(job_id, 'TRANSCRIBING')
        update_progress(job_id, 'TRANSCRIBING', 0, started_at)

        transcript_data, face_data, speaker_data = run_parallel_analysis(
            job_id, video_path, job_dir,
            transcribe_service, face_detector,
            lambda jid, status, prog, msg: update_progress(jid, 'TRANSCRIBING', prog, started_at, msg),
            whisper_language=whisper_language
        )

        update_progress(job_id, 'TRANSCRIBING', 100, started_at)

        # Get video properties
        video_duration, video_width, video_fps = get_video_properties(video_path)

        # Phase 2: ANALYZING (Clip Detection)
        job_manager.transition_job_state(job_id, 'ANALYZING')
        update_progress(job_id, 'ANALYZING', 0, started_at)

        clips = detect_clips(job_id, job_dir, video_path, transcript_data, speaker_data, video_duration, language=whisper_language)
        update_progress(job_id, 'ANALYZING', 100, started_at)

        # Phase 3: CLIPPING (now handled in process_all_clips)
        job_manager.transition_job_state(job_id, 'CLIPPING')
        update_progress(job_id, 'CLIPPING', 0, started_at)

        ensure_video_in_job_dir(video_path, job_dir)
        update_progress(job_id, 'CLIPPING', 50, started_at, 'Preparing clips...')
        update_progress(job_id, 'CLIPPING', 100, started_at)

        # Phase 4: COMPOSING (Scene Detection + Reframe + Cover + Composition)
        # This uses the new scene-based dynamic crop flow
        job_manager.transition_job_state(job_id, 'COMPOSING')
        update_progress(job_id, 'COMPOSING', 0, started_at)

        # Process all clips with appropriate mode (crop or scale_to_fit)
        # This handles: extraction, scene detection, crop timeline, caption, reframe, cover
        update_progress(job_id, 'COMPOSING', 10, started_at, f'Processing {len(clips)} clips with {config.REFRAME_MODE} mode...')

        clips = process_all_clips(
            job_id=job_id,
            clips=clips,
            video_path=video_path,
            transcript_data=transcript_data,
            job_dir=job_dir,
            video_width=video_width,
            speaker_data=speaker_data,
            source_channel=source_channel,
            language=whisper_language
        )

        update_progress(job_id, 'COMPOSING', 60, started_at, 'Composing final clips...')

        # Compose final clips (hook cover + main clip with captions)
        final_dir = os.path.join(job_dir, "final")
        os.makedirs(final_dir, exist_ok=True)

        for clip in clips:
            clip_id = clip.get('clip_id', 1)
            # Get the reframed clip path (9:16 format)
            reframed_path = clip.get('files', {}).get('9:16')
            if not reframed_path:
                # Try to find the clip file
                reframed_path = os.path.join(job_dir, "clips", f"clip_{clip_id:02d}_9x16_crop.mp4")

            if reframed_path and os.path.exists(reframed_path):
                # Get hook cover path (already generated in process_all_clips)
                hook_cover_path = clip.get('cover_path')

                # Compose final clip (caption already burned during reframe)
                result = clip_composer.compose_clip(
                    job_id=job_id,
                    clip_id=clip_id,
                    main_clip_path=reframed_path,
                    hook_cover_path=hook_cover_path if os.path.exists(hook_cover_path) else None,
                    output_dir=final_dir
                )

                if result['success']:
                    clip['final_path'] = result['output_path']
                    logger.info(f"Composed final clip {clip_id}: {result['output_path']}")
                else:
                    logger.warning(f"Composition failed for clip {clip_id}: {result['issues']}")

        update_progress(job_id, 'COMPOSING', 90, started_at, 'Finalizing clips...')

        # Phase 5: Metadata Assembly
        final_clips = build_final_clip_metadata(clips, speaker_data)

        # Sort clips by quality_score DESC and assign final_clip_id
        sorted_clips = sorted(final_clips, key=lambda x: x.get('quality_score', 0), reverse=True)
        for idx, clip in enumerate(sorted_clips, 1):
            clip['final_clip_id'] = idx

        save_json(os.path.join(job_dir, 'final_clips.json'), sorted_clips)

        # Get output directory
        output_dir = get_output_dir_for_job(job_id)
        os.makedirs(output_dir, exist_ok=True)

        # Move final videos to output folder with new naming
        for clip in sorted_clips:
            original_clip_id = clip.get('clip_id', 0)
            final_id = clip.get('final_clip_id', original_clip_id)
            score = int(clip.get('quality_score', 0) * 100)
            duration = int(clip.get('duration', 0))

            src = os.path.join(final_dir, f"final_{original_clip_id:02d}.mp4")
            dst = os.path.join(output_dir, f"clip_{final_id:02d}_score{score}_{duration}s.mp4")

            if os.path.exists(src):
                shutil.move(src, dst)
                clip['final_path'] = dst
                logger.info(f"Moved clip {original_clip_id} -> clip_{final_id:02d} (score {score})")

        # Generate captions and summary in output folder
        generate_captions_file(job_id, sorted_clips, output_dir=output_dir)
        generate_summary_json(output_dir, job_id, sorted_clips, load_json(os.path.join(job_dir, 'metadata.json')))

        # Copy metadata.json and thumbnail to output folder for history scanner
        metadata_src = os.path.join(job_dir, 'metadata.json')
        if os.path.exists(metadata_src):
            shutil.copy2(metadata_src, os.path.join(output_dir, 'metadata.json'))
        for thumb_name in ['thumbnail.jpg', 'thumbnail.png']:
            thumb_src = os.path.join(job_dir, thumb_name)
            if os.path.exists(thumb_src):
                shutil.copy2(thumb_src, os.path.join(output_dir, thumb_name))
                break

        # Save output folder to metadata
        update_job_metadata(job_id, {'output_folder': output_dir})
        update_progress(job_id, 'COMPOSING', 100, started_at, 'Finalizing clips...')

        # Calculate processing duration before COMPLETED transition
        processing_end = datetime.now(timezone.utc)
        processing_duration_seconds = int(processing_end.timestamp() - processing_start_timestamp)

        # Transition to COMPLETED
        job_manager.transition_job_state(job_id, 'COMPLETED')
        update_job_metadata(job_id, {
            'processing_completed_at': processing_end.isoformat(),
            'processing_duration_seconds': processing_duration_seconds
        })
        update_progress(job_id, 'COMPLETED', 100, started_at, f'Selesai! Generated {len(final_clips)} clips')
        logger.info(f"Processing complete for job: {job_id} (duration: {processing_duration_seconds}s)")

        # Re-copy metadata.json to output folder with COMPLETED state
        metadata_src = os.path.join(job_dir, 'metadata.json')
        if os.path.exists(metadata_src) and os.path.exists(output_dir):
            shutil.copy2(metadata_src, os.path.join(output_dir, 'metadata.json'))

    except Exception as e:
        logger.error(f"Processing error for job {job_id}: {str(e)}")
        import traceback
        traceback.print_exc()
        
        # Transition to FAILED state with error
        job_manager.transition_job_state(job_id, 'FAILED', error=str(e))
        update_progress(job_id, 'FAILED', 0, datetime.now(timezone.utc), f'Error: {str(e)}')


def update_progress(job_id: str, state: str, phase_progress: int, started_at, message: str = None):
    """
    Update job progress with state machine and ETA calculation.
    
    Args:
        job_id: Job ID
        state: Current job state
        phase_progress: Progress within current phase (0-100)
        started_at: Job start datetime
        message: Optional custom message (uses STATUS_MESSAGES if not provided)
    """
    # Calculate overall progress
    overall_progress = job_manager.calculate_overall_progress(state, phase_progress)
    
    # Calculate ETA
    eta = job_manager.calculate_eta(started_at, overall_progress)
    
    # Get status message
    if message is None:
        message = config.STATUS_MESSAGES.get(state, '')
    
    # Update metadata.json
    updates = {
        'state': state,
        'phase_progress': phase_progress,
        'overall_progress': overall_progress,
        'message': message,
        'updated_at': datetime.now().isoformat()
    }
    
    if eta is not None:
        updates['eta'] = eta
    
    job_manager.update_job_metadata(job_id, updates)
    
    # Update in-memory jobs dict
    if job_id in jobs:
        jobs[job_id].update({
            'state': state,
            'phase_progress': phase_progress,
            'overall_progress': overall_progress,
            'progress': overall_progress,  # For backward compatibility
            'message': message,
            'eta': eta
        })
    
    logger.info(f"Job {job_id}: {state} - {message} (Overall: {overall_progress}%, Phase: {phase_progress}%, ETA: {eta}s)")


def process_reframe_job(
    reframe_job_id: str,
    job_id: str,
    selected_clips: list,
    resolutions: list,
    reframe_mode: str,
    caption_enabled: bool
):
    """
    Background job to process reframing for selected clips

    Args:
        reframe_job_id: Unique ID for this reframe job
        job_id: Original job ID
        selected_clips: List of clip IDs to process
        resolutions: List of resolution formats (e.g., ['9:16', '4:5'])
        reframe_mode: 'scale_to_fit' or 'speaker_center'
        caption_enabled: Whether to include captions
    """
    from core.caption_manager import CaptionManager
    from core.reframer import VideoReframer

    caption_manager = CaptionManager()
    video_reframer = VideoReframer()

    source_video = os.path.join(config.TEMP_DIR, job_id, "source.mp4")
    output_dir = os.path.join(config.TEMP_DIR, job_id, "final")
    os.makedirs(output_dir, exist_ok=True)

    total_tasks = len(selected_clips) * len(resolutions)
    completed = 0
    results = []

    logger.info(f"Starting reframe job: {reframe_job_id}")
    logger.info(f"Processing {len(selected_clips)} clips × {len(resolutions)} resolutions")

    # Load clip data
    clip_ai_path = os.path.join(config.TEMP_DIR, job_id, "clip_ai.json")
    if not os.path.exists(clip_ai_path):
        clip_ai_path = os.path.join(config.TEMP_DIR, job_id, "clips.json")

    if not os.path.exists(clip_ai_path):
        logger.error(f"Clips data not found for job {job_id}")
        jobs[reframe_job_id].update({
            'status': 'error',
            'progress': 0,
            'results': []
        })
        return

    all_clips = load_json(clip_ai_path)

    # Load language from job metadata (with auto-detect fallback)
    metadata_path = os.path.join(config.TEMP_DIR, job_id, "metadata.json")
    metadata = load_json(metadata_path) if os.path.exists(metadata_path) else {}
    language_setting = metadata.get('whisper_language', config.WHISPER_LANGUAGE)
    if language_setting == 'auto':
        transcript_path = os.path.join(config.TEMP_DIR, job_id, "transcript.json")
        transcript_data = load_json(transcript_path) if os.path.exists(transcript_path) else {}
        language = transcript_data.get('language', 'id')
    else:
        language = language_setting

    for clip_id in selected_clips:
        for resolution in resolutions:
            try:
                # Load edited caption if exists
                caption_data = None
                if caption_enabled:
                    try:
                        caption_data = caption_manager.load_caption(job_id, clip_id, prefer_edited=True)
                    except FileNotFoundError:
                        logger.warning(f"No caption found for clip {clip_id}, skipping captions")

                # Get clip info
                clip_info = next((c for c in all_clips if (c.get("clip_id") or c.get("id")) == clip_id), None)

                if not clip_info:
                    logger.error(f"Clip {clip_id} not found in clips data")
                    continue

                # Generate output filename
                mode_suffix = "speaker" if reframe_mode == "speaker_center" else "scale"
                caption_suffix = "cap" if caption_enabled and caption_data else "nocap"
                res_suffix = resolution.replace(":", "")
                output_filename = f"clip_{clip_id:02d}_{res_suffix}_{mode_suffix}_{caption_suffix}.mp4"
                output_path = os.path.join(output_dir, output_filename)

                # Reframe the clip
                logger.info(f"Reframing clip {clip_id} to {resolution} ({reframe_mode})")

                # Extract clip segment from source video
                clip_start = clip_info["start"]
                clip_end = clip_info["end"]
                duration = clip_end - clip_start

                # Create temporary clip file
                temp_clip_path = os.path.join(config.TEMP_DIR, job_id, "clips", f"clip_{clip_id:02d}.mp4")
                if not os.path.exists(temp_clip_path):
                    logger.warning(f"Clip video not found for {clip_id}, skipping")
                    continue

                # Call reframer
                try:
                    # Use existing reframer functionality
                    if caption_data and config.CAPTION_ENABLED:
                        # Create caption file from segments
                        caption_file = os.path.join(config.TEMP_DIR, job_id, f"clip_{clip_id:02d}_temp.ass")
                        from core.caption_generator import CaptionGenerator

                        cg = CaptionGenerator()
                        cg.generate_captions(
                            {"segments": caption_data.get("segments", [])},
                            caption_file,
                            video_width=1080,
                            video_height=1920 if resolution == "9:16" else 1080,
                            style=config.CAPTION_STYLE,
                            clip_start=clip_start,
                            clip_end=clip_end,
                            reframe_mode=config.REFRAME_MODE,
                            language=language
                        )
                    else:
                        caption_file = None

                    # Reframe based on mode
                    if resolution == "9:16":
                        target_width, target_height = 1080, 1920
                    elif resolution == "4:5":
                        target_width, target_height = 1080, 1350
                    else:  # 1:1
                        target_width, target_height = 1080, 1080

                    # Use reframer to process the clip
                    if reframe_mode == "speaker_center":
                        # Use speaker/face-aware centering
                        reframed_files = video_reframer.reframe_all_formats(
                            temp_clip_path,
                            output_dir,
                            clip_id,
                            {"positions": []},  # Face data would be loaded if available
                            caption_file
                        )
                        # Find the file with matching resolution
                        for res, filepath in reframed_files.items():
                            if resolution in res or (resolution == "9:16" and "9:16" in res):
                                output_path = filepath
                                break
                    else:
                        # Scale to fit mode
                        reframed_files = video_reframer.reframe_all_formats(
                            temp_clip_path,
                            output_dir,
                            clip_id,
                            caption_file=caption_file
                        )
                        # Find the file with matching resolution
                        for res, filepath in reframed_files.items():
                            if resolution in res or (resolution == "9:16" and "9:16" in res):
                                output_path = filepath
                                break

                except Exception as e:
                    logger.error(f"Reframing error for clip {clip_id}: {e}")
                    # Continue with next clip
                    pass

                completed += 1
                progress = int((completed / total_tasks) * 100)

                # Update job status
                jobs[reframe_job_id].update({
                    'progress': progress,
                    'completed_clips': completed
                })

                results.append({
                    'clip_id': clip_id,
                    'resolution': resolution,
                    'path': output_path
                })

                logger.info(f"Completed {completed}/{total_tasks}: {output_filename}")

            except Exception as e:
                logger.error(f"Failed to reframe clip {clip_id} ({resolution}): {e}")
                completed += 1  # Still increment to avoid infinite loop

    # Mark job as completed
    jobs[reframe_job_id].update({
        'status': 'completed',
        'progress': 100,
        'completed_clips': completed,
        'results': results
    })

    logger.info(f"Reframe job {reframe_job_id} completed. Generated {len(results)} videos.")


if __name__ == '__main__':
    logger.info("Starting Video Clipper application")
    logger.info(f"Server: http://{config.HOST}:{config.PORT}")

    # Log feature configurations
    logger.info("=== Feature Configuration ===")
    logger.info(f"AI Clip Detection: {'ENABLED' if config.AI_CLIP_DETECTION_ENABLED else 'DISABLED'}")
    logger.info(f"Speaker-Aware Centering: {'ENABLED' if config.SPEAKER_AWARE_CENTERING else 'DISABLED'}")

    if config.CAPTION_ENABLED:
        logger.info(f"Caption Generation: ENABLED (style={config.CAPTION_STYLE})")
        logger.info("  → Word timestamps will be extracted from Whisper (+15-20% transcription time)")
    else:
        logger.info("Caption Generation: DISABLED")
        logger.info("  → Word timestamps skipped for better performance")

    logger.info("=" * 30)

    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG)
