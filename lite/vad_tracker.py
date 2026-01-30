"""
Voice Activity Detection using Whisper segments.
No separate VAD model needed - uses transcription timing as speech regions.
"""

from typing import Dict, List
from core.utils import logger


class VADTracker:
    """
    Voice Activity Detection using Whisper transcript segments.

    In Lite mode, we don't have Pyannote diarization, so we use
    Whisper segments as a proxy for when speech is occurring.

    Each segment represents a continuous speech region.
    """

    # Minimum gap to consider segments as separate speech regions
    MIN_GAP_SECONDS = 1.0

    # Minimum segment duration to consider valid speech
    MIN_SEGMENT_DURATION = 0.3

    def __init__(self):
        """Initialize VAD tracker."""
        logger.info("VADTracker initialized (using Whisper segments)")

    def get_speech_regions(self, transcript: Dict) -> List[Dict]:
        """
        Extract speech regions from Whisper transcript.

        Args:
            transcript: Transcript from TranscribeAPIService with segments

        Returns:
            [
                {
                    "start": float,
                    "end": float,
                    "duration": float,
                    "text": str
                }
            ]
        """
        segments = transcript.get('segments', [])

        if not segments:
            logger.warning("No segments in transcript for VAD")
            return []

        # Merge segments that are close together
        merged = self._merge_close_segments(segments)

        logger.info(f"VAD: {len(segments)} segments -> {len(merged)} speech regions")
        return merged

    def _merge_close_segments(self, segments: List[Dict]) -> List[Dict]:
        """Merge segments that are close together in time."""
        if not segments:
            return []

        merged = []
        current = {
            "start": segments[0].get('start', 0),
            "end": segments[0].get('end', 0),
            "text": segments[0].get('text', '')
        }

        for seg in segments[1:]:
            seg_start = seg.get('start', 0)
            seg_end = seg.get('end', 0)
            seg_text = seg.get('text', '')

            gap = seg_start - current["end"]

            if gap <= self.MIN_GAP_SECONDS:
                # Merge with current
                current["end"] = seg_end
                current["text"] += " " + seg_text
            else:
                # Save current and start new
                current["duration"] = current["end"] - current["start"]
                if current["duration"] >= self.MIN_SEGMENT_DURATION:
                    merged.append(current)

                current = {
                    "start": seg_start,
                    "end": seg_end,
                    "text": seg_text
                }

        # Don't forget last segment
        current["duration"] = current["end"] - current["start"]
        if current["duration"] >= self.MIN_SEGMENT_DURATION:
            merged.append(current)

        return merged

    def is_speech_at_time(
        self,
        speech_regions: List[Dict],
        timestamp: float
    ) -> bool:
        """
        Check if there's speech at a specific timestamp.

        Args:
            speech_regions: Result from get_speech_regions()
            timestamp: Time in seconds

        Returns:
            True if speech is occurring at timestamp
        """
        for region in speech_regions:
            if region['start'] <= timestamp <= region['end']:
                return True
        return False

    def get_region_at_time(
        self,
        speech_regions: List[Dict],
        timestamp: float
    ) -> Dict:
        """
        Get the speech region containing a timestamp.

        Args:
            speech_regions: Result from get_speech_regions()
            timestamp: Time in seconds

        Returns:
            Speech region dict or None
        """
        for region in speech_regions:
            if region['start'] <= timestamp <= region['end']:
                return region
        return None
