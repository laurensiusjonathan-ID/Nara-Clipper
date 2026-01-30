"""
Full Mode Pipeline Orchestrator
Coordinates GPU-dependent services for video processing.
"""

import os
import threading
from typing import Dict, List, Tuple, Callable, Optional

import config
from core.utils import logger, save_json
from full.transcribe_local import TranscribeService
from full.speaker_detector import SpeakerDetector
from full.face_detector_yolo import FaceDetector
from full.speaker_face_matcher import SpeakerFaceMatcher
from full.clip_generator import ClipGeneratorService
from full.ai_clip_detector import AIClipDetector


class FullPipeline:
    """
    Full mode orchestrator with GPU-dependent services.

    Pipeline stages:
    1. TRANSCRIBING - Whisper, Pyannote, YOLO (parallel with GPU serialization)
    2. ANALYZING - AI clip detection with LLM
    3. CLIPPING - Extract clip segments
    4. COMPOSING - Reframe, caption, compose final videos
    """

    def __init__(self):
        self.transcribe_service = TranscribeService()
        self.face_detector = FaceDetector()
        self.speaker_detector = SpeakerDetector()
        self.clip_generator = ClipGeneratorService()
        self.ai_clip_detector = AIClipDetector()
        logger.info("FullPipeline initialized")

    def run_parallel_analysis(
        self,
        job_id: str,
        video_path: str,
        job_dir: str,
        update_status_fn: Optional[Callable] = None,
        whisper_language: str = None,
        max_speakers: int = None
    ) -> Tuple[Dict, Dict, Dict]:
        """
        Run transcription, face detection, and speaker detection.

        When GPU_SERIALIZE_ANALYSIS is True, GPU-heavy tasks run sequentially
        to prevent GPU memory contention.

        Args:
            job_id: Job identifier
            video_path: Path to video file
            job_dir: Job directory for saving results
            update_status_fn: Function to update job status
            whisper_language: Language code for Whisper
            max_speakers: Max speakers for diarization

        Returns:
            Tuple of (transcript_data, face_data, speaker_data)
        """
        transcript_data = {}
        face_data = {}
        speaker_data = {}

        def noop_status(*args, **kwargs):
            pass

        status_fn = update_status_fn or noop_status

        def transcribe_task():
            nonlocal transcript_data
            status_fn(job_id, 'transcribing', 20, 'Transcribing audio...')
            transcript_data = self.transcribe_service.transcribe(
                video_path, language=whisper_language
            )
            save_json(os.path.join(job_dir, 'transcript.json'), transcript_data)

        def face_task():
            nonlocal face_data
            status_fn(job_id, 'detecting_faces', 15, 'Detecting faces...')
            face_data = self.face_detector.detect_positions(video_path)
            save_json(os.path.join(job_dir, 'face_positions.json'), face_data)

        def speaker_task():
            nonlocal speaker_data
            status_fn(job_id, 'detecting_speakers', 15, 'Detecting speakers...')
            speaker_data = self.speaker_detector.detect_speakers(
                video_path, max_speakers=max_speakers
            )
            save_json(os.path.join(job_dir, 'speaker_data.json'), speaker_data)

        if config.GPU_SERIALIZE_ANALYSIS:
            logger.info("GPU serialization enabled - running transcription first")
            face_thread = threading.Thread(target=face_task)
            face_thread.start()
            transcribe_task()
            logger.info("Transcription complete, starting speaker detection")
            speaker_task()
            face_thread.join()
        else:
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

    def detect_clips(
        self,
        transcript: Dict,
        video_duration_seconds: float,
        speaker_data: Dict = None,
        language: str = None
    ) -> List[Dict]:
        """
        Detect optimal clip boundaries using AI.

        Args:
            transcript: Transcript data from Whisper
            video_duration_seconds: Total video duration
            speaker_data: Speaker diarization data
            language: Content language

        Returns:
            List of clip candidates with scores
        """
        return self.ai_clip_detector.detect_clips(
            transcript=transcript,
            video_duration_seconds=video_duration_seconds,
            speaker_data=speaker_data,
            language=language
        )

    def build_speaker_mapping(
        self,
        speaker_segments: List[Dict],
        face_positions: List[Dict],
        video_path: str = None,
        video_width: int = 1920,
        video_fps: float = 30.0
    ) -> Dict[str, Dict]:
        """
        Build mapping between speaker labels and screen positions.

        Args:
            speaker_segments: Speaker segments from diarization
            face_positions: Face positions from YOLO
            video_path: Path to video (for lip sync validation)
            video_width: Video width in pixels
            video_fps: Video frame rate

        Returns:
            Speaker to position mapping
        """
        matcher = SpeakerFaceMatcher(video_width=video_width)

        if video_path:
            matcher.set_video_path(video_path)

        return matcher.build_mapping(
            speaker_segments=speaker_segments,
            face_positions=face_positions,
            video_fps=video_fps
        )
