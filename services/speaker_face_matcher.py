"""
Speaker-Face Matcher Service
Maps Pyannote speaker labels to physical screen positions using YOLO face data
"""

from typing import Dict, List, Optional, Tuple
import numpy as np
from utils import logger


class SpeakerFaceMatcher:
    """
    Maps speaker labels (from Pyannote) to screen positions (from YOLO face detection).

    For podcast/interview videos with 2 speakers on left/right sides,
    this determines which speaker corresponds to which screen region.
    """

    def __init__(self, video_width: int = 1920):
        """
        Initialize matcher.

        Args:
            video_width: Width of source video in pixels
        """
        self.video_width = video_width
        self.speaker_positions: Dict[str, Dict] = {}
        self.face_cluster_centers: List[float] = []  # Dominant face positions
        logger.info("SpeakerFaceMatcher initialized")

    def build_mapping(
        self,
        speaker_segments: List[Dict],
        face_positions: List[Dict],
        video_fps: float = 30.0
    ) -> Dict[str, Dict]:
        """
        Build mapping between speaker labels and screen positions.

        Algorithm:
        1. Divide screen into left/right regions
        2. For each speaker, find which region has more face detections
           during their speaking segments
        3. Assign speakers to regions

        Args:
            speaker_segments: List of {start, end, speaker} from Pyannote
            face_positions: List of {frame, center_x, ...} from YOLO
            video_fps: Video frame rate for time-to-frame conversion

        Returns:
            Dict mapping speaker names to positions:
            {
                "Speaker 1": {"region": "left", "avg_x": 480},
                "Speaker 2": {"region": "right", "avg_x": 1440}
            }
        """
        if not speaker_segments or not face_positions:
            logger.warning("No speaker segments or face positions available")
            return self._default_center_mapping()

        # Get unique speakers
        speakers = list(set(seg["speaker"] for seg in speaker_segments))
        logger.info(f"Building mapping for {len(speakers)} speakers: {speakers}")

        if len(speakers) == 1:
            # Single speaker - use average face position
            return self._single_speaker_mapping(speakers[0], face_positions)

        # First, check if video is already zoomed/cropped
        # by analyzing face cluster spread
        clusters = self._cluster_face_positions(face_positions)

        if len(clusters) >= 2:
            cluster_spread = max(clusters) - min(clusters)
            if cluster_spread < 300:
                # Face clusters too close - video is likely already zoomed
                logger.warning(f"Face clusters too close ({cluster_spread:.0f}px spread) - video may be pre-zoomed")
                logger.warning("Falling back to single-position mapping (no speaker tracking)")
                avg_x = np.mean(clusters)
                self.face_cluster_centers = [float(avg_x)]
                result = {}
                for speaker in speakers:
                    result[speaker] = {"region": "center", "avg_x": float(avg_x)}
                self.speaker_positions = result
                return result

        # Multiple speakers with good spread - use spatial clustering
        return self._multi_speaker_mapping(
            speakers, speaker_segments, face_positions, video_fps
        )

    def _default_center_mapping(self) -> Dict[str, Dict]:
        """Return center position when no data available"""
        center_x = self.video_width / 2
        return {
            "default": {"region": "center", "avg_x": center_x}
        }

    def _single_speaker_mapping(
        self,
        speaker: str,
        face_positions: List[Dict]
    ) -> Dict[str, Dict]:
        """Handle single speaker case"""
        if face_positions:
            avg_x = np.mean([pos["center_x"] for pos in face_positions])
            # Store face cluster for fallback
            self.face_cluster_centers = [float(avg_x)]
        else:
            avg_x = self.video_width / 2

        region = self._get_region(avg_x)
        logger.info(f"Single speaker '{speaker}' mapped to {region} (x={avg_x:.0f})")

        return {
            speaker: {"region": region, "avg_x": float(avg_x)}
        }

    def _cluster_face_positions(
        self,
        face_positions: List[Dict],
        cluster_threshold: float = 200.0
    ) -> List[float]:
        """
        Cluster face X positions to find distinct speaker locations.

        For podcast/interview videos, this typically finds 2 clusters (left/right).

        Args:
            face_positions: List of face detection results
            cluster_threshold: Minimum X distance between clusters

        Returns:
            List of cluster center X positions, sorted left to right
        """
        if not face_positions:
            return []

        # Extract all X positions
        x_positions = [pos["center_x"] for pos in face_positions]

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
                clusters.append(np.median(current_cluster))
                current_cluster = [x]

        # Add last cluster
        if current_cluster:
            clusters.append(np.median(current_cluster))

        logger.info(f"Found {len(clusters)} face clusters at X positions: {[f'{x:.0f}' for x in clusters]}")
        return clusters

    def _multi_speaker_mapping(
        self,
        speakers: List[str],
        speaker_segments: List[Dict],
        face_positions: List[Dict],
        video_fps: float
    ) -> Dict[str, Dict]:
        """
        Map multiple speakers to screen regions.

        Strategy:
        1. First find face clusters (distinct screen positions)
        2. Build a frame-indexed lookup for face positions
        3. For each speaker, collect face X positions during their speaking time
        4. Map speakers without data to nearest face cluster (not center)
        """
        # First, find face clusters for fallback
        self.face_cluster_centers = self._cluster_face_positions(face_positions)

        # Build frame lookup for face positions
        frame_to_face = {}
        for pos in face_positions:
            frame = pos["frame"]
            if frame not in frame_to_face:
                frame_to_face[frame] = []
            frame_to_face[frame].append(pos)

        # Collect X positions for each speaker during their speaking segments
        speaker_x_positions: Dict[str, List[float]] = {s: [] for s in speakers}

        for segment in speaker_segments:
            speaker = segment["speaker"]
            start_frame = int(segment["start"] * video_fps)
            end_frame = int(segment["end"] * video_fps)

            # Find face positions during this segment
            for frame in range(start_frame, end_frame + 1):
                if frame in frame_to_face:
                    # Take the most confident face or first face
                    faces = frame_to_face[frame]
                    if faces:
                        # Use the face position (could be multiple faces)
                        for face in faces:
                            speaker_x_positions[speaker].append(face["center_x"])

        # Calculate median X for each speaker
        speaker_medians = []
        for speaker in speakers:
            positions = speaker_x_positions[speaker]
            if positions:
                median_x = np.median(positions)
                has_data = True
            else:
                # No face data for this speaker - use nearest face cluster, not center
                median_x = self._get_nearest_cluster_x(self.video_width / 2)
                has_data = False
                logger.warning(f"Speaker '{speaker}' has no face data, using fallback x={median_x:.0f}")
            speaker_medians.append((speaker, median_x, has_data))

        # Sort by X position (leftmost first)
        speaker_medians.sort(key=lambda x: x[1])

        # Assign regions - map to face clusters if available
        result = {}
        if self.face_cluster_centers and len(self.face_cluster_centers) >= 2:
            # Use actual face clusters for left/right positions
            left_x = min(self.face_cluster_centers)
            right_x = max(self.face_cluster_centers)

            for i, (speaker, median_x, has_data) in enumerate(speaker_medians):
                # Snap to nearest face cluster
                snapped_x = self._get_nearest_cluster_x(median_x)

                if snapped_x <= left_x + 100:  # Within tolerance of left cluster
                    region = "left"
                elif snapped_x >= right_x - 100:  # Within tolerance of right cluster
                    region = "right"
                else:
                    region = self._get_region(snapped_x)

                result[speaker] = {
                    "region": region,
                    "avg_x": float(snapped_x)  # Use snapped position
                }
                logger.info(f"Speaker '{speaker}' mapped to {region} (x={snapped_x:.0f}, raw={median_x:.0f})")
        else:
            # Fallback: divide speakers by relative position
            for i, (speaker, median_x, has_data) in enumerate(speaker_medians):
                if len(speaker_medians) == 2:
                    region = "left" if i == 0 else "right"
                else:
                    region = self._get_region(median_x)

                result[speaker] = {
                    "region": region,
                    "avg_x": float(median_x)
                }
                logger.info(f"Speaker '{speaker}' mapped to {region} (x={median_x:.0f})")

        self.speaker_positions = result
        return result

    def _get_nearest_cluster_x(self, x: float) -> float:
        """Get the X position of the nearest face cluster."""
        if not self.face_cluster_centers:
            return x

        nearest = min(self.face_cluster_centers, key=lambda c: abs(c - x))
        return nearest

    def _get_region(self, x: float) -> str:
        """Determine screen region based on X position"""
        third = self.video_width / 3
        if x < third:
            return "left"
        elif x > 2 * third:
            return "right"
        else:
            return "center"

    def get_active_speaker_position(
        self,
        timestamp: float,
        speaker_segments: List[Dict],
        min_speak_duration: float = 1.5
    ) -> Tuple[Optional[str], Optional[float]]:
        """
        Get the position to center on at a given timestamp.

        Args:
            timestamp: Time in seconds
            speaker_segments: List of speaker segments
            min_speak_duration: Minimum duration before switching speakers

        Returns:
            Tuple of (speaker_name, x_position) or (None, None) if no speaker
        """
        # Find segment that contains this timestamp
        current_segment = None
        for seg in speaker_segments:
            if seg["start"] <= timestamp <= seg["end"]:
                current_segment = seg
                break

        if not current_segment:
            # No one speaking - return None (caller should use last position)
            return None, None

        speaker = current_segment["speaker"]
        segment_duration = current_segment["end"] - current_segment["start"]
        time_into_segment = timestamp - current_segment["start"]

        # Check if speaker has been talking long enough
        if time_into_segment < min_speak_duration and segment_duration >= min_speak_duration:
            # Not yet past threshold - might want to stay on previous speaker
            # But if this is the only option, use it
            pass

        # Get position for this speaker
        if speaker in self.speaker_positions:
            return speaker, self.speaker_positions[speaker]["avg_x"]

        # Fallback to nearest face cluster (not center)
        fallback_x = self._get_nearest_cluster_x(self.video_width / 2)
        logger.debug(f"Speaker '{speaker}' not in mapping, using fallback x={fallback_x:.0f}")
        return speaker, fallback_x

    def generate_crop_timeline(
        self,
        clip_start: float,
        clip_end: float,
        speaker_segments: List[Dict],
        min_speak_duration: float = 1.5,
        pan_duration: float = 0.3,
        sample_rate: float = 10.0  # samples per second
    ) -> List[Dict]:
        """
        Generate a timeline of crop positions for a clip.

        Args:
            clip_start: Clip start time in seconds
            clip_end: Clip end time in seconds
            speaker_segments: Speaker diarization segments
            min_speak_duration: Min duration before switching
            pan_duration: Duration of smooth pan transition
            sample_rate: How many crop keyframes per second

        Returns:
            List of {time, x, speaker} keyframes
        """
        keyframes = []
        duration = clip_end - clip_start
        num_samples = int(duration * sample_rate)

        last_speaker = None
        # Start at first face cluster or center (not just center)
        last_x = self._get_nearest_cluster_x(self.video_width / 2)
        last_switch_time = clip_start

        for i in range(num_samples + 1):
            timestamp = clip_start + (i / sample_rate)

            # Find active speaker at this timestamp
            speaker, target_x = self.get_active_speaker_position(
                timestamp, speaker_segments, min_speak_duration
            )

            if speaker is None:
                # No one speaking - stay at last position
                speaker = last_speaker
                target_x = last_x
            elif target_x is None:
                target_x = last_x

            # Check if we should switch
            if speaker != last_speaker and speaker is not None:
                time_since_switch = timestamp - last_switch_time

                if time_since_switch >= min_speak_duration or last_speaker is None:
                    # Switch to new speaker
                    last_speaker = speaker
                    last_switch_time = timestamp
                else:
                    # Stay on previous speaker
                    target_x = last_x

            # Calculate actual X with easing for smooth pan
            # (simplified - actual implementation would interpolate)
            actual_x = target_x if target_x is not None else last_x

            keyframes.append({
                "time": timestamp - clip_start,  # Relative to clip start
                "x": actual_x,
                "speaker": speaker
            })

            last_x = actual_x

        # Smooth the keyframes with pan transitions
        return self._smooth_keyframes(keyframes, pan_duration, sample_rate)

    def _smooth_keyframes(
        self,
        keyframes: List[Dict],
        pan_duration: float,
        sample_rate: float
    ) -> List[Dict]:
        """Apply smooth easing to keyframe transitions"""
        if len(keyframes) < 2:
            return keyframes

        smoothed = [keyframes[0].copy()]
        pan_samples = int(pan_duration * sample_rate)

        for i in range(1, len(keyframes)):
            current = keyframes[i]
            prev = smoothed[-1]

            # Check if position changed significantly
            x_diff = abs(current["x"] - prev["x"])

            if x_diff > 50:  # Significant movement threshold
                # Apply easing
                progress = min(1.0, 1.0 / max(1, pan_samples))
                eased_x = prev["x"] + (current["x"] - prev["x"]) * self._ease_in_out(progress)

                smoothed.append({
                    "time": current["time"],
                    "x": eased_x,
                    "speaker": current["speaker"]
                })
            else:
                smoothed.append(current.copy())

        return smoothed

    def _ease_in_out(self, t: float) -> float:
        """Ease-in-out cubic function for smooth transitions"""
        if t < 0.5:
            return 4 * t * t * t
        else:
            return 1 - pow(-2 * t + 2, 3) / 2
