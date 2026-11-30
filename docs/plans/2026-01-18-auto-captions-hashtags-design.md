# Auto-Generate Title, Caption & Hashtags

**Date:** 2026-01-18
**Status:** Draft

## Overview

A feature that auto-generates titles, captions, and hashtags for 3 platforms (YouTube Shorts, TikTok, Instagram Reels), ready to post. The output is stored in one markdown file in the final folder.

## Goals

- Generate titles, captions, and hashtags optimized for viral potential
- Copy-paste-ready output, no further editing needed
- The language follows the video's language (auto-detected from the transcript)
- Simplify the UI: remove the review step, replace it with an "Open Folder" button

## Flow Changes

```
BEFORE:
ANALYZING → CLIPPING → COMPOSING → COMPLETED → Review UI

AFTER:
ANALYZING (+ generate metadata) → CLIPPING → COMPOSING → COMPLETED → "Open Folder" button
```

## Platform Specifications

### YouTube Shorts
- **Title:** SEO-focused, keyword-rich, under 40 characters
- **Caption:** Informative, include hook
- **Hashtags:** 3-4 tags (always include `#Shorts`)

### TikTok
- **Title:** Casual/trendy, POV style OK
- **Caption:** Conversational, engaging
- **Hashtags:** 5-6 tags (niche + trending topic)

### Instagram Reels
- **Title:** Polished, emoji OK
- **Caption:** Include CTA (save, comment, share)
- **Hashtags:** 5-8 tags (mix broad + specific)

## Hashtag Guidelines

### AVOID (generic/overused):
- `#fyp`, `#foryou`, `#viral`, `#trending`
- Hashtags irrelevant to the content
- Too many hashtags (a spam signal)

### USE:
- Niche-specific hashtags
- Content-descriptive hashtags
- Trending-topic hashtags (not generic viral tags)

### Formula:
```
[1 platform tag] + [2-3 niche tags] + [1-2 content-specific tags]
```

### Example (a coding-tips video):
```
❌ BAD:  #fyp #viral #coding
✅ GOOD: #PythonTips #CodeNewbie #LearnToCode #DevLife #ProgrammerHumor
```

## AI Output Structure

Extend `ai_clip_detector.detect_clips()` response:

```json
{
  "clips": [...],
  "clip_metadata": [
    {
      "clip_id": 1,
      "core_topic": "rahasia produktivitas pagi",
      "youtube": {
        "title": "Rutinitas pagi yang bikin produktif seharian",
        "caption": "Ternyata 5 menit pertama bangun tidur itu krusial...",
        "hashtags": ["#Shorts", "#Produktivitas", "#MorningRoutine", "#Tips"]
      },
      "tiktok": {
        "title": "POV: morning routine yang actually works",
        "caption": "Gue udah coba 30 hari dan hasilnya...",
        "hashtags": ["#morningroutine", "#produktif", "#lifehack", "#tipskerja", "#routine"]
      },
      "instagram": {
        "title": "Morning routine anti mager",
        "caption": "Save buat besok pagi! Rutinitas simple yang...",
        "hashtags": ["#reels", "#morningroutine", "#productivity", "#tipshidup", "#lifestyle", "#motivasi"]
      }
    }
  ]
}
```

## Output File Format

**Location:** `{job_dir}/final/captions.md`

```markdown
# Video Captions & Hashtags
Generated: 2026-01-18 14:30
Source: [video title/URL]
Language: Indonesian

---

## Clip 01

### YouTube Shorts
**Title:** Rutinitas pagi yang bikin produktif seharian
**Caption:**
Ternyata 5 menit pertama bangun tidur itu krusial. Kebanyakan orang langsung cek HP, padahal ini yang bikin mood jelek seharian...

**Hashtags:** `#Shorts` `#Produktivitas` `#MorningRoutine` `#Tips`

---

### TikTok
**Title:** morning routine yang actually works
**Caption:**
Gue udah coba 30 hari dan hasilnya beda banget. Coba deh ikutin step-stepnya...

**Hashtags:** `#morningroutine` `#produktif` `#lifehack` `#tipskerja` `#routine`

---

### Instagram Reels
**Title:** Morning routine anti mager
**Caption:**
Save buat besok pagi! Rutinitas simple tapi impactful. Yang udah coba, komen hasilnya gimana?

**Hashtags:** `#reels` `#morningroutine` `#productivity` `#tipshidup` `#lifestyle` `#motivasi`

---

## Clip 02
...
```

## UI Changes

### Remove:
- Review section (`#reviewSection`)
- Review grid, clip cards, select/deselect logic
- Export selected functionality

### Add:
- "Open Folder" button per job after COMPLETED

### Single Mode:
```
Processing complete!
[📂 Open Final Folder]
```

### Batch Mode:
```
Job #1 - video_abc    ✅ COMPLETED  [📂 Open Folder]
Job #2 - video_xyz    ✅ COMPLETED  [📂 Open Folder]
Job #3 - video_123    ⏳ COMPOSING   75%
```

## Backend Changes

### New Endpoint:
```python
@app.route('/api/open-folder/<job_id>', methods=['POST'])
def open_folder(job_id):
    folder_path = os.path.join(TEMP_DIR, job_id, "final")
    os.startfile(folder_path)  # Windows
    return jsonify({'success': True})
```

### Generate Captions File:
```python
def generate_captions_file(job_id: str, clip_metadata: list, source_info: dict):
    """Generate captions.md in final folder."""
    final_dir = os.path.join(TEMP_DIR, job_id, "final")
    output_path = os.path.join(final_dir, "captions.md")

    # Build markdown content from clip_metadata
    # Write to file
```

## Implementation Files

| File | Changes |
|------|---------|
| `services/ai_clip_detector.py` | Extend the prompt to generate a title/caption/hashtags per clip |
| `main.py` | Add `/api/open-folder/<job_id>` endpoint, generate `captions.md` |
| `static/js/app.js` | Remove the review logic, add an "Open Folder" button per job |
| `static/css/style.css` | Remove the review styles, add button styles |
| `templates/index.html` | Remove the review section HTML |

## Implementation Order

1. Extend `ai_clip_detector.py` - add metadata generation to prompt
2. Add `generate_captions_file()` function in `main.py`
3. Add `/api/open-folder/<job_id>` endpoint
4. Update UI - remove review, add Open Folder button
5. Test end-to-end flow
