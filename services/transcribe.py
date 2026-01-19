"""
Whisper Transcription Service
Converts video audio to text with timestamps using OpenAI Whisper
"""

import whisper
from typing import Dict, Optional
import os
import config
from utils import logger

class TranscribeService:
    """Service for transcribing video/audio using Whisper"""

    def __init__(self, model_name: str = None):
        """
        Initialize Whisper transcription service

        Args:
            model_name: Whisper model name (tiny, base, small, medium, large)
                       Defaults to config.WHISPER_MODEL
        """
        self.model_name = model_name or config.WHISPER_MODEL
        self.model = None
        self.language = config.WHISPER_LANGUAGE
        logger.info(f"TranscribeService initialized with model: {self.model_name}")

    def _load_model(self) -> None:
        """Lazy load Whisper model (only when needed)"""
        if self.model is None:
            logger.info(f"Loading Whisper model: {self.model_name}")
            self.model = whisper.load_model(self.model_name)
            logger.info("Whisper model loaded successfully")

    def transcribe(self, video_path: str, language: Optional[str] = None) -> Dict:
        """
        Transcribe video/audio file to text with timestamps

        Args:
            video_path: Path to video file
            language: Language code (e.g., 'id', 'en'). None for auto-detect

        Returns:
            Dictionary containing:
            {
                "text": "full transcript",
                "language": "detected language",
                "segments": [
                    {
                        "id": 0,
                        "start": 0.0,
                        "end": 2.5,
                        "text": "segment text"
                    },
                    ...
                ]
            }

        Raises:
            FileNotFoundError: If video file doesn't exist
            Exception: If transcription fails
        """
        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        # Load model if not already loaded
        self._load_model()

        # Use provided language or default
        lang = language or self.language

        logger.info(f"Starting transcription for: {video_path}")
        logger.info(f"Language: {lang if lang else 'auto-detect'}")

        # Determine word timestamps based on caption setting
        # Word timestamps add ~15-20% processing time but required for proper caption sync
        use_word_timestamps = config.CAPTION_ENABLED

        # Language-specific optimization: English generates 50%+ more segments
        # Disable word timestamps for English to speed up diarization
        if lang == 'en' and config.DISABLE_WORD_TIMESTAMPS_FOR_ENGLISH:
            use_word_timestamps = False
            logger.warning("Word timestamps DISABLED for English (optimization)")

        logger.info(f"Word timestamps: {'ENABLED' if use_word_timestamps else 'DISABLED'}")

        try:
            import time
            start_time = time.time()

            # Transcribe with Whisper
            result = self.model.transcribe(
                video_path,
                language=lang if lang else None,
                task="transcribe",
                verbose=False,
                word_timestamps=use_word_timestamps
            )

            duration = time.time() - start_time
            logger.info(f"Transcription took {duration:.1f}s (word_timestamps={use_word_timestamps})")

            # Format output
            transcript = {
                "text": result["text"],
                "language": result.get("language", lang),
                "segments": [
                    {
                        "id": seg["id"],
                        "start": seg["start"],
                        "end": seg["end"],
                        "text": seg["text"].strip(),
                        # Include words array only if word_timestamps enabled
                        **({"words": seg.get("words", [])} if use_word_timestamps else {})
                    }
                    for seg in result["segments"]
                ]
            }

            logger.info(f"Transcription complete. Segments: {len(transcript['segments'])}")
            logger.info(f"Detected language: {transcript['language']}")

            return transcript

        except Exception as e:
            logger.error(f"Transcription failed: {str(e)}")
            raise

    def set_language(self, lang_code: str) -> None:
        """
        Set default language for transcription

        Args:
            lang_code: Language code (e.g., 'id', 'en', 'zh')
        """
        self.language = lang_code
        logger.info(f"Default language set to: {lang_code}")
