"""
Speaker Detection Service
Detects and labels different speakers in audio/video using Pyannote
"""

from typing import Dict, List, Optional
import os
import warnings
import config
from core.utils import logger

# Suppress torchcodec warnings (safe to ignore on CPU-only systems)
warnings.filterwarnings("ignore", message="torchcodec is not installed correctly")

class SpeakerDetector:
    """Service for detecting and diarizing speakers using Pyannote"""

    def __init__(self, model_name: str = None, auth_token: str = None):
        """
        Initialize speaker detection service

        Args:
            model_name: Pyannote model name
                       Defaults to config.DIARIZATION_MODEL
            auth_token: HuggingFace authentication token
                       Defaults to config.HUGGINGFACE_TOKEN
        """
        self.model_name = model_name or config.DIARIZATION_MODEL
        self.auth_token = auth_token or config.HUGGINGFACE_TOKEN
        self.pipeline = None
        logger.info("SpeakerDetector initialized")

    def _load_model(self) -> None:
        """Lazy load Pyannote speaker diarization model"""
        if self.pipeline is None:
            logger.info(f"Loading Pyannote model: {self.model_name}")

            if not self.auth_token:
                logger.warning("HuggingFace token not set. Speaker detection may fail.")
                logger.warning("Please set HUGGINGFACE_TOKEN environment variable.")
                logger.warning("Get token from: https://huggingface.co/settings/tokens")

            try:
                from pyannote.audio import Pipeline

                # Try different parameter names for HuggingFace authentication
                # pyannote.audio 3.3+ uses 'use_auth_token', older versions may use 'token'
                try:
                    # Try use_auth_token first (pyannote.audio 3.x standard)
                    self.pipeline = Pipeline.from_pretrained(
                        self.model_name,
                        use_auth_token=self.auth_token if self.auth_token else None
                    )
                except TypeError as e:
                    if "unexpected keyword argument" in str(e):
                        # Fallback to 'token' parameter
                        logger.info("Trying alternative authentication parameter...")
                        self.pipeline = Pipeline.from_pretrained(
                            self.model_name,
                            token=self.auth_token if self.auth_token else None
                        )
                    else:
                        raise

                # Move to GPU if available and enabled
                import torch
                if config.DIARIZATION_USE_GPU and torch.cuda.is_available():
                    self.pipeline = self.pipeline.to(torch.device("cuda"))
                    logger.info(f"Pyannote model loaded on GPU (model: {self.model_name})")
                else:
                    if config.DIARIZATION_USE_GPU and not torch.cuda.is_available():
                        logger.warning("GPU requested but CUDA not available, using CPU")
                    logger.info(f"Pyannote model loaded on CPU (model: {self.model_name})")

            except Exception as e:
                logger.error(f"Failed to load Pyannote model: {str(e)}")
                logger.error("Speaker detection will be disabled")
                raise

    def detect_speakers(self, video_path: str, max_speakers: Optional[int] = None) -> Dict:
        """
        Detect and label speakers in video/audio

        Args:
            video_path: Path to video/audio file
            max_speakers: Maximum number of speakers to detect
                         Defaults to config.MAX_SPEAKERS

        Returns:
            Dictionary containing speaker information:
            {
                "speakers": ["Speaker 1", "Speaker 2"],
                "segments": [
                    {
                        "start": 0.0,
                        "end": 15.5,
                        "speaker": "Speaker 1",
                        "duration": 15.5
                    },
                    ...
                ],
                "total_speakers": 2
            }

        Raises:
            FileNotFoundError: If video file doesn't exist
            Exception: If speaker detection fails
        """
        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        # Load model if not already loaded
        try:
            self._load_model()
        except Exception as e:
            # Return empty result if model loading fails
            logger.warning("Returning empty speaker data due to model loading failure")
            return {
                "speakers": [],
                "segments": [],
                "total_speakers": 0,
                "error": str(e)
            }

        logger.info(f"Detecting speakers in: {video_path}")
        max_spk = max_speakers or config.MAX_SPEAKERS
        logger.info(f"Max speakers: {max_spk}")

        # Check if we should skip diarization for 2-speaker videos
        if config.SKIP_DIARIZATION_FOR_2_SPEAKERS and max_spk == 2:
            logger.warning("SKIPPING speaker diarization (SKIP_DIARIZATION_FOR_2_SPEAKERS=True)")
            logger.warning("Using face clustering for positioning instead (30+ min faster)")
            logger.warning("Trade-off: Cannot distinguish which speaker is talking")
            return {
                "speakers": [],
                "segments": [],
                "total_speakers": 0,
                "skipped": True  # Flag to indicate diarization was skipped
            }

        try:
            # Extract audio to temporary WAV file (Pyannote works better with audio files)
            import tempfile
            import subprocess

            # Create temp audio file
            temp_audio = tempfile.NamedTemporaryFile(suffix='.wav', delete=False)
            temp_audio_path = temp_audio.name
            temp_audio.close()

            logger.info("Extracting audio from video for speaker detection...")

            # FFmpeg: Extract audio to WAV (Pyannote-compatible format)
            ffmpeg_cmd = [
                "ffmpeg",
                "-i", video_path,
                "-vn",  # No video
                "-acodec", "pcm_s16le",  # PCM 16-bit
                "-ar", "16000",  # 16kHz sample rate (Pyannote standard)
                "-ac", "1",  # Mono
                "-y",  # Overwrite
                temp_audio_path
            ]

            subprocess.run(ffmpeg_cmd, check=True, capture_output=True)
            logger.info("Audio extracted successfully")

            # Run diarization on audio file with max_speakers constraint
            logger.info(f"Running speaker diarization (max_speakers={max_spk})...")
            logger.info("This may take 10-30 minutes on CPU depending on video length...")

            # Track progress with time-based logging
            import time
            diarization_start = time.time()

            # Run diarization
            diarization = self.pipeline(temp_audio_path, num_speakers=max_spk)

            elapsed = time.time() - diarization_start
            logger.info(f"Diarization processing completed in {elapsed:.1f}s")

            # Process results
            speaker_mapping = {}
            speaker_count = 0
            segments = []

            for turn, _, speaker in diarization.itertracks(yield_label=True):
                # Map speaker labels to readable names
                if speaker not in speaker_mapping:
                    speaker_count += 1
                    speaker_mapping[speaker] = f"Speaker {speaker_count}"

                segments.append({
                    "start": float(turn.start),
                    "end": float(turn.end),
                    "speaker": speaker_mapping[speaker],
                    "duration": float(turn.end - turn.start)
                })

            result = {
                "speakers": list(speaker_mapping.values()),
                "segments": segments,
                "total_speakers": len(speaker_mapping)
            }

            logger.info(f"Speaker detection complete. Found {len(speaker_mapping)} speakers")
            logger.info(f"Total segments: {len(segments)}")

            # Cleanup temp audio file
            try:
                os.unlink(temp_audio_path)
            except:
                pass

            return result

        except Exception as e:
            logger.error(f"Speaker detection failed: {str(e)}")

            # Cleanup temp audio file if exists
            try:
                if 'temp_audio_path' in locals():
                    os.unlink(temp_audio_path)
            except:
                pass

            # Return empty result on failure
            return {
                "speakers": [],
                "segments": [],
                "total_speakers": 0,
                "error": str(e)
            }

    def get_speakers_for_clip(
        self,
        clip_start: float,
        clip_end: float,
        speaker_segments: List[Dict]
    ) -> List[str]:
        """
        Get list of speakers that appear in a specific clip

        Args:
            clip_start: Clip start time in seconds
            clip_end: Clip end time in seconds
            speaker_segments: List of speaker segments from detect_speakers()

        Returns:
            List of unique speaker names in the clip
        """
        speakers_in_clip = set()

        for segment in speaker_segments:
            # Check if segment overlaps with clip
            if segment["start"] < clip_end and segment["end"] > clip_start:
                speakers_in_clip.add(segment["speaker"])

        return sorted(list(speakers_in_clip))
