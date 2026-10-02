"""
Clip Generator Service
Analyzes transcript and generates optimal clips using ClipsAI algorithms
"""

from typing import Dict, List
import os
import config
from core.utils import logger
from core.ffmpeg_utils import extract_video_segment

class ClipGeneratorService:
    """Service for generating video clips from transcript analysis"""

    def __init__(self):
        """Initialize clip generation service"""
        logger.info("ClipGeneratorService initialized")

    def generate(self, video_path: str, transcript: Dict) -> List[Dict]:
        """
        Analyze transcript and generate clip candidates

        IMPORTANT: This function ONLY consumes the transcript from Whisper.
        It does NOT use face positions or speaker data.
        Those are used later in the pipeline (reframing and metadata assembly).

        Args:
            video_path: Path to source video file
            transcript: Transcript dictionary from Whisper with segments

        Returns:
            List of clip candidates:
            [
                {
                    "clip_id": 1,
                    "start": 0.0,
                    "end": 25.3,
                    "duration": 25.3,
                    "text": "Halo selamat datang...",
                    "quality_score": 0.82,
                    "reason": "Intro segment + strong engagement"
                },
                ...
            ]
        """
        logger.info("Analyzing transcript for clip generation")
        logger.info(f"Total segments: {len(transcript.get('segments', []))}")

        # Use ClipsAI algorithm to detect moments
        clips = self._detect_moments(transcript)

        logger.info(f"Generated {len(clips)} clip candidates")
        return clips

    def _detect_moments(self, transcript: Dict) -> List[Dict]:
        """
        Detect interesting moments from transcript using smart grouping algorithm

        Algorithm Strategy:
        - Target clip duration: 30-60 seconds (sweet spot for TikTok/Shorts)
        - Accumulate multiple sentences before cutting
        - Cut at natural conversation breaks (long pauses, topic shifts)
        - Prefer coherent topic clusters over arbitrary sentence breaks

        Args:
            transcript: Whisper transcript with segments

        Returns:
            List of clip candidates
        """
        segments = transcript.get("segments", [])
        if not segments:
            logger.warning("No segments in transcript")
            return []

        clips = []
        clip_id = 1

        current_clip_start = 0
        current_clip_text = []
        sentence_count = 0

        for i, segment in enumerate(segments):
            current_clip_text.append(segment["text"])

            # Count sentences in current segment
            text = segment["text"].strip()
            sentence_endings = text.count('.') + text.count('!') + text.count('?')
            sentence_count += sentence_endings

            # Calculate current clip duration
            current_duration = segment["end"] - current_clip_start

            # Check if we should end this clip
            should_end = False

            # HARD STOP: Exceed maximum duration
            if current_duration >= config.MAX_CLIP_DURATION:
                should_end = True
                logger.debug(f"Clip {clip_id}: Hard stop at {current_duration:.1f}s (max duration)")

            # SMART BREAK: Good duration + natural conversation break
            elif current_duration >= 30:  # Target minimum 30 seconds
                # Strong signals for natural break:

                # 1. Accumulated enough sentences (at least 3-4 complete thoughts)
                if sentence_count >= 3 and text.endswith(('.', '!', '?', '。', '！', '？')):
                    should_end = True
                    logger.debug(f"Clip {clip_id}: Natural break at {current_duration:.1f}s ({sentence_count} sentences)")

                # 2. Question-answer pattern (good clip boundary)
                elif sentence_count >= 2 and ('?' in text or 'apa' in text.lower() or 'kenapa' in text.lower()):
                    should_end = True
                    logger.debug(f"Clip {clip_id}: Q&A break at {current_duration:.1f}s")

                # 3. Reached sweet spot duration (45-60s) with sentence ending
                elif current_duration >= 45 and text.endswith(('.', '!', '?', '。', '！', '？')):
                    should_end = True
                    logger.debug(f"Clip {clip_id}: Sweet spot at {current_duration:.1f}s")

            # FORCE END: Last segment
            if i == len(segments) - 1:
                should_end = True

            # Create clip if conditions met
            if should_end and current_duration >= config.MIN_CLIP_DURATION:
                # Calculate quality score
                quality_score = self._calculate_quality_score(
                    current_clip_text,
                    current_duration
                )

                clips.append({
                    "clip_id": clip_id,
                    "start": float(current_clip_start),
                    "end": float(segment["end"]),
                    "duration": float(current_duration),
                    "text": " ".join(current_clip_text).strip(),
                    "quality_score": round(quality_score, 2),
                    "reason": self._get_clip_reason(current_clip_text, clip_id)
                })

                clip_id += 1
                current_clip_start = segment["end"]
                current_clip_text = []
                sentence_count = 0

        # Vendored edit #5 (Task 10): guard the avg-duration log — a transcript shorter
        # than MIN_CLIP_DURATION yields 0 clips and the division crashed ANALYZING.
        if clips:
            logger.info(f"Smart algorithm generated {len(clips)} clips (avg: {sum(c['duration'] for c in clips)/len(clips):.1f}s per clip)")
        else:
            logger.info("Smart algorithm generated 0 clips (transcript shorter than MIN_CLIP_DURATION)")
        return clips

    def _calculate_quality_score(self, text_segments: List[str], duration: float) -> float:
        """
        Calculate quality score for a clip (0.0 to 1.0).

        Args:
            text_segments: List of text segments in the clip
            duration: Clip duration in seconds

        Returns:
            Quality score between 0.0 and 1.0
        """
        score = 0.0
        full_text = " ".join(text_segments)
        text_lower = full_text.lower()
        word_count = len(full_text.split())

        # Duration scoring
        score += self._score_duration(duration)

        # Sentence completeness
        if full_text.strip().endswith(('.', '!', '?', '。', '！', '？')):
            score += 0.2

        # Content richness
        if word_count >= 100:
            score += 0.25
        elif word_count >= 60:
            score += 0.15
        elif word_count >= 30:
            score += 0.05

        # Engagement signals
        score += self._score_engagement(text_lower)

        return min(max(score, 0.0), 1.0)

    def _score_duration(self, duration: float) -> float:
        """Score based on clip duration."""
        if 30 <= duration <= 60:
            return 0.3
        if 25 <= duration < 30 or 60 < duration <= 75:
            return 0.2
        if 20 <= duration < 25 or 75 < duration <= 90:
            return 0.1
        return 0.0

    def _score_engagement(self, text_lower: str) -> float:
        """Score based on engagement signals in text."""
        score = 0.0

        question_patterns = ['?', 'apa', 'kenapa', 'bagaimana', 'mengapa', 'gimana']
        emphasis_patterns = ['penting', 'harus', 'jangan', 'perlu', 'banget', 'sekali']
        narrative_patterns = ['jadi', 'kemudian', 'lalu', 'akhirnya', 'ternyata', 'waktu itu']
        emotional_patterns = ['wow', 'wah', 'asik', 'seru', 'keren', 'lucu', 'sedih']

        if any(q in text_lower for q in question_patterns):
            score += 0.1
        if any(e in text_lower for e in emphasis_patterns):
            score += 0.05
        if any(s in text_lower for s in narrative_patterns):
            score += 0.05
        if any(em in text_lower for em in emotional_patterns):
            score += 0.05

        return score

    def _get_clip_reason(self, text_segments: List[str], clip_id: int) -> str:
        """
        Generate reason for why this clip was selected

        Args:
            text_segments: List of text segments
            clip_id: Clip ID

        Returns:
            Reason string
        """
        if clip_id == 1:
            return "Opening segment"

        full_text = " ".join(text_segments).lower()

        # Check for question patterns
        if any(q in full_text for q in ['?', 'apa', 'kenapa', 'bagaimana', 'mengapa']):
            return "Question/Answer segment"

        # Check for emphasis patterns
        if any(e in full_text for e in ['penting', 'harus', 'jangan', 'perlu']):
            return "Emphasis/Important point"

        return "Content segment"

    def cut_video(
        self,
        video_path: str,
        start: float,
        end: float,
        output_path: str
    ) -> str:
        """
        Cut video segment using FFmpeg with re-encoding for precise sync.

        Args:
            video_path: Source video path
            start: Start time in seconds
            end: End time in seconds
            output_path: Output file path

        Returns:
            Path to output file
        """
        logger.info(f"Cutting video: {start:.1f}s to {end:.1f}s")
        return extract_video_segment(
            video_path,
            output_path,
            start,
            end - start,
            reencode=True
        )
