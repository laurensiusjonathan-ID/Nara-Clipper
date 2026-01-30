"""
Video processing pipeline helpers
Extracted from main.py for better organization and testability
"""

import os
import threading
import shutil
from typing import Dict, List, Tuple
import cv2

import config
from core.utils import logger, save_json


def run_parallel_analysis(
    job_id: str,
    video_path: str,
    job_dir: str,
    transcribe_service,
    face_detector,
    speaker_detector,
    update_status_fn,
    whisper_language: str = None,
    max_speakers: int = None
) -> Tuple[Dict, Dict, Dict]:
    """
    Run transcription, face detection, and speaker detection.

    When GPU_SERIALIZE_ANALYSIS is True, GPU-heavy tasks (transcription, speaker detection)
    run sequentially to prevent GPU memory contention. Face detection runs in parallel
    since it uses less GPU memory.

    Args:
        job_id: Job identifier
        video_path: Path to video file
        job_dir: Job directory for saving results
        transcribe_service: Transcription service instance
        face_detector: Face detector instance
        speaker_detector: Speaker detector instance
        update_status_fn: Function to update job status
        whisper_language: Language code for Whisper (optional, per-job override)
        max_speakers: Max speakers for diarization (optional, per-job override)

    Returns:
        Tuple of (transcript_data, face_data, speaker_data)
    """
    transcript_data = {}
    face_data = {}
    speaker_data = {}

    def transcribe_task():
        nonlocal transcript_data
        update_status_fn(job_id, 'transcribing', 20, 'Transcribing audio...')
        transcript_data = transcribe_service.transcribe(video_path, language=whisper_language)
        save_json(os.path.join(job_dir, 'transcript.json'), transcript_data)

    def face_task():
        nonlocal face_data
        update_status_fn(job_id, 'detecting_faces', 15, 'Detecting faces...')
        face_data = face_detector.detect_positions(video_path)
        save_json(os.path.join(job_dir, 'face_positions.json'), face_data)

    def speaker_task():
        nonlocal speaker_data
        # Check if speaker detection is enabled
        if not getattr(config, 'SPEAKER_DETECTION_ENABLED', True):
            logger.info("Speaker detection disabled in settings, skipping diarization...")
            speaker_data = {'skipped': True, 'segments': [], 'use_lip_sync': True}
            return
        update_status_fn(job_id, 'detecting_speakers', 15, 'Detecting speakers...')
        speaker_data = speaker_detector.detect_speakers(video_path, max_speakers=max_speakers)
        save_json(os.path.join(job_dir, 'speaker_data.json'), speaker_data)

    if config.GPU_SERIALIZE_ANALYSIS:
        # Serialize GPU-heavy tasks to prevent memory contention
        # Order: Transcription → Speaker Detection (both use GPU heavily)
        # Face detection runs in parallel with transcription (lighter GPU usage)
        logger.info("GPU serialization enabled - running transcription first")

        # Start face detection in background (light GPU usage)
        face_thread = threading.Thread(target=face_task)
        face_thread.start()

        # Run transcription (Whisper) - heavy GPU
        transcribe_task()
        logger.info("Transcription complete, starting speaker detection")

        # Run speaker detection (Pyannote) - heavy GPU
        speaker_task()

        # Wait for face detection to complete
        face_thread.join()
    else:
        # Original parallel execution
        threads = [
            threading.Thread(target=transcribe_task),
            threading.Thread(target=face_task),
            threading.Thread(target=speaker_task)
        ]

        for t in threads:
            t.start()
        for t in threads:
            t.join()

    return transcript_data, face_data, speaker_data


def get_video_properties(video_path: str) -> Tuple[float, int, float]:
    """
    Get video duration, width, and FPS.

    Args:
        video_path: Path to video file

    Returns:
        Tuple of (duration_seconds, width, fps)
    """
    cap = cv2.VideoCapture(video_path)
    duration = cap.get(cv2.CAP_PROP_FRAME_COUNT) / cap.get(cv2.CAP_PROP_FPS)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    fps = cap.get(cv2.CAP_PROP_FPS)
    cap.release()
    return duration, width, fps


