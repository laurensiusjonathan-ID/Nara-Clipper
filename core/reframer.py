"""
Video Reframing Service
Reframes videos from 16:9 to different aspect ratios (9:16, 4:5, 1:1)
with intelligent face centering using OpenCV + FFmpeg

Supports two modes:
1. Static centering: Uses average face position (original behavior)
2. Speaker-Aware centering: Follows active speaker with smooth panning
"""

import cv2
import numpy as np
import subprocess
from typing import Dict, List, Tuple, Optional
import os
import tempfile
import json
import config
from core.utils import logger
from core.ffmpeg_utils import build_source_overlay_filter

class VideoReframer:
    """Service for reframing videos to different aspect ratios with face centering"""

    def __init__(self):
        """Initialize video reframing service"""
        logger.info("VideoReframer initialized")

    def reframe_scale_to_fit(
        self,
        input_path: str,
        output_path: str,
        target_ratio: str = "9:16",
        caption_file: str = None,
        source_channel: str = None
    ) -> str:
        """
        Reframe video using scale-to-fit with blurred background.
        Best for pre-zoomed videos where cropping would cut off content.

        Creates a vertical video with:
        - Blurred, scaled version of video as background
        - Sharp, scaled video centered on top
        - Optional caption overlay
        - Optional source channel overlay

        Args:
            input_path: Source video path
            output_path: Output video path
            target_ratio: Target aspect ratio ("9:16", "4:5", "1:1")
            caption_file: Optional path to ASS subtitle file for captions
            source_channel: Optional source channel name for overlay

        Returns:
            Path to reframed video
        """
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"Input video not found: {input_path}")

        if target_ratio not in config.VIDEO_FORMATS:
            raise ValueError(f"Invalid target ratio: {target_ratio}")

        logger.info(f"Scale-to-fit reframing: {input_path}")
        logger.info(f"Target ratio: {target_ratio}")
        if caption_file:
            logger.info(f"Caption file: {caption_file}")

        target_width, target_height = config.VIDEO_FORMATS[target_ratio]

        # Ensure output directory exists
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        # Build source overlay filter if channel provided
        source_filter = ""
        if source_channel:
            source_filter = "," + build_source_overlay_filter(source_channel, target_height)

        # FFmpeg filter for scale-to-fit with blur background
        # 1. Create blurred background scaled to fill target
        # 2. Scale original to fit within target (maintaining aspect ratio)
        # 3. Overlay centered original on blurred background
        # 4. Optionally burn in captions
        # 5. Optionally add source channel overlay
        # Build filter with PTS reset to fix A/V sync issues
        # setpts=PTS-STARTPTS ensures video starts at 0
        if caption_file and os.path.exists(caption_file):
            # Escape path for FFmpeg (Windows paths need special handling)
            escaped_caption = caption_file.replace("\\", "/").replace(":", "\\:")
            filter_complex = (
                f"[0:v]setpts=PTS-STARTPTS,scale={target_width}:{target_height}:force_original_aspect_ratio=increase,"
                f"crop={target_width}:{target_height},boxblur=20:5[bg];"
                f"[0:v]setpts=PTS-STARTPTS,scale={target_width}:{target_height}:force_original_aspect_ratio=decrease[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2,ass='{escaped_caption}'{source_filter}[outv];"
                f"[0:a]asetpts=PTS-STARTPTS[outa]"
            )
        else:
            filter_complex = (
                f"[0:v]setpts=PTS-STARTPTS,scale={target_width}:{target_height}:force_original_aspect_ratio=increase,"
                f"crop={target_width}:{target_height},boxblur=20:5[bg];"
                f"[0:v]setpts=PTS-STARTPTS,scale={target_width}:{target_height}:force_original_aspect_ratio=decrease[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2{source_filter}[outv];"
                f"[0:a]asetpts=PTS-STARTPTS[outa]"
            )

        cmd = [
            "ffmpeg",
            "-i", input_path,
            "-filter_complex", filter_complex,
            "-map", "[outv]",
            "-map", "[outa]",
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "23",
            "-c:a", "aac",  # Re-encode audio to ensure proper sync
            "-b:a", "192k",
            "-y",
            output_path
        ]

        try:
            logger.info("Running FFmpeg scale-to-fit...")
            result = subprocess.run(
                cmd,
                check=True,
                capture_output=True,
                text=True
            )
            logger.info(f"Scale-to-fit complete: {output_path}")
            return output_path

        except subprocess.CalledProcessError as e:
            logger.error(f"FFmpeg scale-to-fit error: {e.stderr}")
            raise

    def reframe_all_formats_scale_to_fit(
        self,
        input_path: str,
        output_dir: str,
        clip_id: int,
        caption_file: str = None
    ) -> Dict[str, str]:
        """
        Reframe video to all target formats using scale-to-fit.

        Args:
            input_path: Source video path
            output_dir: Output directory
            clip_id: Clip ID for naming
            caption_file: Optional path to ASS subtitle file for captions

        Returns:
            Dictionary mapping format to output path
        """
        output_files = {}

        for ratio in config.TARGET_FORMATS:
            ratio_key = ratio.replace(":", "x")
            output_path = os.path.join(
                output_dir,
                f"clip_{clip_id:03d}_{ratio_key}.mp4"
            )

            logger.info(f"Scale-to-fit reframing to {ratio}")
            self.reframe_scale_to_fit(input_path, output_path, ratio, caption_file)
            output_files[ratio] = output_path

        return output_files

    def reframe_video(
        self,
        input_path: str,
        output_path: str,
        face_positions: Dict,
        target_ratio: str = "9:16",
        caption_file: str = None,
        source_channel: str = None
    ) -> str:
        """
        Reframe video from 16:9 to target aspect ratio with face centering
        Uses FFmpeg to preserve audio stream

        Args:
            input_path: Source video path (16:9)
            output_path: Output video path
            face_positions: Face position data from FaceDetector
            target_ratio: Target aspect ratio ("9:16", "4:5", "1:1")
            caption_file: Optional path to ASS subtitle file for captions
            source_channel: Optional source channel name for overlay

        Returns:
            Path to reframed video

        Raises:
            FileNotFoundError: If input video doesn't exist
            ValueError: If target ratio is invalid
        """
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"Input video not found: {input_path}")

        if target_ratio not in config.VIDEO_FORMATS:
            raise ValueError(f"Invalid target ratio: {target_ratio}")

        logger.info(f"Reframing video: {input_path}")
        logger.info(f"Target ratio: {target_ratio}")

        # Get target dimensions
        target_width, target_height = config.VIDEO_FORMATS[target_ratio]

        # Get source video dimensions
        cap = cv2.VideoCapture(input_path)
        source_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        source_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()

        logger.info(f"Source: {source_width}x{source_height}, Target: {target_width}x{target_height}")

        # Calculate crop dimensions
        crop_width, crop_height = self._calculate_crop_dimensions(
            source_width,
            source_height,
            target_width,
            target_height
        )

        # Get face center position with validation
        if config.FACE_CENTERING:
            face_clusters = face_positions.get("face_clusters", [])
            is_mostly_wide_shot = face_positions.get("is_mostly_wide_shot", False)
            wide_shot_ratio = face_positions.get("wide_shot_ratio", 0)

            if face_clusters and is_mostly_wide_shot:
                # Majority of frames have 2+ faces = multi-speaker setup
                # Pick one of the OUTER clusters to avoid blank center
                center = source_width / 2
                left_cluster = min(face_clusters)
                right_cluster = max(face_clusters)

                left_dist = abs(center - left_cluster)
                right_dist = abs(center - right_cluster)

                face_center_x = left_cluster if left_dist < right_dist else right_cluster
                logger.info(f"Multi-speaker detected ({wide_shot_ratio*100:.0f}% wide-shot frames)")
                logger.info(f"Clusters: {[f'{x:.0f}' for x in face_clusters]}")
                logger.info(f"Using outer cluster x={face_center_x:.0f} (avoiding blank center)")
            else:
                # Majority of frames have 1 face = close-up / single speaker
                # Use detected face position (center on speaker)
                face_center_x = face_positions.get("average_center_x", source_width / 2)
                logger.info(f"Close-up/single speaker detected ({(1-wide_shot_ratio)*100:.0f}% close-up frames)")
                logger.info(f"Using detected face position x={face_center_x:.0f}")

            face_center_y = face_positions.get("average_center_y", source_height / 2)

            # Validate face position is within bounds
            if face_center_x < 0 or face_center_x > source_width:
                logger.warning(f"Face center X ({face_center_x}) out of bounds, using video center")
                face_center_x = source_width / 2

            if face_center_y < 0 or face_center_y > source_height:
                logger.warning(f"Face center Y ({face_center_y}) out of bounds, using video center")
                face_center_y = source_height / 2

            logger.info(f"Face centering ENABLED")
            logger.info(f"Face center: ({face_center_x:.1f}, {face_center_y:.1f})")
        else:
            # Use video center if face centering disabled
            face_center_x = source_width / 2
            face_center_y = source_height / 2
            logger.info(f"Face centering DISABLED - using video center")

        logger.info(f"Video center: ({source_width/2:.1f}, {source_height/2:.1f})")

        # Calculate crop position (center on face)
        crop_left = int(max(0, min(
            face_center_x - crop_width / 2,
            source_width - crop_width
        )))

        crop_top = int(max(0, min(
            face_center_y - crop_height / 2,
            source_height - crop_height
        )))

        # Ensure crop doesn't exceed video bounds
        if crop_left + crop_width > source_width:
            crop_left = source_width - crop_width
            logger.warning(f"Adjusted crop_left to {crop_left} to fit video width")

        if crop_top + crop_height > source_height:
            crop_top = source_height - crop_height
            logger.warning(f"Adjusted crop_top to {crop_top} to fit video height")

        logger.info(f"Crop position: ({crop_left}, {crop_top}), Size: {crop_width}x{crop_height}")
        logger.info(f"Crop offset from center: X={crop_left + crop_width/2 - source_width/2:.1f}, Y={crop_top + crop_height/2 - source_height/2:.1f}")

        # Ensure output directory exists
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        # Build video filter
        vf_filter = f"crop={crop_width}:{crop_height}:{crop_left}:{crop_top},scale={target_width}:{target_height}"

        # Add caption if provided
        if caption_file and os.path.exists(caption_file):
            logger.info(f"Adding captions from: {caption_file}")
            # Escape path for FFmpeg (Windows paths need special handling)
            escaped_caption = caption_file.replace("\\", "/").replace(":", "\\:")
            vf_filter += f",ass='{escaped_caption}'"

        # Add source channel overlay if provided
        if source_channel:
            source_filter = build_source_overlay_filter(source_channel, target_height)
            vf_filter += f",{source_filter}"

        # FFmpeg command with crop and scale filters (PRESERVES AUDIO!)
        cmd = [
            "ffmpeg",
            "-i", input_path,
            "-vf", vf_filter,
            "-c:a", "copy",  # Copy audio stream (NO RE-ENCODING)
            "-y",  # Overwrite output file
            output_path
        ]

        try:
            logger.info("Running FFmpeg reframing...")
            result = subprocess.run(
                cmd,
                check=True,
                capture_output=True,
                text=True
            )
            logger.info(f"Reframing complete: {output_path}")
            return output_path

        except subprocess.CalledProcessError as e:
            logger.error(f"FFmpeg reframing error: {e.stderr}")
            raise

    def _calculate_crop_dimensions(
        self,
        source_width: int,
        source_height: int,
        target_width: int,
        target_height: int
    ) -> Tuple[int, int]:
        """
        Calculate crop dimensions to maintain aspect ratio

        Args:
            source_width: Source video width
            source_height: Source video height
            target_width: Target video width
            target_height: Target video height

        Returns:
            Tuple of (crop_width, crop_height)
        """
        target_aspect = target_width / target_height
        source_aspect = source_width / source_height

        if target_aspect > source_aspect:
            # Target is wider, crop height
            crop_width = source_width
            crop_height = int(source_width / target_aspect)
        else:
            # Target is taller, crop width
            crop_height = source_height
            crop_width = int(source_height * target_aspect)

        return crop_width, crop_height

    def _reframe_single_frame(
        self,
        frame: np.ndarray,
        crop_width: int,
        crop_height: int,
        target_width: int,
        target_height: int,
        face_center_x: float,
        face_center_y: float
    ) -> np.ndarray:
        """
        Reframe a single frame with face centering

        Args:
            frame: Input frame
            crop_width: Width to crop
            crop_height: Height to crop
            target_width: Final output width
            target_height: Final output height
            face_center_x: X coordinate of face center
            face_center_y: Y coordinate of face center

        Returns:
            Reframed frame
        """
        frame_height, frame_width = frame.shape[:2]

        # Calculate crop position (center on face)
        crop_left = int(max(0, min(
            face_center_x - crop_width / 2,
            frame_width - crop_width
        )))

        crop_top = int(max(0, min(
            face_center_y - crop_height / 2,
            frame_height - crop_height
        )))

        crop_right = crop_left + crop_width
        crop_bottom = crop_top + crop_height

        # Crop frame
        cropped = frame[crop_top:crop_bottom, crop_left:crop_right]

        # Resize to target dimensions
        resized = cv2.resize(cropped, (target_width, target_height))

        return resized

    def reframe_all_formats(
        self,
        input_path: str,
        output_dir: str,
        clip_id: int,
        face_positions: Dict,
        caption_file: str = None
    ) -> Dict[str, str]:
        """
        Reframe video to all target formats

        Args:
            input_path: Source video path (16:9)
            output_dir: Output directory
            clip_id: Clip ID for naming
            face_positions: Face position data
            caption_file: Optional path to ASS subtitle file for captions

        Returns:
            Dictionary mapping format to output path:
            {
                "9:16": "path/to/clip_1_9x16.mp4",
                "4:5": "path/to/clip_1_4x5.mp4",
                "1:1": "path/to/clip_1_1x1.mp4"
            }
        """
        output_files = {}

        for ratio in config.TARGET_FORMATS:
            ratio_key = ratio.replace(":", "x")
            output_path = os.path.join(
                output_dir,
                f"clip_{clip_id:03d}_{ratio_key}.mp4"
            )

            logger.info(f"Reframing to {ratio}")
            self.reframe_video(
                input_path,
                output_path,
                face_positions,
                ratio,
                caption_file
            )

            output_files[ratio] = output_path

        return output_files

    def reframe_with_speaker_tracking(
        self,
        input_path: str,
        output_path: str,
        crop_timeline: List[Dict],
        target_ratio: str = "9:16",
        clip_start: float = 0.0,
        clip_duration: float = None,
        caption_file: str = None,
        source_channel: str = None
    ) -> str:
        """
        Reframe video with dynamic speaker-aware cropping.
        Uses FFmpeg expression-based single-pass processing (fast).
        Falls back to cv2 frame-by-frame if FFmpeg fails.

        Args:
            input_path: Source video path (16:9)
            output_path: Output video path
            crop_timeline: List of {time, x, speaker} keyframes from SpeakerFaceMatcher
            target_ratio: Target aspect ratio ("9:16", "4:5", "1:1")
            clip_start: Start time of clip in source video
            clip_duration: Duration of clip
            caption_file: Optional path to ASS subtitle file for captions
            source_channel: Optional source channel name for overlay

        Returns:
            Path to reframed video
        """
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"Input video not found: {input_path}")

        if target_ratio not in config.VIDEO_FORMATS:
            raise ValueError(f"Invalid target ratio: {target_ratio}")

        logger.info(f"Speaker-aware reframing: {input_path}")
        logger.info(f"Target ratio: {target_ratio}, Keyframes: {len(crop_timeline)}")

        target_width, target_height = config.VIDEO_FORMATS[target_ratio]

        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        # Try FFmpeg expression approach first (fast, single-pass)
        success = self._reframe_with_ffmpeg_expression(
            input_path,
            output_path,
            crop_timeline,
            target_width,
            target_height,
            caption_file,
            source_channel
        )

        if success:
            logger.info(f"Speaker-aware reframing complete (FFmpeg): {output_path}")
            return output_path

        # Fallback to cv2 frame-by-frame processing (slow but reliable)
        logger.warning("FFmpeg expression failed, falling back to cv2 processing")

        cap = cv2.VideoCapture(input_path)
        source_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        source_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

        if clip_duration is None:
            clip_duration = total_frames / fps

        cap.release()

        crop_width, crop_height = self._calculate_crop_dimensions(
            source_width, source_height, target_width, target_height
        )

        frame_x_positions = self._interpolate_crop_positions(
            crop_timeline, clip_duration, fps, source_width, crop_width
        )

        temp_video = tempfile.NamedTemporaryFile(suffix='.avi', delete=False)
        temp_video_path = temp_video.name
        temp_video.close()

        try:
            self._process_frames_with_tracking(
                input_path,
                temp_video_path,
                frame_x_positions,
                crop_width,
                crop_height,
                target_width,
                target_height,
                fps
            )

            self._mux_audio(input_path, temp_video_path, output_path, caption_file, source_channel)

            logger.info(f"Speaker-aware reframing complete (cv2 fallback): {output_path}")
            return output_path

        finally:
            try:
                os.unlink(temp_video_path)
            except:
                pass
            try:
                avi_path = temp_video_path.replace('.avi', '_temp.avi')
                if os.path.exists(avi_path):
                    os.unlink(avi_path)
            except:
                pass

    def _interpolate_crop_positions(
        self,
        crop_timeline: List[Dict],
        duration: float,
        fps: float,
        source_width: int,
        crop_width: int
    ) -> List[int]:
        """
        Interpolate crop X positions for each frame with smooth easing.

        Args:
            crop_timeline: Keyframes from SpeakerFaceMatcher
            duration: Clip duration in seconds
            fps: Video frame rate
            source_width: Source video width
            crop_width: Width of crop region

        Returns:
            List of crop_left positions for each frame
        """
        total_frames = int(duration * fps)
        frame_positions = []

        if not crop_timeline:
            # No timeline - use center
            center_x = source_width / 2
            crop_left = int(max(0, min(center_x - crop_width / 2, source_width - crop_width)))
            return [crop_left] * total_frames

        # Build time-indexed lookup
        keyframes = sorted(crop_timeline, key=lambda k: k["time"])

        for frame_idx in range(total_frames):
            frame_time = frame_idx / fps

            # Find surrounding keyframes
            prev_kf = keyframes[0]
            next_kf = keyframes[-1]

            for i, kf in enumerate(keyframes):
                if kf["time"] <= frame_time:
                    prev_kf = kf
                if kf["time"] >= frame_time:
                    next_kf = kf
                    break

            # Interpolate between keyframes
            if prev_kf["time"] == next_kf["time"]:
                target_x = prev_kf["x"]
            else:
                # No interpolation - use previous keyframe position (instant switch)
                target_x = prev_kf["x"]

            # Convert center X to crop_left
            crop_left = int(max(0, min(target_x - crop_width / 2, source_width - crop_width)))
            frame_positions.append(crop_left)

        return frame_positions

    def _ease_in_out(self, t: float) -> float:
        """Ease-in-out cubic function for smooth transitions"""
        if t < 0.5:
            return 4 * t * t * t
        else:
            return 1 - pow(-2 * t + 2, 3) / 2

    def _crop_timeline_to_expression(
        self,
        crop_timeline: List[Dict],
        source_width: int,
        crop_width: int
    ) -> str:
        """
        Convert crop_timeline to FFmpeg expression for crop filter x parameter.
        Uses nested if() for instant position changes at keyframe times.

        Checks from LATEST time to EARLIEST so the cascade works correctly:
        if(gte(t,79.96),x19, if(gte(t,77.28),x18, ... if(gte(t,6.76),x1, x0)))
        """
        if not crop_timeline:
            return str((source_width - crop_width) // 2)

        sorted_by_time = sorted(crop_timeline, key=lambda k: k["time"])
        first_kf = sorted_by_time[0]
        first_x = int(max(0, min(first_kf["x"] - crop_width / 2, source_width - crop_width)))

        expr = str(first_x)

        for kf in sorted_by_time:
            if kf["time"] <= 0:
                continue
            crop_left = int(max(0, min(kf["x"] - crop_width / 2, source_width - crop_width)))
            expr = f"if(gte(t\\,{kf['time']:.3f})\\,{crop_left}\\,{expr})"

        return expr

    def _reframe_with_ffmpeg_expression(
        self,
        input_path: str,
        output_path: str,
        crop_timeline: List[Dict],
        target_width: int,
        target_height: int,
        caption_file: str = None,
        source_channel: str = None
    ) -> bool:
        """
        Reframe video using FFmpeg expression-based dynamic crop.
        Single-pass processing - much faster than cv2 frame-by-frame.

        Returns:
            True if successful, False otherwise
        """
        # Get source video properties
        cap = cv2.VideoCapture(input_path)
        source_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        source_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()

        # Calculate crop dimensions (9:16 from 16:9)
        crop_height = source_height
        crop_width = int(crop_height * target_width / target_height)

        if crop_width > source_width:
            crop_width = source_width
            crop_height = int(crop_width * target_height / target_width)

        crop_top = (source_height - crop_height) // 2

        # Generate expression for x position
        x_expr = self._crop_timeline_to_expression(crop_timeline, source_width, crop_width)

        logger.info(f"FFmpeg expression length: {len(x_expr)} chars, keyframes: {len(crop_timeline)}")

        # Build source overlay filter if channel provided
        source_filter = ""
        if source_channel:
            source_filter = "," + build_source_overlay_filter(source_channel, target_height)

        # Build filter chain
        if caption_file and os.path.exists(caption_file):
            escaped_caption = caption_file.replace("\\", "/").replace(":", "\\:")
            filter_chain = (
                f"crop=w={crop_width}:h={crop_height}:x='{x_expr}':y={crop_top},"
                f"scale={target_width}:{target_height},"
                f"ass='{escaped_caption}'{source_filter}"
            )
        else:
            filter_chain = (
                f"crop=w={crop_width}:h={crop_height}:x='{x_expr}':y={crop_top},"
                f"scale={target_width}:{target_height}{source_filter}"
            )

        cmd = [
            "ffmpeg", "-y",
            "-i", str(input_path),
            "-vf", filter_chain,
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "23",
            "-c:a", "aac",
            "-b:a", "128k",
            str(output_path)
        ]

        try:
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                logger.error(f"FFmpeg expression reframe error: {result.stderr[-500:]}")
                return False
            return True
        except Exception as e:
            logger.error(f"FFmpeg expression reframe exception: {e}")
            return False

    def _process_frames_with_tracking(
        self,
        input_path: str,
        output_path: str,
        frame_x_positions: List[int],
        crop_width: int,
        crop_height: int,
        target_width: int,
        target_height: int,
        fps: float
    ) -> None:
        """
        Process video frames with dynamic crop positions.
        Uses XVID codec in AVI container for reliable frame timing.

        Args:
            input_path: Source video path
            output_path: Output video path (no audio, AVI format)
            frame_x_positions: List of crop_left for each frame
            crop_width: Crop region width
            crop_height: Crop region height
            target_width: Output width
            target_height: Output height
            fps: Frame rate
        """
        cap = cv2.VideoCapture(input_path)
        source_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        source_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        actual_fps = cap.get(cv2.CAP_PROP_FPS)
        total_frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

        # Use actual FPS from video for accurate timing
        fps = actual_fps if actual_fps > 0 else fps

        # Calculate vertical crop position (centered vertically)
        crop_top = int((source_height - crop_height) / 2)

        # Use XVID codec for reliable frame timing (AVI container expected)
        fourcc = cv2.VideoWriter_fourcc(*'XVID')
        out = cv2.VideoWriter(output_path, fourcc, fps, (target_width, target_height))

        if not out.isOpened():
            # Fallback to mp4v if XVID fails
            logger.warning("XVID codec failed, falling back to mp4v")
            fourcc = cv2.VideoWriter_fourcc(*'mp4v')
            out = cv2.VideoWriter(output_path, fourcc, fps, (target_width, target_height))

        frame_idx = 0
        total_frames = len(frame_x_positions)

        logger.info(f"Processing {total_frame_count} frames at {fps:.2f} FPS")

        try:
            while True:
                ret, frame = cap.read()
                if not ret:
                    break

                # Get crop position for this frame
                if frame_idx < total_frames:
                    crop_left = frame_x_positions[frame_idx]
                else:
                    crop_left = frame_x_positions[-1] if frame_x_positions else 0

                # Ensure crop bounds are valid
                crop_left = max(0, min(crop_left, source_width - crop_width))

                # Crop and resize
                cropped = frame[crop_top:crop_top + crop_height, crop_left:crop_left + crop_width]

                # Verify crop dimensions and pad if necessary
                if cropped.shape[0] != crop_height or cropped.shape[1] != crop_width:
                    # Create black frame and paste cropped content
                    padded = np.zeros((crop_height, crop_width, 3), dtype=np.uint8)
                    h = min(cropped.shape[0], crop_height)
                    w = min(cropped.shape[1], crop_width)
                    if h > 0 and w > 0:
                        padded[:h, :w] = cropped[:h, :w]
                    cropped = padded

                resized = cv2.resize(cropped, (target_width, target_height))

                out.write(resized)
                frame_idx += 1

                # Log progress periodically
                if frame_idx % 300 == 0:
                    logger.info(f"Processing frame {frame_idx}/{total_frame_count}")

        finally:
            cap.release()
            out.release()

        logger.info(f"Processed {frame_idx} frames")

    def _mux_audio(
        self,
        original_video: str,
        processed_video: str,
        output_path: str,
        caption_file: str = None,
        source_channel: str = None
    ) -> None:
        """
        Mux audio from original video with processed video.
        Ensures proper audio-video synchronization.
        Optionally burns in captions and source channel overlay.

        Args:
            original_video: Original video with audio
            processed_video: Processed video without audio
            output_path: Final output path
            caption_file: Optional path to ASS subtitle file for captions
            source_channel: Optional source channel name for overlay
        """
        # Get video properties for sync
        cap = cv2.VideoCapture(processed_video)
        processed_fps = cap.get(cv2.CAP_PROP_FPS)
        processed_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        processed_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()

        cap = cv2.VideoCapture(original_video)
        original_fps = cap.get(cv2.CAP_PROP_FPS)
        original_duration = cap.get(cv2.CAP_PROP_FRAME_COUNT) / original_fps
        cap.release()

        processed_duration = processed_frames / processed_fps if processed_fps > 0 else original_duration

        logger.info(f"Muxing: processed={processed_frames}f@{processed_fps:.2f}fps ({processed_duration:.2f}s), original={original_duration:.2f}s")

        # Build source overlay filter if channel provided
        source_filter = ""
        if source_channel:
            source_filter = "," + build_source_overlay_filter(source_channel, processed_height)

        # Build FFmpeg command
        if caption_file and os.path.exists(caption_file):
            # With caption: apply ass filter to video before encoding
            logger.info(f"Adding captions from: {caption_file}")
            escaped_caption = caption_file.replace("\\", "/").replace(":", "\\:")

            cmd = [
                "ffmpeg",
                "-i", processed_video,     # Video input (no audio)
                "-i", original_video,      # Audio source
                "-vf", f"ass='{escaped_caption}'{source_filter}",  # Burn in captions + source
                "-c:v", "libx264",
                "-preset", "fast",
                "-crf", "23",
                "-c:a", "copy",  # Copy audio to prevent desync
                "-map", "0:v:0",           # Video from first input
                "-map", "1:a:0",           # Audio from second input
                "-t", str(processed_duration),  # Limit to processed video duration
                "-y",
                output_path
            ]
        elif source_channel:
            # With source channel only
            cmd = [
                "ffmpeg",
                "-i", processed_video,     # Video input (no audio)
                "-i", original_video,      # Audio source
                "-vf", build_source_overlay_filter(source_channel, processed_height),
                "-c:v", "libx264",
                "-preset", "fast",
                "-crf", "23",
                "-c:a", "copy",  # Copy audio to prevent desync
                "-map", "0:v:0",           # Video from first input
                "-map", "1:a:0",           # Audio from second input
                "-t", str(processed_duration),  # Limit to processed video duration
                "-y",
                output_path
            ]
        else:
            # Without caption: simpler mux
            cmd = [
                "ffmpeg",
                "-i", processed_video,     # Video input (no audio)
                "-i", original_video,      # Audio source
                "-c:v", "libx264",
                "-preset", "fast",
                "-crf", "23",
                "-c:a", "copy",  # Copy audio to prevent desync
                "-map", "0:v:0",           # Video from first input
                "-map", "1:a:0",           # Audio from second input
                "-t", str(processed_duration),  # Limit to processed video duration
                "-y",
                output_path
            ]

        try:
            result = subprocess.run(cmd, check=True, capture_output=True, text=True)
            logger.info(f"Audio mux complete: {output_path}")
        except subprocess.CalledProcessError as e:
            logger.error(f"FFmpeg mux error: {e.stderr}")
            raise

    def reframe_all_formats_with_speaker_tracking(
        self,
        input_path: str,
        output_dir: str,
        clip_id: int,
        crop_timeline: List[Dict],
        clip_start: float = 0.0,
        clip_duration: float = None,
        caption_file: str = None
    ) -> Dict[str, str]:
        """
        Reframe video to all target formats with speaker-aware tracking.

        Args:
            input_path: Source video path (16:9)
            output_dir: Output directory
            clip_id: Clip ID for naming
            crop_timeline: Keyframes from SpeakerFaceMatcher
            clip_start: Start time of clip
            clip_duration: Duration of clip
            caption_file: Optional path to ASS subtitle file for captions

        Returns:
            Dictionary mapping format to output path
        """
        output_files = {}

        for ratio in config.TARGET_FORMATS:
            ratio_key = ratio.replace(":", "x")
            output_path = os.path.join(
                output_dir,
                f"clip_{clip_id:03d}_{ratio_key}.mp4"
            )

            logger.info(f"Speaker-aware reframing to {ratio}")
            self.reframe_with_speaker_tracking(
                input_path,
                output_path,
                crop_timeline,
                ratio,
                clip_start,
                clip_duration,
                caption_file
            )

            output_files[ratio] = output_path

        return output_files
