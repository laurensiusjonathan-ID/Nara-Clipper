"""
Lip Sync Validation Service
Validates if a visible face is actually speaking by correlating
audio energy with mouth region motion.
"""

import cv2
import numpy as np
from typing import Dict, List, Tuple, Optional
from core.utils import logger


class LipSyncValidator:
    """
    Validates speaker identity by correlating audio energy with lip motion.

    For each close-up scene, computes:
    1. Audio energy (RMS) per frame window
    2. Mouth region motion (frame differencing)
    3. Correlation between the two signals

    High correlation (>0.4) = face is speaking
    Low correlation (<0.4) = reaction shot (face is listening)
    """

    # Mouth region is bottom 40% of face bounding box
    MOUTH_REGION_TOP_RATIO = 0.6

    # Minimum correlation to confirm speaker
    MIN_SYNC_THRESHOLD = 0.4

    # Frame window for analysis (20ms matches typical audio frame)
    FRAME_WINDOW_MS = 20

    def __init__(self, sample_rate: int = 16000):
        """
        Initialize lip sync validator.

        Args:
            sample_rate: Audio sample rate in Hz
        """
        self.sample_rate = sample_rate
        logger.info("LipSyncValidator initialized")

    def validate_speaker_sync(
        self,
        video_path: str,
        audio_data: np.ndarray,
        face_bbox: Tuple[int, int, int, int],
        start_time: float,
        end_time: float,
        video_fps: float = 30.0
    ) -> float:
        """
        Validate if the face in bbox is speaking during the time window.

        Args:
            video_path: Path to video file
            audio_data: Audio waveform as numpy array (mono, 16kHz)
            face_bbox: Face bounding box (x, y, width, height)
            start_time: Start time in seconds
            end_time: End time in seconds
            video_fps: Video frame rate

        Returns:
            Sync score 0.0-1.0 (higher = more likely speaking)
        """
        if end_time - start_time < 0.5:
            logger.debug("Segment too short for lip sync validation")
            return 0.5  # Neutral score for very short segments

        # Extract audio energy series
        audio_energy = self._compute_audio_energy(
            audio_data, start_time, end_time
        )

        if len(audio_energy) < 5:
            logger.debug("Not enough audio frames for analysis")
            return 0.5

        # Extract lip motion series
        lip_motion = self._compute_lip_motion(
            video_path, face_bbox, start_time, end_time, video_fps
        )

        if len(lip_motion) < 5:
            logger.debug("Not enough video frames for analysis")
            return 0.5

        # Align lengths
        min_len = min(len(audio_energy), len(lip_motion))
        audio_energy = audio_energy[:min_len]
        lip_motion = lip_motion[:min_len]

        # Normalize both signals to 0-1
        audio_norm = self._normalize(audio_energy)
        motion_norm = self._normalize(lip_motion)

        # Compute correlation
        if np.std(audio_norm) < 0.01 or np.std(motion_norm) < 0.01:
            # One signal is nearly constant - can't compute correlation
            logger.debug("Signal variance too low for correlation")
            return 0.3  # Low confidence

        correlation = np.corrcoef(audio_norm, motion_norm)[0, 1]

        # Clamp to 0-1 range
        sync_score = max(0.0, min(1.0, correlation))

        logger.debug(f"Lip sync score: {sync_score:.2f} "
                    f"(audio frames: {len(audio_energy)}, motion frames: {len(lip_motion)})")

        return float(sync_score)

    def _compute_audio_energy(
        self,
        audio_data: np.ndarray,
        start_time: float,
        end_time: float
    ) -> np.ndarray:
        """
        Compute RMS energy per frame window.

        Args:
            audio_data: Full audio waveform
            start_time: Start time in seconds
            end_time: End time in seconds

        Returns:
            Array of RMS energy values per frame
        """
        start_sample = int(start_time * self.sample_rate)
        end_sample = int(end_time * self.sample_rate)

        # Clamp to valid range
        start_sample = max(0, start_sample)
        end_sample = min(len(audio_data), end_sample)

        audio_segment = audio_data[start_sample:end_sample]

        # Frame length for 20ms window
        frame_length = int(self.sample_rate * self.FRAME_WINDOW_MS / 1000)

        energies = []
        for i in range(0, len(audio_segment) - frame_length, frame_length):
            frame = audio_segment[i:i + frame_length]
            rms = np.sqrt(np.mean(frame ** 2))
            energies.append(rms)

        return np.array(energies)

    def _compute_lip_motion(
        self,
        video_path: str,
        face_bbox: Tuple[int, int, int, int],
        start_time: float,
        end_time: float,
        video_fps: float
    ) -> np.ndarray:
        """
        Compute mouth region motion using frame differencing.

        Args:
            video_path: Path to video file
            face_bbox: Face bounding box (x, y, width, height)
            start_time: Start time in seconds
            end_time: End time in seconds
            video_fps: Video frame rate

        Returns:
            Array of motion intensity values per frame
        """
        cap = cv2.VideoCapture(video_path)

        start_frame = int(start_time * video_fps)
        end_frame = int(end_time * video_fps)

        cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)

        x, y, w, h = face_bbox

        # Mouth region is bottom 40% of face
        mouth_y = y + int(h * self.MOUTH_REGION_TOP_RATIO)
        mouth_h = h - int(h * self.MOUTH_REGION_TOP_RATIO)

        prev_gray = None
        motions = []

        for frame_idx in range(start_frame, end_frame):
            ret, frame = cap.read()
            if not ret:
                break

            # Clamp coordinates to frame bounds
            frame_h, frame_w = frame.shape[:2]
            x1 = max(0, x)
            y1 = max(0, mouth_y)
            x2 = min(frame_w, x + w)
            y2 = min(frame_h, y + h)

            if x2 <= x1 or y2 <= y1:
                motions.append(0.0)
                continue

            mouth_region = frame[y1:y2, x1:x2]

            if mouth_region.size == 0:
                motions.append(0.0)
                continue

            gray = cv2.cvtColor(mouth_region, cv2.COLOR_BGR2GRAY)

            if prev_gray is None:
                prev_gray = gray
                motions.append(0.0)
                continue

            # Resize if dimensions changed
            if gray.shape != prev_gray.shape:
                prev_gray = cv2.resize(prev_gray, (gray.shape[1], gray.shape[0]))

            # Frame difference
            diff = cv2.absdiff(gray, prev_gray)
            motion = float(np.mean(diff))
            motions.append(motion)

            prev_gray = gray

        cap.release()
        return np.array(motions)

    def _normalize(self, signal: np.ndarray) -> np.ndarray:
        """Normalize signal to 0-1 range."""
        if len(signal) == 0:
            return signal

        min_val = np.min(signal)
        max_val = np.max(signal)

        if max_val - min_val < 1e-6:
            return np.zeros_like(signal)

        return (signal - min_val) / (max_val - min_val)

    def is_speaking(self, sync_score: float) -> bool:
        """
        Determine if sync score indicates active speaking.

        Args:
            sync_score: Lip sync correlation score 0-1

        Returns:
            True if score indicates the face is speaking
        """
        return sync_score >= self.MIN_SYNC_THRESHOLD

    def load_audio_from_video(self, video_path: str) -> np.ndarray:
        """
        Extract audio from video file as numpy array.

        Args:
            video_path: Path to video file

        Returns:
            Audio waveform as mono numpy array at self.sample_rate
        """
        try:
            import librosa

            audio, _ = librosa.load(video_path, sr=self.sample_rate, mono=True)
            logger.info(f"Loaded audio from video: {len(audio)} samples "
                       f"({len(audio)/self.sample_rate:.1f}s)")
            return audio

        except ImportError:
            logger.error("librosa not installed. Run: pip install librosa")
            raise
        except Exception as e:
            logger.error(f"Failed to load audio from {video_path}: {e}")
            raise
