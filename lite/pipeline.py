"""
Lite Mode Pipeline Orchestrator
API-first, no GPU required.
"""

import os
import threading
from typing import Dict, List, Tuple, Callable, Optional

import config
from core.utils import logger, save_json
from lite.transcribe_api import TranscribeAPIService
from lite.face_detector_simple import SimpleFaceDetector
from lite.vad_tracker import VADTracker
from lite.active_speaker import ActiveSpeakerDetector
from lite.clip_generator import LiteClipGenerator
from lite.ai_clip_detector import AIClipDetector


class LitePipeline:
    """
    Lite mode orchestrator - API-first, no GPU required.

    Pipeline stages:
    1. TRANSCRIBING - OpenAI Whisper API (no local GPU)
    2. FACE DETECTION - MediaPipe (CPU-based)
    3. ACTIVE SPEAKER - Lip sync correlation (no diarization)
    4. ANALYZING - AI clip detection with LLM
    5. CLIPPING - Extract and compose clips
    """

    def __init__(self, openai_api_key: str = None):
        """
        Initialize lite pipeline.

        Args:
            openai_api_key: OpenAI API key for Whisper. Defaults to config.
        """
        self.transcriber = TranscribeAPIService(api_key=openai_api_key)
        self.face_detector = SimpleFaceDetector(method="mediapipe")
        self.vad_tracker = VADTracker()
        self.active_speaker = ActiveSpeakerDetector()
        self.clip_generator = LiteClipGenerator()
        self.ai_clip_detector = AIClipDetector()
        logger.info("LitePipeline initialized (API-first, no GPU)")

    def run_analysis(
        self,
        job_id: str,
        video_path: str,
        job_dir: str,
        update_status_fn: Optional[Callable] = None,
        language: str = None
    ) -> Tuple[Dict, Dict, List[Dict]]:
        """
        Run transcription and face detection in parallel.

        Args:
            job_id: Job identifier
            video_path: Path to video file
            job_dir: Job directory for saving results
            update_status_fn: Function to update job status
            language: Language code for Whisper

        Returns:
            Tuple of (transcript_data, face_data, active_speaker_data)
        """
        transcript_data = {}
        face_data = {}
        active_data = []

        def noop_status(*args, **kwargs):
            pass

        status_fn = update_status_fn or noop_status

        def transcribe_task():
            nonlocal transcript_data
            status_fn(job_id, 'transcribing', 30, 'Transcribing via API...')
            transcript_data = self.transcriber.transcribe(video_path, language=language)
            save_json(os.path.join(job_dir, 'transcript.json'), transcript_data)

        def face_task():
            nonlocal face_data
            status_fn(job_id, 'detecting_faces', 20, 'Detecting faces...')
            face_data = self.face_detector.detect_positions(video_path)
            save_json(os.path.join(job_dir, 'face_positions.json'), face_data)

        # Run transcription and face detection in parallel
        threads = [
            threading.Thread(target=transcribe_task),
            threading.Thread(target=face_task)
        ]

        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Now run active speaker detection using transcription segments
        status_fn(job_id, 'active_speaker', 40, 'Detecting active speaker...')
        speech_regions = self.vad_tracker.get_speech_regions(transcript_data)
        video_fps = face_data.get('video_fps', 30.0)

        active_data = self.active_speaker.get_active_face_per_segment(
            video_path, speech_regions, face_data, video_fps
        )
        save_json(os.path.join(job_dir, 'active_speaker.json'), active_data)

        return transcript_data, face_data, active_data

    def detect_clips(
        self,
        transcript: Dict,
        video_duration_seconds: float,
        language: str = None,
        use_ai: bool = True
    ) -> List[Dict]:
        """
        Detect optimal clip boundaries.

        Args:
            transcript: Transcript from Whisper API
            video_duration_seconds: Total video duration
            language: Content language
            use_ai: Whether to use AI refinement (default: True)

        Returns:
            List of clip candidates with scores
        """
        if use_ai and config.AI_CLIP_DETECTION_ENABLED:
            # Use AI for clip detection (no speaker data in lite mode)
            return self.ai_clip_detector.detect_clips(
                transcript=transcript,
                video_duration_seconds=video_duration_seconds,
                speaker_data=None,  # No diarization in lite mode
                language=language
            )
        else:
            # Use simple segment-based detection
            return self.clip_generator.generate(transcript, video_duration_seconds)

    def get_active_face_for_clip(
        self,
        clip: Dict,
        active_speaker_data: List[Dict]
    ) -> Optional[Dict]:
        """
        Get the most common active face for a clip's time range.

        Args:
            clip: Clip with start/end times
            active_speaker_data: Result from run_analysis()

        Returns:
            Most common face bbox or None
        """
        clip_start = clip.get('start', 0)
        clip_end = clip.get('end', 0)

        # Find all segments overlapping with this clip
        relevant_faces = []
        for seg in active_speaker_data:
            seg_start = seg.get('start', 0)
            seg_end = seg.get('end', 0)

            # Check overlap
            if seg_end > clip_start and seg_start < clip_end:
                active_idx = seg.get('active_face_index')
                faces = seg.get('faces', [])
                if active_idx is not None and active_idx < len(faces):
                    relevant_faces.append(faces[active_idx])

        if not relevant_faces:
            return None

        # Return the most common face (by center x position)
        # For simplicity, just return the first one
        return relevant_faces[0]
