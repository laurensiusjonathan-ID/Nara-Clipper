"""
Active speaker detection using lip sync correlation.
No diarization required - determines which face is speaking per segment.
"""

import cv2
import numpy as np
from typing import Dict, List, Optional, Tuple

from core.utils import logger


class ActiveSpeakerDetector:
    """
    Detects which face is actively speaking during speech segments.

    For Lite mode without Pyannote diarization, we use lip motion
    correlation with audio to determine the active speaker.

    Algorithm:
    1. For each Whisper segment (speech region)
    2. Get faces visible during that time
    3. Compute lip motion for each face
    4. Face with highest motion during speech = active speaker
    """

    # Mouth region is bottom 40% of face
    MOUTH_REGION_TOP_RATIO = 0.6

    # Minimum motion threshold to consider someone speaking
    MIN_MOTION_THRESHOLD = 5.0

    # Sample rate for motion analysis
    SAMPLE_FPS = 10

    def __init__(self):
        """Initialize active speaker detector."""
        logger.info("ActiveSpeakerDetector initialized (lip sync based)")

    def detect_active_speaker(
        self,
        video_path: str,
        segment: Dict,
        faces: List[Dict],
        video_fps: float = 30.0
    ) -> Dict:
        """
        Detect which face is speaking during a segment.

        Args:
            video_path: Path to video file
            segment: Speech segment {"start": float, "end": float}
            faces: List of face bboxes [{"x", "y", "w", "h"}]
            video_fps: Video frame rate

        Returns:
            {
                "active_face_index": int or None,
                "confidence": float,
                "motion_scores": [float]  # per face
            }
        """
        if not faces:
            return {
                "active_face_index": None,
                "confidence": 0.0,
                "motion_scores": []
            }

        start_time = segment.get('start', 0)
        end_time = segment.get('end', 0)

        if end_time - start_time < 0.5:
            # Segment too short for analysis
            return {
                "active_face_index": 0 if faces else None,
                "confidence": 0.5,
                "motion_scores": [0.5] * len(faces)
            }

        # Compute motion for each face
        motion_scores = []
        for face in faces:
            motion = self._compute_lip_motion(
                video_path, face, start_time, end_time, video_fps
            )
            motion_scores.append(motion)

        if not motion_scores or max(motion_scores) < self.MIN_MOTION_THRESHOLD:
            # No significant motion detected
            return {
                "active_face_index": None,
                "confidence": 0.3,
                "motion_scores": motion_scores
            }

        # Face with highest motion is likely speaking
        max_motion = max(motion_scores)
        active_index = motion_scores.index(max_motion)

        # Confidence based on how much higher the winner is
        if len(motion_scores) > 1:
            sorted_scores = sorted(motion_scores, reverse=True)
            ratio = sorted_scores[0] / (sorted_scores[1] + 0.001)
            confidence = min(1.0, ratio / 2.0)  # Ratio of 2+ = high confidence
        else:
            confidence = 0.8 if max_motion > self.MIN_MOTION_THRESHOLD else 0.5

        return {
            "active_face_index": active_index,
            "confidence": round(confidence, 2),
            "motion_scores": [round(s, 2) for s in motion_scores]
        }

    def _compute_lip_motion(
        self,
        video_path: str,
        face: Dict,
        start_time: float,
        end_time: float,
        video_fps: float
    ) -> float:
        """
        Compute average lip motion for a face during time window.

        Args:
            video_path: Path to video
            face: Face bounding box {"x", "y", "w", "h"}
            start_time: Start time in seconds
            end_time: End time in seconds
            video_fps: Video frame rate

        Returns:
            Average motion intensity (higher = more lip movement)
        """
        cap = cv2.VideoCapture(video_path)

        start_frame = int(start_time * video_fps)
        end_frame = int(end_time * video_fps)
        frame_skip = max(1, int(video_fps / self.SAMPLE_FPS))

        cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)

        x, y, w, h = face.get('x', 0), face.get('y', 0), face.get('w', 0), face.get('h', 0)

        # Mouth region
        mouth_y = y + int(h * self.MOUTH_REGION_TOP_RATIO)
        mouth_h = h - int(h * self.MOUTH_REGION_TOP_RATIO)

        prev_gray = None
        motions = []
        frame_idx = start_frame

        while frame_idx < end_frame:
            ret, frame = cap.read()
            if not ret:
                break

            if (frame_idx - start_frame) % frame_skip == 0:
                frame_h, frame_w = frame.shape[:2]

                # Clamp coordinates
                x1 = max(0, x)
                y1 = max(0, mouth_y)
                x2 = min(frame_w, x + w)
                y2 = min(frame_h, y + h)

                if x2 > x1 and y2 > y1:
                    mouth_region = frame[y1:y2, x1:x2]

                    if mouth_region.size > 0:
                        gray = cv2.cvtColor(mouth_region, cv2.COLOR_BGR2GRAY)

                        if prev_gray is not None:
                            if gray.shape == prev_gray.shape:
                                diff = cv2.absdiff(gray, prev_gray)
                                motion = float(np.mean(diff))
                                motions.append(motion)

                        prev_gray = gray

            frame_idx += 1

        cap.release()

        return np.mean(motions) if motions else 0.0

    def get_active_face_per_segment(
        self,
        video_path: str,
        speech_regions: List[Dict],
        face_data: Dict,
        video_fps: float = 30.0
    ) -> List[Dict]:
        """
        Determine active speaker for each speech region.

        Args:
            video_path: Path to video
            speech_regions: From VADTracker.get_speech_regions()
            face_data: From SimpleFaceDetector.detect_positions()
            video_fps: Video frame rate

        Returns:
            List of active speaker info per segment
        """
        results = []

        for region in speech_regions:
            # Get faces visible during this region
            mid_time = (region['start'] + region['end']) / 2
            faces = self._get_faces_near_time(face_data, mid_time)

            # Detect active speaker
            active = self.detect_active_speaker(
                video_path, region, faces, video_fps
            )

            results.append({
                "start": region['start'],
                "end": region['end'],
                "text": region.get('text', ''),
                "active_face_index": active['active_face_index'],
                "confidence": active['confidence'],
                "faces": faces
            })

        logger.info(f"Active speaker detection: {len(results)} segments processed")
        return results

    def _get_faces_near_time(
        self,
        face_data: Dict,
        timestamp: float,
        tolerance: float = 0.5
    ) -> List[Dict]:
        """Get faces detected near a timestamp."""
        for pos in face_data.get('positions', []):
            if abs(pos['timestamp'] - timestamp) <= tolerance:
                return pos.get('faces', [])
        return []
