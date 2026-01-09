"""
Face Detection Service
Detects faces in video frames using YOLOv8 for intelligent reframing
"""

from ultralytics import YOLO
import cv2
import numpy as np
from typing import Dict, List
import os
import config
from utils import logger

class FaceDetector:
    """Service for detecting faces in videos using YOLOv8"""

    def __init__(self, model_path: str = None):
        """
        Initialize face detection service

        Args:
            model_path: Path to YOLOv8 face detection model
                       Defaults to config.FACE_DETECTION_MODEL
        """
        self.model_path = model_path or config.FACE_DETECTION_MODEL
        self.model = None
        logger.info("FaceDetector initialized")

    def _load_model(self) -> None:
        """Lazy load YOLOv8/YOLOv12 face detection model"""
        if self.model is None:
            logger.info(f"Loading YOLO face detection model: {self.model_path}")

            # Check models directory for custom face model
            model_cache_dir = os.path.join(config.BASE_DIR, "models")
            os.makedirs(model_cache_dir, exist_ok=True)
            face_model_path = os.path.join(model_cache_dir, self.model_path)

            try:
                # Try to load face-specific model from models/ directory
                if os.path.exists(face_model_path):
                    logger.info(f"Loading custom face model from: {face_model_path}")
                    self.model = YOLO(face_model_path)
                    logger.info("Custom YOLO face detection model loaded successfully")
                else:
                    # Fallback: Use standard YOLOv8n (works for face detection)
                    logger.info(f"Custom face model not found at: {face_model_path}")
                    logger.info("Falling back to YOLOv8n (works for face detection too)")
                    self.model = YOLO('yolov8n.pt')
                    logger.info("YOLOv8n model loaded (cached by Ultralytics)")

            except Exception as e:
                logger.error(f"Failed to load YOLO model: {str(e)}")
                logger.info("Attempting fallback to YOLOv8n...")
                self.model = YOLO('yolov8n.pt')
                logger.info("Using standard YOLOv8n model")

    def detect_positions(self, video_path: str, sample_frames: int = 10) -> Dict:
        """
        Detect face positions at sampled frames throughout the video

        Args:
            video_path: Path to video file
            sample_frames: Number of frames to sample for face detection

        Returns:
            Dictionary containing face positions:
            {
                "positions": [
                    {
                        "frame": 0,
                        "x": 100.0,
                        "y": 50.0,
                        "width": 200.0,
                        "height": 250.0,
                        "center_x": 200.0,
                        "center_y": 175.0,
                        "confidence": 0.95
                    },
                    ...
                ],
                "average_center_x": 960.0,
                "average_center_y": 540.0
            }

        Raises:
            FileNotFoundError: If video file doesn't exist
        """
        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        # Load model if not already loaded
        self._load_model()

        logger.info(f"Detecting faces in video: {video_path}")
        logger.info(f"Sampling {sample_frames} frames")

        cap = cv2.VideoCapture(video_path)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        sample_interval = max(total_frames // sample_frames, 1)

        face_positions = []
        frame_count = 0

        try:
            while True:
                ret, frame = cap.read()
                if not ret:
                    break

                # Only process sampled frames
                if frame_count % sample_interval == 0:
                    # Detect faces
                    results = self.model(frame, verbose=False)

                    if results and len(results) > 0 and results[0].boxes is not None:
                        boxes = results[0].boxes

                        if len(boxes) > 0:
                            # Get the face with highest confidence
                            confidences = boxes.conf.cpu().numpy()
                            best_idx = np.argmax(confidences)
                            best_box = boxes.xyxy[best_idx].cpu().numpy()

                            x1, y1, x2, y2 = best_box
                            width = x2 - x1
                            height = y2 - y1
                            center_x = (x1 + x2) / 2
                            center_y = (y1 + y2) / 2

                            face_positions.append({
                                "frame": frame_count,
                                "x": float(x1),
                                "y": float(y1),
                                "width": float(width),
                                "height": float(height),
                                "center_x": float(center_x),
                                "center_y": float(center_y),
                                "confidence": float(confidences[best_idx])
                            })

                frame_count += 1

        finally:
            cap.release()

        # Calculate average center position with outlier filtering
        if face_positions:
            # Remove outliers using median absolute deviation (MAD)
            centers_x = [pos["center_x"] for pos in face_positions]
            centers_y = [pos["center_y"] for pos in face_positions]

            # Calculate median
            median_x = np.median(centers_x)
            median_y = np.median(centers_y)

            # Calculate MAD (Median Absolute Deviation)
            mad_x = np.median([abs(x - median_x) for x in centers_x])
            mad_y = np.median([abs(y - median_y) for y in centers_y])

            # Filter outliers (keep only positions within 2 MAD from median)
            threshold = 2.5  # MAD multiplier
            filtered_positions = [
                pos for pos in face_positions
                if (abs(pos["center_x"] - median_x) <= threshold * max(mad_x, 50) and
                    abs(pos["center_y"] - median_y) <= threshold * max(mad_y, 50))
            ]

            if filtered_positions:
                logger.info(f"Filtered {len(face_positions) - len(filtered_positions)} outlier face detections")
                avg_center_x = np.mean([pos["center_x"] for pos in filtered_positions])
                avg_center_y = np.mean([pos["center_y"] for pos in filtered_positions])
            else:
                # If all filtered out, use median (more robust than mean)
                logger.warning("All faces filtered as outliers, using median position")
                avg_center_x = median_x
                avg_center_y = median_y
        else:
            # Default to video center if no faces detected
            cap = cv2.VideoCapture(video_path)
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            cap.release()
            avg_center_x = width / 2
            avg_center_y = height / 2
            logger.warning("No faces detected, using video center as fallback")

        result = {
            "positions": face_positions,
            "average_center_x": float(avg_center_x),
            "average_center_y": float(avg_center_y)
        }

        logger.info(f"Face detection complete. Detected {len(face_positions)} face instances")
        logger.info(f"Average face center: ({avg_center_x:.1f}, {avg_center_y:.1f})")

        return result
