# Word-Level Timestamps Integration Design

**Date:** 2026-01-07
**Status:** Approved
**Context:** Caption generation requires word-level timing from Whisper

## Problem

Caption generation (both "simple" and "capcut" styles) requires word-level timestamps for proper audio sync. Currently, `TranscribeService` only extracts segment-level timing, causing:

- Poor caption synchronization (segments can be 10-20 seconds long)
- Inaccurate word-by-word highlighting in CapCut style
- Fallback behavior with degraded quality

## Solution

Auto-enable Whisper's `word_timestamps=True` when `CAPTION_ENABLED=True`, creating a tight coupling between caption feature and word-level extraction.

## Design Decision: Strict Coupling

**Approach:** Single setting (`CAPTION_ENABLED`) controls both caption generation and word timestamp extraction.

**Rationale:**
- Captions fundamentally require word timestamps - both styles need per-word timing
- Prevents user configuration errors (caption on but words off)
- Performance optimization: skip expensive word extraction when not needed
- Simpler mental model: one feature toggle

**Trade-off Accepted:**
- Cannot enable word timestamps without captions (rare edge case)
- Use case for standalone word analysis currently doesn't exist

## Architecture

### 1. Transcription Flow

```python
# services/transcribe.py

def transcribe(self, video_path: str, language: Optional[str] = None) -> Dict:
    # Determine word timestamps based on caption setting
    use_word_timestamps = config.CAPTION_ENABLED

    # Transcribe with conditional word extraction
    result = self.model.transcribe(
        video_path,
        language=lang if lang else None,
        task="transcribe",
        verbose=False,
        word_timestamps=use_word_timestamps  # NEW
    )

    # Format output with conditional words array
    transcript = {
        "text": result["text"],
        "language": result.get("language", lang),
        "segments": [
            {
                "id": seg["id"],
                "start": seg["start"],
                "end": seg["end"],
                "text": seg["text"].strip(),
                # Only include words if extracted
                **({"words": seg.get("words", [])} if use_word_timestamps else {})
            }
            for seg in result["segments"]
        ]
    }
```

**Output Format (with words):**
```json
{
    "text": "full transcript",
    "language": "id",
    "segments": [
        {
            "id": 0,
            "start": 0.0,
            "end": 2.5,
            "text": "Halo semuanya",
            "words": [
                {"word": "Halo", "start": 0.0, "end": 0.5},
                {"word": "semuanya", "start": 0.5, "end": 1.2}
            ]
        }
    ]
}
```

**Output Format (without words - caption disabled):**
```json
{
    "text": "full transcript",
    "language": "id",
    "segments": [
        {
            "id": 0,
            "start": 0.0,
            "end": 2.5,
            "text": "Halo semuanya"
        }
    ]
}
```

### 2. Token Optimization for AI

**Problem:** Words array adds ~70% token overhead when sending transcript to AI for scoring.

**Solution:** Strip words array before sending to AI - only keep segment-level text and timing.

```python
# services/ai_clip_detector.py

def _build_system_prompt(self, transcript: Dict, target_clips: int) -> str:
    """Build system prompt with transcript data"""

    # Strip words array to save tokens (AI doesn't need word-level timing)
    cleaned_segments = [
        {
            "start": seg["start"],
            "end": seg["end"],
            "text": seg["text"]
            # SKIP words array
        }
        for seg in transcript.get("segments", [])
    ]

    # Build prompt with cleaned segments
    transcript_text = json.dumps(cleaned_segments, ensure_ascii=False)

    # Existing truncation logic...
    if len(transcript_text) > config.AI_TRANSCRIPT_MAX_CHARS:
        transcript_text = transcript_text[:config.AI_TRANSCRIPT_MAX_CHARS]

    prompt = f"""Analyze this podcast transcript and identify {target_clips} viral-worthy clips.

Transcript segments:
{transcript_text}

[rest of prompt...]
"""
    return prompt
```

