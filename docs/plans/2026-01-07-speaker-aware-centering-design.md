# Speaker-Aware Centering Design

**Date:** 2026-01-07
**Status:** Approved
**Author:** Claude (AI-assisted design)

## Problem Statement

Current face detection calculates the average position of ALL faces in the video. For podcast/interview videos with 2 speakers (left & right), this results in centering to the MIDDLE of the frame where no one is located.

```
Current behavior (WRONG):
┌─────────────────────────────────────┐
│  👤           ❌            👤     │
│ Speaker1    CENTER      Speaker2   │
│  (kiri)    (kosong!)     (kanan)   │
└─────────────────────────────────────┘
```

## Solution: Follow Active Speaker

Center the crop on the speaker who is currently talking, with smooth transitions when speakers change.

```
Desired behavior:
┌─────────────────────────────────────┐
│  [👤]          │            👤     │  ← Speaker 1 talking: crop left
│ Speaker1       │         Speaker2   │
└─────────────────────────────────────┘

┌─────────────────────────────────────┐
│  👤            │          [👤]     │  ← Speaker 2 talking: crop right
│ Speaker1       │         Speaker2   │
└─────────────────────────────────────┘
```

## Design Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Transition style | Smooth pan (0.3s) | Natural, like professional cameraman |
| During silence | Stay on last speaker | Avoids unnecessary movement |
| Min speak duration | 1.5 seconds | Prevents ping-pong from interjections |
| Fallback | Center | When detection fails |

## Architecture

### Data Flow

```
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────┐
│  speaker_data   │────▶│  SpeakerFace     │────▶│  Dynamic Crop   │
│  (siapa bicara) │     │    Matcher       │     │   per-frame     │
└─────────────────┘     └──────────────────┘     └─────────────────┘
        +                        │
┌─────────────────┐              │
│ face_positions  │──────────────┘
│ (posisi wajah)  │
└─────────────────┘
```

### Components

#### 1. SpeakerFaceMatcher (NEW)

**Purpose:** Map Pyannote speaker labels to physical screen positions.

**Algorithm:**
1. Collect all face positions from YOLO
2. Cluster by X position (left vs right regions)
3. Correlate with speaking segments:
   - When "Speaker 1" talks, which face region is most active?
   - When "Speaker 2" talks, which face region is most active?
4. Build mapping: Speaker → Screen Region

**Output:**
```python
speaker_positions = {
    "Speaker 1": {"region": "left", "avg_x": 480},
    "Speaker 2": {"region": "right", "avg_x": 1440}
}
```

#### 2. DynamicCropper (MODIFY reframer.py)

**Purpose:** Generate per-frame crop positions following active speaker.

**Input:**
- Video source (1920x1080)
- Target format (9:16, 4:5, 1:1)
- Speaker timeline with positions

**Behavior:**
```
Timeline example (30 second clip):
─────────────────────────────────────────────────
0s        5s        10s       15s       20s    30s
├─────────┼─────────┼─────────┼─────────┼───────┤
│ Speaker1│ Speaker2│ Speaker1│  Silence │Spkr2 │
│  (left) │ (right) │  (left) │(stay s1) │(right)│

Crop X position:
     480 ──────╮     ╭── 480 ──────────╮
               ╰─ 1440               ╰── 1440
         (pan 0.3s)        (stay)    (pan)
```

**Parameters:**
- `MIN_SPEAK_DURATION = 1.5` seconds before switching
- `PAN_DURATION = 0.3` seconds for smooth transition
- `EASING = "ease-in-out"` for natural acceleration

## File Changes

### New Files
- `services/speaker_face_matcher.py` - Speaker to position mapping

### Modified Files
- `services/reframer.py` - Add dynamic cropping logic
- `config.py` - Add new settings
- `main.py` - Integrate into pipeline

### Config Additions
```python
# Speaker-Aware Centering
SPEAKER_AWARE_CENTERING = True
MIN_SPEAK_DURATION = 1.5      # seconds before switch
PAN_DURATION = 0.3            # seconds for transition
FALLBACK_TO_CENTER = True     # if detection fails
```

## Edge Cases

| Case | Handling |
|------|----------|
| Only 1 speaker detected | Center on that speaker |
| Face detection fails | Fallback to video center |
| No speaker data | Use original average-based centering |
| Speaker changes rapidly | Respect MIN_SPEAK_DURATION threshold |
| New speaker mid-video | Assign to unused region |

## Testing Plan

1. Test with 2-speaker podcast video
2. Verify smooth pan transitions
3. Check MIN_SPEAK_DURATION prevents ping-pong
4. Verify fallback behavior when data missing
5. Compare output quality: before vs after

## Future Enhancements (Phase B)

- AI-powered clip selection for viral-worthy content
- Configurable speaker priority (host vs guest)
- Multi-speaker support (3+ speakers)
