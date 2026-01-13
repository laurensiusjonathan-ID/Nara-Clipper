"""
Clip Composer Service
Composes final clips by combining hook cover, main clip with captions, and normalizing audio.
Story 1.8.5: Final Clip Composition
"""

import os
import subprocess
import tempfile
from typing import Dict, List, Optional
import config
from utils import logger


class ClipComposer:
    """
    Composes final clips from hook covers, main clips, and captions.

    Pipeline:
    1. Prepare hook cover (optional)
    2. Prepare main clip
    3. Burn captions into main clip
    4. Concatenate segments (hook + main)
    5. Normalize audio (-16 LUFS)
    6. Validate output
    """

    def __init__(self):
        """Initialize composer with config"""
        self.concat_config = config.CONCAT_CONFIG
        self.burn_in_config = config.BURN_IN_CONFIG
        self.output_config = config.OUTPUT_CONFIG
        self.base_dir = config.BASE_DIR
        logger.info("ClipComposer initialized")

    def compose_clip(
        self,
        job_id: str,
        clip_id: int,
        main_clip_path: str,
        caption_path: Optional[str] = None,
        hook_cover_path: Optional[str] = None,
        output_dir: Optional[str] = None
    ) -> Dict:
        """
        Compose a final clip from all elements.

        Args:
            job_id: Job identifier
            clip_id: Clip number
            main_clip_path: Path to extracted main clip
            caption_path: Path to ASS caption file (optional)
            hook_cover_path: Path to hook cover video (optional)
            output_dir: Output directory (default: temp/{job_id})

        Returns:
            {
                'success': bool,
                'output_path': str,
                'duration': float,
                'file_size': int,
                'issues': List[str]
            }
        """
        logger.info(f"Composing clip {clip_id} for job {job_id}")

        # Setup output path
        if output_dir is None:
            output_dir = os.path.join(self.base_dir, "temp", job_id)
        os.makedirs(output_dir, exist_ok=True)

        output_path = os.path.join(output_dir, f"final_{clip_id:02d}.mp4")
        issues = []

        try:
            # Step 1: Burn captions into main clip (if captions provided)
            if caption_path and os.path.exists(caption_path):
                main_with_captions = self._burn_captions(
                    main_clip_path, caption_path, output_dir, clip_id
                )
                if main_with_captions is None:
                    issues.append("Caption burn-in failed, using main clip without captions")
                    main_with_captions = main_clip_path
            else:
                main_with_captions = main_clip_path
                logger.info("No captions to burn, using main clip as-is")

            # Step 2: Concatenate hook + main (if hook provided)
            if hook_cover_path and os.path.exists(hook_cover_path):
                concatenated = self._concat_segments(
                    [hook_cover_path, main_with_captions],
                    output_dir,
                    clip_id
                )
                if concatenated is None:
                    issues.append("Concatenation failed, using main clip only")
                    concatenated = main_with_captions
            else:
                concatenated = main_with_captions
                logger.info("No hook cover, using main clip only")

            # Step 3: Normalize audio and create final output
            if self.concat_config.get('audio_normalize', True):
                final_result = self._normalize_audio(concatenated, output_path)
                if not final_result:
                    issues.append("Audio normalization failed, copying without normalization")
                    # Fallback: just copy to output
                    self._copy_video(concatenated, output_path)
            else:
                self._copy_video(concatenated, output_path)

            # Step 4: Validate output
            validation = self._validate_output(output_path)

            # Clean up intermediate files
            self._cleanup_intermediate(output_dir, clip_id, output_path)

            return {
                'success': validation['valid'],
                'output_path': output_path,
                'duration': validation.get('duration', 0),
                'file_size': validation.get('file_size', 0),
                'issues': issues + validation.get('issues', [])
            }

        except Exception as e:
            logger.error(f"Composition failed for clip {clip_id}: {e}")
            return {
                'success': False,
                'output_path': None,
                'duration': 0,
                'file_size': 0,
                'issues': [str(e)]
            }

    def _burn_captions(
        self,
        video_path: str,
        caption_path: str,
        output_dir: str,
        clip_id: int
    ) -> Optional[str]:
        """
        Burn ASS captions into video.

        Returns:
            Path to video with burned captions, or None on failure
        """
        output_path = os.path.join(output_dir, f"captioned_{clip_id:02d}.mp4")

        # Escape path for FFmpeg filter (Windows paths need special handling)
        escaped_caption_path = caption_path.replace('\\', '/').replace(':', '\\:')

        cmd = [
            'ffmpeg', '-y',
            '-i', video_path,
            '-vf', f"ass='{escaped_caption_path}'",
            '-c:v', self.output_config.get('video_codec', 'libx264'),
            '-preset', self.output_config.get('video_preset', 'fast'),
            '-crf', str(self.output_config.get('video_crf', 23)),
            '-c:a', 'copy',
            output_path
        ]

        logger.debug(f"Caption burn-in command: {' '.join(cmd)}")

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300
            )

            if result.returncode == 0 and os.path.exists(output_path):
                logger.info(f"Captions burned successfully: {output_path}")
                return output_path
            else:
                logger.error(f"Caption burn-in failed: {result.stderr}")
                return None

        except subprocess.TimeoutExpired:
            logger.error("Caption burn-in timed out")
            return None
        except Exception as e:
            logger.error(f"Caption burn-in error: {e}")
            return None

    def _concat_segments(
        self,
        segments: List[str],
        output_dir: str,
        clip_id: int
    ) -> Optional[str]:
        """
        Concatenate video segments with crossfade transition.

        Returns:
            Path to concatenated video, or None on failure
        """
        if len(segments) == 1:
            return segments[0]

        output_path = os.path.join(output_dir, f"concat_{clip_id:02d}.mp4")

        # Crossfade duration (0.3 seconds for smooth but not too long transition)
        xfade_duration = 0.3

        # For 2 segments with crossfade transition
        if len(segments) == 2:
            # Get duration of first segment to calculate offset
            first_duration = self._get_video_duration(segments[0])
            if first_duration <= xfade_duration:
                # Fallback to simple concat if first segment is too short
                first_duration = 0
                xfade_duration = 0

            offset = max(0, first_duration - xfade_duration)

            # Build xfade filter for smooth video transition
            # acrossfade for smooth audio transition
            filter_complex = (
                f"[0:v][1:v]xfade=transition=fade:duration={xfade_duration}:offset={offset}[outv];"
                f"[0:a][1:a]acrossfade=d={xfade_duration}:c1=tri:c2=tri[outa]"
            )

            cmd = [
                'ffmpeg', '-y',
                '-i', segments[0],
                '-i', segments[1],
                '-filter_complex', filter_complex,
                '-map', '[outv]',
                '-map', '[outa]',
                '-c:v', self.output_config.get('video_codec', 'libx264'),
                '-preset', self.output_config.get('video_preset', 'fast'),
                '-crf', str(self.output_config.get('video_crf', 23)),
                '-c:a', self.output_config.get('audio_codec', 'aac'),
                '-b:a', self.output_config.get('audio_bitrate', '192k'),
                output_path
            ]
        else:
            # For more than 2 segments, use simple concat
            inputs = []
            filter_parts = []

            for i, segment in enumerate(segments):
                inputs.extend(['-i', segment])
                filter_parts.append(f"[{i}:v:0][{i}:a:0]")

            filter_complex = f"{''.join(filter_parts)}concat=n={len(segments)}:v=1:a=1[outv][outa]"

            cmd = [
                'ffmpeg', '-y',
            ] + inputs + [
                '-filter_complex', filter_complex,
                '-map', '[outv]',
                '-map', '[outa]',
                '-c:v', self.output_config.get('video_codec', 'libx264'),
                '-preset', self.output_config.get('video_preset', 'fast'),
                '-crf', str(self.output_config.get('video_crf', 23)),
                '-c:a', self.output_config.get('audio_codec', 'aac'),
                '-b:a', self.output_config.get('audio_bitrate', '192k'),
                output_path
            ]

        logger.debug(f"Concat command: {' '.join(cmd)}")

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300
            )

            if result.returncode == 0 and os.path.exists(output_path):
                logger.info(f"Segments concatenated: {output_path}")
                return output_path
            else:
                logger.error(f"Concatenation failed: {result.stderr}")
                return None

        except subprocess.TimeoutExpired:
            logger.error("Concatenation timed out")
            return None
        except Exception as e:
            logger.error(f"Concatenation error: {e}")
            return None

    def _get_video_duration(self, video_path: str) -> float:
        """Get video duration using ffprobe."""
        try:
            cmd = [
                'ffprobe', '-v', 'quiet',
                '-show_entries', 'format=duration',
                '-of', 'default=noprint_wrappers=1:nokey=1',
                video_path
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            if result.returncode == 0:
                return float(result.stdout.strip())
        except Exception as e:
            logger.error(f"Error getting video duration: {e}")
        return 0.0

    def _normalize_audio(self, input_path: str, output_path: str) -> bool:
        """
        Normalize audio to target LUFS.

        Returns:
            True on success, False on failure
        """
        target_lufs = self.concat_config.get('target_lufs', -16)

        cmd = [
            'ffmpeg', '-y',
            '-i', input_path,
            '-c:v', 'copy',
            '-af', f"loudnorm=I={target_lufs}:LRA=11:TP=-1.5",
            '-c:a', self.output_config.get('audio_codec', 'aac'),
            '-b:a', self.output_config.get('audio_bitrate', '192k'),
            output_path
        ]

        logger.debug(f"Audio normalize command: {' '.join(cmd)}")

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300
            )

            if result.returncode == 0 and os.path.exists(output_path):
                logger.info(f"Audio normalized to {target_lufs} LUFS: {output_path}")
                return True
            else:
                logger.error(f"Audio normalization failed: {result.stderr}")
                return False

        except subprocess.TimeoutExpired:
            logger.error("Audio normalization timed out")
            return False
        except Exception as e:
            logger.error(f"Audio normalization error: {e}")
            return False

    def _copy_video(self, input_path: str, output_path: str) -> bool:
        """Copy video without re-encoding"""
        cmd = [
            'ffmpeg', '-y',
            '-i', input_path,
            '-c', 'copy',
            output_path
        ]

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=120
            )
            return result.returncode == 0

        except Exception as e:
            logger.error(f"Video copy error: {e}")
            return False

    def _validate_output(self, output_path: str) -> Dict:
        """
        Validate composed output.

        Returns:
            {
                'valid': bool,
                'duration': float,
                'file_size': int,
                'issues': List[str]
            }
        """
        issues = []

        # Check file exists
        if not os.path.exists(output_path):
            return {
                'valid': False,
                'duration': 0,
                'file_size': 0,
                'issues': ['Output file does not exist']
            }

        # Check file size
        file_size = os.path.getsize(output_path)
        if file_size < 100_000:  # 100KB minimum
            issues.append(f"File size too small: {file_size} bytes")

        # Probe with FFprobe
        probe = self._probe_video(output_path)

        if not probe.get('playable', False):
            issues.append("Video not playable")

        if not probe.get('has_video', False):
            issues.append("No video stream detected")

        if not probe.get('has_audio', False):
            issues.append("No audio stream detected")

        return {
            'valid': len(issues) == 0,
            'duration': probe.get('duration', 0),
            'file_size': file_size,
            'issues': issues
        }

    def _probe_video(self, video_path: str) -> Dict:
        """Probe video with FFprobe"""
        cmd = [
            'ffprobe',
            '-v', 'quiet',
            '-print_format', 'json',
            '-show_format',
            '-show_streams',
            video_path
        ]

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=30
            )

            if result.returncode != 0:
                return {'playable': False}

            import json
            probe_data = json.loads(result.stdout)

            # Extract info
            duration = float(probe_data.get('format', {}).get('duration', 0))
            streams = probe_data.get('streams', [])

            has_video = any(s.get('codec_type') == 'video' for s in streams)
            has_audio = any(s.get('codec_type') == 'audio' for s in streams)

            return {
                'playable': True,
                'duration': duration,
                'has_video': has_video,
                'has_audio': has_audio
            }

        except Exception as e:
            logger.error(f"Probe error: {e}")
            return {'playable': False}

    def _cleanup_intermediate(
        self,
        output_dir: str,
        clip_id: int,
        final_output: str
    ) -> None:
        """Clean up intermediate files"""
        intermediate_patterns = [
            f"captioned_{clip_id:02d}.mp4",
            f"concat_{clip_id:02d}.mp4"
        ]

        for pattern in intermediate_patterns:
            file_path = os.path.join(output_dir, pattern)
            if os.path.exists(file_path) and file_path != final_output:
                try:
                    os.remove(file_path)
                    logger.debug(f"Cleaned up: {file_path}")
                except Exception as e:
                    logger.warning(f"Failed to clean up {file_path}: {e}")

    def compose_all_clips(
        self,
        job_id: str,
        clips_data: List[Dict],
        progress_callback=None
    ) -> Dict[int, Dict]:
        """
        Compose all clips for a job.

        Args:
            job_id: Job identifier
            clips_data: List of {
                'clip_id': int,
                'main_clip_path': str,
                'caption_path': str (optional),
                'hook_cover_path': str (optional)
            }
            progress_callback: Function(clip_id, progress, message)

        Returns:
            Dict[clip_id, compose_result]
        """
        results = {}
        total_clips = len(clips_data)

        for i, clip_data in enumerate(clips_data):
            clip_id = clip_data['clip_id']

            if progress_callback:
                progress = (i / total_clips) * 100
                progress_callback(clip_id, progress, f"Composing clip {clip_id}...")

            result = self.compose_clip(
                job_id=job_id,
                clip_id=clip_id,
                main_clip_path=clip_data['main_clip_path'],
                caption_path=clip_data.get('caption_path'),
                hook_cover_path=clip_data.get('hook_cover_path')
            )

            results[clip_id] = result

            if progress_callback:
                status = "completed" if result['success'] else "failed"
                progress_callback(
                    clip_id,
                    ((i + 1) / total_clips) * 100,
                    f"Clip {clip_id} {status}"
                )

        logger.info(f"Composed {len([r for r in results.values() if r['success']])} of {total_clips} clips")
        return results
