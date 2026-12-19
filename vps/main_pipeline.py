"""Nara VPS pipeline — torch-free Flask API (contract-identical with root main.py).

Routes mirror root main.py shapes so the vendored automation agent
(automation/nara-youtube-agent/src/nara_client.py + result_picker.py) can drive
this API unchanged:
- POST /api/download-video -> {'job_id', 'message'} (agent parses job_id)
- GET  /api/status/<job_id> -> {job_id, state, phase_progress, overall_progress,
  message, eta, created_at, updated_at, error[, recovery_suggestion]} (agent reads
  state COMPLETED/FAILED + error)
- GET  /api/jobs, /api/clips/<job_id>, batch/*, reframe/*, /api/jobs/<job_id>

VPS adaptations (vs root main.py):
- POST /api/download-video runs gate.pre_gate_url(url) FIRST; on fail -> 422
  {'error': reason, 'job_id': None} and no job/download is created (spec §6).
- Root's _require_same_origin browser guard IS ported (security commit 0aaf4e3)
  and applied to every POST route (root's exact scope — the routes that exist
  here: download-video, batch/*, reframe). The agent calls server-to-server from
  another container with no Origin header; it shares the server's network
  namespace (docker-compose network_mode: service:nara-vps), so its requests
  originate from 127.0.0.1 and pass the guard's local-source fall-through.
- Processing targets the torch-free job_flow (subtitle-first transcript, hybrid
  reframe) instead of root's GPU pipeline.
- /api/jobs/<job_id> follows root's get_reprocess_info pattern (main.py:1293) and
  reports has_transcript.
"""
import os
import sys
import threading
import uuid
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv
load_dotenv()

# fail-fast: config must load (and resolve to the vps/ copy) at import time
import config
from flask import Flask, Response, jsonify, request, send_file
from flask_cors import CORS

# Pre-gate patch point for tests: main_pipeline.pre_gate_url (gate imports only
# config at module level, so this is import-safe).
from gate import pre_gate_url
from core.utils import logger, load_json
from core.validators import validate_url
from core import job_manager
from core.job_manager import create_job, get_job_dir, update_job_metadata
from core.downloader import VideoDownloader
from core.batch_manager import batch_manager
from core.history_scanner import scan_output_folder

# job_flow imports only config/core/gate/transcript modules (no main_pipeline), so a
# top-level import is circular-free; its heavy deps (mediapipe/scenedetect/faster-whisper)
# stay lazy inside job_flow functions. It owns the in-memory jobs dict that
# update_progress writes (root main.py:64 pattern — single source of truth).
import job_flow

# Dashboard aggregation (plan 2026-10-03-vps-dashboard): read-only builders for
# /api/dashboard/*; imports only config/core — no circular import.
import dashboard_service
dashboard_service.load_persisted_settings()

# OAuth loopback-paste flow (plan Task 3): auth-URL builder + code exchange.
import oauth_flow

app = Flask(__name__)
CORS(app)

# App mode indicator (set by app_vps.py)
APP_MODE = os.environ.get('NARA_MODE', 'vps')

# Shared in-memory job tracker (root main.py:64)
jobs = job_flow.jobs

# generate_job_id is implemented in job_flow (with its sanitize helpers) and
# re-exported here: the vendored core/job_manager.create_job lazily imports it
# from main_pipeline (vendored edit #2), mirroring root where main.py owns it.
generate_job_id = job_flow.generate_job_id

# Download service for route-level info/thumbnail calls (root main.py:198)
downloader = VideoDownloader()


# ============================================================
# SECURITY — same-origin guard (ported verbatim from root main.py:67-116,
# security commit 0aaf4e3). Every browser-facing POST route calls
# _require_same_origin() first (root's exact scope). The vendored agent issues
# requests with no Origin/Referer header; sharing the server's network
# namespace (docker-compose network_mode: service:nara-vps) it originates from
# 127.0.0.1 and passes the local-source fall-through below.
# ============================================================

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


def _require_same_origin():
    if not _is_same_origin_request():
        return _forbidden_origin_response()
    return None


@app.context_processor
def inject_app_mode():
    return {'app_mode': APP_MODE}


@app.route('/api/health')
def health():
    return jsonify({'app_mode': 'vps', 'torch_free': True, 'version': '1.0.0'})