def ensure_video_in_job_dir(video_path: str, job_dir: str) -> str:
    """
    Copy video to job directory if not already there.

    Args:
        video_path: Source video path
        job_dir: Job directory

    Returns:
        Path to video in job directory
    """
    job_video_path = os.path.join(job_dir, "source.mp4")
    legacy_video_path = os.path.join(job_dir, "video.mp4")
    if os.path.exists(job_video_path):
        return job_video_path
    if os.path.exists(legacy_video_path):
        return legacy_video_path
    shutil.copy(video_path, job_video_path)
    return job_video_path


def determine_reframe_mode(
    speaker_data: Dict,
    face_data: Dict,
    video_width: int,
    video_fps: float,
    video_path: str = None,
    transcript_data: Dict = None
) -> Tuple[bool, object]:
    """
    Determine if speaker-aware centering should be used and set up matcher.

    Args:
        speaker_data: Speaker diarization data
        face_data: Face detection data
        video_width: Video width in pixels
        video_fps: Video frame rate
        video_path: Path to video (for lip sync fallback)
        transcript_data: Transcript data (for lip sync fallback)

    Returns:
        Tuple of (use_speaker_tracking, speaker_face_matcher or None)
    """
    from services.speaker_face_matcher import SpeakerFaceMatcher

    # Always try speaker-aware centering when REFRAME_MODE is "crop"
    # to prevent blank screens when both speakers are visible
    use_speaker_aware = config.SPEAKER_AWARE_CENTERING or config.REFRAME_MODE == "crop"

    if not use_speaker_aware:
        logger.info("Using static face centering (speaker-aware disabled)")
        return False, None

    # Check if we have the data needed for speaker tracking
    has_speaker_segments = bool(speaker_data.get('segments'))
    has_face_positions = bool(face_data.get('positions'))

    if not has_face_positions:
        logger.info("Using static face centering (no face positions available)")
        return False, None

    # Check if diarization was skipped and lip sync should be used
    use_lip_sync = speaker_data.get('use_lip_sync', False)

    if speaker_data.get('skipped') and use_lip_sync and video_path and transcript_data:
        logger.info("Diarization skipped, using lip sync fallback for speaker detection")
        return _setup_lip_sync_matcher(
            video_path, face_data, transcript_data, video_width, video_fps
        )

    # Check if diarization was skipped without lip sync
    if speaker_data.get('skipped'):
        logger.warning("Diarization was skipped, using face clustering only")
        logger.warning("Speaker tracking will be based on face positions, not voice")

    # Create matcher - it will handle missing speaker data gracefully
    logger.info("Using Speaker-Aware Centering mode")
    matcher = SpeakerFaceMatcher(video_width=video_width)

    if has_speaker_segments:
        matcher.build_mapping(
            speaker_data.get('segments', []),
            face_data.get('positions', []),
            video_fps
        )
        logger.info(f"Speaker positions mapped: {matcher.speaker_positions}")
    else:
        # No speaker segments but have face positions - use face clusters directly
        # This works even when diarization is skipped
        logger.warning("No speaker segments available, using face clusters for positioning")
        face_positions = face_data.get('positions', [])
        clusters = matcher._cluster_face_positions(face_positions)
        if clusters:
            matcher.face_cluster_centers = clusters
            # Map all to "default" with first face cluster position
            matcher.speaker_positions = {
                "default": {"region": "center", "avg_x": float(clusters[0])}
            }
            logger.info(f"Face clusters found: {[f'{x:.0f}' for x in clusters]}")

    return True, matcher


