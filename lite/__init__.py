# lite/ - Lightweight module for Nara Clipper Lite Mode
# API-first, no GPU required
# Dependencies: OpenAI API, MediaPipe (or Haar cascade)

from lite.transcribe_api import TranscribeAPIService
from lite.face_detector_simple import SimpleFaceDetector
from lite.vad_tracker import VADTracker
from lite.active_speaker import ActiveSpeakerDetector
from lite.clip_generator import LiteClipGenerator
from lite.ai_clip_detector import AIClipDetector, AIClipDetectionError
from lite.pipeline import LitePipeline

__all__ = [
    'TranscribeAPIService',
    'SimpleFaceDetector',
    'VADTracker',
    'ActiveSpeakerDetector',
    'LiteClipGenerator',
    'AIClipDetector',
    'AIClipDetectionError',
    'LitePipeline',
]