**Token Savings:**
- With words: ~15,000 tokens (1000 words × start/end timestamps)
- Without words: ~4,000 tokens (segment text + timing only)
- **Savings: ~70% reduction**

### 3. Error Handling

**Edge Case: Words extraction fails**
```python
# In caption_generator.py (already implemented)
if not words:
    logger.warning("No words found in transcript for caption generation")
    # Create empty subtitle file - don't fail pipeline
    self._write_ass_file(output_path, [], video_width, video_height, style)
    return output_path
```

**Edge Case: Old transcript without words**
- Caption generator already has fallback behavior
- Generates segment-level captions (degraded quality)
- Logs warning for debugging

**Performance logging:**
```python
# In transcribe.py
import time
start_time = time.time()
result = self.model.transcribe(...)
duration = time.time() - start_time
logger.info(f"Transcription took {duration:.1f}s (word_timestamps={use_word_timestamps})")
```

**Startup validation:**
```python
# In main.py - after service initialization
if config.CAPTION_ENABLED:
    logger.info("Caption generation ENABLED - word timestamps will be extracted")
else:
    logger.info("Caption generation DISABLED - word timestamps skipped for performance")
```

## Configuration

**`config.py` updates:**
```python
# ============================================================
# CAPTION SETTINGS
# ============================================================
CAPTION_ENABLED = True                        # Enable auto captions on reframed videos
CAPTION_STYLE = "capcut"                      # Options: "simple", "capcut"

# NOTE: When CAPTION_ENABLED=True, Whisper will extract word-level timestamps.
# This adds ~15-20% processing time but is REQUIRED for proper caption sync.
# Disabling captions will skip word timestamp extraction for better performance.
```

## Performance Impact

**Transcription:**
- Word timestamps add ~15-20% processing time
- Only enabled when captions needed
- Logged for monitoring

**AI Scoring:**
- Token reduction: ~70% (words stripped)
- Faster API calls, lower cost

**Net Impact:**
- Worthwhile trade-off for proper caption sync
- Performance cost only when feature used

## Implementation Checklist

**Code Changes:**
- [ ] `services/transcribe.py` - Add `word_timestamps` logic
- [ ] `services/transcribe.py` - Conditional words array in output
- [ ] `services/transcribe.py` - Add performance logging
- [ ] `services/ai_clip_detector.py` - Strip words before sending to AI
- [ ] `config.py` - Add documentation comments
- [ ] `main.py` - Add startup validation log

**No Changes Needed:**
- `services/caption_generator.py` - Already handles words array
- `main.py` pipeline - Already integrated

**Testing:**
- [ ] Unit test: Transcribe with CAPTION_ENABLED=True (verify words exist)
- [ ] Unit test: Transcribe with CAPTION_ENABLED=False (verify no words)
- [ ] Integration test: Full pipeline with real video
- [ ] Performance benchmark: Log transcription time with/without words
- [ ] Token count: Verify AI prompt size reduction

**Documentation:**
- [x] Design doc written
- [ ] Config comments updated
- [ ] Code comments added

## Migration Path

**Backward Compatibility:**
- Existing code expecting old transcript format (no words) continues to work
- Caption generator has fallback for missing words
- No breaking changes to API or data structures

**User Impact:**
- No action required
- Automatic behavior based on `CAPTION_ENABLED` setting
- Performance improvement when captions disabled

## Success Metrics

- ✅ Captions sync accurately with audio (word-level timing)
- ✅ No pipeline failures from missing words
- ✅ Token usage reduced by ~70% for AI scoring
- ✅ Performance degradation ≤20% when captions enabled
- ✅ Clear logging for debugging

## Future Considerations

**Potential Enhancements:**
- Make word_timestamps independent setting (if use case emerges)
- Alternative caption generation without word timestamps (experimental)
- Cache word timestamps for re-processing

**Current Decision:**
Keep strict coupling until proven need for independence.
