"""
Lightweight face detection using MediaPipe or Haar cascade.
No GPU required - runs on CPU efficiently.
"""

import cv2
import numpy as np
from typing import Dict, List, Optional
from pathlib import Path

from core.utils import logger


class SimpleFaceDetector:
    """
    Lightweight face detection for Lite mode.

    Supports two backends:
    - MediaPipe: More accurate, slightly slower
    - Haar: Fastest, lower accuracy

    Optimized for podcast/interview videos with 1-2 speakers.
    """

    # Minimum face size to filter noise
    MIN_FACE_WIDTH = 80
    MIN_FACE_HEIGHT = 80

    def __init__(self, method: str = "mediapipe"):
        """
        Initialize face detector.

        Args:
            method: Detection method - "mediapipe" or "haar"
        """
        self.method = method
        self.detector = None
        self._load_detector()
        logger.info(f"SimpleFaceDetector initialized (method: {method})")

    def _load_detector(self):
        """Load the appropriate face detector."""
        if self.method == "mediapipe":
            try:
                import mediapipe as mp
                self.mp_face = mp.solutions.face_detection
                self.detector = self.mp_face.FaceDetection(
                    model_selection=1,  # Full range model (better for various distances)
                    min_detection_confidence=0.5
                )
            except ImportError:
                logger.warning("MediaPipe not available, falling back to Haar cascade")
                self.method = "haar"
                self._load_haar()
        else:
            self._load_haar()

    def _load_haar(self):
        """Load Haar cascade detector."""
        self.detector = cv2.CascadeClassifier(
            cv2.data.haarcascades + 'haarcascade_frontalface_default.xml'
        )

    def detect_positions(
        self,
        video_path: str,
        sample_fps: float = 1.0,
        max_frames: int = 300
    ) -> Dict:
        """
        Detect face positions throughout video.

        Args:
            video_path: Path to video file
            sample_fps: Frames per second to sample (default: 1 fps)
            max_frames: Maximum frames to analyze

        Returns:
            {
                "video_path": str,
                "video_width": int,
                "video_height": int,
                "video_fps": float,
                "positions": [
                    {
                        "timestamp": float,
                        "frame_number": int,
                        "faces": [{"x": int, "y": int, "w": int, "h": int, "confidence": float}]
                    }
                ]
            }
        """
        logger.info(f"Detecting faces in: {video_path}")

        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise RuntimeError(f"Cannot open video: {video_path}")

        video_fps = cap.get(cv2.CAP_PROP_FPS)
        video_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        video_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

        # Calculate frame skip interval
        frame_interval = max(1, int(video_fps / sample_fps))

        positions = []
        frame_count = 0
        analyzed_count = 0

        while True:
            ret, frame = cap.read()
            if not ret:
                break

            if frame_count % frame_interval == 0 and analyzed_count < max_frames:
                timestamp = frame_count / video_fps
                faces = self._detect_faces_in_frame(frame)

                positions.append({
                    "timestamp": round(timestamp, 2),
                    "frame_number": frame_count,
                    "faces": faces
                })

                analyzed_count += 1

                if analyzed_count % 50 == 0:
                    logger.debug(f"Analyzed {analyzed_count} frames...")

            frame_count += 1

        cap.release()

        # Compute dominant positions (for speaker layout detection)
        dominant = self._compute_dominant_positions(positions, video_width)

        result = {
            "video_path": video_path,
            "video_width": video_width,
            "video_height": video_height,
            "video_fps": video_fps,
            "positions": positions,
            "dominant_positions": dominant
        }

        logger.info(f"Face detection complete: {analyzed_count} frames analyzed, "
                   f"{len(dominant)} dominant positions found")

        return result

    def _detect_faces_in_frame(self, frame: np.ndarray) -> List[Dict]:
        """Detect faces in a single frame."""
        if self.method == "mediapipe":
            return self._detect_mediapipe(frame)
        else:
            return self._detect_haar(frame)

    def _detect_mediapipe(self, frame: np.ndarray) -> List[Dict]:
        """Detect faces using MediaPipe."""
        rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        results = self.detector.process(rgb_frame)

        faces = []
        if results.detections:
            h, w = frame.shape[:2]
            for detection in results.detections:
                bbox = detection.location_data.relative_bounding_box

                x = int(bbox.xmin * w)
                y = int(bbox.ymin * h)
                face_w = int(bbox.width * w)
                face_h = int(bbox.height * h)

                # Filter small faces
                if face_w >= self.MIN_FACE_WIDTH and face_h >= self.MIN_FACE_HEIGHT:
                    faces.append({
                        "x": max(0, x),
                        "y": max(0, y),
                        "w": face_w,
                        "h": face_h,
                        "confidence": round(detection.score[0], 2)
                    })

        return faces

    def _detect_haar(self, frame: np.ndarray) -> List[Dict]:
        """Detect faces using Haar cascade."""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        detections = self.detector.detectMultiScale(
            gray,
            scaleFactor=1.1,
            minNeighbors=5,
            minSize=(self.MIN_FACE_WIDTH, self.MIN_FACE_HEIGHT)
        )

        faces = []
        for (x, y, w, h) in detections:
            faces.append({
                "x": int(x),
                "y": int(y),
                "w": int(w),
                "h": int(h),
                "confidence": 0.8  # Haar doesn't provide confidence
            })

        return faces

    def _compute_dominant_positions(
        self,
        positions: List[Dict],
        video_width: int
    ) -> List[Dict]:
        """
        Compute dominant face positions (for layout detection).

        Clusters faces into left/center/right regions.
        """
        # Collect all face center X positions
        face_centers = []
        for pos in positions:
            for face in pos.get('faces', []):
                center_x = face['x'] + face['w'] // 2
                face_centers.append(center_x)

        if not face_centers:
            return []

        # Simple clustering: left third, center third, right third
        left_threshold = video_width / 3
        right_threshold = video_width * 2 / 3

        left_count = sum(1 for x in face_centers if x < left_threshold)
        center_count = sum(1 for x in face_centers if left_threshold <= x < right_threshold)
        right_count = sum(1 for x in face_centers if x >= right_threshold)

        total = len(face_centers)
        dominant = []

        if left_count > total * 0.1:
            avg_x = np.mean([x for x in face_centers if x < left_threshold])
            dominant.append({
                "region": "LEFT",
                "center_x": int(avg_x),
                "frequency": round(left_count / total, 2)
            })

        if center_count > total * 0.1:
            avg_x = np.mean([x for x in face_centers if left_threshold <= x < right_threshold])
            dominant.append({
                "region": "CENTER",
                "center_x": int(avg_x),
                "frequency": round(center_count / total, 2)
            })

        if right_count > total * 0.1:
            avg_x = np.mean([x for x in face_centers if x >= right_threshold])
            dominant.append({
                "region": "RIGHT",
                "center_x": int(avg_x),
                "frequency": round(right_count / total, 2)
            })

        return dominant

    def get_faces_at_time(
        self,
        face_data: Dict,
        timestamp: float,
        tolerance: float = 0.5
    ) -> List[Dict]:
        """
        Get faces near a specific timestamp.

        Args:
            face_data: Result from detect_positions()
            timestamp: Time in seconds
            tolerance: Time window to search

        Returns:
            List of face bounding boxes
        """
        for pos in face_data.get('positions', []):
            if abs(pos['timestamp'] - timestamp) <= tolerance:
                return pos.get('faces', [])
        return []
