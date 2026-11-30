# AI-First Clip Detection Design

**Date:** 2026-01-07
**Status:** Approved
**Goal:** Replace rule-based clip detection with AI-powered detection for better quality clips with complete Q&A context

## Problem Statement

Current implementation has two issues:
1. Rule-based algorithm cuts clips at questions, separating Q&A pairs
2. Two-phase scoring (keyword filter → LLM score) can only select from poorly-cut clips

Result: Many clips start with answers without question context, reducing viral potential.

## Solution: AI-First Detection

Replace the entire clip detection pipeline with a single AI call that:
1. Reads full transcript
2. Identifies viral-worthy moments with complete context
3. Ensures Q&A pairs stay together
4. Scores and filters in one pass

## Architecture

### Before (Current)
```
Transcript → Rule-based Detection → 55 clips → Keyword Filter → LLM Score → 15 clips
             (breaks Q&A pairs)      (many bad)   (30 clips)      (rank only)
```

### After (New)
```
Transcript → AI Detection → 10-20 quality clips
             (understands context, keeps Q&A together)
```

## Dynamic Target Formula

```python
def calculate_target_clips(video_duration_seconds: float) -> int:
    """
    Calculate target clip count based on video duration.

    Ratio: ~1 clip per 4 minutes of content
    Minimum: 8 clips
    Maximum: 25 clips
    """
    duration_minutes = video_duration_seconds / 60
    target = int(duration_minutes / 4)
    return max(8, min(25, target))
```

| Duration | Target |
|----------|--------|
| 30 min   | 8      |
| 60 min   | 15     |
| 80 min   | 20     |
| 120 min  | 25     |

## Quality Threshold

- Minimum score: 7/10
- If fewer clips meet threshold, return fewer clips
- Never pad with low-quality clips

## LLM Prompt Design

### System Prompt
```
You are an expert content strategist for short-form content (TikTok, Reels, Shorts).

TASK: Analyze the podcast transcript and identify the best moments to turn into viral clips.

GOOD-CLIP CRITERIA:
1. STRONG HOOK - the first 3 seconds must grab attention (an interesting question, a shocking statement, or a curiosity-building setup)
2. COMPLETE CONTEXT - if there is a question, the answer MUST be included. If there is an answer, the preceding question MUST be included.
3. ONE TOPIC - stay on one idea/story, no jumping around
4. A PAYOFF - there is an insight, punchline, or "wow" moment at the end
5. OPTIMAL LENGTH - 30-90 seconds is ideal for short-form

SCORING CRITERIA (1-10):
- 9-10: strong hook + emotional + highly shareable, certain to go viral
- 7-8: interesting, valuable, high viral potential
- 5-6: decent but not standout
- 1-4: uninteresting, skip

HIGH-VALUE KEYWORDS (prioritize clips containing them):
{keywords}

IMPORTANT:
- DO NOT cut in the middle of a sentence
- DO NOT separate a question from its answer
- ALWAYS start from the beginning of the question/topic, not from the middle
- A slightly longer clip is better than losing context
```

### User Prompt
```
Here is a {duration}-minute podcast transcript.
Identify the {target_count} best moments to turn into short-form clips.
Only return clips with a score >= 7.

FORMAT OUTPUT (JSON ONLY):
{
  "clips": [
    {
      "start": 125.5,
      "end": 178.3,
      "score": 9,
      "hook": "The clip's opening line (for preview)",
      "reason": "A short reason why this clip is good"
    }
  ]
}

TRANSKRIP:
{transcript_with_timestamps}
```

## Transcript Format for AI

Send transcript with timestamps for accurate clip boundaries:

```
[00:00] Host: Welcome to today's podcast...
[00:15] Host: First question, why did you decide...
[00:18] Guest: So the story goes, back then I...
[01:45] Guest: And eventually I realized that...
[02:10] Host: Wow, that is an interesting insight...
```

## Implementation Changes

### 1. New: `services/ai_clip_detector.py`
- Main class for AI-powered clip detection
- Handles prompt building, API calls, response parsing
- Calculates dynamic targets

### 2. Modified: `services/clip_generator.py`
- Keep `cut_video()` method (still needed for FFmpeg cutting)
- Remove `_detect_moments()` and scoring methods
- Or deprecate entirely, move `cut_video()` elsewhere

### 3. Deprecated: `services/clip_scorer.py`
- No longer needed (merged into AI detection)
- Keep file but mark as deprecated for reference

### 4. Modified: `config.py`
```python
# AI Clip Detection Settings
AI_CLIP_DETECTION_ENABLED = True
AI_CLIP_MIN_SCORE = 7                    # Minimum score threshold
AI_CLIP_TARGET_RATIO = 4                 # 1 clip per N minutes
AI_CLIP_MIN_COUNT = 8                    # Minimum clips
AI_CLIP_MAX_COUNT = 25                   # Maximum clips
AI_CLIP_MIN_DURATION = 30                # Minimum clip duration (seconds)
AI_CLIP_MAX_DURATION = 90                # Maximum clip duration (seconds)
```

### 5. Modified: `main.py`
```python
# Phase 2: AI Clip Detection (replaces old Phase 2 + 2.5)
if config.AI_CLIP_DETECTION_ENABLED:
    from services.ai_clip_detector import AIClipDetector
    ai_detector = AIClipDetector()
    clips = ai_detector.detect_clips(transcript_data, video_duration)
else:
    # Fallback to old method
    clips = clip_generator.generate(video_path, transcript_data)
    if config.CLIP_SCORING_ENABLED:
        clips = clip_scorer.score_and_filter(clips)
```

## Error Handling

1. **API Failure**: Fallback to rule-based detection
2. **Invalid JSON Response**: Retry once, then fallback
3. **No Clips Found**: Return empty list with warning
4. **Timeout**: 120 second timeout for long transcripts

## Cost Estimation

| Video Duration | Transcript Tokens | Output Tokens | Est. Cost (Gemini Flash) |
|----------------|-------------------|---------------|--------------------------|
| 30 min         | ~6K               | ~1K           | ~$0.01                   |
| 60 min         | ~12K              | ~1.5K         | ~$0.02                   |
| 80 min         | ~16K              | ~2K           | ~$0.03                   |
| 120 min        | ~24K              | ~2.5K         | ~$0.04                   |

## Testing Plan

1. Test with existing 30-min video transcript
2. Verify Q&A pairs stay together
3. Compare clip quality vs old method
4. Validate timestamp accuracy
5. Test fallback on API failure
