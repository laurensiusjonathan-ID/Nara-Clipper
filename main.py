"""
Video Clipper - Main Flask Application
Handles all API endpoints and background processing
"""

from flask import Flask, render_template, request, jsonify, send_file
from flask_cors import CORS
from dotenv import load_dotenv
import threading
import uuid
import os
from typing import Dict
from datetime import datetime

# Load environment variables BEFORE importing config
load_dotenv()

import config
from utils import logger, save_json, load_json, validate_video_file
from services.validators import validate_video_format, validate_file_size, validate_url
from services.job_manager import create_job, get_job_dir, update_job_metadata
from services import job_manager  # Import module for other functions
from services.transcribe import TranscribeService
from services.face_detector import FaceDetector
from services.speaker_detector import SpeakerDetector
from services.clip_generator import ClipGeneratorService
from services.reframer import VideoReframer
from services.downloader import VideoDownloader
from services.speaker_face_matcher import SpeakerFaceMatcher
from services.clip_scorer import ClipScorer
from services.ai_clip_detector import AIClipDetector
from services.caption_generator import CaptionGenerator
from services.hook_cover_generator import HookCoverGenerator
from services.clip_composer import ClipComposer
from services.pipeline_helpers import (
    run_parallel_analysis,
    get_video_properties,
    ensure_video_in_job_dir,
    determine_reframe_mode,
    build_final_clip_metadata
)

# Initialize Flask app
app = Flask(__name__)
CORS(app)

# Job status tracking
jobs: Dict[str, Dict] = {}

# Initialize services (lazy loading)
transcribe_service = TranscribeService()
face_detector = FaceDetector()
speaker_detector = SpeakerDetector()
clip_generator = ClipGeneratorService()
clip_scorer = ClipScorer()
ai_clip_detector = AIClipDetector()
caption_generator = CaptionGenerator()
hook_cover_generator = HookCoverGenerator()
clip_composer = ClipComposer()
reframer = VideoReframer()
downloader = VideoDownloader()


@app.route('/')
def index():
    """Serve main UI"""
    return render_template('index.html')


