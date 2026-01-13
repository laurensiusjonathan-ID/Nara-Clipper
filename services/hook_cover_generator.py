# services/hook_cover_generator.py
"""
Hook Cover Generator for viral clips (Story 1.6)
Generates eye-catching cover videos with hook text, Ken Burns effect, and TTS VO
"""

import os
import subprocess
import asyncio
from typing import Dict, List, Optional
from utils import logger
import config


class HookCoverGenerator:
    """
    Generates hook covers for viral clips.

    Features:
    - Hook type-specific styling (quote, reaction, question, controversial)
    - Ken Burns zoom effect
    - Text overlay with emoji
    - TTS voice over using edge-tts
    """

    def __init__(self):
        """Initialize HookCoverGenerator with config settings."""
        self.config = config.HOOK_COVER_CONFIG
        self.styles = config.HOOK_TYPE_STYLES
        self.ken_burns = config.KEN_BURNS_CONFIG
        self.tts_voice = "id-ID-ArdiNeural"  # Indonesian male voice

    def generate_cover(
        self,
        video_path: str,
        clip_metadata: Dict,
        output_dir: str,
        job_id: str
    ) -> Optional[str]:
        """
        Generate a hook cover video for a clip.

        Args:
            video_path: Path to the source video
            clip_metadata: Clip metadata with hook, hook_type, start, end
            output_dir: Directory to save the cover
            job_id: Job identifier

        Returns:
            Path to generated cover video, or None if failed
        """
        try:
            clip_id = clip_metadata.get('clip_id', 1)
            hook_type = clip_metadata.get('hook_type', 'quote')
            hook_text = clip_metadata.get('text', clip_metadata.get('hook', ''))

            # Validate hook_type
            if hook_type not in self.styles:
                hook_type = 'quote'  # Default fallback

            # Get style settings
            style = self.styles[hook_type]

            # Prepare hook text for display (with emoji and wrapper)
            formatted_text = self._format_hook_text(hook_text, style)

            # Generate TTS audio - duration based on TTS
            tts_output = os.path.join(output_dir, f"tts_{clip_id}.mp3")
            tts_duration = self._generate_tts(hook_text, tts_output)

            if tts_duration is None or tts_duration <= 0:
                # Fallback to calculated duration if TTS fails
                logger.warning(f"TTS failed for clip {clip_id}, using calculated duration")
                tts_duration = self._calculate_duration(hook_text)
                tts_output = None

            # Output path
            output_path = os.path.join(output_dir, f"cover_{clip_id}.mp4")

            # Get clip start time for frame extraction
            start_time = clip_metadata.get('start', 0)

            # Generate cover with FFmpeg
            success = self._generate_cover_video(
                video_path=video_path,
                output_path=output_path,
                start_time=start_time,
                duration=tts_duration,
                text=formatted_text,
                style=style,
                hook_type=hook_type,
                tts_audio_path=tts_output
            )

            if success:
                logger.info(f"Generated hook cover: {output_path}")
                return output_path
            else:
                logger.error(f"Failed to generate cover for clip {clip_id}")
                return None

        except Exception as e:
            logger.error(f"Error generating hook cover: {e}")
            return None

    def _generate_tts(self, text: str, output_path: str) -> Optional[float]:
        """
        Generate TTS audio using edge-tts.

        Args:
            text: Text to convert to speech
            output_path: Path to save the audio file

        Returns:
            Duration of the generated audio in seconds, or None if failed
        """
        try:
            import edge_tts

            async def _generate():
                communicate = edge_tts.Communicate(text, self.tts_voice)
                await communicate.save(output_path)

            # Run async function
            asyncio.run(_generate())

            # Get audio duration using ffprobe
            if os.path.exists(output_path):
                duration = self._get_audio_duration(output_path)
                logger.info(f"TTS generated: {output_path} ({duration:.2f}s)")
                return duration
            return None

        except Exception as e:
            logger.error(f"TTS generation failed: {e}")
            return None

    def _get_audio_duration(self, audio_path: str) -> float:
        """Get audio duration using ffprobe."""
        try:
            cmd = [
                'ffprobe', '-v', 'quiet',
                '-show_entries', 'format=duration',
                '-of', 'default=noprint_wrappers=1:nokey=1',
                audio_path
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            if result.returncode == 0:
                return float(result.stdout.strip())
        except Exception as e:
            logger.error(f"Error getting audio duration: {e}")
        return 0.0

    def _calculate_duration(self, hook_text: str) -> float:
        """
        Calculate cover duration based on text length.

        Args:
            hook_text: The hook text to display

        Returns:
            Duration in seconds (1.5-3.0)
        """
        min_dur, max_dur = self.config['duration_sec']
        word_count = len(hook_text.split())

        # Linear interpolation based on word count
        # 1-3 words = min_dur, 10+ words = max_dur
        ratio = min(word_count / self.config['max_words'], 1.0)
        duration = min_dur + (max_dur - min_dur) * ratio

        return round(duration, 1)

    def _format_hook_text(self, text: str, style: Dict) -> str:
        """
        Format hook text with wrapper, limit word count, and wrap lines.

        Args:
            text: Raw hook text
            style: Style configuration

        Returns:
            Formatted text with emoji, wrapper, and line breaks
        """
        # Limit word count
        words = text.split()
        if len(words) > self.config['max_words']:
            words = words[:self.config['max_words']]
            text = ' '.join(words)

        # Apply text wrapper
        wrapper = style.get('text_wrapper', '{text}')
        formatted = wrapper.replace('{text}', text)

        # Add emoji
        emoji = style.get('emoji', '')
        formatted = f"{emoji} {formatted}"

        # Wrap text to prevent cutoff (max ~20 chars per line for 1080px width)
        formatted = self._wrap_text(formatted, max_chars_per_line=20)

        return formatted

    def _wrap_text(self, text: str, max_chars_per_line: int = 20) -> str:
        """
        Wrap text into multiple lines for display.

        Args:
            text: Text to wrap
            max_chars_per_line: Maximum characters per line

        Returns:
            Text with newlines inserted
        """
        words = text.split()
        lines = []
        current_line = []
        current_length = 0

        for word in words:
            word_len = len(word)
            if current_length + word_len + (1 if current_line else 0) <= max_chars_per_line:
                current_line.append(word)
                current_length += word_len + (1 if len(current_line) > 1 else 0)
            else:
                if current_line:
                    lines.append(' '.join(current_line))
                current_line = [word]
                current_length = word_len

        if current_line:
            lines.append(' '.join(current_line))

        return '\n'.join(lines)

    def _get_text_style_filter(self, style: Dict) -> str:
        """
        Get FFmpeg drawtext filter parameters based on text style.

        Args:
            style: Style configuration

        Returns:
            FFmpeg font style string
        """
        return f"fontfile=/Windows/Fonts/impact.ttf:fontsize={self.config['font_size']}"

    def _get_background_filter(self, style: Dict, duration: float) -> str:
        """
        Get FFmpeg filter for background effect.

        Args:
            style: Style configuration
            duration: Cover duration

        Returns:
            FFmpeg filter string for background
        """
        bg_type = style.get('background', 'blur_frame')

        if bg_type == 'blur_frame':
            return "boxblur=20:5"
        elif bg_type == 'dark_overlay_70':
            return "colorchannelmixer=aa=0.7"
        elif bg_type == 'gradient_blue':
            # Dark blue tint
            return "colorbalance=bs=0.3:bm=0.3:bh=0.2"
        elif bg_type == 'red_tint_30':
            return "colorbalance=rs=0.3:rm=0.2:rh=0.1"
        else:
            return "boxblur=10:3"

    def _get_ken_burns_filter(self, duration: float, width: int = 1080, height: int = 1920) -> str:
        """
        Get FFmpeg filter for Ken Burns zoom effect.

        Args:
            duration: Cover duration
            width: Output width
            height: Output height

        Returns:
            FFmpeg filter string for Ken Burns effect
        """
        zoom_start = self.ken_burns['zoom_start']
        zoom_end = self.ken_burns['zoom_end']

        # Zoom expression: linear interpolation from start to end
        # on_frame / n_frames gives progress 0-1
        zoom_expr = f"{zoom_start}+({zoom_end}-{zoom_start})*(on/({duration}*25))"

        # Center the zoom
        return f"zoompan=z='{zoom_expr}':d={int(duration * 25)}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={width}x{height}"

    def _generate_cover_video(
        self,
        video_path: str,
        output_path: str,
        start_time: float,
        duration: float,
        text: str,
        style: Dict,
        hook_type: str,
        tts_audio_path: Optional[str] = None
    ) -> bool:
        """
        Generate the cover video using FFmpeg.

        Args:
            video_path: Source video path
            output_path: Output cover path
            start_time: Start time for frame extraction
            duration: Cover duration
            text: Formatted hook text
            style: Style configuration
            hook_type: Type of hook
            tts_audio_path: Path to TTS audio file (optional)

        Returns:
            True if successful, False otherwise
        """
        try:
            # Get background filter
            bg_filter = self._get_background_filter(style, duration)

            # Escape text for FFmpeg
            escaped_text = self._escape_text_for_ffmpeg(text)

            # Get text color
            text_color = style.get('color', '#FFFFFF')

            # Build FFmpeg command based on whether we have TTS audio
            if tts_audio_path and os.path.exists(tts_audio_path):
                # Use TTS audio
                filter_complex = (
                    f"[0:v]trim=start={start_time}:duration={duration},setpts=PTS-STARTPTS,"
                    f"{bg_filter},"
                    f"scale=1080:1920:force_original_aspect_ratio=decrease,"
                    f"pad=1080:1920:(ow-iw)/2:(oh-ih)/2,"
                    f"zoompan=z='min(max(zoom,pzoom)+0.0015,1.15)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=25,"
                    f"drawtext=text='{escaped_text}':"
                    f"fontfile='C\\:/Windows/Fonts/BebasNeue-Regular.ttf':"
                    f"fontsize={self.config['font_size']}:"
                    f"fontcolor={text_color}:"
                    f"x=(w-text_w)/2:y=(h-text_h)/2:"
                    f"line_spacing=10:"
                    f"alpha='if(lt(t,0.5),t/0.5,1)':"
                    f"borderw=4:bordercolor=black[v];"
                    f"[1:a]afade=t=out:st={duration-0.1}:d=0.1[a]"
                )

                cmd = [
                    'ffmpeg', '-y',
                    '-i', video_path,
                    '-i', tts_audio_path,
                    '-filter_complex', filter_complex,
                    '-map', '[v]',
                    '-map', '[a]',
                    '-c:v', 'libx264',
                    '-preset', 'fast',
                    '-crf', '23',
                    '-c:a', 'aac',
                    '-b:a', '192k',
                    '-t', str(duration),
                    output_path
                ]
            else:
                # Fallback: use clip audio with echo effect
                filter_complex = (
                    f"[0:v]trim=start={start_time}:duration={duration},setpts=PTS-STARTPTS,"
                    f"{bg_filter},"
                    f"scale=1080:1920:force_original_aspect_ratio=decrease,"
                    f"pad=1080:1920:(ow-iw)/2:(oh-ih)/2,"
                    f"zoompan=z='min(max(zoom,pzoom)+0.0015,1.15)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=25,"
                    f"drawtext=text='{escaped_text}':"
                    f"fontfile='C\\:/Windows/Fonts/BebasNeue-Regular.ttf':"
                    f"fontsize={self.config['font_size']}:"
                    f"fontcolor={text_color}:"
                    f"x=(w-text_w)/2:y=(h-text_h)/2:"
                    f"line_spacing=10:"
                    f"alpha='if(lt(t,0.5),t/0.5,1)':"
                    f"borderw=4:bordercolor=black[v];"
                    f"[0:a]atrim=start={start_time}:duration={duration},asetpts=PTS-STARTPTS,"
                    f"aecho=0.8:0.9:50:0.3[a]"
                )

                cmd = [
                    'ffmpeg', '-y',
                    '-i', video_path,
                    '-filter_complex', filter_complex,
                    '-map', '[v]',
                    '-map', '[a]',
                    '-c:v', 'libx264',
                    '-preset', 'fast',
                    '-crf', '23',
                    '-c:a', 'aac',
                    '-b:a', '128k',
                    '-t', str(duration),
                    output_path
                ]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=180  # Increased timeout for longer videos
            )

            if result.returncode != 0:
                logger.error(f"FFmpeg error: {result.stderr}")
                return False

            return os.path.exists(output_path)

        except subprocess.TimeoutExpired:
            logger.error("FFmpeg timed out generating cover")
            return False
        except Exception as e:
            logger.error(f"Error in _generate_cover_video: {e}")
            return False

    def _escape_text_for_ffmpeg(self, text: str) -> str:
        """
        Escape text for FFmpeg drawtext filter.

        Args:
            text: Raw text

        Returns:
            Escaped text safe for FFmpeg
        """
        # Escape special characters for FFmpeg
        text = text.replace("\\", "\\\\")
        text = text.replace("'", "\\'")
        text = text.replace(":", "\\:")
        text = text.replace("%", "\\%")
        return text

    def generate_covers_batch(
        self,
        video_path: str,
        clips: List[Dict],
        output_dir: str,
        job_id: str
    ) -> List[Dict]:
        """
        Generate covers for multiple clips.

        Args:
            video_path: Path to source video
            clips: List of clip metadata
            output_dir: Output directory
            job_id: Job identifier

        Returns:
            List of clips with cover_path added
        """
        os.makedirs(output_dir, exist_ok=True)

        for clip in clips:
            cover_path = self.generate_cover(
                video_path=video_path,
                clip_metadata=clip,
                output_dir=output_dir,
                job_id=job_id
            )
            clip['cover_path'] = cover_path

        return clips

    def get_style_for_hook_type(self, hook_type: str) -> Dict:
        """
        Get style configuration for a hook type.

        Args:
            hook_type: Type of hook (quote, reaction, question, controversial)

        Returns:
            Style dictionary
        """
        return self.styles.get(hook_type, self.styles['quote'])
