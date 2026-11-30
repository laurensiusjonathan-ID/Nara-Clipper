# AI-Powered Clip Scoring Design

**Date:** 2026-01-07
**Status:** Approved
**Author:** Claude (AI-assisted design)

## Problem Statement

Current clip generation produces too many clips (55 clips from 30-min video). Users need 10-15 high-quality, viral-worthy clips instead of overwhelming quantity.

## Solution: Hybrid Scoring System

Two-phase filtering approach:
1. **Keyword Filter** (FREE) - Score clips based on engagement keywords
2. **LLM Ranking** (Low cost) - AI scores top clips for viral potential

### Flow

```
Transcript → ClipGenerator (tuned params) → ~30-35 clips
                        ↓
              Keyword Filter → ~20-25 clips
                        ↓
              LLM Ranking → Top 10-15 clips
                        ↓
              FFmpeg Cut + Reframe (only final clips)
```

## Design Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Initial clip count | ~30-35 | Tune MIN_CLIP_DURATION and thresholds |
| Keyword storage | JSON file | Easy to edit without code changes |
| LLM model | gemini-3-flash-preview | Fast, cheap, sufficient accuracy |
| LLM API | VibeDev API | User's existing API key |
| Prompt language | Indonesian | Match podcast language for better detection |
| Target clips | 10-15 | Balance quality vs coverage |

## Architecture

### Phase 1: Keyword Scoring

**File:** `config/engagement_keywords.json`

Categories with weights:
- `high_impact` (weight: 3) - "rahasia", "ternyata", "penting banget"
- `emotional` (weight: 2) - "sedih", "kaget", "excited"
- `questions` (weight: 2) - question words such as "kenapa" (why), "bagaimana" (how), "apa yang" (what)
- `story` (weight: 1) - "waktu itu", "pengalaman", "ceritanya"
- `conclusion` (weight: 2) - "intinya", "kesimpulannya"

**Scoring Formula:**
```python
keyword_score = sum(weight * keyword_count for each category)
normalized_score = min(100, keyword_score * 10)
```

**Filter:** Keep clips with keyword_score >= threshold (configurable)

### Phase 2: LLM Ranking

**API:** VibeDev API (OpenAI-compatible)
- Endpoint: `https://api.vibe-dev.web.id/v1/chat/completions`
- Model: `gemini-3-flash-preview`
- Auth: Bearer token

**Batch Request:** Send all filtered clips in one API call

**System Prompt:**
```
You are an expert content strategist for short-form content (TikTok, Reels, Shorts).

Your task: analyze excerpts of a podcast transcript and score them 1-10 for VIRAL POTENTIAL.

SCORING CRITERIA:
- 9-10: strong hook, emotional, shareable, certain to go viral
- 7-8: interesting, has value, high viral potential
- 5-6: decent, worth posting
- 3-4: average, skip if there are better options
- 1-2: boring, uninteresting, do not use

WHAT MAKES A CLIP VIRAL:
1. A "hook" in the first 3 seconds
2. One clear topic
3. A memorable punchline or insight
4. Felt emotion (funny, inspiring, shocking, relatable)
5. Viewers want to share it with friends

WHAT MAKES A CLIP BAD:
1. Starting in the middle of a sentence
2. Too long without a payoff
3. A boring topic
4. No "wow" moment
```

**Response Format:**
```json
{
  "scores": [
    {"clip_id": 1, "score": 8, "reason": "Strong hook about X"},
    {"clip_id": 2, "score": 5, "reason": "Weak opening"}
  ]
}
```

## File Structure

### New Files
- `config/engagement_keywords.json` - Editable keyword config
- `services/clip_scorer.py` - Keyword + LLM scoring service

### Modified Files
- `config.py` - Add scoring settings and API config
- `main.py` - Integrate scoring before video cutting

## Config Additions

```python
# AI Clip Scoring
CLIP_SCORING_ENABLED = True
TARGET_CLIP_COUNT = 15                    # Target number of final clips
KEYWORD_SCORE_THRESHOLD = 10              # Min keyword score to pass filter
LLM_SCORE_THRESHOLD = 5                   # Min LLM score to include

# LLM API Settings
LLM_API_URL = "https://api.vibe-dev.web.id/v1/chat/completions"
LLM_API_KEY = os.getenv("LLM_API_KEY")     # From environment variable
LLM_MODEL = "gemini-3-flash-preview"

# Tuned Clip Generation (reduce initial clips)
MIN_CLIP_DURATION = 30                    # Increased from 15
TOPIC_SHIFT_THRESHOLD = 0.75              # Increased from 0.65
```

## Cost Estimate

Per 30-minute video:
- Keyword Filter: FREE
- LLM Batch (25 clips × ~200 tokens): ~2,500 input tokens + ~500 output tokens
- Estimated cost: **~$0.01-0.02 per video**

## Future Improvements

1. Learn from user feedback (which clips they actually use)
2. Add audio energy analysis for excitement detection
3. Multi-language keyword support
4. A/B testing different prompts
