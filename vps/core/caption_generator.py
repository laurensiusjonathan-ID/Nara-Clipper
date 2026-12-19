"""
Caption Generator Service
Generates ASS subtitle files from Whisper transcripts for video captions
Supports multiple styles: simple, capcut, and hormozi (Alex Hormozi viral style)
"""

import os
import re
import json
from typing import Dict, List, Optional, Tuple
import config
from core.utils import logger


class CaptionGenerator:
    """
    Generates ASS (Advanced SubStation Alpha) subtitle files from transcripts.

    Supports three styles:
    - simple: Plain white text, no animation
    - capcut: Word-by-word highlight with yellow active word
    - hormozi: Alex Hormozi style (1-2 words, uppercase, hard cut, center position)
    """

    def __init__(self):
        """Initialize caption generator with style settings"""
        self.styles = self._load_styles()
        logger.info("CaptionGenerator initialized")

    def _load_styles(self) -> Dict:
        """Load caption styles from JSON config or use defaults"""
        styles_path = os.path.join(config.BASE_DIR, "config", "caption_styles.json")

        try:
            with open(styles_path, 'r', encoding='utf-8') as f:
                styles = json.load(f)
            logger.info("Loaded caption styles from config")
            return styles
        except FileNotFoundError:
            logger.info("Using default caption styles")
            return self._default_styles()

    def _default_styles(self) -> Dict:
        """Default style definitions"""
        return {
            "simple": {
                "font": "Arial",
                "font_size": 60,
                "primary_color": "&H00FFFFFF",  # White (AABBGGRR format)
                "outline_color": "&H00000000",  # Black
                "outline_width": 2,
                "shadow": 0,
                "margin_v": 80,  # Bottom margin
                "alignment": 2  # Bottom center
            },
            "capcut": {
                "font": "Arial Black",
                "font_size": 60,
                "primary_color": "&H00FFFFFF",  # White
                "highlight_color": "&H0000FFFF",  # Yellow (AABBGGRR)
                "outline_color": "&H00000000",  # Black
                "outline_width": 4,
                "shadow": 0,
                "margin_v": 80,
                "alignment": 2,
                "words_per_group": 4,
                "fade_duration": 150  # ms
            },
            "hormozi": {
                "font": config.HORMOZI_CAPTION_STYLE.get("font_family", "Bebas Neue"),
                "font_size": config.HORMOZI_CAPTION_STYLE.get("font_size", 110),
                "primary_color": config.HORMOZI_CAPTION_STYLE.get("primary_color", "&HFFFFFF&"),
                "number_color": config.HORMOZI_CAPTION_STYLE.get("number_color", "&H00FFFF&"),
                "outline_color": config.HORMOZI_CAPTION_STYLE.get("outline_color", "&H000000&"),
                "outline_width": config.HORMOZI_CAPTION_STYLE.get("outline_width", 7),
                "shadow": config.HORMOZI_CAPTION_STYLE.get("shadow_depth", 0),
                "margin_v": config.HORMOZI_CAPTION_STYLE.get("margin_v", 50),
                "alignment": config.HORMOZI_CAPTION_STYLE.get("alignment", 5),  # Center-center
                "position_y": config.HORMOZI_CAPTION_STYLE.get("position_y", 800),
                "uppercase": config.HORMOZI_CAPTION_STYLE.get("uppercase", True),
                "words_per_chunk": config.HORMOZI_ANIMATION_CONFIG.get("words_per_chunk", 2),
            }
        }

    def generate_captions(
        self,
        transcript: Dict,
        output_path: str,
        video_width: int = 1080,
        video_height: int = 1920,
        style: str = None,
        clip_start: float = 0,
        clip_end: float = None,
        reframe_mode: str = None,
        language: str = None,
        timeline: List = None,
        sticker: str = None
    ) -> str:
        """
        Generate ASS subtitle file from transcript.

        Args:
            transcript: Whisper transcript with 'segments' containing word-level data
            output_path: Path to save .ass file
            video_width: Video width for positioning
            video_height: Video height for positioning
            style: Caption style ("simple" or "capcut"), defaults to config
            clip_start: Start time of clip (for filtering words)
            clip_end: End time of clip
            reframe_mode: Reframe mode ("scale_to_fit" or "crop") for position adjustment
            language: Language code for word-breaking strategy (e.g., "en", "id")
            timeline: [(src_start, src_end), ...] source spans in output order
                (episode clock, same as clip_start/clip_end). Words are rebased
                through the spans, so captions follow a cold open / every cut.
                None = one contiguous clip from clip_start to clip_end.
            sticker: short text shown as an opaque box on frame 0 (topic sticker)

        Returns:
            Path to generated ASS file
        """
        style = style or getattr(config, 'CAPTION_STYLE', 'capcut')
        self._reframe_mode = reframe_mode or getattr(config, 'REFRAME_MODE', 'scale_to_fit')
        self._language = language or config.WHISPER_LANGUAGE or 'id'
        self._word_config = config.get_caption_word_config(self._language)

        if style not in self.styles:
            logger.warning(f"Unknown style '{style}', falling back to 'simple'")
            style = "simple"

        logger.info(f"Generating captions: style={style}, resolution={video_width}x{video_height}")

        # Extract words from transcript
        words = self._extract_words(transcript, clip_start, clip_end, timeline)

        if not words:
            logger.warning("No words found in transcript for caption generation")
            # Create empty subtitle file
            self._write_ass_file(output_path, [], video_width, video_height, style, sticker=sticker)
            return output_path

        logger.info(f"Extracted {len(words)} words for captions")

        # Generate dialogue events based on style
        if style == "capcut":
            events = self._generate_capcut_events(words)
        elif style == "hormozi":
            events = self._generate_hormozi_events(words)
        else:
            events = self._generate_simple_events(words)

        # Write ASS file
        self._write_ass_file(output_path, events, video_width, video_height, style, sticker=sticker)

        logger.info(f"Caption file generated: {output_path}")
        return output_path

    def _extract_words(
        self,
        transcript: Dict,
        clip_start: float = 0,
        clip_end: float = None,
        timeline: List = None
    ) -> List[Dict]:
        """
        Extract word-level timestamps from transcript.

        Args:
            transcript: Whisper transcript
            clip_start: Start time filter
            clip_end: End time filter
            timeline: ordered source spans; output time = span offset + (t - span start)

        Returns:
            List of {"word": str, "start": float, "end": float}
        """
        if timeline:
            return self._extract_words_on_timeline(transcript, clip_start, clip_end, timeline)
        words = []
        segments = transcript.get('segments', [])

        for segment in segments:
            # Check if segment has word-level data
            segment_words = segment.get('words', [])

            if segment_words:
                # Use word-level timestamps
                for word_data in segment_words:
                    word_start = word_data.get('start', 0)
                    word_end = word_data.get('end', 0)

                    # Filter by clip boundaries
                    if clip_end and word_start >= clip_end:
                        break
                    if word_end <= clip_start:
                        continue

                    # Adjust timing relative to clip start
                    words.append({
                        'word': word_data.get('word', '').strip(),
                        'start': max(0, word_start - clip_start),
                        'end': max(0, word_end - clip_start)
                    })
            else:
                # Fallback: estimate word timing from segment
                segment_start = segment.get('start', 0)
                segment_end = segment.get('end', 0)
                text = segment.get('text', '').strip()

                if not text:
                    continue

                # Filter by clip boundaries
                if clip_end and segment_start >= clip_end:
                    break
                if segment_end <= clip_start:
                    continue

                # Estimate word timings
                segment_words = text.split()
                if not segment_words:
                    continue

                duration = segment_end - segment_start
                word_duration = duration / len(segment_words)

                for i, word in enumerate(segment_words):
                    word_start = segment_start + (i * word_duration)
                    word_end = word_start + word_duration

                    words.append({
                        'word': word,
                        'start': max(0, word_start - clip_start),
                        'end': max(0, word_end - clip_start)
                    })

        return words

    def _extract_words_on_timeline(
        self,
        transcript: Dict,
        clip_start: float,
        clip_end,
        timeline: List
    ) -> List[Dict]:
        """Words for an ordered list of source spans, on the output clock.

        A word cut by a span edge is clipped to the span. The last word of a
        span carries ``brk`` so no caption chunk ever straddles a cut."""
        timed = []   # (start, end, text) for the whole transcript, time-sorted
        for segment in transcript.get('segments', []):
            segment_words = segment.get('words', [])
            if segment_words:
                for word_data in segment_words:
                    start, end = word_data.get('start'), word_data.get('end')
                    if start is None or end is None:
                        continue
                    timed.append((float(start), float(end), str(word_data.get('word', ''))))
                continue
            # No word-level data: estimate from the segment, like _extract_words
            segment_start, segment_end = segment.get('start'), segment.get('end')
            text = (segment.get('text') or '').strip()
            if segment_start is None or segment_end is None or not text:
                continue
            toks = text.split()
            step = (float(segment_end) - float(segment_start)) / len(toks)
            for i, word in enumerate(toks):
                timed.append((float(segment_start) + i * step, float(segment_start) + (i + 1) * step, word))
        timed.sort()

        words: List[Dict] = []
        offset = 0.0
        for src_start, src_end in timeline:
            src_start = max(float(src_start), clip_start)
            src_end = min(float(src_end), clip_end) if clip_end else float(src_end)
            in_span = [(s, e, t) for s, e, t in timed if e > src_start and s < src_end]
            last = None
            for start, end, text in in_span:
                text = text.strip()
                if not text:
                    continue
                a, b = max(start, src_start), min(end, src_end)
                last = {'word': text, 'start': round(offset + a - src_start, 3),
                        'end': round(offset + b - src_start, 3)}
                words.append(last)
            if last is not None:
                last['brk'] = True
            offset += src_end - src_start
        return words

    def _generate_simple_events(self, words: List[Dict]) -> List[Dict]:
        """
        Generate simple subtitle events (no word highlight).
        Groups words and displays as plain text.
        """
        events = []
        style_config = self.styles.get('simple', {})
        words_per_group = style_config.get('words_per_group', 6)

        # Group words
        groups = self._group_words(words, words_per_group)

        for group in groups:
            text = ' '.join([w['word'] for w in group])
            start_time = group[0]['start']
            end_time = group[-1]['end'] + 0.3  # Add padding

            events.append({
                'layer': 0,
                'start': start_time,
                'end': end_time,
                'style': 'Default',
                'text': text
            })

        return events

    def _generate_capcut_events(self, words: List[Dict]) -> List[Dict]:
        """
        Generate CapCut-style events with word-by-word highlighting.

        Uses \r style override tags to change word colors inline.
        Each word creates an event showing ALL words, with only the active word in yellow.
        """
        events = []
        style_config = self.styles.get('capcut', {})
        words_per_group = style_config.get('words_per_group', 4)

        # Group words
        groups = self._group_words(words, words_per_group)

        for group in groups:
            if not group:
                continue

            # Generate highlight events for each word in group
            for i, word_data in enumerate(group):
                word = word_data['word']
                word_start = word_data['start']
                word_end = word_data['end']

                # Build the text with color overrides
                # \r[style_name] resets to a style, \c&H[color] changes text color
                text_parts = []

                for j, w in enumerate(group):
                    w_word = w['word']
                    if j == i:
                        # Current word: yellow (BGR format: &H00BBGGRR&)
                        text_parts.append(f"{{\\c&H0000FFFF&}}{w_word}")
                    else:
                        # Other words: white (BGR format: &H00FFFFFF&)
                        text_parts.append(f"{{\\c&H00FFFFFF&}}{w_word}")

                highlight_text = ' '.join(text_parts)

                events.append({
                    'layer': 1,
                    'start': word_start,
                    'end': word_end,
                    'style': 'Highlight',
                    'text': highlight_text
                })

        return events

    def _generate_hormozi_events(self, words: List[Dict]) -> List[Dict]:
        """
        Generate Hormozi-style events: 1-2 words per frame, hard cut, uppercase.

        Key characteristics:
        - 1-2 words maximum per frame
        - UPPERCASE text
        - Hard cut (no fade/animation)
        - Numbers highlighted in yellow
        - Center-center position
        - Silence handling with fade out
        """
        events = []
        style_config = self.styles.get('hormozi', {})

        # Use language-specific word config if available, else fallback
        word_config = getattr(self, '_word_config', config.get_caption_word_config())
        words_per_chunk = word_config.get('words_per_chunk', style_config.get('words_per_chunk', 2))
        uppercase = style_config.get('uppercase', True)

        # Long word handling config from language-specific settings
        max_word_length = word_config.get('max_word_length', 12)

        # Silence detection config
        silence_threshold_sec = config.HORMOZI_SILENCE_CONFIG.get('detection_threshold_ms', 800) / 1000.0

        # Group words into 1-2 word chunks
        chunks = self._group_words_hormozi(words, words_per_chunk, max_word_length)

        for i, chunk in enumerate(chunks):
            if not chunk:
                continue

            # Calculate timing
            chunk_start = chunk[0]['start']
            chunk_end = chunk[-1]['end']

            # Check for silence gap after this chunk (before next chunk)
            if i < len(chunks) - 1:
                next_chunk_start = chunks[i + 1][0]['start']
                gap = next_chunk_start - chunk_end

                # If there's a silence gap > threshold, don't extend
                if gap > silence_threshold_sec:
                    # Just use natural end time
                    pass
                else:
                    # Extend slightly for natural reading
                    chunk_end = min(chunk_end + 0.05, next_chunk_start)

            # Build text
            text_parts = []
            for word_data in chunk:
                word = word_data['word'].strip()

                # Uppercase transformation
                if uppercase:
                    word = word.upper()

                # Number highlighting (yellow color)
                if self._contains_number(word):
                    # Use yellow color for numbers
                    text_parts.append(f"{{\\c&H00FFFF&}}{word}{{\\c&HFFFFFF&}}")
                else:
                    text_parts.append(word)

            # Join words
            display_text = ' '.join(text_parts)

            # Handle long words - scale down font
            total_chars = sum(len(w['word']) for w in chunk)
            font_scale = self._calculate_font_scale(total_chars, max_word_length)

            if font_scale < 100:
                # Apply font scale using ASS override
                display_text = f"{{\\fscx{font_scale}\\fscy{font_scale}}}" + display_text

            events.append({
                'layer': 0,
                'start': chunk_start,
                'end': chunk_end,
                'style': 'Hormozi',
                'text': display_text
            })

        logger.info(f"Generated {len(events)} Hormozi caption events")
        return events

    def _group_words_hormozi(
        self,
        words: List[Dict],
        words_per_chunk: int,
        max_word_length: int
    ) -> List[List[Dict]]:
        """
        Group words for Hormozi style: 1-2 words per chunk.

        Special handling:
        - Very long words get their own chunk
        - Short words can be grouped (1-2)
        - Sentence endings create natural breaks
        """
        chunks = []
        current_chunk = []

        for word_data in words:
            word = word_data['word'].strip()

            # Very long word gets its own chunk
            if len(word) > max_word_length:
                # Save current chunk if exists
                if current_chunk:
                    chunks.append(current_chunk)
                    current_chunk = []
                # Long word as single chunk
                chunks.append([word_data])
                continue

            current_chunk.append(word_data)

            # Check if we should end this chunk
            should_break = False

            # Reached word limit
            if len(current_chunk) >= words_per_chunk:
                should_break = True

            # Sentence ending punctuation
            if word.rstrip().endswith(('.', '!', '?')):
                should_break = True

            # End of a timeline span: the next word comes from another place
            if word_data.get('brk'):
                should_break = True

            if should_break and current_chunk:
                chunks.append(current_chunk)
                current_chunk = []

        # Add remaining
        if current_chunk:
            chunks.append(current_chunk)

        return chunks

    def _contains_number(self, text: str) -> bool:
        """Check if text contains any digits"""
        return bool(re.search(r'\d', text))

    def _calculate_font_scale(self, total_chars: int, max_length: int) -> int:
        """
        Calculate font scale percentage for long text.

        Returns:
            Scale percentage (100 = normal, lower = smaller)
        """
        # Use language-specific config if available
        word_config = getattr(self, '_word_config', config.get_caption_word_config())
        scale_threshold = word_config.get('scale_down_threshold', 10)
        min_font_size = word_config.get('min_font_size', 80)
        base_font_size = config.HORMOZI_CAPTION_STYLE.get('font_size', 110)

        if total_chars <= scale_threshold:
            return 100

        # Calculate scale ratio
        # Scale down proportionally, but not below min_font_size
        scale_ratio = scale_threshold / total_chars
        min_scale = int((min_font_size / base_font_size) * 100)

        return max(int(scale_ratio * 100), min_scale)

    def _group_words(self, words: List[Dict], words_per_group: int) -> List[List[Dict]]:
        """Group words into chunks for display"""
        groups = []
        current_group = []

        for word in words:
            current_group.append(word)

            # Check if we should end this group
            if len(current_group) >= words_per_group:
                # Also check for sentence endings
                if word['word'].rstrip().endswith(('.', '!', '?', ',')) or word.get('brk'):
                    groups.append(current_group)
                    current_group = []
                elif len(current_group) >= words_per_group:
                    groups.append(current_group)
                    current_group = []

        # Add remaining words
        if current_group:
            groups.append(current_group)

        return groups

    def _write_ass_file(
        self,
        output_path: str,
        events: List[Dict],
        video_width: int,
        video_height: int,
        style: str,
        sticker: str = None
    ) -> None:
        """Write ASS subtitle file with mode-specific positioning.

        sticker: when given, one extra opaque-box event on frame 0 (layer 2,
        above the captions) using the "Sticker" style, at the configured
        fixed spot (config.TOPIC_STICKER_CONFIG['margin_v'])."""
        style_config = self.styles.get(style, self.styles.get('simple', {}))

        # Scale font size based on video height
        base_font_size = style_config.get('font_size', 60)
        font_size = int(base_font_size * (video_height / 1920))

        font = style_config.get('font', 'Arial')
        primary_color = style_config.get('primary_color', '&H00FFFFFF')
        outline_color = style_config.get('outline_color', '&H00000000')
        outline_width = style_config.get('outline_width', 2)

        # Get positioning based on reframe mode (for hormozi style)
        reframe_mode = getattr(self, '_reframe_mode', 'default')
        position_config = config.CAPTION_POSITION_BY_MODE.get(
            reframe_mode,
            config.CAPTION_POSITION_BY_MODE.get('default', {})
        )

        # Use mode-specific positioning for hormozi, otherwise use style config
        if style == "hormozi" and position_config:
            alignment = position_config.get('alignment', style_config.get('alignment', 2))
            base_margin_v = position_config.get('margin_v', style_config.get('margin_v', 280))
        else:
            alignment = style_config.get('alignment', 2)
            base_margin_v = style_config.get('margin_v', 80)

        margin_v = int(base_margin_v * (video_height / 1920))

        logger.info(f"Caption positioning: mode={reframe_mode}, alignment={alignment}, margin_v={margin_v}")

        # Ensure output directory exists
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        with open(output_path, 'w', encoding='utf-8') as f:
            # Script Info
            f.write("[Script Info]\n")
            f.write("ScriptType: v4.00+\n")
            f.write(f"PlayResX: {video_width}\n")
            f.write(f"PlayResY: {video_height}\n")
            f.write("WrapStyle: 0\n")
            f.write("\n")

            # Styles
            f.write("[V4+ Styles]\n")
            f.write("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n")

            # Default style (white text)
            f.write(f"Style: Default,{font},{font_size},{primary_color},{primary_color},{outline_color},&H00000000,1,0,0,0,100,100,0,0,1,{outline_width},0,{alignment},10,10,{margin_v},1\n")

            # Highlight style (yellow text for CapCut)
            if style == "capcut":
                highlight_color = style_config.get('highlight_color', '&H0000FFFF')
                f.write(f"Style: Highlight,{font},{font_size},{highlight_color},{highlight_color},{outline_color},&H00000000,1,0,0,0,100,100,0,0,1,{outline_width},0,{alignment},10,10,{margin_v},1\n")

            # Hormozi style (center-center, bold, large)
            elif style == "hormozi":
                f.write(f"Style: Hormozi,{font},{font_size},{primary_color},{primary_color},{outline_color},&H00000000,1,0,0,0,100,100,0,0,1,{outline_width},0,{alignment},10,10,{margin_v},1\n")

            if sticker:
                f.write(self._sticker_style_line(video_height) + "\n")

            f.write("\n")

            # Events
            f.write("[Events]\n")
            f.write("Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")

            if sticker:
                f.write(self._sticker_dialogue_line(sticker, video_height) + "\n")

            for event in events:
                start_str = self._format_time(event['start'])
                end_str = self._format_time(event['end'])
                layer = event.get('layer', 0)
                style_name = event.get('style', 'Default')
                text = event.get('text', '')

                f.write(f"Dialogue: {layer},{start_str},{end_str},{style_name},,0,0,0,,{text}\n")

    def _sticker_style_line(self, video_height: int, margin_v: int = None) -> str:
        """Opaque box, dark bold text, top-centre (config.TOPIC_STICKER_CONFIG).
        BorderStyle=3 draws the box in the OutlineColour; BackColour is set to
        the same white so either reading of the spec renders the same.
        margin_v is given on a 1920-high frame and scaled with the video."""
        c = config.TOPIC_STICKER_CONFIG
        scale = video_height / 1920
        size = max(10, int(c['font_size'] * scale))
        padding = max(2, int(c['padding'] * scale))
        margin_v = int((c['margin_v'] if margin_v is None else margin_v) * scale)
        # Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour,
        # BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing,
        # Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
        return (f"Style: Sticker,{c['font_family']},{size},{c['text_color']},{c['text_color']},"
                f"{c['box_color']},{c['box_color']},1,0,0,0,100,100,0,0,3,{padding},0,8,40,40,{margin_v},1")

    def _sticker_dialogue_line(self, text: str, video_height: int) -> str:
        """The sticker event: visible from 0 for duration_sec, fading out over
        fade_out_sec. ASS override braces and backslashes are stripped from the
        text so a question mark or quote can never inject tags."""
        c = config.TOPIC_STICKER_CONFIG
        clean = re.sub(r'[{}\\]', '', str(text or '')).replace('\n', ' ').strip()
        lines = self._wrap_sticker(clean, c['max_chars_per_line'])[:c['max_lines']]
        fade_out_ms = int(round(c['fade_out_sec'] * 1000))
        longest = max((len(line) for line in lines), default=0)
        if longest > c['max_chars_per_line']:
            shrink = max(60, int(100 * c['max_chars_per_line'] / longest))
            lines = [f"{{\\fscx{shrink}\\fscy{shrink}}}" + lines[0]] + lines[1:]
        return (f"Dialogue: 2,{self._format_time(0)},{self._format_time(c['duration_sec'])},Sticker,,0,0,0,,"
                f"{{\\fad(0,{fade_out_ms})}}" + r"\N".join(lines))

    @staticmethod
    def _wrap_sticker(text: str, max_chars: int) -> List[str]:
        """Greedy word wrap; a single word longer than max_chars stays alone."""
        lines, current = [], ""
        for word in text.split():
            if current and len(current) + 1 + len(word) > max_chars:
                lines.append(current)
                current = word
            else:
                current = f"{current} {word}" if current else word
        if current:
            lines.append(current)
        return lines

    def _format_time(self, seconds: float) -> str:
        """Format seconds to ASS time format (H:MM:SS.cc)"""
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        centisecs = int((seconds % 1) * 100)
        return f"{hours}:{minutes:02d}:{secs:02d}.{centisecs:02d}"
