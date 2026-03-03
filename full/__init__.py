# full/ - GPU-dependent module for Nara Clipper Full Mode
# Requires: Whisper (local), YOLO face detection

from full.transcribe_local import TranscribeService
from full.face_detector_yolo import FaceDetector
from full.active_speaker import ActiveSpeakerDetector
from full.lip_sync_validator import LipSyncValidator
from full.speaker_face_matcher import SpeakerFaceMatcher, is_closeup_scene
from full.clip_generator import ClipGeneratorService
from full.ai_clip_detector import AIClipDetector, AIClipDetectionError
from full.pipeline import FullPipeline

__all__ = [
    'TranscribeService',
    'FaceDetector',
    'ActiveSpeakerDetector',
    'LipSyncValidator',
    'SpeakerFaceMatcher',
    'is_closeup_scene',
    'ClipGeneratorService',
    'AIClipDetector',
    'AIClipDetectionError',
    'FullPipeline',
]
