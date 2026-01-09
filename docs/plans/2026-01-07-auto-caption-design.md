# Auto Caption Design - CapCut Style

**Date:** 2026-01-07
**Status:** Approved

## Overview

Add automatic captions to reframed videos with CapCut-style word-by-word highlighting.

## Requirements

- Word-by-word highlight (active word in different color)
- 3-4 words displayed per group
- Bold white text with black outline
- Yellow highlight for active word
- Position: Center-bottom with safe area (15-20% from bottom)
- Configurable styles: "simple" or "capcut"

## Architecture

```
Whisper Transcript (word-level timestamps)
    ↓
CaptionGenerator Service
    ↓
Generate ASS Subtitle File (with styling & animation)
    ↓
FFmpeg burn subtitle during reframe
    ↓
Final video with caption
```

## Style Definitions

| Setting | Simple | CapCut |
|---------|--------|--------|
| Font | Arial | Montserrat Bold |
| Text color | White | White |
| Outline | 2px black | 4px black |
| Highlight | None | Yellow (#FFFF00) |
| Animation | None | Fade-in per group |
| Word tracking | No | Yes (active word highlight) |

## Configuration

```python
# config.py
CAPTION_ENABLED = True
CAPTION_STYLE = "capcut"  # Options: "simple", "capcut"
CAPTION_FONT_SIZE = 60    # Base size for 1080p
CAPTION_POSITION = "bottom"
CAPTION_WORDS_PER_GROUP = 4
CAPTION_HIGHLIGHT_COLOR = "&H0000FFFF"  # Yellow in ASS format (AABBGGRR)
```

## ASS Subtitle Format

### CapCut Style Example
```
[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Style: Default,Arial Black,60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,4,0,2,10,10,50,1
Style: Highlight,Arial Black,60,&H0000FFFF,&H0000FFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,4,0,2,10,10,50,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:02.50,Default,,0,0,0,,{\fad(150,0)}Ini adalah contoh
Dialogue: 1,0:00:01.50,0:00:02.50,Highlight,,0,0,0,,{\fad(150,0)}     contoh
```

### Word Grouping Algorithm
1. Get word-level timestamps from Whisper
2. Group words in chunks of 3-4
3. Calculate display timing: start of first word to end of last word + padding
4. For CapCut style: create overlay dialogue for each active word

## Files

| File | Action | Description |
|------|--------|-------------|
| `services/caption_generator.py` | NEW | Generate ASS subtitle files |
| `config/caption_styles.json` | NEW | Editable style definitions |
| `config.py` | MODIFY | Add caption settings |
| `services/reframer.py` | MODIFY | Add caption burn option |
| `main.py` | MODIFY | Integrate caption generation |

## FFmpeg Integration

### Scale-to-fit with Caption
```bash
ffmpeg -i input.mp4 \
  -filter_complex "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,
                   crop=1080:1920,boxblur=20:5[bg];
                   [0:v]scale=1080:1920:force_original_aspect_ratio=decrease[fg];
                   [bg][fg]overlay=(W-w)/2:(H-h)/2,
                   ass=captions.ass" \
  -c:a aac output.mp4
```

### Crop-based with Caption
```bash
ffmpeg -i input.mp4 \
  -vf "crop=608:1080:656:0,scale=1080:1920,ass=captions.ass" \
  -c:a copy output.mp4
```

## Integration Flow

1. After clip detection (Phase 2), extract word timestamps for each clip
2. Generate ASS file per clip using CaptionGenerator
3. Pass ASS file path to reframer
4. Reframer burns caption during FFmpeg processing

## Testing

- Update `test_reframe.py` to include caption generation
- Compare simple vs capcut style output
- Verify timing sync with audio
