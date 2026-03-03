"""
Speaker-Face Matcher Service
Maps Pyannote speaker labels to physical screen positions using YOLO face data
"""

from typing import Dict, List, Optional, Tuple
import numpy as np
from core.utils import logger
from full.lip_sync_validator import LipSyncValidator


def is_closeup_scene(scene: Dict) -> Tuple[bool, Optional[str]]:
    """
    Determine if scene is a close-up (only one face visible) and which side.

    Returns:
        (is_closeup, side) where side is "LEFT", "RIGHT", or None
    """
    has_left = scene.get("left_face_x") is not None
    has_right = scene.get("right_face_x") is not None

    if has_left and not has_right:
        return True, "LEFT"
    elif has_right and not has_left:
        return True, "RIGHT"
    else:
        return False, None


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
        self.lip_sync_validator = LipSyncValidator()
        self._cached_audio = None
        self._cached_video_path = None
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

        # If no speaker segments, use face clusters for intelligent positioning
        if not speaker_segments and self.face_cluster_centers:
            logger.info(f"No speaker segments - using face cluster positioning")
            # Use face clusters to determine crop position
            # For 2-speaker setup, alternate or use dominant cluster
            return self._generate_face_cluster_timeline(
                clip_start, clip_end, sample_rate
            )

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

    def _generate_face_cluster_timeline(
        self,
        clip_start: float,
        clip_end: float,
        sample_rate: float = 10.0,
        is_mostly_wide_shot: bool = True
    ) -> List[Dict]:
        """
        Generate crop timeline based on face cluster positions when no speaker data available.

        Logic:
        1. If is_mostly_wide_shot = True → pick outer cluster (avoid blank center)
        2. If is_mostly_wide_shot = False → use video center (no zoom)

        Args:
            clip_start: Clip start time in seconds
            clip_end: Clip end time in seconds
            sample_rate: How many crop keyframes per second
            is_mostly_wide_shot: Whether majority of frames have 2+ faces

        Returns:
            List of {time, x, speaker} keyframes
        """
        if not self.face_cluster_centers:
            center_x = self.video_width / 2
            return [{"time": 0.0, "x": center_x, "speaker": "unknown"}]

        center = self.video_width / 2

        if is_mostly_wide_shot and len(self.face_cluster_centers) >= 2:
            # Multi-speaker - pick outer cluster
            left_cluster = min(self.face_cluster_centers)
            right_cluster = max(self.face_cluster_centers)

            left_dist = abs(center - left_cluster)
            right_dist = abs(center - right_cluster)

            target_x = left_cluster if left_dist < right_dist else right_cluster
            logger.info(f"Multi-speaker timeline - using outer cluster x={target_x:.0f}")
        else:
            # Close-up / single speaker - use video center
            target_x = center
            logger.info(f"Close-up timeline - using video center (no zoom)")

        # Generate static timeline at this position
        duration = clip_end - clip_start
        num_samples = int(duration * sample_rate)

        keyframes = []
        for i in range(num_samples + 1):
            relative_time = i / sample_rate
            keyframes.append({
                "time": relative_time,
                "x": target_x,
                "speaker": "face_cluster"
            })

        return keyframes

    def generate_dynamic_crop_timeline(
        self,
        face_positions: List[Dict],
        video_fps: float,
        clip_start: float = 0.0,
        clip_end: float = None,
        min_segment_duration: float = 1.0,
        pan_duration: float = 0.3,
        transition_offset: float = 0.08
    ) -> List[Dict]:
        """
        Generate dynamic crop timeline based on per-frame face count.

        For each frame/segment:
        - 2+ faces visible → use outer face cluster (avoid blank center)
        - 1 face visible → use video center (show as-is)

        This adapts crop position dynamically within the clip based on
        whether each moment is a wide-shot (2 speakers) or close-up (1 speaker).

        Args:
            face_positions: List of face detections with num_faces_in_frame
            video_fps: Video frame rate
            clip_start: Start time in seconds
            clip_end: End time in seconds
            min_segment_duration: Minimum duration before switching positions
            pan_duration: Duration for smooth pan transitions
            transition_offset: Seconds to anticipate transitions (avoid 1-frame lag)

        Returns:
            List of {time, x, speaker} keyframes
        """
        if not face_positions:
            center_x = self.video_width / 2
            return [{"time": 0.0, "x": center_x, "speaker": "unknown"}]

        # Build frame-indexed lookup
        frame_to_face = {}
        for pos in face_positions:
            frame = pos["frame"]
            frame_to_face[frame] = pos

        # Get frame range
        frames = sorted(frame_to_face.keys())
        if not frames:
            center_x = self.video_width / 2
            return [{"time": 0.0, "x": center_x, "speaker": "unknown"}]

        start_frame = frames[0]
        end_frame = frames[-1]

        # First, find face clusters for wide-shot positioning
        self.face_cluster_centers = self._cluster_face_positions(face_positions)

        center = self.video_width / 2

        # Determine outer cluster for wide-shot moments
        if len(self.face_cluster_centers) >= 2:
            left_cluster = min(self.face_cluster_centers)
            right_cluster = max(self.face_cluster_centers)
            left_dist = abs(center - left_cluster)
            right_dist = abs(center - right_cluster)
            wide_shot_x = left_cluster if left_dist < right_dist else right_cluster
        else:
            wide_shot_x = center

        logger.info(f"Dynamic crop: wide-shot X={wide_shot_x:.0f}, clusters={[f'{x:.0f}' for x in self.face_cluster_centers]}")

        # Generate segments based on face count transitions
        segments = []
        current_segment = None

        for frame in frames:
            pos = frame_to_face[frame]
            num_faces = pos.get("num_faces_in_frame", 1)
            face_x = pos["center_x"]
            timestamp = frame / video_fps

            is_wide_shot = num_faces >= 2

            if current_segment is None:
                # Start first segment
                current_segment = {
                    "start_time": timestamp,
                    "is_wide_shot": is_wide_shot,
                    "face_x": face_x
                }
            elif current_segment["is_wide_shot"] != is_wide_shot:
                # Transition detected
                current_segment["end_time"] = timestamp
                segments.append(current_segment)
                current_segment = {
                    "start_time": timestamp,
                    "is_wide_shot": is_wide_shot,
                    "face_x": face_x
                }
            else:
                # Update face_x for close-up segments (use latest face position)
                if not is_wide_shot:
                    current_segment["face_x"] = face_x

        # Close final segment
        if current_segment:
            current_segment["end_time"] = end_frame / video_fps
            segments.append(current_segment)

        # Merge short segments (less than min_segment_duration)
        merged_segments = []
        for seg in segments:
            duration = seg["end_time"] - seg["start_time"]
            if merged_segments and duration < min_segment_duration:
                # Merge with previous segment
                merged_segments[-1]["end_time"] = seg["end_time"]
            else:
                merged_segments.append(seg)

        logger.info(f"Dynamic crop: {len(merged_segments)} segments (merged from {len(segments)})")

        # Generate keyframes from segments
        keyframes = []

        for seg in merged_segments:
            if seg["is_wide_shot"]:
                # Wide shot: use outer cluster to avoid blank center
                target_x = wide_shot_x
                speaker = "wide_shot"
            else:
                # Close-up: source is already centered on speaker
                # Use video center = no additional crop offset (show as-is)
                target_x = center
                speaker = "close_up"

            # Add keyframe at segment start (with offset to anticipate transition)
            keyframe_time = seg["start_time"] - (clip_start if clip_start else 0)
            # Apply offset for non-first keyframes to avoid 1-frame lag
            if keyframes:  # Not the first keyframe
                keyframe_time = max(0, keyframe_time - transition_offset)

            keyframes.append({
                "time": keyframe_time,
                "x": target_x,
                "speaker": speaker
            })

            logger.debug(f"Segment {seg['start_time']:.1f}s-{seg['end_time']:.1f}s: {speaker} x={target_x:.0f}")

        # Add final keyframe
        if merged_segments:
            last_seg = merged_segments[-1]
            keyframes.append({
                "time": last_seg["end_time"] - (clip_start if clip_start else 0),
                "x": keyframes[-1]["x"] if keyframes else center,
                "speaker": keyframes[-1]["speaker"] if keyframes else "unknown"
            })

        # Log raw keyframes before smoothing
        for kf in keyframes:
            logger.info(f"Raw keyframe: {kf['time']:.1f}s x={kf['x']:.0f} ({kf['speaker']})")

        # Return keyframes directly - smoothing is done in interpolation
        return keyframes

    def generate_scene_based_crop_timeline(
        self,
        scenes: List[Dict],
        video_width: int = 1920,
        speaker_segments: List[Dict] = None,
        clip_start_time: float = 0.0,
        video_path: str = None
    ) -> List[Dict]:
        """
        Generate crop timeline based on PySceneDetect scene boundaries.

        Uses CLOSE-UP scenes only to build reliable speaker-to-side mapping,
        then applies that mapping to all scenes (including wide shots).

        Args:
            scenes: Enhanced scene list from detect_faces_per_scene()
            video_width: Video width in pixels
            speaker_segments: Speaker diarization segments
            clip_start_time: Start time of clip in original video
            video_path: Path to video for lip sync validation

        Returns:
            List of {time, x, speaker} keyframes
        """
        if not scenes:
            center_x = video_width / 2
            return [{"time": 0.0, "x": center_x, "speaker": "unknown"}]

        # Step 1: Build speaker-side mapping from CLOSE-UP scenes only
        speaker_side_mapping = {}
        if speaker_segments:
            speaker_side_mapping = self._build_speaker_side_mapping(
                scenes, speaker_segments, clip_start_time, video_path
            )
            logger.info(f"Speaker-side mapping (from close-ups): {speaker_side_mapping}")

        if not speaker_side_mapping:
            logger.warning("No close-up mapping available, will use face_x fallback")

        keyframes = []

        for scene in scenes:
            # Step 2: Find dominant speaker for this scene
            scene_start = clip_start_time + scene["start_time"]
            scene_end = clip_start_time + scene["end_time"]
            active_speaker = self._get_dominant_speaker_for_scene(
                scene_start, scene_end, speaker_segments
            )

            # Step 3: Get crop target using new simplified logic
            target_x = self._get_crop_target_x(scene, active_speaker, speaker_side_mapping)

            # Determine label for debugging
            if active_speaker and active_speaker in speaker_side_mapping:
                side = speaker_side_mapping[active_speaker]
                speaker_label = f"{active_speaker}_{side}"
            else:
                speaker_label = "fallback"

            # Add keyframe at exact scene start
            keyframes.append({
                "time": scene["start_time"],
                "x": float(target_x),
                "speaker": speaker_label
            })

            logger.info(f"Scene {scene.get('scene_num', '?')}: {scene['start_time']:.2f}s x={target_x:.0f} ({speaker_label})")

        # Add final keyframe at last scene end
        if scenes:
            last_scene = scenes[-1]
            keyframes.append({
                "time": last_scene["end_time"],
                "x": keyframes[-1]["x"],
                "speaker": keyframes[-1]["speaker"]
            })

        return keyframes

    def _build_speaker_position_map(
        self,
        speaker_segments: List[Dict],
        left_cluster: float,
        right_cluster: float,
        clip_start_time: float,
        scenes: List[Dict] = None
    ) -> Dict[str, float]:
        """
        Build mapping from speaker ID to screen position by correlating
        speaker segments with actual face positions per scene.

        For each scene where a speaker is talking, check if face_x is closer
        to left or right cluster. Accumulate votes and assign based on majority.
        """
        speakers = list(set(seg["speaker"] for seg in speaker_segments))
        if len(speakers) != 2:
            return {}

        # If no scene data, fall back to empty map (Priority 2 will handle it)
        if not scenes:
            logger.warning("No scenes provided to _build_speaker_position_map, returning empty")
            return {}

        # Accumulate left/right votes for each speaker
        speaker_left_votes = {s: 0.0 for s in speakers}
        speaker_right_votes = {s: 0.0 for s in speakers}

        for scene in scenes:
            scene_start = clip_start_time + scene["start_time"]
            scene_end = clip_start_time + scene["end_time"]
            face_x = scene.get("face_x")

            if face_x is None:
                continue

            # Determine which cluster this face is closer to
            dist_left = abs(face_x - left_cluster)
            dist_right = abs(face_x - right_cluster)
            is_left = dist_left < dist_right

            # Find which speaker is active during most of this scene
            for seg in speaker_segments:
                # Calculate overlap between speaker segment and scene
                overlap_start = max(seg["start"], scene_start)
                overlap_end = min(seg["end"], scene_end)
                overlap = max(0, overlap_end - overlap_start)

                if overlap > 0:
                    # Weight vote by overlap duration
                    if is_left:
                        speaker_left_votes[seg["speaker"]] += overlap
                    else:
                        speaker_right_votes[seg["speaker"]] += overlap

        # Assign each speaker to their dominant cluster
        result = {}
        for speaker in speakers:
            left_v = speaker_left_votes[speaker]
            right_v = speaker_right_votes[speaker]

            if left_v > right_v:
                result[speaker] = left_cluster
                logger.info(f"Speaker '{speaker}' -> LEFT (votes: L={left_v:.1f}s, R={right_v:.1f}s)")
            elif right_v > left_v:
                result[speaker] = right_cluster
                logger.info(f"Speaker '{speaker}' -> RIGHT (votes: L={left_v:.1f}s, R={right_v:.1f}s)")
            else:
                # Equal votes - skip this speaker (let Priority 2 handle)
                logger.warning(f"Speaker '{speaker}' has equal votes L={left_v:.1f}s R={right_v:.1f}s, skipping")

        # Verify no collision (both speakers assigned to same cluster)
        positions = list(result.values())
        if len(positions) == 2 and positions[0] == positions[1]:
            logger.warning(f"Speaker collision detected - both assigned to {positions[0]}, clearing map")
            return {}

        return result

    def _get_dominant_speaker_for_scene(
        self,
        scene_start: float,
        scene_end: float,
        speaker_segments: List[Dict]
    ) -> Optional[str]:
        """
        Find which speaker talks most during a scene's duration.

        Instead of just checking who speaks at scene start, this calculates
        the total speaking time for each speaker within the scene window
        and returns the one with most coverage.
        """
        if not speaker_segments:
            return None

        speaker_durations = {}

        for seg in speaker_segments:
            # Calculate overlap between segment and scene
            overlap_start = max(seg["start"], scene_start)
            overlap_end = min(seg["end"], scene_end)
            overlap = max(0, overlap_end - overlap_start)

            if overlap > 0:
                speaker = seg["speaker"]
                speaker_durations[speaker] = speaker_durations.get(speaker, 0) + overlap

        if not speaker_durations:
            return None

        # Return speaker with most speaking time in this scene
        return max(speaker_durations, key=speaker_durations.get)

    def _get_face_bbox_for_scene(
        self,
        video_path: str,
        scene: Dict,
        side: str
    ) -> Optional[Tuple[int, int, int, int]]:
        """
        Get face bounding box for a close-up scene using YOLO detection.

        Args:
            video_path: Path to video file
            scene: Scene dictionary with face data
            side: "LEFT" or "RIGHT"

        Returns:
            (x, y, width, height) or None if not available
        """
        from full.face_detector_yolo import FaceDetector

        # Sample from middle of scene for most stable detection
        mid_time = (scene["start_time"] + scene["end_time"]) / 2

        detector = FaceDetector()
        return detector.get_face_bbox_at_time(video_path, mid_time, side)

    def _build_speaker_side_mapping(
        self,
        scenes: List[Dict],
        speaker_segments: List[Dict],
        clip_start_time: float,
        video_path: str = None
    ) -> Dict[str, str]:
        """
        Build speaker to side mapping from close-up scenes ONLY,
        validated by lip sync correlation.

        Close-up scenes have only 1 face visible (high confidence).
        Lip sync validation filters out reaction shots where the
        visible face is not the one speaking.

        Args:
            scenes: Scene list with face data
            speaker_segments: Pyannote diarization segments
            clip_start_time: Clip start time in original video
            video_path: Path to video for lip sync analysis

        Returns:
            {"Speaker 1": "LEFT", "Speaker 2": "RIGHT"}
        """
        if not scenes or not speaker_segments:
            return {}

        # Track duration per speaker per side (only from validated close-ups)
        speaker_left_duration: Dict[str, float] = {}
        speaker_right_duration: Dict[str, float] = {}

        # Load audio once for lip sync validation
        audio_data = None
        if video_path:
            try:
                audio_data = self.lip_sync_validator.load_audio_from_video(video_path)
            except Exception as e:
                logger.warning(f"Could not load audio for lip sync: {e}")

        for scene in scenes:
            is_closeup, side = is_closeup_scene(scene)

            if not is_closeup:
                continue  # Skip wide shots

            # Find dominant speaker during this scene
            scene_start = clip_start_time + scene["start_time"]
            scene_end = clip_start_time + scene["end_time"]
            dominant_speaker = self._get_dominant_speaker_for_scene(
                scene_start, scene_end, speaker_segments
            )

            if not dominant_speaker:
                continue

            # === LIP SYNC VALIDATION ===
            if audio_data is not None and video_path:
                face_bbox = self._get_face_bbox_for_scene(video_path, scene, side)

                if face_bbox:
                    # Get video FPS
                    import cv2
                    cap = cv2.VideoCapture(video_path)
                    video_fps = cap.get(cv2.CAP_PROP_FPS)
                    cap.release()

                    sync_score = self.lip_sync_validator.validate_speaker_sync(
                        video_path=video_path,
                        audio_data=audio_data,
                        face_bbox=face_bbox,
                        start_time=scene_start,
                        end_time=scene_end,
                        video_fps=video_fps
                    )

                    if not self.lip_sync_validator.is_speaking(sync_score):
                        logger.info(f"Scene {scene.get('scene_num', '?')}: "
                                   f"REJECTED (lip_sync={sync_score:.2f}, side={side})")
                        continue  # Skip this scene - it's a reaction shot

                    logger.info(f"Scene {scene.get('scene_num', '?')}: "
                               f"VALIDATED (lip_sync={sync_score:.2f}, side={side})")

            # Accumulate duration
            duration = scene["end_time"] - scene["start_time"]

            if side == "LEFT":
                speaker_left_duration[dominant_speaker] = \
                    speaker_left_duration.get(dominant_speaker, 0) + duration
            else:
                speaker_right_duration[dominant_speaker] = \
                    speaker_right_duration.get(dominant_speaker, 0) + duration

        # Determine final mapping based on dominant side
        mapping = {}
        all_speakers = set(speaker_left_duration.keys()) | set(speaker_right_duration.keys())

        for speaker in all_speakers:
            left_dur = speaker_left_duration.get(speaker, 0)
            right_dur = speaker_right_duration.get(speaker, 0)

            if left_dur > right_dur:
                mapping[speaker] = "LEFT"
                logger.info(f"Speaker '{speaker}' -> LEFT (dur: L={left_dur:.1f}s, R={right_dur:.1f}s)")
            elif right_dur > left_dur:
                mapping[speaker] = "RIGHT"
                logger.info(f"Speaker '{speaker}' -> RIGHT (dur: L={left_dur:.1f}s, R={right_dur:.1f}s)")
            else:
                logger.warning(f"Speaker '{speaker}' has equal duration L={left_dur:.1f}s R={right_dur:.1f}s, skipping")

        return mapping

    def _get_crop_target_x(
        self,
        scene: Dict,
        active_speaker: Optional[str],
        speaker_side_mapping: Dict[str, str]
    ) -> float:
        """
        Get the X position to center crop on.

        Priority:
        1. Speaker mapping (if available) → use scene's left_face_x or right_face_x
        2. face_x fallback

        Applies body offset to shift crop toward the speaker's body side
        (left speaker → shift left, right speaker → shift right).
        """
        import config
        body_offset = getattr(config, 'CROP_BODY_OFFSET', 0)
        video_center = self.video_width / 2

        face_x = None
        side = None

        # Priority 1: Use speaker mapping
        if active_speaker and active_speaker in speaker_side_mapping:
            side = speaker_side_mapping[active_speaker]

            if side == "LEFT" and scene.get("left_face_x") is not None:
                face_x = scene["left_face_x"]
            elif side == "RIGHT" and scene.get("right_face_x") is not None:
                face_x = scene["right_face_x"]

        # Priority 2: Fallback to face_x
        if face_x is None:
            face_x = scene.get("face_x") or scene.get("left_face_x") or scene.get("right_face_x") or video_center

        # Apply body offset based on which side the speaker is on
        # Left speaker (face_x < center) → shift crop left (subtract offset from face_x)
        # Right speaker (face_x > center) → shift crop right (add offset to face_x)
        if body_offset and face_x != video_center:
            if face_x < video_center:
                # Left speaker - shift crop left to show more of their left side
                face_x -= body_offset
            else:
                # Right speaker - shift crop right to show more of their right side
                face_x += body_offset

        return face_x
