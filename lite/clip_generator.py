"""
Simplified Clip Generator for Lite Mode.
Uses Whisper segments as the primary structure for clip detection.
"""

from typing import Dict, List
import config
from core.utils import logger


class LiteClipGenerator:
    """
    Simplified clip detection for Lite mode.

    Unlike Full mode which uses smart grouping with speaker data,
    Lite mode uses Whisper segments directly with simpler heuristics.

    Algorithm:
    1. Group consecutive segments until target duration reached
    2. Cut at sentence boundaries
    3. Score based on content and duration
    """

    # Target clip duration range
    MIN_CLIP_DURATION = 20
    MAX_CLIP_DURATION = 90
    TARGET_CLIP_DURATION = 45

    def __init__(self):
        """Initialize lite clip generator."""
        logger.info("LiteClipGenerator initialized")

    def generate(self, transcript: Dict, video_duration: float = None) -> List[Dict]:
        """
        Generate clip candidates from transcript.

        Args:
            transcript: Transcript with segments from TranscribeAPIService
            video_duration: Total video duration in seconds

        Returns:
            List of clip candidates with scores
        """
        segments = transcript.get('segments', [])

        if not segments:
            logger.warning("No segments in transcript")
            return []

        clips = self._group_into_clips(segments)

        # Score clips
        for clip in clips:
            clip['quality_score'] = self._calculate_score(clip)
            clip['reason'] = self._get_reason(clip)

        logger.info(f"Generated {len(clips)} clip candidates")
        return clips

    def _group_into_clips(self, segments: List[Dict]) -> List[Dict]:
        """Group segments into clips based on duration and sentence boundaries."""
        clips = []
        clip_id = 1

        current_start = segments[0].get('start', 0)
        current_texts = []

        for i, seg in enumerate(segments):
            current_texts.append(seg.get('text', '').strip())
            current_end = seg.get('end', 0)
            current_duration = current_end - current_start

            # Check if we should end this clip
            should_end = False

            # Hard stop at max duration
            if current_duration >= self.MAX_CLIP_DURATION:
                should_end = True

            # Natural break at good duration
            elif current_duration >= self.MIN_CLIP_DURATION:
                text = seg.get('text', '').strip()

                # End on sentence boundary
                if text.endswith(('.', '!', '?', '。', '！', '？')):
                    if current_duration >= self.TARGET_CLIP_DURATION:
                        should_end = True
                    elif len(current_texts) >= 3:  # At least 3 segments
                        should_end = True

            # Last segment
            if i == len(segments) - 1:
                should_end = True

            if should_end and current_duration >= self.MIN_CLIP_DURATION:
                clips.append({
                    "clip_id": clip_id,
                    "start": float(current_start),
                    "end": float(current_end),
                    "duration": float(current_duration),
                    "text": " ".join(current_texts)
                })

                clip_id += 1
                if i < len(segments) - 1:
                    current_start = segments[i + 1].get('start', current_end)
                current_texts = []

        return clips

    def _calculate_score(self, clip: Dict) -> float:
        """Calculate quality score for a clip."""
        score = 0.0
        duration = clip.get('duration', 0)
        text = clip.get('text', '').lower()

        # Duration scoring (30-60s is ideal)
        if 30 <= duration <= 60:
            score += 0.3
        elif 20 <= duration < 30 or 60 < duration <= 75:
            score += 0.2
        else:
            score += 0.1

        # Sentence completeness
        if clip.get('text', '').strip().endswith(('.', '!', '?', '。', '！', '？')):
            score += 0.2

        # Content richness (word count)
        word_count = len(text.split())
        if word_count >= 80:
            score += 0.2
        elif word_count >= 50:
            score += 0.15
        elif word_count >= 30:
            score += 0.1

        # Engagement signals
        engagement_words = [
            '?', 'apa', 'kenapa', 'bagaimana', 'mengapa',  # Questions
            'penting', 'harus', 'jangan', 'perlu',  # Emphasis
            'jadi', 'kemudian', 'ternyata',  # Narrative
            'what', 'why', 'how', 'important', 'must', 'should'  # English
        ]
        if any(w in text for w in engagement_words):
            score += 0.15

        return min(max(score, 0.0), 1.0)

    def _get_reason(self, clip: Dict) -> str:
        """Generate reason for clip selection."""
        clip_id = clip.get('clip_id', 1)
        text = clip.get('text', '').lower()

        if clip_id == 1:
            return "Opening segment"

        if any(q in text for q in ['?', 'apa', 'kenapa', 'what', 'why', 'how']):
            return "Question/Answer segment"

        if any(e in text for e in ['penting', 'harus', 'important', 'must']):
            return "Key point"

        return "Content segment"
