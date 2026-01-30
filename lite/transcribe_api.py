"""
Transcription service for Lite mode.
Uses OpenAI Whisper API if available, falls back to local Whisper (small model).
"""

import os
import tempfile
from pathlib import Path
from typing import Dict, Optional, List
import subprocess

import config
from core.utils import logger


class TranscribeAPIService:
    """
    Transcription service with fallback support.

    Priority:
    1. OpenAI Whisper API (if OPENAI_API_KEY is set)
    2. Local Whisper with "small" model (CPU-friendly fallback)
    """

    # OpenAI Whisper API file size limit
    MAX_FILE_SIZE_MB = 25
    MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024

    # Chunk duration for splitting large files (10 minutes)
    CHUNK_DURATION_SECONDS = 600

    def __init__(self, api_key: str = None):
        """
        Initialize transcription service.

        Args:
            api_key: OpenAI API key. Defaults to config.OPENAI_API_KEY
        """
        self.api_key = api_key or config.OPENAI_API_KEY
        self.client = None
        self.use_api = bool(self.api_key)
        self.local_model = None

        if self.use_api:
            logger.info("TranscribeAPIService initialized (OpenAI Whisper API)")
        else:
            logger.info("TranscribeAPIService initialized (Local Whisper fallback - small model)")

    def _get_client(self):
        """Lazy load OpenAI client."""
        if self.client is None:
            try:
                from openai import OpenAI
                self.client = OpenAI(api_key=self.api_key)
            except ImportError:
                raise ImportError("openai package not installed. Run: pip install openai")
        return self.client

    def _get_local_model(self):
        """Lazy load local Whisper model (small)."""
        if self.local_model is None:
            try:
                import whisper
                logger.info("Loading local Whisper model (small)...")
                self.local_model = whisper.load_model("small")
                logger.info("Local Whisper model loaded")
            except ImportError:
                raise ImportError(
                    "whisper package not installed. Run: pip install openai-whisper\n"
                    "Or set OPENAI_API_KEY to use cloud transcription."
                )
        return self.local_model

    def transcribe(self, video_path: str, language: Optional[str] = None) -> Dict:
        """
        Transcribe video/audio.

        Uses OpenAI API if available, otherwise falls back to local Whisper.

        Args:
            video_path: Path to video or audio file
            language: Language code (e.g., 'id', 'en'). None for auto-detect.

        Returns:
            {
                "text": str,
                "language": str,
                "segments": [{"start": float, "end": float, "text": str}],
                "words": [{"word": str, "start": float, "end": float}]
            }
        """
        if self.use_api:
            return self._transcribe_api(video_path, language)
        else:
            return self._transcribe_local(video_path, language)

    def _transcribe_local(self, video_path: str, language: Optional[str]) -> Dict:
        """Transcribe using local Whisper model."""
        logger.info(f"Transcribing locally (small model): {video_path}")

        model = self._get_local_model()

        # Prepare options
        options = {"word_timestamps": True}
        if language:
            options["language"] = language.split('-')[0]

        # Transcribe
        result = model.transcribe(video_path, **options)

        # Convert to standard format
        output = {
            "text": result.get("text", ""),
            "language": result.get("language", language or "unknown"),
            "segments": [],
            "words": []
        }

        for seg in result.get("segments", []):
            output["segments"].append({
                "start": seg.get("start", 0),
                "end": seg.get("end", 0),
                "text": seg.get("text", "")
            })

            # Extract word-level timestamps if available
            for word in seg.get("words", []):
                output["words"].append({
                    "word": word.get("word", ""),
                    "start": word.get("start", 0),
                    "end": word.get("end", 0)
                })

        logger.info(f"Transcription complete: {len(output['segments'])} segments, {len(output['words'])} words")
        return output

    def _transcribe_api(self, video_path: str, language: Optional[str]) -> Dict:
        """Transcribe using OpenAI Whisper API."""
        logger.info(f"Transcribing via OpenAI API: {video_path}")

        # Extract audio from video
        audio_path = self._extract_audio(video_path)

        try:
            # Check file size
            file_size = os.path.getsize(audio_path)

            if file_size > self.MAX_FILE_SIZE_BYTES:
                logger.info(f"File size {file_size / 1024**2:.1f}MB exceeds limit, chunking...")
                return self._transcribe_chunked(audio_path, language)
            else:
                return self._transcribe_single(audio_path, language)
        finally:
            # Cleanup temp audio file
            if audio_path != video_path and os.path.exists(audio_path):
                os.remove(audio_path)

    def _extract_audio(self, video_path: str) -> str:
        """Extract audio from video to temporary file."""
        if video_path.endswith(('.mp3', '.wav', '.m4a', '.flac')):
            return video_path

        # Extract to temp mp3
        temp_dir = tempfile.gettempdir()
        audio_path = os.path.join(temp_dir, f"whisper_audio_{os.getpid()}.mp3")

        cmd = [
            'ffmpeg', '-y', '-i', video_path,
            '-vn', '-acodec', 'libmp3lame', '-q:a', '4',
            audio_path
        ]

        logger.info("Extracting audio from video...")
        result = subprocess.run(cmd, capture_output=True, text=True)

        if result.returncode != 0:
            raise RuntimeError(f"FFmpeg audio extraction failed: {result.stderr}")

        return audio_path

    def _transcribe_single(self, audio_path: str, language: Optional[str]) -> Dict:
        """Transcribe a single audio file via API."""
        client = self._get_client()

        with open(audio_path, 'rb') as audio_file:
            # Request word-level timestamps
            params = {
                "model": "whisper-1",
                "file": audio_file,
                "response_format": "verbose_json",
                "timestamp_granularities": ["word", "segment"]
            }

            if language:
                params["language"] = language.split('-')[0]  # 'id-ID' -> 'id'

            logger.info("Calling OpenAI Whisper API...")
            response = client.audio.transcriptions.create(**params)

        # Convert response to standard format
        result = {
            "text": response.text,
            "language": getattr(response, 'language', language or 'unknown'),
            "segments": [],
            "words": []
        }

        # Process segments
        if hasattr(response, 'segments') and response.segments:
            for seg in response.segments:
                result["segments"].append({
                    "start": seg.get('start', 0),
                    "end": seg.get('end', 0),
                    "text": seg.get('text', '')
                })

        # Process words
        if hasattr(response, 'words') and response.words:
            for word in response.words:
                result["words"].append({
                    "word": word.get('word', ''),
                    "start": word.get('start', 0),
                    "end": word.get('end', 0)
                })

        logger.info(f"Transcription complete: {len(result['segments'])} segments, {len(result['words'])} words")
        return result

    def _transcribe_chunked(self, audio_path: str, language: Optional[str]) -> Dict:
        """Transcribe large audio by splitting into chunks."""
        chunks = self._split_audio(audio_path)

        all_segments = []
        all_words = []
        all_text = []
        detected_language = language

        try:
            for i, (chunk_path, offset) in enumerate(chunks):
                logger.info(f"Transcribing chunk {i+1}/{len(chunks)} (offset: {offset:.1f}s)")

                chunk_result = self._transcribe_single(chunk_path, language)

                if not detected_language:
                    detected_language = chunk_result.get('language')

                all_text.append(chunk_result.get('text', ''))

                # Adjust timestamps with offset
                for seg in chunk_result.get('segments', []):
                    all_segments.append({
                        "start": seg['start'] + offset,
                        "end": seg['end'] + offset,
                        "text": seg['text']
                    })

                for word in chunk_result.get('words', []):
                    all_words.append({
                        "word": word['word'],
                        "start": word['start'] + offset,
                        "end": word['end'] + offset
                    })
        finally:
            # Cleanup chunk files
            for chunk_path, _ in chunks:
                if os.path.exists(chunk_path):
                    os.remove(chunk_path)

        return {
            "text": " ".join(all_text),
            "language": detected_language or 'unknown',
            "segments": all_segments,
            "words": all_words
        }

    def _split_audio(self, audio_path: str) -> List[tuple]:
        """
        Split audio into chunks for API upload.

        Returns:
            List of (chunk_path, offset_seconds) tuples
        """
        # Get audio duration
        cmd = [
            'ffprobe', '-v', 'error', '-show_entries', 'format=duration',
            '-of', 'default=noprint_wrappers=1:nokey=1', audio_path
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        duration = float(result.stdout.strip())

        chunks = []
        temp_dir = tempfile.gettempdir()
        offset = 0
        chunk_idx = 0

        while offset < duration:
            chunk_path = os.path.join(temp_dir, f"whisper_chunk_{os.getpid()}_{chunk_idx}.mp3")
            chunk_duration = min(self.CHUNK_DURATION_SECONDS, duration - offset)

            cmd = [
                'ffmpeg', '-y', '-i', audio_path,
                '-ss', str(offset), '-t', str(chunk_duration),
                '-acodec', 'libmp3lame', '-q:a', '4',
                chunk_path
            ]

            subprocess.run(cmd, capture_output=True)
            chunks.append((chunk_path, offset))

            offset += chunk_duration
            chunk_idx += 1

        logger.info(f"Split audio into {len(chunks)} chunks")
        return chunks
