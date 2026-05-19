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
- `questions` (weight: 2) - "kenapa", "bagaimana", "apa yang"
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
Kamu adalah expert content strategist untuk konten short-form (TikTok, Reels, Shorts).

Tugasmu: Analisa potongan transkrip podcast dan beri skor 1-10 untuk VIRAL POTENTIAL.

KRITERIA SCORING:
- 9-10: Hook kuat, emosional, shareable, pasti viral
- 7-8: Menarik, ada value, kemungkinan viral tinggi
- 5-6: Cukup bagus, worth posting
- 3-4: Biasa saja, skip jika ada pilihan lebih baik
- 1-2: Boring, tidak menarik, jangan pakai

YANG MEMBUAT CLIP VIRAL:
1. Ada "hook" di 3 detik pertama
2. Satu topik jelas
3. Ada punchline atau insight memorable
4. Emosi terasa (lucu, inspiring, shocking, relatable)
5. Penonton ingin share ke teman

YANG MEMBUAT CLIP JELEK:
1. Mulai di tengah kalimat
2. Terlalu panjang tanpa payoff
3. Topik membosankan
4. Tidak ada momen "wow"
```

**Response Format:**
```json
{
  "scores": [
    {"clip_id": 1, "score": 8, "reason": "Hook kuat tentang X"},
    {"clip_id": 2, "score": 5, "reason": "Opening lemah"}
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