# ============================================================
# JOBS
# ============================================================

@app.route('/api/jobs', methods=['GET'])
def list_jobs():
    """List all available jobs with rich metadata (root main.py:329)."""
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


@app.route('/api/jobs/<job_id>', methods=['GET'])
def get_job_info(job_id: str):
    """Job info for reprocessing / agent inspection (root main.py:1293 pattern).

    Reports has_transcript (root main.py:1305) plus what else is on disk.
    """
    job_dir = os.path.join(config.TEMP_DIR, job_id)

    if not os.path.exists(job_dir):
        return jsonify({'error': 'Job not found'}), 404

    metadata = load_json(os.path.join(job_dir, 'metadata.json')) if os.path.exists(
        os.path.join(job_dir, 'metadata.json')) else {}

    info = {
        'job_id': job_id,
        'state': metadata.get('state', 'QUEUED'),
        'has_transcript': os.path.exists(os.path.join(job_dir, 'transcript.json')),
        'has_speaker_data': os.path.exists(os.path.join(job_dir, 'speaker_data.json')),
        'has_face_data': os.path.exists(os.path.join(job_dir, 'face_positions.json')),
        'has_clips': os.path.exists(os.path.join(job_dir, 'clips.json')),
        'has_video': os.path.exists(os.path.join(job_dir, 'source.mp4')) or os.path.exists(os.path.join(job_dir, 'video.mp4')),
        'clips': [],
        'available_steps': []
    }

    # Moment selection (vps/content_map.py): episode zones and the clip gate's
    # outcome, when the job mapped them — lets the daily skill report drops.
    for key in ('content_map', 'clip_gate'):
        if metadata.get(key):
            info[key] = metadata[key]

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


# ============================================================
# DOWNLOAD + PROCESS
# ============================================================

@app.route('/api/download-video', methods=['POST'])
def download_video():
    """
    Download video from URL (root main.py:537, VPS pre-gate added).

    Request JSON:
        {
            "url": "https://youtube.com/...",
            "language": "en"
        }

    Returns:
        JSON with job_id; 422 {'error', 'job_id': None} when the pre-download
        1080p gate rejects the source (no job, no download).
    """
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        data = request.get_json(silent=True) or {}
        url = data.get('url')

        if not url:
            return jsonify({'error': 'No URL provided'}), 400

        # Validate URL format (AC3, AC4)
        url_error = validate_url(url)
        if url_error:
            return jsonify({'error': url_error}), 400

        # VPS mandatory pre-download gate (spec §6) — runs before any job creation
        # or download: a below-1080p source is rejected outright.
        gate_result = pre_gate_url(url)
        if not gate_result.ok:
            logger.warning(f"Pre-gate rejected {url}: {gate_result.reason}")
            return jsonify({'error': gate_result.reason, 'job_id': None}), 422

        # Get per-video settings
        language = data.get('language', config.WHISPER_LANGUAGE)

        # Get video info first (for channel/title in job ID).
        # NOTE: this is the second yt-dlp pass (pre_gate_url already fetched raw
        # info) — kept separate so the gate stays a standalone, individually
        # patchable check and the metadata fetch stays root-faithful (:571).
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
        thread = threading.Thread(target=job_flow.download_and_process_vps, args=(job_id, url))
        thread.daemon = True
        thread.start()

        return jsonify({'job_id': job_id, 'message': 'Download started'}), 200

    except Exception as e:
        logger.exception(f"Download error: {e}")
        return jsonify({'success': False, 'error': 'Failed to download video'}), 500


