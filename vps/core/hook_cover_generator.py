# services/hook_cover_generator.py
"""
Hook Cover Generator for viral clips (Story 1.6)
Generates eye-catching cover videos with hook text, Ken Burns effect, and TTS VO
"""

import io
import os
import subprocess
import asyncio
import time
from typing import Dict, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont
from core.utils import logger
import config
from core.ffmpeg_utils import build_source_overlay_filter


# Voice presets with more expressive prosody settings
# Edge TTS supports: rate -50% to +100%, pitch -50Hz to +50Hz, volume -50% to +50%
VOICE_PRESETS = {
    "ENERGETIC": {"rate": "+20%", "pitch": "+15Hz", "volume": "+10%"},   # Radio DJ pagi - upbeat, curious
    "DRAMATIC":  {"rate": "-18%", "pitch": "+8Hz",  "volume": "+15%"},   # Breaking news anchor - slow, impactful
    "WARM":      {"rate": "-5%",  "pitch": "+8Hz",  "volume": "+0%"},    # Podcast storyteller - intimate, natural
    "PUNCHY":    {"rate": "+12%", "pitch": "+12Hz", "volume": "+12%"},   # Stand-up comedian - quick, fun
}

# Map hook types to voice presets
HOOK_TYPE_TO_PRESET = {
    "shocking":      "DRAMATIC",
    "controversial": "DRAMATIC",
    "question":      "ENERGETIC",
    "emotional":     "WARM",
    "quote":         "WARM",
    "reaction":      "PUNCHY",
}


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
        self.text_fade_in = self.config.get('text_fade_in', False)
        self.text_fade_duration = self.config.get('text_fade_duration', 0.5)
        self.max_duration = self.config.get('duration_sec', (1.5, 3.0))[1]
        self.max_speedup = self.config.get('tts_max_speedup', 1.15)

    def generate_cover(
        self,
        video_path: str,
        clip_metadata: Dict,
        output_dir: str,
        job_id: str,
        crop_x: Optional[float] = None,
        video_width: int = 1920,
        reframed_clip_path: Optional[str] = None,
        source_channel: Optional[str] = None,
        language: Optional[str] = None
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
            reframed_clip_path: Path to already-reframed 9:16 clip (faster approach)
            source_channel: Optional source channel name for overlay
            language: Language code for TTS voice selection (id, en, etc.)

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
            tts_duration = self._generate_tts(hook_text, tts_output, hook_type=tts_hook_type, language=language)

            if tts_duration is None or tts_duration <= 0:
                # Fallback to calculated duration if TTS fails
                logger.warning(f"TTS failed for clip {clip_id}, using calculated duration")
                tts_duration = self._calculate_duration(hook_text)
                tts_output = None
            else:
                # Apply safety cap - speed up TTS if duration > max (keeps VO natural)
                tts_output, tts_duration = self._speedup_tts_if_needed(tts_output, tts_duration)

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
                video_width=video_width,
                reframed_clip_path=reframed_clip_path,
                source_channel=source_channel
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

    def _generate_tts(self, text: str, output_path: str, hook_type: str = "", language: str = None) -> Optional[float]:
        """Generate TTS audio using edge-tts with voice presets based on hook type and language."""
        try:
            import edge_tts

            # Get TTS voice based on language
            tts_voice = config.get_tts_voice(language)
            logger.info(f"TTS voice selected: {tts_voice} (language={language})")

            # Map hook_type variations to normalized categories
            hook_type_aliases = {
                # Direct matches
                'shocking': 'shocking',
                'controversial': 'controversial',
                'question': 'question',
                'emotional': 'emotional',
                'quote': 'quote',
                'reaction': 'reaction',
                # LLM variations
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

            # Normalize hook_type and get preset
            normalized_type = hook_type_aliases.get(hook_type.lower(), 'quote')
            preset_name = HOOK_TYPE_TO_PRESET.get(normalized_type, 'WARM')
            prosody = VOICE_PRESETS.get(preset_name, VOICE_PRESETS['WARM'])

            logger.info(f"TTS preset '{preset_name}' for '{hook_type}': rate={prosody['rate']}, pitch={prosody['pitch']}, volume={prosody['volume']}")

            async def _generate():
                communicate = edge_tts.Communicate(
                    text,
                    tts_voice,
                    rate=prosody['rate'],
                    pitch=prosody['pitch'],
                    volume=prosody['volume']
                )
                await communicate.save(output_path)

            # Run async function. The Edge endpoint blips now and then, and the
            # failure is silent — a 0-byte mp3 downgraded a real cover to
            # echo'd clip audio (seen live 2026-12-19). Retry, and only trust
            # a file that carries actual audio.
            for attempt in range(1, 4):
                try:
                    asyncio.run(_generate())
                except Exception as e:
                    logger.warning(f"TTS attempt {attempt}/3 failed: {e}")
                if os.path.exists(output_path) and os.path.getsize(output_path) > 1024:
                    break
                if os.path.exists(output_path):
                    os.remove(output_path)
                if attempt < 3:
                    time.sleep(1.5 * attempt)
            else:
                logger.warning(f"TTS failed after 3 attempts; cover falls back to clip audio")
                return None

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

    def _speedup_tts_if_needed(self, audio_path: str, duration: float) -> Tuple[str, float]:
        """
        Speed up TTS audio if duration exceeds max, with configurable max speedup.

        Args:
            audio_path: Path to TTS audio file
            duration: Current audio duration

        Returns:
            Tuple of (audio_path, new_duration) - path may be new file if sped up
        """
        if duration <= self.max_duration:
            return audio_path, duration

        # Calculate required speedup
        required_speedup = duration / self.max_duration

        # Cap at max_speedup to keep audio natural
        actual_speedup = min(required_speedup, self.max_speedup)
        new_duration = duration / actual_speedup

        logger.info(f"TTS duration {duration:.2f}s > max {self.max_duration}s, "
                    f"applying {actual_speedup:.2f}x speedup -> {new_duration:.2f}s")

        # Create sped-up audio file
        output_path = audio_path.replace('.mp3', '_fast.mp3')

        cmd = [
            'ffmpeg', '-y',
            '-i', audio_path,
            '-filter:a', f'atempo={actual_speedup}',
            '-vn',
            output_path
        ]

        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            if result.returncode == 0 and os.path.exists(output_path):
                # Remove original, use sped-up version
                os.remove(audio_path)
                return output_path, new_duration
            else:
                logger.warning(f"TTS speedup failed, using original: {result.stderr}")
                return audio_path, duration
        except Exception as e:
            logger.warning(f"TTS speedup error, using original: {e}")
            return audio_path, duration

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

    @staticmethod
    def _fallback_font_paths() -> List[str]:
        """Cross-platform bold/sans fallback fonts when a preset's TTF is missing."""
        fonts_dir = getattr(config, 'FONTS_DIR', os.path.join(config.BASE_DIR, 'assets', 'fonts'))
        return [
            os.path.join(fonts_dir, "Bangers-Regular.ttf"),
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
            "C:/Windows/Fonts/impact.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]

    @staticmethod
    def _expand_font_candidates(paths: List[str]) -> List[str]:
        """Expand relative font paths against config.BASE_DIR while preserving order."""
        seen = set()
        expanded = []
        for path in paths:
            if not path:
                continue
            candidates = [path]
            if not os.path.isabs(path):
                candidates.append(os.path.join(config.BASE_DIR, path))
            for cand in candidates:
                norm = os.path.normpath(cand)
                if norm not in seen:
                    seen.add(norm)
                    expanded.append(cand)
        return expanded

    def resolve_font_info(self, style_key: str) -> Dict:
        """Report which font file resolves for a preset without rendering."""
        presets = getattr(config, 'HOOK_TEXT_STYLE_PRESETS', {})
        text_style = presets.get(style_key, {})
        for path in self._expand_font_candidates(text_style.get('font_paths', [])):
            if os.path.isfile(path):
                return {
                    "font_found": True,
                    "font_file": os.path.basename(path),
                    "font_path": path,
                }
        for path in self._expand_font_candidates(self._fallback_font_paths()):
            if os.path.isfile(path):
                return {
                    "font_found": False,
                    "font_file": os.path.basename(path),
                    "font_path": path,
                }
        return {"font_found": False, "font_file": None, "font_path": None}

    def _load_font(self, text_style: Dict, font_size: int) -> Tuple[ImageFont.ImageFont, Optional[str], bool]:
        """Load preset TTF, falling back to Linux/Windows system fonts, then sized PIL default."""
        default_preset_paths = [
            os.path.join(getattr(config, 'FONTS_DIR', os.path.join(config.BASE_DIR, 'assets', 'fonts')), "Bangers-Regular.ttf"),
            "C:/Windows/Fonts/impact.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]
        preset_paths = self._expand_font_candidates(text_style.get('font_paths', default_preset_paths))
        for font_path in preset_paths:
            if os.path.isfile(font_path):
                try:
                    font = ImageFont.truetype(font_path, font_size)
                    logger.info(f"Loaded font: {font_path}")
                    return font, font_path, True
                except Exception:
                    continue

        for font_path in self._expand_font_candidates(self._fallback_font_paths()):
            if os.path.isfile(font_path):
                try:
                    font = ImageFont.truetype(font_path, font_size)
                    logger.warning(f"Using fallback font: {font_path}")
                    return font, font_path, False
                except Exception:
                    continue

        # Pillow >= 10.1 supports size= on load_default(); avoids the tiny 10px bitmap font
        try:
            font = ImageFont.load_default(size=font_size)
        except TypeError:
            font = ImageFont.load_default()
        logger.warning(f"Using Pillow default font (requested size={font_size})")
        return font, None, False

    def _render_text_layer(
        self,
        text: str,
        style: Dict,
        width: int = 1080,
        height: int = 1920,
        text_style_key: Optional[str] = None,
    ) -> Tuple[Image.Image, int]:
        """Render hook text onto a transparent RGBA PIL Image and return (image, text_bottom_y)."""
        import re

        # Get active text style preset
        if not text_style_key:
            text_style_key = getattr(config, 'HOOK_TEXT_STYLE', 'viral_pop')
        text_style_presets = getattr(config, 'HOOK_TEXT_STYLE_PRESETS', {})
        text_style = text_style_presets.get(text_style_key, text_style_presets.get('viral_pop', {}))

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

        # Apply text transform
        text_transform = text_style.get('text_transform', 'none')
        if text_transform == 'uppercase':
            text = text.upper()
        elif text_transform == 'title':
            text = text.title()

        # Create transparent image
        img = Image.new('RGBA', (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        font_size = text_style.get('font_size', self.config.get('font_size', 90))
        font, _, _ = self._load_font(text_style, font_size)

        # Get colors from preset
        text_color_hex = text_style.get('text_color', style.get('color', '#FFFFFF'))
        text_color = self._hex_to_rgb(text_color_hex)

        # Word wrap the text
        wrapped_lines = self._wrap_text_for_pil(text, font, width - 100, draw)

        # Calculate total text height
        line_spacing = 18
        line_heights = []
        for line in wrapped_lines:
            bbox = draw.textbbox((0, 0), line, font=font)
            line_heights.append(bbox[3] - bbox[1])

        total_height = sum(line_heights) + line_spacing * (len(wrapped_lines) - 1)

        # Start Y position (center vertically)
        y = (height - total_height) // 2

        # Get effect type
        effect = text_style.get('effect', 'pop_shadow')

        # Render based on effect type
        if effect == 'pop_shadow':
            self._render_pop_shadow(draw, wrapped_lines, font, text_color, text_style, width, y, line_heights, line_spacing)
        elif effect == 'neon_glow':
            img = self._render_neon_glow(img, draw, wrapped_lines, font, text_color, text_style, width, y, line_heights, line_spacing)
        elif effect == 'double_stroke':
            self._render_double_stroke(draw, wrapped_lines, font, text_color, text_style, width, y, line_heights, line_spacing)
        elif effect == '3d_stack':
            self._render_3d_stack(draw, wrapped_lines, font, text_color, text_style, width, y, line_heights, line_spacing)
        else:
            # Default: simple outline
            self._render_simple_outline(draw, wrapped_lines, font, text_color, text_style, width, y, line_heights, line_spacing)

        # Calculate text bottom position for source overlay positioning
        text_bottom_y = y + total_height
        logger.info(f"Rendered hook text with style '{text_style_key}', effect '{effect}'")
        return img, text_bottom_y

    def _render_text_to_image(
        self,
        text: str,
        style: Dict,
        width: int = 1080,
        height: int = 1920,
        text_style_key: Optional[str] = None,
    ) -> Tuple[str, int]:
        """
        Render hook text to a PNG image using PIL with configurable style presets.
        Supports multiple effects: pop_shadow, neon_glow, double_stroke, 3d_stack.

        Returns:
            Tuple of (path to generated PNG image, text_bottom_y)
        """
        import tempfile

        img, text_bottom_y = self._render_text_layer(
            text=text,
            style=style,
            width=width,
            height=height,
            text_style_key=text_style_key,
        )
        temp_path = tempfile.mktemp(suffix='.png')
        img.save(temp_path, 'PNG')
        return temp_path, text_bottom_y

    def render_style_preview_png(
        self,
        style_key: str,
        sample_text: Optional[str] = None,
        source_label: str = "Source: SUARA BERKELAS",
    ) -> bytes:
        """Render a WYSIWYG PNG preview card for a hook text style preset.

        Renders at full 1080px horizontal scale (exact 9:16 video metrics) and
        downscales cleanly to 540x250 so font proportions, stroke, shadows, and
        Source label ratio match real rendered clips 1:1.
        """
        presets = getattr(config, 'HOOK_TEXT_STYLE_PRESETS', {})
        if style_key not in presets:
            raise KeyError(f"Unknown hook text style: {style_key}")

        text = (sample_text or '').strip()
        if not text:
            text = '"RAHASIA SUKSES YANG JARANG DIBAHAS"'
        else:
            text = text[:80]

        canvas_w, canvas_h = 1080, 500
        quote_style = self.styles.get('quote', {'color': '#FFFFFF'})
        text_img, text_bottom_y = self._render_text_layer(
            text=text,
            style=quote_style,
            width=canvas_w,
            height=canvas_h,
            text_style_key=style_key,
        )

        # Blurred-podcast-like dark studio gradient background
        bg = Image.new('RGBA', (canvas_w, canvas_h), (24, 26, 34, 255))
        bg_draw = ImageDraw.Draw(bg)
        for row in range(canvas_h):
            t = row / max(1, canvas_h - 1)
            r = int(48 - 26 * t)
            g = int(42 - 20 * t)
            b = int(46 - 16 * t)
            bg_draw.line([(0, row), (canvas_w, row)], fill=(r, g, b, 255))

        # Subtle warm radial highlight behind the text (mimics blurred speaker frame)
        glow = Image.new('RGBA', (canvas_w, canvas_h), (0, 0, 0, 0))
        glow_draw = ImageDraw.Draw(glow)
        glow_draw.ellipse(
            [(canvas_w * 0.2, canvas_h * 0.05), (canvas_w * 0.8, canvas_h * 0.95)],
            fill=(110, 92, 82, 75),
        )
        from PIL import ImageFilter
        glow = glow.filter(ImageFilter.GaussianBlur(radius=90))
        bg = Image.alpha_composite(bg, glow)

        # Shift text slightly upward when source_label is present so the whole block stays balanced
        composed = Image.new('RGBA', (canvas_w, canvas_h), (0, 0, 0, 0))
        shift_y = -28 if source_label else 0
        composed.paste(text_img, (0, shift_y), text_img)
        out = Image.alpha_composite(bg, composed)

        if source_label:
            src_draw = ImageDraw.Draw(out)
            src_font = None
            for cand in (
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
                "C:/Windows/Fonts/arial.ttf",
            ):
                if os.path.isfile(cand):
                    try:
                        src_font = ImageFont.truetype(cand, 36)
                        break
                    except Exception:
                        continue
            if src_font is None:
                try:
                    src_font = ImageFont.load_default(size=36)
                except TypeError:
                    src_font = ImageFont.load_default()

            bbox = src_draw.textbbox((0, 0), source_label, font=src_font)
            sw = bbox[2] - bbox[0]
            sx = (canvas_w - sw) // 2
            sy = min(canvas_h - 54, max(text_bottom_y + shift_y + 36, canvas_h - 86))
            # Match ffmpeg drawtext opacity=0.6 white + 2px black border
            for dx in (-2, 0, 2):
                for dy in (-2, 0, 2):
                    if dx or dy:
                        src_draw.text((sx + dx, sy + dy), source_label, font=src_font, fill=(0, 0, 0, 155))
            src_draw.text((sx, sy), source_label, font=src_font, fill=(255, 255, 255, 175))

        preview = out.convert('RGB').resize((540, 250), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        preview.save(buf, format='PNG', optimize=True)
        return buf.getvalue()

    def _render_pop_shadow(self, draw, lines, font, text_color, style, width, y, line_heights, line_spacing):
        """Render text with pop shadow effect (yellow/colored drop shadow)."""
        shadow_color = self._hex_to_rgb(style.get('shadow_color', '#FFE135'))
        shadow_offset = style.get('shadow_offset', (8, 8))
        outline_color = self._hex_to_rgb(style.get('outline_color', '#000000'))
        outline_width = style.get('outline_width', 6)

        for i, line in enumerate(lines):
            bbox = draw.textbbox((0, 0), line, font=font)
            line_width = bbox[2] - bbox[0]
            x = (width - line_width) // 2

            # Draw pop shadow
            draw.text((x + shadow_offset[0], y + shadow_offset[1]), line, font=font, fill=shadow_color)

            # Draw outline
            for dx in range(-outline_width, outline_width + 1):
                for dy in range(-outline_width, outline_width + 1):
                    if dx != 0 or dy != 0:
                        draw.text((x + dx, y + dy), line, font=font, fill=outline_color)

            # Draw main text
            draw.text((x, y), line, font=font, fill=text_color)
            y += line_heights[i] + line_spacing

    def _render_neon_glow(self, img, draw, lines, font, text_color, style, width, y, line_heights, line_spacing):
        """Render text with neon glow effect."""
        from PIL import ImageFilter

        glow_color = self._hex_to_rgb(style.get('glow_color', '#00FFFF'))
        glow_blur = style.get('glow_blur', 15)
        outline_color = self._hex_to_rgb(style.get('outline_color', '#000000'))
        outline_width = style.get('outline_width', 4)

        # Create glow layer
        glow_img = Image.new('RGBA', img.size, (0, 0, 0, 0))
        glow_draw = ImageDraw.Draw(glow_img)

        temp_y = y
        for i, line in enumerate(lines):
            bbox = glow_draw.textbbox((0, 0), line, font=font)
            line_width = bbox[2] - bbox[0]
            x = (width - line_width) // 2

            # Draw glow text (thicker for glow effect)
            for dx in range(-3, 4):
                for dy in range(-3, 4):
                    glow_draw.text((x + dx, temp_y + dy), line, font=font, fill=(*glow_color, 255))

            temp_y += line_heights[i] + line_spacing

        # Apply blur to glow
        glow_img = glow_img.filter(ImageFilter.GaussianBlur(radius=glow_blur))

        # Composite glow onto main image
        img = Image.alpha_composite(img, glow_img)
        draw = ImageDraw.Draw(img)

        # Draw outline and main text
        for i, line in enumerate(lines):
            bbox = draw.textbbox((0, 0), line, font=font)
            line_width = bbox[2] - bbox[0]
            x = (width - line_width) // 2

            for dx in range(-outline_width, outline_width + 1):
                for dy in range(-outline_width, outline_width + 1):
                    if dx != 0 or dy != 0:
                        draw.text((x + dx, y + dy), line, font=font, fill=outline_color)

            draw.text((x, y), line, font=font, fill=text_color)
            y += line_heights[i] + line_spacing

        return img

    def _render_double_stroke(self, draw, lines, font, text_color, style, width, y, line_heights, line_spacing):
        """Render text with double stroke effect."""
        outer_stroke_color = self._hex_to_rgb(style.get('outer_stroke_color', '#000000'))
        outer_stroke_width = style.get('outer_stroke_width', 8)
        inner_stroke_color = self._hex_to_rgb(style.get('inner_stroke_color', '#FFFFFF'))
        inner_stroke_width = style.get('inner_stroke_width', 2)

        for i, line in enumerate(lines):
            bbox = draw.textbbox((0, 0), line, font=font)
            line_width = bbox[2] - bbox[0]
            x = (width - line_width) // 2

            # Draw outer stroke
            for dx in range(-outer_stroke_width, outer_stroke_width + 1):
                for dy in range(-outer_stroke_width, outer_stroke_width + 1):
                    if dx != 0 or dy != 0:
                        draw.text((x + dx, y + dy), line, font=font, fill=outer_stroke_color)

            # Draw inner stroke
            for dx in range(-inner_stroke_width, inner_stroke_width + 1):
                for dy in range(-inner_stroke_width, inner_stroke_width + 1):
                    if dx != 0 or dy != 0:
                        draw.text((x + dx, y + dy), line, font=font, fill=inner_stroke_color)

            # Draw main text
            draw.text((x, y), line, font=font, fill=text_color)
            y += line_heights[i] + line_spacing

    def _render_3d_stack(self, draw, lines, font, text_color, style, width, y, line_heights, line_spacing):
        """Render text with 3D stacked shadow effect."""
        shadow_layers = style.get('shadow_layers', [
            {"offset": (3, 3), "color": "#333333"},
            {"offset": (6, 6), "color": "#555555"},
            {"offset": (9, 9), "color": "#777777"},
        ])
        outline_color = self._hex_to_rgb(style.get('outline_color', '#000000'))
        outline_width = style.get('outline_width', 3)

        for i, line in enumerate(lines):
            bbox = draw.textbbox((0, 0), line, font=font)
            line_width = bbox[2] - bbox[0]
            x = (width - line_width) // 2

            # Draw shadow layers (back to front)
            for layer in reversed(shadow_layers):
                offset = layer.get('offset', (3, 3))
                color = self._hex_to_rgb(layer.get('color', '#555555'))
                draw.text((x + offset[0], y + offset[1]), line, font=font, fill=color)

            # Draw outline
            for dx in range(-outline_width, outline_width + 1):
                for dy in range(-outline_width, outline_width + 1):
                    if dx != 0 or dy != 0:
                        draw.text((x + dx, y + dy), line, font=font, fill=outline_color)

            # Draw main text
            draw.text((x, y), line, font=font, fill=text_color)
            y += line_heights[i] + line_spacing

    def _render_simple_outline(self, draw, lines, font, text_color, style, width, y, line_heights, line_spacing):
        """Render text with simple outline (fallback)."""
        outline_color = self._hex_to_rgb(style.get('outline_color', '#000000'))
        outline_width = style.get('outline_width', 5)

        for i, line in enumerate(lines):
            bbox = draw.textbbox((0, 0), line, font=font)
            line_width = bbox[2] - bbox[0]
            x = (width - line_width) // 2

            for dx in range(-outline_width, outline_width + 1):
                for dy in range(-outline_width, outline_width + 1):
                    if dx != 0 or dy != 0:
                        draw.text((x + dx, y + dy), line, font=font, fill=outline_color)

            draw.text((x, y), line, font=font, fill=text_color)
            y += line_heights[i] + line_spacing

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
        video_width: int = 1920,
        reframed_clip_path: Optional[str] = None,
        source_channel: Optional[str] = None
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
            reframed_clip_path: Path to already-reframed 9:16 clip (faster approach)
            source_channel: Optional source channel name for overlay

        Returns:
            True if successful, False otherwise
        """
        text_overlay_path = None
        try:
            # Render text to PNG image using PIL (stable multiline/Unicode support)
            text_overlay_path, text_bottom_y = self._render_text_to_image(text, style)

            # Get background filter
            bg_filter = self._get_background_filter(style, duration)

            # Build text fade filter (configurable for TikTok thumbnail compatibility)
            if self.text_fade_in:
                text_fade_filter = f",fade=t=in:st=0:d={self.text_fade_duration}:alpha=1"
            else:
                text_fade_filter = ""  # No fade = instant appear (visible in frame 0)

            # Build source overlay filter if channel provided (position right below hook text)
            source_filter = ""
            if source_channel:
                # Position source 40px below the hook text bottom
                source_y_from_top = text_bottom_y + 40
                source_y_from_bottom = 1920 - source_y_from_top
                source_filter = "," + build_source_overlay_filter(source_channel, 1920, font_size=36, y_offset=source_y_from_bottom)

            # OPTIMIZED PATH: Use already-reframed 9:16 clip (7x faster)
            if reframed_clip_path and os.path.exists(reframed_clip_path):
                logger.info(f"Using optimized cover generation from reframed clip")

                if tts_audio_path and os.path.exists(tts_audio_path):
                    # Reframed clip + TTS audio
                    filter_complex = (
                        f"[0:v]trim=0:{duration},setpts=PTS-STARTPTS,"
                        f"{bg_filter},"
                        f"zoompan=z='min(max(zoom,pzoom)+0.0015,1.15)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=25[bg];"
                        f"[2:v]scale=1080:1920,format=rgba{text_fade_filter}[txt];"
                        f"[bg][txt]overlay=0:0:format=auto{source_filter}[v];"
                        f"[1:a]afade=t=out:st={duration-0.1}:d=0.1[a]"
                    )
                    cmd = [
                        'ffmpeg', '-y',
                        '-i', reframed_clip_path,
                        '-i', tts_audio_path,
                        '-loop', '1', '-t', str(duration), '-i', text_overlay_path,
                        '-filter_complex', filter_complex,
                        '-map', '[v]', '-map', '[a]',
                        '-c:v', 'libx264', '-preset', 'fast', '-crf', '23',
                        '-c:a', 'aac', '-b:a', '192k',
                        '-t', str(duration),
                        output_path
                    ]
                else:
                    # Reframed clip + clip audio
                    filter_complex = (
                        f"[0:v]trim=0:{duration},setpts=PTS-STARTPTS,"
                        f"{bg_filter},"
                        f"zoompan=z='min(max(zoom,pzoom)+0.0015,1.15)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=25[bg];"
                        f"[1:v]scale=1080:1920,format=rgba{text_fade_filter}[txt];"
                        f"[bg][txt]overlay=0:0:format=auto{source_filter}[v];"
                        f"[0:a]atrim=0:{duration},asetpts=PTS-STARTPTS,aecho=0.8:0.9:50:0.3[a]"
                    )
                    cmd = [
                        'ffmpeg', '-y',
                        '-i', reframed_clip_path,
                        '-loop', '1', '-t', str(duration), '-i', text_overlay_path,
                        '-filter_complex', filter_complex,
                        '-map', '[v]', '-map', '[a]',
                        '-c:v', 'libx264', '-preset', 'fast', '-crf', '23',
                        '-c:a', 'aac', '-b:a', '128k',
                        '-t', str(duration),
                        output_path
                    ]

                result = subprocess.run(cmd, capture_output=True, text=True, timeout=180)

                if result.returncode == 0:
                    return os.path.exists(output_path)
                else:
                    logger.error(f"FFmpeg error (optimized path): {result.stderr}")
                    return False

            # LEGACY PATH: Process from 16:9 source video (slower)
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
                    f"[2:v]scale=1080:1920,format=rgba{text_fade_filter}[txt];"
                    f"[bg][txt]overlay=0:0:format=auto{source_filter}[v];"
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
                    f"[1:v]scale=1080:1920,format=rgba{text_fade_filter}[txt];"
                    f"[bg][txt]overlay=0:0:format=auto{source_filter}[v];"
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
        job_id: str,
        language: str = None
    ) -> List[Dict]:
        """
        Generate covers for multiple clips.

        Args:
            video_path: Path to source video
            clips: List of clip metadata
            output_dir: Output directory
            job_id: Job identifier
            language: Language code for TTS voice selection

        Returns:
            List of clips with cover_path added
        """
        os.makedirs(output_dir, exist_ok=True)

        for clip in clips:
            cover_path = self.generate_cover(
                video_path=video_path,
                clip_metadata=clip,
                output_dir=output_dir,
                job_id=job_id,
                language=language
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
