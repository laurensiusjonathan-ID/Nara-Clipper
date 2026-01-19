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
        clip_start_time: float = 0.0
    ) -> List[Dict]:
        """
        Generate crop timeline based on PySceneDetect scene boundaries.

        This provides frame-accurate transitions by using actual scene cuts
        detected in the video rather than sparse face sampling.

        Priority logic for each scene:
        1. Diarization data → active speaker position mapping
        2. Left/right face data → face-based positioning
        3. Fallback → detected face_x

        Args:
            scenes: Enhanced scene list from detect_faces_per_scene()
                   Each scene has: start_time, end_time, is_wide_shot, face_x, left_face_x, right_face_x
            video_width: Video width in pixels
            speaker_segments: Speaker diarization segments with start, end, speaker
            clip_start_time: Start time of clip in original video (for diarization lookup)

        Returns:
            List of {time, x, speaker} keyframes with frame-accurate timing
        """
        if not scenes:
            center_x = video_width / 2
            return [{"time": 0.0, "x": center_x, "speaker": "unknown"}]

        center = video_width / 2

        # Collect left and right face positions from ALL scenes that have both
        # (not just wide_shot - detection can be inconsistent)
        all_left_positions = []
        all_right_positions = []
        for s in scenes:
            left_x = s.get("left_face_x")
            right_x = s.get("right_face_x")
            # Only count if BOTH positions detected (confirms 2 speakers)
            if left_x is not None and right_x is not None:
                all_left_positions.append(left_x)
                all_right_positions.append(right_x)

        left_cluster = float(np.median(all_left_positions)) if all_left_positions else None
        right_cluster = float(np.median(all_right_positions)) if all_right_positions else None

        logger.info(f"Speaker clusters: left={left_cluster}, right={right_cluster} (from {len(all_left_positions)} scenes with both faces)")

        # Build speaker-to-position mapping from diarization if available
        speaker_position_map = {}
        if speaker_segments and left_cluster is not None and right_cluster is not None:
            speaker_position_map = self._build_speaker_position_map(
                speaker_segments, left_cluster, right_cluster, clip_start_time
            )
            logger.info(f"Speaker position map: {speaker_position_map}")

        logger.info(f"Scene-based timeline: center={center:.0f}")

        keyframes = []

        for scene in scenes:
            left_x = scene.get("left_face_x")
            right_x = scene.get("right_face_x")
            has_both_faces = left_x is not None and right_x is not None

            # Priority logic:
            # 1. Diarization data (speaker_segments) → active speaker position
            # 2. Left/right face data → face-based positioning
            # 3. Fallback → scene["face_x"]

            scene_time = clip_start_time + scene["start_time"]
            active_speaker = self._get_active_speaker_at_time(scene_time, speaker_segments)

            if active_speaker and active_speaker in speaker_position_map:
                # Priority 1: Use diarization data
                target_x = speaker_position_map[active_speaker]
                speaker_label = f"speaker_{active_speaker}"
                logger.info(f"Scene {scene['scene_num']}: {active_speaker} speaking -> x={target_x:.0f}")
            elif has_both_faces:
                # Priority 2: Use left/right face data
                target_x = left_x
                speaker_label = "face_based_left"
                logger.info(f"Scene {scene['scene_num']}: face-based (left={left_x:.0f})")
            else:
                # Priority 3: Fallback to detected face position
                target_x = scene["face_x"]
                speaker_label = "fallback_face_x"

            # Add keyframe at exact scene start
            keyframes.append({
                "time": scene["start_time"],
                "x": float(target_x),
                "speaker": speaker_label
            })

            logger.info(f"Scene {scene['scene_num']}: {scene['start_time']:.2f}s x={target_x:.0f} ({speaker_label})")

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
        clip_start_time: float
    ) -> Dict[str, float]:
        """
        Build mapping from speaker ID to screen position based on speaking time.

        Analyzes which speaker talks more from left vs right position.
        """
        speakers = list(set(seg["speaker"] for seg in speaker_segments))
        if len(speakers) != 2:
            return {}

        # For 2-speaker setup, assign based on typical interview format:
        # Speaker 1 (talks more) = usually guest on left
        # Speaker 2 (talks less) = usually host on right
        speaker_durations = {s: 0.0 for s in speakers}
        for seg in speaker_segments:
            speaker_durations[seg["speaker"]] += seg.get("duration", seg["end"] - seg["start"])

        sorted_speakers = sorted(speakers, key=lambda s: speaker_durations[s], reverse=True)
        main_speaker = sorted_speakers[0]  # Talks more
        other_speaker = sorted_speakers[1]  # Talks less

        # Main speaker (talks more) typically on left in Indonesian podcasts
        return {
            main_speaker: left_cluster,
            other_speaker: right_cluster
        }

    def _get_active_speaker_at_time(
        self,
        timestamp: float,
        speaker_segments: List[Dict]
    ) -> Optional[str]:
        """Find which speaker is active at a given timestamp."""
        if not speaker_segments:
            return None

        for seg in speaker_segments:
            if seg["start"] <= timestamp <= seg["end"]:
                return seg["speaker"]

        return None