@app.route('/api/upload', methods=['POST'])
def upload_video():
    """
    Upload video file

    Returns:
        JSON with job_id
    """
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

        # Create job
        jobs[job_id] = {
            'status': 'uploaded',
            'video_path': video_path,
            'progress': 0,
            'message': 'Video uploaded successfully'
        }

        # Start processing in background
        thread = threading.Thread(target=process_video, args=(job_id, video_path))
        thread.daemon = True
        thread.start()

        return jsonify({'job_id': job_id, 'message': 'Upload successful'}), 200

    except Exception as e:
        logger.error(f"Upload error: {str(e)}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/download-video', methods=['POST'])
def download_video():
    """
    Download video from URL

    Request JSON:
        {
            "url": "https://youtube.com/..."
        }

    Returns:
        JSON with job_id
    """
    try:
        data = request.get_json()
        url = data.get('url') if data else None

        if not url:
            return jsonify({'error': 'No URL provided'}), 400

        # Validate URL format (AC3, AC4)
        url_error = validate_url(url)
        if url_error:
            return jsonify({'error': url_error}), 400

        # Create job with proper directory structure (AC5)
        job_metadata = create_job('url', url)
        job_id = job_metadata['job_id']

        logger.info(f"Starting download: {job_id} - {url}")

        # Create job in memory tracker
        jobs[job_id] = {
            'status': 'downloading',
            'url': url,
            'progress': 0,
            'message': 'Starting download...'
        }

        # Start download and processing in background
        thread = threading.Thread(target=download_and_process, args=(job_id, url))
        thread.daemon = True
        thread.start()

        return jsonify({'job_id': job_id, 'message': 'Download started'}), 200

    except Exception as e:
        logger.error(f"Download error: {str(e)}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/status/<job_id>', methods=['GET'])
def get_status(job_id: str):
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
        from utils import load_json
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
        from services.caption_manager import CaptionManager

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
        from services.caption_manager import CaptionManager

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
    try:
        from services.caption_manager import CaptionManager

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
        logger.error(f"Error saving caption: {e}")
        return jsonify({'error': str(e)}), 500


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
        logger.error(f"Error starting reframe: {e}")
        return jsonify({'error': str(e)}), 500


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
    from services.validators import validate_job_id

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
    from services.validators import validate_job_id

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


@app.route('/api/download/<job_id>', methods=['GET'])
def download_reframed_clips(job_id: str):
    """
    Download all reframed clips as a ZIP file

    Args:
        job_id: Job identifier

    Returns:
        ZIP file containing all videos from temp/{job_id}/final/
    """
    try:
        import zipfile
        import io

        final_dir = os.path.join(config.TEMP_DIR, job_id, "final")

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
    from services.export_manager import export_job_clips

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
        logger.error(f"Error exporting clips: {e}")
        return jsonify({'error': str(e)}), 500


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
    from services.export_manager import get_export_status as get_status

    try:
        result = get_status(job_id, export_id)

        if result is None:
            return jsonify({'error': 'Export not found'}), 404

        return jsonify(result)

    except Exception as e:
        logger.error(f"Error getting export status: {e}")
        return jsonify({'error': str(e)}), 500


def generate_captions_for_clips(job_id: str, transcript: Dict, clips: list):
    """
    Generate caption files for all detected clips

    Args:
        job_id: Job identifier
        transcript: Full transcript with word timestamps
        clips: List of detected clips from AI
    """
    from services.caption_manager import CaptionManager
    from services.clip_extractor import ClipExtractor

    caption_manager = CaptionManager()
    clip_extractor = ClipExtractor()

    # Get source video path
    source_video = os.path.join(config.TEMP_DIR, job_id, "video.mp4")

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


def detect_clips(job_id: str, job_dir: str, video_path: str, transcript_data: Dict, speaker_data: Dict, video_duration: float) -> list:
    """
    Detect clips using AI or rule-based methods.

    Args:
        job_id: Job identifier
        job_dir: Job directory path
        video_path: Path to video file
        transcript_data: Transcript data from Whisper
        speaker_data: Speaker diarization data
        video_duration: Video duration in seconds

    Returns:
        List of detected clips
    """
    if config.AI_CLIP_DETECTION_ENABLED:
        clips = ai_clip_detector.detect_clips(transcript_data, video_duration, speaker_data)
        save_json(os.path.join(job_dir, 'clips_ai.json'), clips)
        logger.info(f"AI detected {len(clips)} quality clips")
    else:
        clips = clip_generator.generate(video_path, transcript_data)
        save_json(os.path.join(job_dir, 'clips_raw.json'), clips)
        logger.info(f"Generated {len(clips)} raw clips")

        if config.CLIP_SCORING_ENABLED:
            clips = clip_scorer.score_and_filter(clips)
            logger.info(f"After scoring: {len(clips)} clips selected")

    save_json(os.path.join(job_dir, 'clips.json'), clips)
    return clips


def process_clip_cutting(job_dir: str, video_path: str, clips: list, transcript_data: Dict):
    """
    Cut clips from source video and generate captions.

    Args:
        job_dir: Job directory path
        video_path: Path to source video
        clips: List of clip dictionaries
        transcript_data: Transcript data for captions
    """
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
                reframe_mode=config.REFRAME_MODE
            )
            clip['caption_file'] = caption_path
            logger.info(f"Caption generated for clip {clip['clip_id']}")
        else:
            clip['caption_file'] = None


def process_clip_reframing(clips: list, job_dir: str, speaker_data: Dict, face_data: Dict, video_width: int, video_fps: float):
    """
    Reframe clips to target formats.

    Args:
        clips: List of clip dictionaries
        job_dir: Job directory path
        speaker_data: Speaker diarization data
        face_data: Face detection data
        video_width: Original video width
        video_fps: Video frame rate
    """
    use_speaker_tracking, speaker_face_matcher = determine_reframe_mode(
        speaker_data, face_data, video_width, video_fps
    )

    for clip in clips:
        if not config.REFRAMING_ENABLED:
            clip['files'] = {'16:9': clip['file_16x9']}
            continue

        caption_file = clip.get('caption_file')

        if use_speaker_tracking and speaker_face_matcher:
            crop_timeline = speaker_face_matcher.generate_crop_timeline(
                clip['start'],
                clip['end'],
                speaker_data.get('segments', []),
                min_speak_duration=config.MIN_SPEAK_DURATION,
                pan_duration=config.PAN_DURATION
            )

            reframed_files = reframer.reframe_all_formats_with_speaker_tracking(
                clip['file_16x9'],
                job_dir,
                clip['clip_id'],
                crop_timeline,
                clip['start'],
                clip['end'] - clip['start'],
                caption_file=caption_file
            )
        elif config.REFRAME_MODE == "scale_to_fit":
            logger.info(f"Clip {clip['clip_id']}: Using scale-to-fit with blur background")
            reframed_files = reframer.reframe_all_formats_scale_to_fit(
                clip['file_16x9'],
                job_dir,
                clip['clip_id'],
                caption_file=caption_file
            )
        else:
            logger.info(f"Clip {clip['clip_id']}: Using crop-based reframing")
            reframed_files = reframer.reframe_all_formats(
                clip['file_16x9'],
                job_dir,
                clip['clip_id'],
                face_data,
                caption_file=caption_file
            )

        clip['files'] = reframed_files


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

        # Download video
        video_path = downloader.download(url, filename=job_id)

        # Update job with video path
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

        # Store start time for ETA calculation
        from datetime import datetime
        started_at = datetime.now()
        job_manager.update_job_metadata(job_id, {'started_at': started_at.isoformat()})

        # Phase 1: TRANSCRIBING (Parallel Data Gathering)
        job_manager.transition_job_state(job_id, 'TRANSCRIBING')
        update_progress(job_id, 'TRANSCRIBING', 0, started_at)

        transcript_data, face_data, speaker_data = run_parallel_analysis(
            job_id, video_path, job_dir,
            transcribe_service, face_detector, speaker_detector,
            lambda jid, status, prog, msg: update_progress(jid, 'TRANSCRIBING', prog, started_at, msg)
        )
        
        update_progress(job_id, 'TRANSCRIBING', 100, started_at)

        # Get video properties
        video_duration, video_width, video_fps = get_video_properties(video_path)

        # Phase 2: ANALYZING (Clip Detection)
        job_manager.transition_job_state(job_id, 'ANALYZING')
        update_progress(job_id, 'ANALYZING', 0, started_at)
        
        clips = detect_clips(job_id, job_dir, video_path, transcript_data, speaker_data, video_duration)
        update_progress(job_id, 'ANALYZING', 100, started_at)

        # Phase 3: CLIPPING (FFmpeg Cutting and caption generation)
        job_manager.transition_job_state(job_id, 'CLIPPING')
        update_progress(job_id, 'CLIPPING', 0, started_at)
        
        ensure_video_in_job_dir(video_path, job_dir)
        generate_captions_for_clips(job_id, transcript_data, clips)
        update_progress(job_id, 'CLIPPING', 50, started_at, 'Generating captions for clips...')
        
        process_clip_cutting(job_dir, video_path, clips, transcript_data)
        update_progress(job_id, 'CLIPPING', 100, started_at)

        # Phase 4: COMPOSING (Video Reframing + Hook Covers + Final Composition)
        job_manager.transition_job_state(job_id, 'COMPOSING')
        update_progress(job_id, 'COMPOSING', 0, started_at)

        # Generate hook covers with TTS
        update_progress(job_id, 'COMPOSING', 10, started_at, 'Generating hook covers with TTS...')
        covers_dir = os.path.join(job_dir, "covers")
        clips = hook_cover_generator.generate_covers_batch(
            video_path=video_path,
            clips=clips,
            output_dir=covers_dir,
            job_id=job_id
        )

        update_progress(job_id, 'COMPOSING', 30, started_at, 'Reframing clips...')
        process_clip_reframing(clips, job_dir, speaker_data, face_data, video_width, video_fps)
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
                reframed_path = os.path.join(job_dir, f"clip_{clip_id:03d}_9x16.mp4")

            if reframed_path and os.path.exists(reframed_path):
                # Get caption file
                caption_path = clip.get('caption_file')
                # Get hook cover path
                hook_cover_path = clip.get('cover_path')

                # Compose final clip
                result = clip_composer.compose_clip(
                    job_id=job_id,
                    clip_id=clip_id,
                    main_clip_path=reframed_path,
                    caption_path=caption_path,
                    hook_cover_path=hook_cover_path,
                    output_dir=final_dir
                )

                if result['success']:
                    clip['final_path'] = result['output_path']
                    logger.info(f"Composed final clip {clip_id}: {result['output_path']}")
                else:
                    logger.warning(f"Composition failed for clip {clip_id}: {result['issues']}")

        update_progress(job_id, 'COMPOSING', 90, started_at, 'Finalizing clips...')

        # Phase 5: Metadata Assembly
        final_clips = build_final_clip_metadata(clips, speaker_data, speaker_detector)
        save_json(os.path.join(job_dir, 'final_clips.json'), final_clips)
        update_progress(job_id, 'COMPOSING', 100, started_at, 'Finalizing clips...')

        # Transition to COMPLETED
        job_manager.transition_job_state(job_id, 'COMPLETED')
        update_progress(job_id, 'COMPLETED', 100, started_at, f'Selesai! Generated {len(final_clips)} clips')
        logger.info(f"Processing complete for job: {job_id}")

    except Exception as e:
        logger.error(f"Processing error for job {job_id}: {str(e)}")
        import traceback
        traceback.print_exc()
        
        # Transition to FAILED state with error
        job_manager.transition_job_state(job_id, 'FAILED', error=str(e))
        update_progress(job_id, 'FAILED', 0, datetime.now(), f'Error: {str(e)}')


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
    from services.caption_manager import CaptionManager
    from services.reframer import VideoReframer

    caption_manager = CaptionManager()
    video_reframer = VideoReframer()

    source_video = os.path.join(config.TEMP_DIR, job_id, "video.mp4")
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
                        from services.caption_generator import CaptionGenerator

                        cg = CaptionGenerator()
                        cg.generate_captions(
                            {"segments": caption_data.get("segments", [])},
                            caption_file,
                            video_width=1080,
                            video_height=1920 if resolution == "9:16" else 1080,
                            style=config.CAPTION_STYLE,
                            clip_start=clip_start,
                            clip_end=clip_end,
                            reframe_mode=config.REFRAME_MODE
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
