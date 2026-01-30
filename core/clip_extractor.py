# services/clip_extractor.py
"""
Clip Extractor service (Story 1.7)
Extracts individual clip videos from source video using FFmpeg
with keyframe snapping, parallel extraction, and quality validation
"""

import os
import subprocess
import json
from typing import Dict, List, Optional, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed
from core.utils import logger
from core.validators import validate_job_id, validate_clip_id
import config


class ClipExtractor:
    """
    Extracts individual clip videos from source video using FFmpeg.

    Features:
    - Audio sync with -c:a copy
    - Keyframe snapping for clean cuts
    - Parallel extraction (configurable concurrency)
    - Quality validation (file size, duration, playability)
    """

    def __init__(self, base_dir: str = None):
        """
        Initialize clip extractor.

        Args:
            base_dir: Base directory for temp files
        """
        self.base_dir = base_dir or config.BASE_DIR
        self.extract_config = config.FFMPEG_EXTRACT_CONFIG
        self.parallel_config = config.PARALLEL_CONFIG
        self.validation_config = config.VALIDATION_CONFIG
        logger.info("ClipExtractor initialized with parallel extraction support")

    def extract_clip(
        self,
        job_id: str,
        clip_id: int,
        source_video: str,
        start_time: float,
        end_time: float,
        snap_to_keyframe: bool = True
    ) -> Dict:
        """
        Extract clip from source video with keyframe snapping.

        Args:
            job_id: Job identifier
            clip_id: Clip ID (integer)
            source_video: Path to source video file
            start_time: Clip start time in seconds
            end_time: Clip end time in seconds
            snap_to_keyframe: Whether to snap to nearest keyframe

        Returns:
            Dictionary with extraction result:
            {
                'clip_id': int,
                'output_path': str,
                'success': bool,
                'duration': float,
                'file_size': int,
                'validated': bool,
                'error': str (if failed)
            }

        Raises:
            FileNotFoundError: If source video doesn't exist
        """
        # Validate inputs to prevent path traversal
        validate_job_id(job_id)
        validate_clip_id(clip_id)

        if not os.path.exists(source_video):
            raise FileNotFoundError(f"Source video not found: {source_video}")

        # Create clips directory
        clips_dir = os.path.join(self.base_dir, "temp", job_id, "clips")
        os.makedirs(clips_dir, exist_ok=True)

        # Generate output filename
        output_filename = f"clip_{clip_id:02d}_raw.mp4"
        output_path = os.path.join(clips_dir, output_filename)

        # Keyframe snapping
        if snap_to_keyframe and self.extract_config.get('keyframe_snap', True):
            snapped_start = self._snap_to_keyframe(
                source_video,
                start_time,
                self.extract_config.get('snap_threshold_sec', 0.5)
            )
        else:
            snapped_start = start_time

        # Calculate duration
        duration = end_time - snapped_start

        logger.info(f"Extracting clip {clip_id}: {snapped_start:.2f}s -> {end_time:.2f}s (duration: {duration:.2f}s)")

        try:
            # Build FFmpeg command
            cmd = self._build_ffmpeg_command(
                source_video,
                output_path,
                snapped_start,
                duration
            )

            # Execute with timeout
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.parallel_config.get('timeout_per_clip_sec', 120)
            )

            if result.returncode != 0:
                logger.error(f"FFmpeg failed for clip {clip_id}: {result.stderr}")
                return {
                    'clip_id': clip_id,
                    'output_path': None,
                    'success': False,
                    'error': result.stderr[:500]
                }

            # Validate output
            validation = self._validate_clip(output_path, duration)

            logger.info(f"Clip {clip_id} extracted: {output_path} (valid: {validation['valid']})")

            return {
                'clip_id': clip_id,
                'output_path': output_path,
                'success': True,
                'duration': validation['actual_duration'],
                'file_size': validation['file_size'],
                'validated': validation['valid'],
                'validation_details': validation
            }

        except subprocess.TimeoutExpired:
            logger.error(f"Clip {clip_id} extraction timed out")
            return {
                'clip_id': clip_id,
                'output_path': None,
                'success': False,
                'error': 'Extraction timed out'
            }
        except Exception as e:
            logger.error(f"Error extracting clip {clip_id}: {e}")
            return {
                'clip_id': clip_id,
                'output_path': None,
                'success': False,
                'error': str(e)
            }

    def _build_ffmpeg_command(
        self,
        input_path: str,
        output_path: str,
        start_time: float,
        duration: float
    ) -> List[str]:
        """
        Build FFmpeg command for clip extraction.

        Args:
            input_path: Source video path
            output_path: Output clip path
            start_time: Start time in seconds
            duration: Duration in seconds

        Returns:
            FFmpeg command as list
        """
        cmd = [
            'ffmpeg', '-y',
            '-ss', str(start_time),
            '-i', input_path,
            '-t', str(duration),
            '-c:v', self.extract_config.get('video_codec', 'libx264'),
            '-preset', self.extract_config.get('video_preset', 'fast'),
            '-crf', str(self.extract_config.get('video_crf', 23)),
            '-c:a', 'aac',
            '-b:a', '192k',
            '-af', 'aresample=async=1:first_pts=0',
            '-avoid_negative_ts', 'make_zero',
            output_path
        ]
        return cmd

    def _snap_to_keyframe(
        self,
        video_path: str,
        target_time: float,
        threshold: float
    ) -> float:
        """
        Find nearest keyframe to target time.

        Args:
            video_path: Path to video file
            target_time: Target time in seconds
            threshold: Maximum allowed deviation

        Returns:
            Snapped time (keyframe time or original if no keyframe found)
        """
        try:
            # Use FFprobe to find keyframes
            cmd = [
                'ffprobe',
                '-select_streams', 'v:0',
                '-show_frames',
                '-show_entries', 'frame=pkt_pts_time,key_frame',
                '-read_intervals', f'{max(0, target_time - threshold)}%{target_time + threshold}',
                '-of', 'json',
                video_path
            ]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=10
            )

            if result.returncode != 0:
                logger.warning(f"FFprobe failed, using original time: {result.stderr}")
                return target_time

            data = json.loads(result.stdout)
            frames = data.get('frames', [])

            # Find keyframes
            keyframes = []
            for frame in frames:
                if frame.get('key_frame') == 1:
                    pts = frame.get('pkt_pts_time')
                    if pts:
                        keyframes.append(float(pts))

            if not keyframes:
                logger.debug(f"No keyframes found near {target_time}s, using original")
                return target_time

            # Find nearest keyframe
            nearest = min(keyframes, key=lambda x: abs(x - target_time))
            distance = abs(nearest - target_time)

            if distance <= threshold:
                logger.debug(f"Snapped {target_time:.2f}s to keyframe {nearest:.2f}s")
                return nearest
            else:
                logger.debug(f"Keyframe {nearest:.2f}s too far ({distance:.2f}s), using original")
                return target_time

        except Exception as e:
            logger.warning(f"Keyframe detection failed: {e}")
            return target_time

    def _validate_clip(self, clip_path: str, expected_duration: float) -> Dict:
        """
        Validate extracted clip.

        Args:
            clip_path: Path to extracted clip
            expected_duration: Expected duration in seconds

        Returns:
            Validation result dictionary
        """
        result = {
            'valid': True,
            'file_size': 0,
            'actual_duration': 0.0,
            'playable': False,
            'issues': []
        }

        if not os.path.exists(clip_path):
            result['valid'] = False
            result['issues'].append('File does not exist')
            return result

        # Check file size
        file_size = os.path.getsize(clip_path)
        result['file_size'] = file_size

        min_size = self.validation_config.get('min_file_size_bytes', 100_000)
        if file_size < min_size:
            result['valid'] = False
            result['issues'].append(f'File too small: {file_size} < {min_size} bytes')

        # Check duration and playability with FFprobe
        if self.validation_config.get('verify_playable', True):
            probe_result = self._probe_clip(clip_path)
            result['actual_duration'] = probe_result.get('duration', 0)
            result['playable'] = probe_result.get('playable', False)

            if not result['playable']:
                result['valid'] = False
                result['issues'].append('Clip is not playable')

            # Check duration tolerance
            tolerance = self.validation_config.get('duration_tolerance_sec', 0.5)
            duration_diff = abs(result['actual_duration'] - expected_duration)
            if duration_diff > tolerance:
                result['issues'].append(
                    f'Duration mismatch: {result["actual_duration"]:.1f}s vs expected {expected_duration:.1f}s'
                )
                # Don't fail for duration mismatch, just note it

        return result

    def _probe_clip(self, clip_path: str) -> Dict:
        """
        Probe clip with FFprobe for duration and playability.

        Args:
            clip_path: Path to clip file

        Returns:
            Probe result dictionary
        """
        try:
            cmd = [
                'ffprobe',
                '-v', 'quiet',
                '-print_format', 'json',
                '-show_format',
                '-show_streams',
                clip_path
            ]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=10
            )

            if result.returncode != 0:
                return {'playable': False, 'duration': 0}

            data = json.loads(result.stdout)
            duration = float(data.get('format', {}).get('duration', 0))

            # Check for video and audio streams
            streams = data.get('streams', [])
            has_video = any(s.get('codec_type') == 'video' for s in streams)
            has_audio = any(s.get('codec_type') == 'audio' for s in streams)

            return {
                'playable': has_video and has_audio,
                'duration': duration,
                'has_video': has_video,
                'has_audio': has_audio
            }

        except Exception as e:
            logger.warning(f"Probe failed: {e}")
            return {'playable': False, 'duration': 0}

    def extract_all_clips(
        self,
        job_id: str,
        source_video: str,
        clips: List[Dict],
        parallel: bool = True,
        progress_callback=None
    ) -> Dict[int, Dict]:
        """
        Extract all clips for a job with optional parallel processing.

        Args:
            job_id: Job identifier
            source_video: Path to source video
            clips: List of clip dictionaries with 'id', 'start', 'end'
            parallel: Whether to use parallel extraction
            progress_callback: Optional callback(clip_id, total, status)

        Returns:
            Dictionary mapping clip_id to extraction result
        """
        results = {}
        total_clips = len(clips)

        if parallel:
            max_workers = self.parallel_config.get('max_concurrent', 3)
            logger.info(f"Extracting {total_clips} clips with {max_workers} parallel workers")

            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                # Submit all extraction jobs
                futures = {}
                for clip in clips:
                    clip_id = clip.get('id', clip.get('clip_id', 0))
                    start_time = clip.get('start', 0)
                    end_time = clip.get('end', 0)

                    future = executor.submit(
                        self.extract_clip,
                        job_id,
                        clip_id,
                        source_video,
                        start_time,
                        end_time
                    )
                    futures[future] = clip_id

                # Collect results as they complete
                completed = 0
                for future in as_completed(futures):
                    clip_id = futures[future]
                    try:
                        result = future.result()
                        results[clip_id] = result
                    except Exception as e:
                        logger.error(f"Clip {clip_id} extraction failed: {e}")
                        results[clip_id] = {
                            'clip_id': clip_id,
                            'success': False,
                            'error': str(e)
                        }

                    completed += 1
                    if progress_callback:
                        progress_callback(clip_id, total_clips, 'extracted')

        else:
            # Sequential extraction
            logger.info(f"Extracting {total_clips} clips sequentially")
            for i, clip in enumerate(clips):
                clip_id = clip.get('id', clip.get('clip_id', i + 1))
                start_time = clip.get('start', 0)
                end_time = clip.get('end', 0)

                result = self.extract_clip(
                    job_id,
                    clip_id,
                    source_video,
                    start_time,
                    end_time
                )
                results[clip_id] = result

                if progress_callback:
                    progress_callback(clip_id, total_clips, 'extracted')

        # Summary
        success_count = sum(1 for r in results.values() if r.get('success', False))
        validated_count = sum(1 for r in results.values() if r.get('validated', False))
        logger.info(f"Extraction complete: {success_count}/{total_clips} successful, {validated_count} validated")

        return results

    def get_keyframe_times(self, video_path: str, max_count: int = 100) -> List[float]:
        """
        Get list of keyframe times from video.

        Args:
            video_path: Path to video file
            max_count: Maximum keyframes to return

        Returns:
            List of keyframe times in seconds
        """
        try:
            cmd = [
                'ffprobe',
                '-select_streams', 'v:0',
                '-show_frames',
                '-show_entries', 'frame=pkt_pts_time,key_frame',
                '-of', 'json',
                video_path
            ]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=60
            )

            if result.returncode != 0:
                return []

            data = json.loads(result.stdout)
            frames = data.get('frames', [])

            keyframes = []
            for frame in frames:
                if frame.get('key_frame') == 1:
                    pts = frame.get('pkt_pts_time')
                    if pts:
                        keyframes.append(float(pts))
                        if len(keyframes) >= max_count:
                            break

            return keyframes

        except Exception as e:
            logger.warning(f"Failed to get keyframes: {e}")
            return []
