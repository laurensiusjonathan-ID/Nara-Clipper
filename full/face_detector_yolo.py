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
from core.utils import logger

class FaceDetector:
    """Service for detecting faces in videos using YOLOv8"""

    # Minimum face size to filter out logos/thumbnails/PiP windows
    # Real faces in 1080p video should be at least 100x100 pixels
    MIN_FACE_WIDTH = 100
    MIN_FACE_HEIGHT = 100

    # Lower threshold for wide shots (faces appear smaller when zoomed out)
    MIN_FACE_WIDTH_WIDE = 80
    MIN_FACE_HEIGHT_WIDE = 80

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

    def detect_positions(self, video_path: str, sample_frames: int = 50) -> Dict:
        """
        Detect face positions at sampled frames throughout the video.
        Uses direct frame seeking for fast processing.

        Args:
            video_path: Path to video file
            sample_frames: Number of frames to sample for face detection

        Returns:
            Dictionary containing face positions and clustering data

        Raises:
            FileNotFoundError: If video file doesn't exist
        """
        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        self._load_model()

        logger.info(f"Detecting faces in video: {video_path}")
        logger.info(f"Sampling {sample_frames} frames (direct seek)")

        cap = cv2.VideoCapture(video_path)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

        # Calculate target frame positions (evenly distributed)
        if total_frames <= sample_frames:
            target_frames = list(range(total_frames))
        else:
            step = total_frames / sample_frames
            target_frames = [int(i * step) for i in range(sample_frames)]

        face_positions = []
        wide_shot_frames = 0
        close_up_frames = 0

        try:
            for target_frame in target_frames:
                # Direct seek to target frame (fast!)
                cap.set(cv2.CAP_PROP_POS_FRAMES, target_frame)
                ret, frame = cap.read()
                if not ret:
                    continue

                results = self.model(frame, verbose=False)

                if results and len(results) > 0 and results[0].boxes is not None:
                    boxes = results[0].boxes
                    num_faces = len(boxes)

                    if num_faces > 0:
                        # PASS 1: Detect faces with LOW threshold (for wide shot detection)
                        faces_low_threshold = []
                        for i in range(num_faces):
                            box = boxes.xyxy[i].cpu().numpy()
                            w = box[2] - box[0]
                            h = box[3] - box[1]
                            if w >= self.MIN_FACE_WIDTH_WIDE and h >= self.MIN_FACE_HEIGHT_WIDE:
                                faces_low_threshold.append((i, w, h))

                        # PASS 2: Adaptive threshold based on face count
                        is_wide_shot_frame = len(faces_low_threshold) >= 2

                        if is_wide_shot_frame:
                            wide_shot_frames += 1
                            valid_indices = [f[0] for f in faces_low_threshold]
                        else:
                            if len(faces_low_threshold) == 1:
                                close_up_frames += 1
                            # Close-up: re-filter with HIGH threshold
                            valid_indices = [
                                f[0] for f in faces_low_threshold
                                if f[1] >= self.MIN_FACE_WIDTH and f[2] >= self.MIN_FACE_HEIGHT
                            ]

                        if valid_indices:
                            valid_confidences = [boxes.conf[i].cpu().numpy() for i in valid_indices]
                            best_valid_idx = valid_indices[np.argmax(valid_confidences)]
                            best_box = boxes.xyxy[best_valid_idx].cpu().numpy()

                            x1, y1, x2, y2 = best_box
                            width = x2 - x1
                            height = y2 - y1
                            center_x = (x1 + x2) / 2
                            center_y = (y1 + y2) / 2

                            face_positions.append({
                                "frame": target_frame,
                                "x": float(x1),
                                "y": float(y1),
                                "width": float(width),
                                "height": float(height),
                                "center_x": float(center_x),
                                "center_y": float(center_y),
                                "confidence": float(valid_confidences[np.argmax(valid_confidences)]),
                                "num_faces_in_frame": len(valid_indices)
                            })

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

            # Cluster face X positions to identify distinct speaker locations
            face_clusters = self._cluster_face_x_positions(centers_x)
        else:
            # Default to video center if no faces detected
            cap = cv2.VideoCapture(video_path)
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            cap.release()
            avg_center_x = width / 2
            avg_center_y = height / 2
            face_clusters = []
            wide_shot_frames = 0
            close_up_frames = 0
            logger.warning("No faces detected, using video center as fallback")

        # Determine dominant frame type
        total_analyzed = wide_shot_frames + close_up_frames
        if total_analyzed > 0:
            wide_shot_ratio = wide_shot_frames / total_analyzed
        else:
            wide_shot_ratio = 0.0

        # Majority rule: if >50% frames are wide shots, treat as multi-speaker
        is_mostly_wide_shot = wide_shot_ratio > 0.5

        result = {
            "positions": face_positions,
            "average_center_x": float(avg_center_x),
            "average_center_y": float(avg_center_y),
            "face_clusters": face_clusters,
            "wide_shot_frames": wide_shot_frames,
            "close_up_frames": close_up_frames,
            "wide_shot_ratio": round(wide_shot_ratio, 2),
            "is_mostly_wide_shot": is_mostly_wide_shot
        }

        logger.info(f"Face detection complete. Detected {len(face_positions)} face instances")
        logger.info(f"Frame types: {wide_shot_frames} wide-shot, {close_up_frames} close-up ({wide_shot_ratio*100:.0f}% wide)")
        logger.info(f"Average face center: ({avg_center_x:.1f}, {avg_center_y:.1f})")
        if face_clusters:
            logger.info(f"Face clusters detected: {[f'{x:.0f}' for x in face_clusters]}")

        return result

    def _cluster_face_x_positions(
        self,
        x_positions: List[float],
        cluster_threshold: float = 200.0
    ) -> List[float]:
        """
        Cluster face X positions to find distinct speaker locations.

        For podcast/interview videos with 2 speakers on left/right sides,
        this identifies the distinct face positions to avoid cropping to blank center.

        Args:
            x_positions: List of face center X coordinates
            cluster_threshold: Minimum X distance between clusters

        Returns:
            List of cluster center X positions, sorted left to right
        """
        if not x_positions:
            return []

        # Simple clustering: sort positions and group nearby ones
        sorted_x = sorted(x_positions)
        clusters = []
        current_cluster = [sorted_x[0]]

        for x in sorted_x[1:]:
            if x - current_cluster[-1] < cluster_threshold:
                # Same cluster
                current_cluster.append(x)
            else:
                # New cluster
                clusters.append(float(np.median(current_cluster)))
                current_cluster = [x]

        # Add last cluster
        if current_cluster:
            clusters.append(float(np.median(current_cluster)))

        return clusters

    def detect_scene_cuts(self, video_path: str, threshold: float = 3.0) -> List[Dict]:
        """
        Detect scene cuts in video using PySceneDetect for frame-accurate transitions.

        Uses AdaptiveDetector which is better at handling fast motion and
        provides more accurate cut detection than simple threshold-based methods.

        Args:
            video_path: Path to video file
            threshold: Scene change detection threshold (lower = more sensitive)
                      Default 3.0 works well for hard cuts

        Returns:
            List of scene dictionaries:
            [
                {
                    "scene_num": 1,
                    "start_frame": 0,
                    "end_frame": 74,
                    "start_time": 0.0,
                    "end_time": 2.96,
                    "duration": 2.96
                },
                ...
            ]
        """
        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        try:
            from scenedetect import detect, AdaptiveDetector, open_video
        except ImportError:
            logger.error("PySceneDetect not installed. Run: pip install scenedetect[opencv]")
            raise

        logger.info(f"Detecting scene cuts in: {video_path}")
        logger.info(f"Using AdaptiveDetector with threshold={threshold}")

        # Get video info
        video = open_video(video_path)
        fps = video.frame_rate

        # Detect scenes using AdaptiveDetector (best for hard cuts)
        scene_list = detect(video_path, AdaptiveDetector(
            adaptive_threshold=threshold,
            min_scene_len=15  # Minimum 15 frames (~0.5s at 30fps)
        ))

        scenes = []
        for i, (start, end) in enumerate(scene_list):
            scenes.append({
                "scene_num": i + 1,
                "start_frame": start.get_frames(),
                "end_frame": end.get_frames() - 1,
                "start_time": start.get_seconds(),
                "end_time": end.get_seconds(),
                "duration": end.get_seconds() - start.get_seconds()
            })

        # Fallback: If no scene cuts detected, create single scene for entire video
        # This ensures face detection still runs for proper centering
        if not scenes:
            total_frames = int(video.duration.get_frames())
            total_seconds = video.duration.get_seconds()
            scenes.append({
                "scene_num": 1,
                "start_frame": 0,
                "end_frame": total_frames - 1,
                "start_time": 0.0,
                "end_time": total_seconds,
                "duration": total_seconds
            })
            logger.info(f"No scene cuts detected, created single scene (0-{total_seconds:.2f}s)")

        logger.info(f"Detected {len(scenes)} scenes")
        for s in scenes[:10]:  # Log first 10
            logger.info(f"  Scene {s['scene_num']}: {s['start_time']:.2f}s - {s['end_time']:.2f}s ({s['duration']:.2f}s)")

        if len(scenes) > 10:
            logger.info(f"  ... and {len(scenes) - 10} more scenes")

        return scenes

    def detect_faces_per_scene(
        self,
        video_path: str,
        scenes: List[Dict],
        samples_per_scene: int = 3
    ) -> List[Dict]:
        """
        Detect faces within each scene to determine if it's wide-shot or close-up.

        Instead of sampling uniformly across the whole video, this samples
        within each detected scene for more accurate per-scene classification.

        Args:
            video_path: Path to video file
            scenes: List of scene dictionaries from detect_scene_cuts()
            samples_per_scene: Number of frames to sample per scene

        Returns:
            Enhanced scene list with face data:
            [
                {
                    ...scene data...,
                    "is_wide_shot": True/False,
                    "avg_face_count": 1.5,
                    "face_x": 529.0  # Primary face X position
                },
                ...
            ]
        """
        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        self._load_model()

        cap = cv2.VideoCapture(video_path)
        fps = cap.get(cv2.CAP_PROP_FPS)
        video_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))

        logger.info(f"Analyzing faces per scene ({samples_per_scene} samples each)")

        enhanced_scenes = []

        for scene in scenes:
            start_frame = scene["start_frame"]
            end_frame = scene["end_frame"]
            scene_frames = end_frame - start_frame + 1

            # Calculate sample positions within this scene
            if scene_frames <= samples_per_scene:
                sample_frames = list(range(start_frame, end_frame + 1))
            else:
                step = scene_frames // samples_per_scene
                sample_frames = [start_frame + i * step for i in range(samples_per_scene)]

            face_counts = []
            face_x_positions = []
            left_face_positions = []
            right_face_positions = []
            center_threshold = video_width / 2

            for frame_num in sample_frames:
                cap.set(cv2.CAP_PROP_POS_FRAMES, frame_num)
                ret, frame = cap.read()
                if not ret:
                    continue

                results = self.model(frame, verbose=False)

                if results and len(results) > 0 and results[0].boxes is not None:
                    boxes = results[0].boxes
                    num_faces = len(boxes)

                    if num_faces > 0:
                        # PASS 1: Detect faces with LOW threshold (for wide shot detection)
                        faces_low_threshold = []
                        for i in range(num_faces):
                            box = boxes.xyxy[i].cpu().numpy()
                            w = box[2] - box[0]
                            h = box[3] - box[1]
                            if w >= self.MIN_FACE_WIDTH_WIDE and h >= self.MIN_FACE_HEIGHT_WIDE:
                                center_x = (box[0] + box[2]) / 2
                                conf = boxes.conf[i].cpu().numpy()
                                faces_low_threshold.append((i, box, center_x, conf, w, h))

                        # PASS 2: Adaptive threshold based on face count
                        is_wide_shot_frame = len(faces_low_threshold) >= 2

                        if is_wide_shot_frame:
                            # Wide shot: use all faces from low threshold
                            valid_faces = [(f[0], f[1], f[2], f[3]) for f in faces_low_threshold]
                        else:
                            # Close-up: re-filter with HIGH threshold
                            valid_faces = [
                                (f[0], f[1], f[2], f[3]) for f in faces_low_threshold
                                if f[4] >= self.MIN_FACE_WIDTH and f[5] >= self.MIN_FACE_HEIGHT
                            ]

                        num_valid_faces = len(valid_faces)
                        face_counts.append(num_valid_faces)

                        if num_valid_faces > 0:
                            # Classify faces as left or right
                            for _, box, center_x, _ in valid_faces:
                                if center_x < center_threshold:
                                    left_face_positions.append(center_x)
                                else:
                                    right_face_positions.append(center_x)

                            # Get highest confidence valid face
                            best_face = max(valid_faces, key=lambda x: x[3])
                            face_x_positions.append(best_face[2])
                else:
                    face_counts.append(0)

            # Determine scene type
            avg_face_count = np.mean(face_counts) if face_counts else 0
            is_wide_shot = avg_face_count >= 1.5  # 1.5+ average = likely 2 faces

            # Determine face X positions
            if face_x_positions:
                face_x = float(np.median(face_x_positions))
            else:
                face_x = video_width / 2

            # Calculate left and right face positions for wide shots
            left_face_x = float(np.median(left_face_positions)) if left_face_positions else None
            right_face_x = float(np.median(right_face_positions)) if right_face_positions else None

            enhanced_scene = {
                **scene,
                "is_wide_shot": bool(is_wide_shot),
                "avg_face_count": round(float(avg_face_count), 2),
                "face_x": float(face_x),
                "left_face_x": left_face_x,
                "right_face_x": right_face_x
            }
            enhanced_scenes.append(enhanced_scene)

            scene_type = "WIDE" if is_wide_shot else "CLOSE"
            logger.debug(f"  Scene {scene['scene_num']}: {scene_type} (avg {avg_face_count:.1f} faces, x={face_x:.0f})")

        cap.release()

        # Summary
        wide_count = sum(1 for s in enhanced_scenes if s["is_wide_shot"])
        close_count = len(enhanced_scenes) - wide_count
        logger.info(f"Scene analysis complete: {wide_count} wide-shot, {close_count} close-up")

        return enhanced_scenes

    def get_face_bbox_at_time(
        self,
        video_path: str,
        timestamp: float,
        expected_side: str = None
    ) -> "Optional[tuple]":
        """
        Get precise face bounding box at a specific timestamp.

        Args:
            video_path: Path to video file
            timestamp: Time in seconds
            expected_side: "LEFT" or "RIGHT" to filter by position

        Returns:
            (x, y, width, height) or None
        """
        self._load_model()

        cap = cv2.VideoCapture(video_path)
        fps = cap.get(cv2.CAP_PROP_FPS)
        video_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))

        target_frame = int(timestamp * fps)
        cap.set(cv2.CAP_PROP_POS_FRAMES, target_frame)

        ret, frame = cap.read()
        cap.release()

        if not ret:
            return None

        results = self.model(frame, verbose=False)

        if not results or len(results) == 0 or results[0].boxes is None:
            return None

        boxes = results[0].boxes
        center_threshold = video_width / 2

        best_box = None
        best_conf = 0

        for i in range(len(boxes)):
            box = boxes.xyxy[i].cpu().numpy()
            conf = float(boxes.conf[i].cpu().numpy())

            x1, y1, x2, y2 = box
            center_x = (x1 + x2) / 2
            width = x2 - x1
            height = y2 - y1

            # Filter by minimum size
            if width < self.MIN_FACE_WIDTH_WIDE or height < self.MIN_FACE_HEIGHT_WIDE:
                continue

            # Filter by side if specified
            if expected_side == "LEFT" and center_x > center_threshold:
                continue
            if expected_side == "RIGHT" and center_x < center_threshold:
                continue

            if conf > best_conf:
                best_conf = conf
                best_box = (int(x1), int(y1), int(width), int(height))

        return best_box