@app.route('/api/status/<job_id>', methods=['GET'])
@app.route('/api/batch/progress/<job_id>', methods=['GET'])
def batch_progress(job_id: str):
    """
    Get job status with full progress tracking information (root main.py:763).

    Returns:
        JSON with comprehensive job status (state, phase_progress, overall_progress,
        message, eta, created_at, updated_at, error)
    """
    # Check in-memory jobs first
    if job_id not in jobs:
        return jsonify({'error': 'Job not found'}), 404

    # Load metadata.json for full status details
    job_dir = get_job_dir(job_id)
    metadata_path = os.path.join(job_dir, 'metadata.json')

    if os.path.exists(metadata_path):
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
    Get all clips for a job (root main.py:823).

    Returns clip metadata including edit status
    """
    try:
        # Load clip_ai.json
        clip_ai_path = os.path.join(config.TEMP_DIR, job_id, 'clip_ai.json')
        if not os.path.exists(clip_ai_path):
            # Fall back to clips.json
            clip_ai_path = os.path.join(config.TEMP_DIR, job_id, 'clips.json')

        if not os.path.exists(clip_ai_path):
            return jsonify({'error': 'Clips not found'}), 404

        clips = load_json(clip_ai_path)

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


# ============================================================
# BATCH PROCESSING API ENDPOINTS (root main.py:621-760)
# ============================================================

@app.route('/api/batch/add', methods=['POST'])
def batch_add_url():
    """Add URL to batch queue."""
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        data = request.get_json(silent=True) or {}
        url = data.get('url')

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
        return jsonify({'success': False, 'error': 'Failed to add URL to batch queue'}), 500


@app.route('/api/batch/remove', methods=['POST'])
def batch_remove_url():
    """Remove URL from batch queue."""
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        data = request.get_json(silent=True) or {}
        temp_id = data.get('temp_id')

        if not temp_id:
            return jsonify({'error': 'No temp_id provided'}), 400

        removed = batch_manager.remove_url(temp_id)
        return jsonify({
            'success': removed,
            'pending_count': len(batch_manager.get_pending_urls())
        }), 200

    except Exception as e:
        logger.exception(f"Batch remove error: {e}")
        return jsonify({'success': False, 'error': 'Failed to remove URL from batch queue'}), 500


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
        return jsonify({'success': False, 'error': 'Failed to clear batch queue'}), 500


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
        data = request.get_json(silent=True) or {}
        item_settings = data.get('items', [])

        result = batch_manager.start_batch(
            create_job_func=create_job,
            download_and_process_func=job_flow.batch_process_video_vps,  # torch-free VPS flow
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
        return jsonify({'success': False, 'error': 'Failed to start batch processing'}), 500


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


# ============================================================
# REFRAME ENDPOINTS (root main.py:934-1016, VPS hybrid backend)
# ============================================================

@app.route('/api/reframe/<job_id>', methods=['POST'])
def start_reframe(job_id: str):
    """
    Start batch reframe for selected clips (root main.py:934).

    Expects JSON:
    {
        'selected_clips': [1, 3, 5],
        'resolutions': ['9:16'],
        'reframe_mode': 'crop',
        'caption_enabled': true
    }

    VPS: reframes run through job_flow.reframe_clip_hybrid (MediaPipe hybrid,
    9:16 only); reframe_mode is accepted for contract compatibility.
    """
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        data = request.get_json(silent=True) or {}
        selected_clips = data.get('selected_clips', [])
        resolutions = data.get('resolutions', ['9:16'])
        reframe_mode = data.get('reframe_mode', config.REFRAME_MODE)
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
            target=job_flow.process_reframe_job_vps,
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
        return jsonify({'success': False, 'error': 'Failed to start reframe'}), 500


@app.route('/api/reframe/<reframe_job_id>/status', methods=['GET'])
def get_reframe_status(reframe_job_id: str):
    """Get reframe job status and results (root main.py:997)."""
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


# ============================================================
# DASHBOARD (plan 2026-10-03-vps-dashboard)
# ============================================================

@app.route('/dashboard')
def dashboard():
    """Serve the single-file dashboard UI (plan Task 4)."""
    return send_file(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), 'dashboard.html'))


@app.route('/api/dashboard/summary')
def dashboard_summary():
    """Jobs (active from job_flow.jobs + history scan) + agent upload state."""
    return jsonify(dashboard_service.build_summary(job_flow.jobs))


@app.route('/api/dashboard/system')
def dashboard_system():
    """Disk, folder sizes, cookies/OAuth access state, config sanity."""
    return jsonify(dashboard_service.build_system())


@app.route('/api/dashboard/hook-style', methods=['GET'])
def dashboard_hook_style_get():
    """List available hook text style presets, resolved font status, and active style."""
    return jsonify(dashboard_service.list_hook_styles())


@app.route('/api/dashboard/hook-style', methods=['POST'])
def dashboard_hook_style_set():
    """Switch and persist the active hook text style (same-origin guarded)."""
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        data = request.get_json(silent=True) or {}
        style = data.get('style')
        if not style:
            return jsonify({'ok': False, 'error': 'style is required'}), 400

        result = dashboard_service.save_hook_style(style)
        return jsonify(result), (200 if result.get('ok') else 400)

    except Exception as e:
        logger.exception(f"Hook style update error: {e}")
        return jsonify({'ok': False, 'error': 'Failed to update hook text style'}), 500


@app.route('/api/dashboard/hook-style/preview/<style_key>', methods=['GET'])
def dashboard_hook_style_preview(style_key: str):
    """Render a WYSIWYG PNG preview of the given hook text style using PIL."""
    if style_key not in config.HOOK_TEXT_STYLE_PRESETS:
        return jsonify({'error': f'Unknown hook text style: {style_key}'}), 404

    try:
        sample_text = (request.args.get('text') or '').strip()
        png_bytes = job_flow.hook_cover_generator.render_style_preview_png(
            style_key,
            sample_text=sample_text or None,
        )
        cache_header = 'no-store' if sample_text else 'public, max-age=300'
        return Response(
            png_bytes,
            mimetype='image/png',
            headers={'Cache-Control': cache_header},
        )
    except Exception as e:
        logger.exception(f"Hook style preview error for {style_key}: {e}")
        return jsonify({'error': 'Failed to render hook style preview'}), 500


@app.route('/api/dashboard/cookies', methods=['POST'])
def dashboard_cookies_upload():
    """Upload cookies.txt (multipart field `cookiesfile`) — replaces the file
    both legs read, with Netscape validation + atomic write (plan Task 2).

    200 on success; 400 on missing/invalid file; 409 when the target path is a
    directory (the Docker footgun — includes the host-side fix in the body).
    """
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        upload = request.files.get('cookiesfile')
        if upload is None:
            return jsonify({'ok': False, 'error': 'no file provided'}), 400

        result = dashboard_service.save_cookies(upload)
        if result.get('ok'):
            return jsonify(result), 200
        return jsonify(result), (409 if result.get('footgun') else 400)

    except Exception as e:
        logger.exception(f"Cookies upload error: {e}")
        return jsonify({'ok': False, 'error': 'Failed to store cookies file'}), 500


@app.route('/api/dashboard/oauth/start', methods=['POST'])
def dashboard_oauth_start():
    """Build the Google auth URL for the loopback-paste flow (plan Task 3).

    Body: {'profile_id'}. The user opens auth_url on their PC; Google
    redirects to http://localhost:1 (refused by design) and the full URL gets
    pasted into /api/dashboard/oauth/finish.
    """
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        data = request.get_json(silent=True) or {}
        profile_id = data.get('profile_id')
        if not profile_id:
            return jsonify({'ok': False, 'error': 'profile_id is required'}), 400

        result = oauth_flow.start_oauth(profile_id)
        return jsonify(result), (200 if result.get('ok') else 400)

    except Exception as e:
        logger.exception(f"OAuth start error: {e}")
        return jsonify({'ok': False, 'error': 'OAuth start failed'}), 500


@app.route('/api/dashboard/oauth/finish', methods=['POST'])
def dashboard_oauth_finish():
    """Exchange the pasted redirect URL for a token and verify the channel.

    Body: {'profile_id', 'redirected_url'} — the full URL Google redirected to
    (browser shows "can't connect"; that is expected — copy it from the bar).
    200 with {verified, channel} on success (verified False when the Google
    check could not run — the token is already saved); 400 on flow/code errors.
    """
    origin_error = _require_same_origin()
    if origin_error:
        return origin_error

    try:
        data = request.get_json(silent=True) or {}
        profile_id = data.get('profile_id')
        redirected_url = data.get('redirected_url')
        if not profile_id or not redirected_url:
            return jsonify({
                'ok': False,
                'error': 'profile_id and redirected_url are required'
            }), 400

        result = oauth_flow.finish_oauth(profile_id, redirected_url)
        return jsonify(result), (200 if result.get('ok') else 400)

    except Exception as e:
        logger.exception(f"OAuth finish error: {e}")
        return jsonify({'ok': False, 'error': 'OAuth finish failed'}), 500


# ============================================================
# FILE SERVING (root main.py:1019-1095)
# ============================================================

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


if __name__ == '__main__':
    logger.info(f"Starting Nara VPS pipeline")
    logger.info(f"Server: http://{config.HOST}:{config.PORT}")
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG)
