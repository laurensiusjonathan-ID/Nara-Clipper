# services/hook_cover_generator.py
"""
Hook Cover Generator for viral clips (Story 1.6)
Generates eye-catching cover videos with hook text, Ken Burns effect, and TTS VO
"""

import os
import subprocess
import asyncio
from typing import Dict, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont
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
        job_id: str,
        crop_x: Optional[float] = None,
        video_width: int = 1920
    ) -> Optional[str]:
        """
        Generate a hook cover video for a clip.

        Args:
            video_path: Path to the source video
            clip_metadata: Clip metadata with hook, hook_type, start, end
            output_dir: Directory to save the cover
            job_id: Job identifier
            crop_x: X position for crop mode (center of crop area). If None, uses scale mode.
            video_width: Source video width (for calculating crop position)

        Returns:
            Path to generated cover video, or None if failed
        """
        try:
            clip_id = clip_metadata.get('clip_id', 1)
            hook_type = clip_metadata.get('hook_type', 'quote')
            hook_text = clip_metadata.get('text', clip_metadata.get('hook', ''))

            # Keep original hook_type for TTS prosody (before fallback for visual style)
            tts_hook_type = hook_type

            # Validate hook_type for visual styling only
            if hook_type not in self.styles:
                hook_type = 'quote'  # Default fallback for visual style

            # Get style settings
            style = self.styles[hook_type]

            # Truncate hook text to max_words FIRST (for both display AND TTS)
            words = hook_text.split()
            if len(words) > self.config['max_words']:
                hook_text = ' '.join(words[:self.config['max_words']])
                logger.info(f"Hook text truncated to {self.config['max_words']} words for TTS sync")

            # Prepare hook text for display (with wrapper)
            formatted_text = self._format_hook_text(hook_text, style)

            # Generate TTS audio - uses same truncated text as display
            # Use original tts_hook_type for prosody settings (pitch, rate, volume)
            tts_output = os.path.join(output_dir, f"tts_{clip_id}.mp3")
            tts_duration = self._generate_tts(hook_text, tts_output, hook_type=tts_hook_type)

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
                tts_audio_path=tts_output,
                crop_x=crop_x,
                video_width=video_width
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

    def _generate_tts(self, text: str, output_path: str, hook_type: str = "") -> Optional[float]:
        """Generate TTS audio using edge-tts with prosody settings based on hook type."""
        try:
            import edge_tts

            # Prosody settings based on hook type for more expressive voice
            # V2: Conservative settings - rate tidak ekstrem, fokus pitch untuk emosi
            # Map various hook_type values to prosody categories
            prosody_mapping = {
                # Direct matches
                'shocking': 'shocking',
                'controversial': 'controversial',
                'question': 'question',
                'emotional': 'emotional',
                'quote': 'quote',
                'reaction': 'reaction',
                # LLM variations -> mapped category
                'shocking statement': 'shocking',
                'secret/insight': 'shocking',
                'secret': 'shocking',
                'insight': 'shocking',
                'humor': 'reaction',
                'funny': 'reaction',
                'educational': 'question',
                'inspirational': 'emotional',
                'motivational': 'emotional',
            }

            # V2 Prosody: lebih konservatif, rate tidak lebih dari ±10%
            # Shocking/dramatic = lebih LAMBAT (bukan cepat) untuk efek dramatis
            prosody_settings = {
                'shocking': {'rate': '-5%', 'pitch': '+8Hz', 'volume': '+5%'},
                'controversial': {'rate': '-8%', 'pitch': '-3Hz', 'volume': '+8%'},
                'question': {'rate': '+0%', 'pitch': '+5Hz', 'volume': '+0%'},
                'emotional': {'rate': '-10%', 'pitch': '+0Hz', 'volume': '-5%'},
                'quote': {'rate': '+0%', 'pitch': '+3Hz', 'volume': '+0%'},
                'reaction': {'rate': '-3%', 'pitch': '+5Hz', 'volume': '+5%'},
            }

            # Normalize hook_type and get prosody
            normalized_type = prosody_mapping.get(hook_type.lower(), 'quote')
            prosody = prosody_settings.get(normalized_type, prosody_settings['quote'])
            logger.info(f"TTS prosody for '{hook_type}': rate={prosody['rate']}, pitch={prosody['pitch']}")

            async def _generate():
                communicate = edge_tts.Communicate(
                    text,
                    self.tts_voice,
                    rate=prosody['rate'],
                    pitch=prosody['pitch'],
                    volume=prosody['volume']
                )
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
            Formatted text with wrapper and line breaks (no emoji - not supported by fonts)
        """
        # Limit word count
        words = text.split()
        if len(words) > self.config['max_words']:
            words = words[:self.config['max_words']]
            text = ' '.join(words)

        # Apply text wrapper (without emoji since fonts don't support it)
        wrapper = style.get('text_wrapper', '{text}')
        formatted = wrapper.replace('{text}', text)

        # Wrap text to prevent cutoff (max ~18 chars per line for 1080px width with large font)
        formatted = self._wrap_text(formatted, max_chars_per_line=18)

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

    def _render_text_to_image(
        self,
        text: str,
        style: Dict,
        width: int = 1080,
        height: int = 1920
    ) -> str:
        """
        Render hook text to a PNG image using PIL.
        More stable than FFmpeg drawtext for multiline and Unicode.

        Args:
            text: Hook text to render
            style: Style configuration
            width: Image width
            height: Image height

        Returns:
            Path to generated PNG image
        """
        import tempfile
        import re

        # Remove emojis - fonts don't support them
        emoji_pattern = re.compile(
            "["
            "\U0001F600-\U0001F64F"
            "\U0001F300-\U0001F5FF"
            "\U0001F680-\U0001F6FF"
            "\U0001F1E0-\U0001F1FF"
            "\U00002702-\U000027B0"
            "\U000024C2-\U0001F251"
            "]+",
            flags=re.UNICODE
        )
        text = emoji_pattern.sub('', text).strip()

        # Create transparent image
        img = Image.new('RGBA', (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        # Font paths to try (prioritize stylish fonts)
        font_paths = [
            "C:/Windows/Fonts/impact.ttf",      # Bold, impactful
            "C:/Windows/Fonts/arialbd.ttf",     # Arial Bold
            "C:/Windows/Fonts/BebasNeue-Regular.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]

        font_size = self.config.get('font_size', 90)
        font = None

        for font_path in font_paths:
            if os.path.exists(font_path):
                try:
                    font = ImageFont.truetype(font_path, font_size)
                    break
                except Exception:
                    continue

        if font is None:
            font = ImageFont.load_default()

        # Get text color from style (convert hex to RGB)
        text_color_hex = style.get('color', '#FFFFFF')
        text_color = self._hex_to_rgb(text_color_hex)

        # Word wrap the text
        wrapped_lines = self._wrap_text_for_pil(text, font, width - 100, draw)

        # Calculate total text height
        line_spacing = 15
        line_heights = []
        for line in wrapped_lines:
            bbox = draw.textbbox((0, 0), line, font=font)
            line_heights.append(bbox[3] - bbox[1])

        total_height = sum(line_heights) + line_spacing * (len(wrapped_lines) - 1)

        # Start Y position (center vertically)
        y = (height - total_height) // 2

        # Draw each line with outline (centered)
        outline_color = (0, 0, 0)  # Black outline
        outline_width = 5

        for i, line in enumerate(wrapped_lines):
            # Get line width for centering
            bbox = draw.textbbox((0, 0), line, font=font)
            line_width = bbox[2] - bbox[0]
            x = (width - line_width) // 2

            # Draw outline (by drawing text multiple times offset)
            for dx in range(-outline_width, outline_width + 1):
                for dy in range(-outline_width, outline_width + 1):
                    if dx != 0 or dy != 0:
                        draw.text((x + dx, y + dy), line, font=font, fill=outline_color)

            # Draw main text
            draw.text((x, y), line, font=font, fill=text_color)

            y += line_heights[i] + line_spacing

        # Save to temp file
        temp_path = tempfile.mktemp(suffix='.png')
        img.save(temp_path, 'PNG')

        return temp_path

    def _hex_to_rgb(self, hex_color: str) -> Tuple[int, int, int]:
        """Convert hex color to RGB tuple."""
        hex_color = hex_color.lstrip('#')
        return tuple(int(hex_color[i:i+2], 16) for i in (0, 2, 4))

    def _wrap_text_for_pil(
        self,
        text: str,
        font: ImageFont.FreeTypeFont,
        max_width: int,
        draw: ImageDraw.Draw
    ) -> List[str]:
        """
        Wrap text to fit within max_width using PIL font metrics.

        Args:
            text: Text to wrap
            font: PIL font object
            max_width: Maximum line width in pixels
            draw: PIL Draw object for measuring

        Returns:
            List of wrapped lines
        """
        words = text.split()
        lines = []
        current_line = []

        for word in words:
            test_line = ' '.join(current_line + [word])
            bbox = draw.textbbox((0, 0), test_line, font=font)
            line_width = bbox[2] - bbox[0]

            if line_width <= max_width:
                current_line.append(word)
            else:
                if current_line:
                    lines.append(' '.join(current_line))
                current_line = [word]

        if current_line:
            lines.append(' '.join(current_line))

        return lines if lines else [text]

    def _get_text_style_filter(self, style: Dict) -> str:
        """
        Get FFmpeg drawtext filter parameters based on text style.
        DEPRECATED: Use _render_text_to_image instead.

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
        tts_audio_path: Optional[str] = None,
        crop_x: Optional[float] = None,
        video_width: int = 1920
    ) -> bool:
        """
        Generate the cover video using FFmpeg with PIL text overlay.
        Uses PNG overlay approach for stable text rendering.

        Args:
            video_path: Source video path
            output_path: Output cover path
            start_time: Start time for frame extraction
            duration: Cover duration
            text: Formatted hook text
            style: Style configuration
            hook_type: Type of hook
            tts_audio_path: Path to TTS audio file (optional)
            crop_x: X position for crop mode (center of crop). If None, uses scale mode.
            video_width: Source video width

        Returns:
            True if successful, False otherwise
        """
        text_overlay_path = None
        try:
            # Render text to PNG image using PIL (stable multiline/Unicode support)
            text_overlay_path = self._render_text_to_image(text, style)

            # Get background filter
            bg_filter = self._get_background_filter(style, duration)

            # Build crop filter if crop mode
            # For 9:16 output (1080x1920), we need to crop from 16:9 source
            # crop_x is the CENTER of the crop area
            crop_filter = ""
            if crop_x is not None:
                # Calculate crop dimensions for 9:16 from source
                # Source is 16:9 (e.g., 1920x1080), output is 9:16 (1080x1920)
                # We crop a vertical strip: width=source_height*9/16, height=source_height
                # For 1080p source: crop_w = 1080 * 9 / 16 = 607.5 -> 608
                # But we want to fill 1080x1920, so we crop then scale
                # Actually: crop width that maintains 9:16 ratio from source height
                # crop_w = source_height * 9 / 16, crop_h = source_height
                # For 1920x1080: crop_w = 1080 * 9/16 = 607, crop_h = 1080

                # Calculate crop_x offset (crop_x is center, need left edge)
                # crop_w for 9:16 from 1080p height = 607
                crop_w = int(1080 * 9 / 16)  # 607 for 1080p source
                crop_h = 1080  # source height
                crop_left = int(crop_x - crop_w / 2)

                # Clamp to valid range
                crop_left = max(0, min(crop_left, video_width - crop_w))

                crop_filter = f"crop={crop_w}:{crop_h}:{crop_left}:0,"
                logger.info(f"Cover crop mode: x={crop_x:.0f} -> crop={crop_w}x{crop_h}+{crop_left}")

            # Build FFmpeg command with PNG overlay instead of drawtext
            if tts_audio_path and os.path.exists(tts_audio_path):
                # Use TTS audio with PNG text overlay
                filter_complex = (
                    f"[0:v]trim=start={start_time}:duration={duration},setpts=PTS-STARTPTS,"
                    f"{crop_filter}"
                    f"{bg_filter},"
                    f"scale=1080:1920:force_original_aspect_ratio=decrease,"
                    f"pad=1080:1920:(ow-iw)/2:(oh-ih)/2,"
                    f"zoompan=z='min(max(zoom,pzoom)+0.0015,1.15)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=25[bg];"
                    f"[2:v]scale=1080:1920,format=rgba,fade=t=in:st=0:d=0.5:alpha=1[txt];"
                    f"[bg][txt]overlay=0:0:format=auto[v];"
                    f"[1:a]afade=t=out:st={duration-0.1}:d=0.1[a]"
                )

                cmd = [
                    'ffmpeg', '-y',
                    '-i', video_path,
                    '-i', tts_audio_path,
                    '-loop', '1', '-t', str(duration), '-i', text_overlay_path,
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
                # Fallback: use clip audio with echo effect and PNG overlay
                filter_complex = (
                    f"[0:v]trim=start={start_time}:duration={duration},setpts=PTS-STARTPTS,"
                    f"{crop_filter}"
                    f"{bg_filter},"
                    f"scale=1080:1920:force_original_aspect_ratio=decrease,"
                    f"pad=1080:1920:(ow-iw)/2:(oh-ih)/2,"
                    f"zoompan=z='min(max(zoom,pzoom)+0.0015,1.15)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=25[bg];"
                    f"[1:v]scale=1080:1920,format=rgba,fade=t=in:st=0:d=0.5:alpha=1[txt];"
                    f"[bg][txt]overlay=0:0:format=auto[v];"
                    f"[0:a]atrim=start={start_time}:duration={duration},asetpts=PTS-STARTPTS,"
                    f"aecho=0.8:0.9:50:0.3[a]"
                )

                cmd = [
                    'ffmpeg', '-y',
                    '-i', video_path,
                    '-loop', '1', '-t', str(duration), '-i', text_overlay_path,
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
                timeout=180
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
        finally:
            # Clean up temp text overlay PNG
            if text_overlay_path and os.path.exists(text_overlay_path):
                try:
                    os.remove(text_overlay_path)
                except Exception:
                    pass

    def _escape_text_for_ffmpeg(self, text: str) -> str:
        """
        Escape text for FFmpeg drawtext filter.

        Args:
            text: Raw text

        Returns:
            Escaped text safe for FFmpeg
        """
        # Remove emojis - fonts like Bebas Neue don't support them
        import re
        emoji_pattern = re.compile(
            "["
            "\U0001F600-\U0001F64F"  # emoticons
            "\U0001F300-\U0001F5FF"  # symbols & pictographs
            "\U0001F680-\U0001F6FF"  # transport & map symbols
            "\U0001F1E0-\U0001F1FF"  # flags
            "\U00002702-\U000027B0"  # dingbats
            "\U000024C2-\U0001F251"  # enclosed characters
            "]+",
            flags=re.UNICODE
        )
        text = emoji_pattern.sub('', text)

        # Strip leading/trailing whitespace after emoji removal
        text = text.strip()

        # Escape special characters for FFmpeg
        text = text.replace("\\", "\\\\")
        text = text.replace("'", "\\'")
        text = text.replace(":", "\\:")
        text = text.replace("%", "\\%")

        # Convert newlines to FFmpeg line break format
        # FFmpeg drawtext uses the actual newline but needs proper escaping
        # For filter_complex, we need to escape newlines
        text = text.replace("\n", "\\n")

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