def _setup_lip_sync_matcher(
    video_path: str,
    face_data: Dict,
    transcript_data: Dict,
    video_width: int,
    video_fps: float
) -> Tuple[bool, object]:
    """
    Set up speaker matcher using lip sync detection as fallback.

    This is used when diarization is disabled but we still want to
    track which face is speaking for crop/zoom.
    """
    try:
        from lite.active_speaker import ActiveSpeakerDetector
        from services.speaker_face_matcher import SpeakerFaceMatcher
    except ImportError:
        logger.warning("Lip sync fallback not available, using face clusters only")
        return False, None

    logger.info("Running lip sync detection for speaker tracking...")

    # Get speech segments from transcript
    speech_segments = transcript_data.get('segments', [])
    if not speech_segments:
        logger.warning("No transcript segments for lip sync analysis")
        return False, None

    # Initialize detectors
    active_detector = ActiveSpeakerDetector()

    # Analyze who is speaking in each segment
    active_results = active_detector.get_active_face_per_segment(
        video_path=video_path,
        speech_regions=speech_segments,
        face_data=face_data,
        video_fps=video_fps
    )

    # Build pseudo-speaker segments from lip sync results
    pseudo_segments = _build_pseudo_speaker_segments(active_results, face_data, video_width)

    if not pseudo_segments:
        logger.warning("Lip sync analysis produced no speaker segments")
        return False, None

    # Create matcher with pseudo segments
    matcher = SpeakerFaceMatcher(video_width=video_width)
    matcher.build_mapping(
        pseudo_segments,
        face_data.get('positions', []),
        video_fps
    )

    logger.info(f"Lip sync speaker mapping: {matcher.speaker_positions}")
    return True, matcher


def _build_pseudo_speaker_segments(
    active_results: List[Dict],
    face_data: Dict,
    video_width: int
) -> List[Dict]:
    """
    Convert lip sync results to pseudo speaker segments.

    Maps active face indices to speaker labels (LEFT_SPEAKER, RIGHT_SPEAKER)
    based on face position.
    """
    segments = []
    mid_x = video_width / 2

    for result in active_results:
        active_idx = result.get('active_face_index')
        if active_idx is None:
            continue

        faces = result.get('faces', [])
        if active_idx >= len(faces):
            continue

        active_face = faces[active_idx]
        face_center_x = active_face.get('x', 0) + active_face.get('w', 0) / 2

        # Determine speaker based on screen position
        speaker = "LEFT_SPEAKER" if face_center_x < mid_x else "RIGHT_SPEAKER"

        segments.append({
            'start': result['start'],
            'end': result['end'],
            'speaker': speaker,
            'confidence': result.get('confidence', 0.5)
        })

    # Merge consecutive segments with same speaker
    merged = []
    for seg in segments:
        if merged and merged[-1]['speaker'] == seg['speaker']:
            # Extend previous segment
            merged[-1]['end'] = seg['end']
        else:
            merged.append(seg)

    logger.info(f"Built {len(merged)} pseudo speaker segments from lip sync")
    return merged


def build_final_clip_metadata(
    clips: List[Dict],
    speaker_data: Dict,
    speaker_detector
) -> List[Dict]:
    """
    Build final clip metadata including speaker information.

    Args:
        clips: List of clip dictionaries
        speaker_data: Speaker diarization data
        speaker_detector: Speaker detector instance

    Returns:
        List of final clip metadata dictionaries
    """
    final_clips = []
    speaker_segments = (speaker_data or {}).get('segments', [])

    # If diarization was skipped, mark all clips as having unknown speakers
    diarization_skipped = (speaker_data or {}).get('skipped', False)

    for clip in clips:
        clip_speakers = speaker_detector.get_speakers_for_clip(
            clip['start'],
            clip['end'],
            speaker_segments
        ) if not diarization_skipped else []

        final_clip = {
            'clip_id': clip['clip_id'],
            'start': clip['start'],
            'end': clip['end'],
            'duration': clip['duration'],
            'text': clip['text'],
            'quality_score': clip['quality_score'],
            'reason': clip['reason'],
            'speakers': clip_speakers if clip_speakers else ['Unknown'],
            'files': clip.get('files', {}),
            'keyword_score': clip.get('keyword_score', 0),
            'keyword_matches': clip.get('keyword_matches', {}),
            'llm_score': clip.get('llm_score', 0),
            'llm_reason': clip.get('llm_reason', ''),
            # Platform metadata for captions.md
            'youtube': clip.get('youtube', {}),
            'tiktok': clip.get('tiktok', {}),
            'instagram': clip.get('instagram', {}),
        }
        final_clips.append(final_clip)

    return final_clips
