# Reliable Speaker-to-Position Mapping for Video Cropping

**Date**: 2026-01-22
**Status**: Draft
**Author**: AI Assistant

## Problem Statement

Cropping to 9:16 often shows the wrong person — someone who is not speaking — especially on wide shots. This causes inconsistent results and repeated manual fixing.

### Contoh Kasus
- A clip with 2 people (podcast/interview format)
- Seconds 35-60: the speaker on the LEFT is talking
- Crop result: shows the person on the RIGHT
- Root cause: `face_x` detection is unreliable on wide shots

## Current Approach & Issues

### Current Flow

```
┌─────────────────┐     ┌─────────────────────┐     ┌─────────────────┐
│  Face Detection │ ──► │  Voting from ALL    │ ──► │  Speaker→Position│
│  per scene      │     │  scenes with        │     │  Mapping        │
│                 │     │  both faces         │     │                 │
└─────────────────┘     └─────────────────────┘     └─────────────────┘
         │                        │                         │
         ▼                        ▼                         ▼
    face_x flip-flops        Voting noisy              Mapping can
                             (face_x unreliable)       be inverted
```

### Issues

| # | Issue | Impact |
|---|-------|--------|
| 1 | `face_x` on wide shots is inconsistent | YOLO sometimes picks the left face, sometimes the right, as the "main" face |
| 2 | Voting across all scenes | Noisy scenes influence the mapping too |
| 3 | Diarization gaps at scene starts | Falls back to Priority 2 (face_based), which is also unreliable |
| 4 | The speaker position is an x-coordinate | It must match the scene's left/right cluster, which can mismatch |

### Code Location

```
services/speaker_face_matcher.py
├── _build_speaker_position_map()      # Line 797-884 - Voting logic
├── _get_dominant_speaker_for_scene()  # Line 888-920 - Speaker detection
└── generate_scene_based_crop_timeline() # Line 677-795 - Main logic
```

## Proposed Solution

### Core Concept

**Establish the speaker-to-side mapping ONLY from close-up scenes**, where confidence is high because exactly one face is visible.

```
┌─────────────────────────────────────────────────────────────────────┐
│                         INITIALIZATION PHASE                         │
├─────────────────────────────────────────────────────────────────────┤
│                                                                       │
│  Close-up scenes only:                                               │
│  ┌─────────────────┐                                                 │
│  │ left_face_x=400 │ + Speaker 1 talking → Speaker 1 = LEFT          │
│  │ right_face_x=None│                                                │
│  └─────────────────┘                                                 │
│                                                                       │
│  ┌─────────────────┐                                                 │
│  │ left_face_x=None│ + Speaker 2 talking → Speaker 2 = RIGHT         │
│  │ right_face_x=1500│                                                │
│  └─────────────────┘                                                 │
│                                                                       │
├─────────────────────────────────────────────────────────────────────┤
│                         RUNTIME PHASE                                 │
├─────────────────────────────────────────────────────────────────────┤
│                                                                       │
│  Wide shot + Speaker 1 talking:                                      │
│    → Lookup: Speaker 1 = LEFT                                        │
│    → Use: left_face_x from current scene                             │
│                                                                       │
│  Wide shot + Speaker 2 talking:                                      │
│    → Lookup: Speaker 2 = RIGHT                                       │
│    → Use: right_face_x from current scene                            │
│                                                                       │
└─────────────────────────────────────────────────────────────────────┘
```

### Key Differences

| Aspect | Current | Proposed |
|--------|---------|----------|
| Mapping source | ALL scenes with both faces | ONLY close-up scenes (1 face) |
| Mapping confidence | Low (face_x noisy) | High (close-up = pasti 1 orang) |
| Mapping output | `{Speaker: x_position}` | `{Speaker: "LEFT"/"RIGHT"}` |
| Wide shot handling | Vote + match cluster | Direct lookup → left/right_face_x |

## Detailed Design

### 1. Close-up Detection

```python
def is_closeup_scene(scene: Dict) -> Tuple[bool, Optional[str]]:
    """
    Determine if scene is a close-up and which side.

    Returns:
        (is_closeup, side) where side is "LEFT", "RIGHT", or None
    """
    has_left = scene.get("left_face_x") is not None
    has_right = scene.get("right_face_x") is not None

    if has_left and not has_right:
        return True, "LEFT"
    elif has_right and not has_left:
        return True, "RIGHT"
    else:
        return False, None
```

### 2. Speaker-to-Side Mapping

```python
def build_speaker_side_mapping(
    scenes: List[Dict],
    speaker_segments: List[Dict],
    clip_start_time: float
) -> Dict[str, str]:
    """
    Build speaker to side mapping from close-up scenes only.

    Returns:
        {"Speaker 1": "LEFT", "Speaker 2": "RIGHT"}
    """
    # Track duration per speaker per side
    speaker_left_duration: Dict[str, float] = {}
    speaker_right_duration: Dict[str, float] = {}

    for scene in scenes:
        is_closeup, side = is_closeup_scene(scene)

        if not is_closeup:
            continue  # Skip wide shots

        # Find dominant speaker during this scene
        scene_start = clip_start_time + scene["start_time"]
        scene_end = clip_start_time + scene["end_time"]
        dominant_speaker = get_dominant_speaker_for_scene(
            scene_start, scene_end, speaker_segments
        )

        if not dominant_speaker:
            continue

        # Accumulate duration
        duration = scene["end_time"] - scene["start_time"]

        if side == "LEFT":
            speaker_left_duration[dominant_speaker] = \
                speaker_left_duration.get(dominant_speaker, 0) + duration
        else:
            speaker_right_duration[dominant_speaker] = \
                speaker_right_duration.get(dominant_speaker, 0) + duration

    # Determine final mapping based on dominant side
    mapping = {}
    all_speakers = set(speaker_left_duration.keys()) | set(speaker_right_duration.keys())

    for speaker in all_speakers:
        left_dur = speaker_left_duration.get(speaker, 0)
        right_dur = speaker_right_duration.get(speaker, 0)

        if left_dur > right_dur:
            mapping[speaker] = "LEFT"
        elif right_dur > left_dur:
            mapping[speaker] = "RIGHT"
        # If equal, skip (will use fallback)

    return mapping
```

### 3. Crop Target Selection

```python
def get_crop_target_x(
    scene: Dict,
    active_speaker: Optional[str],
    speaker_side_mapping: Dict[str, str]
) -> float:
    """
    Get the X position to center crop on.

    Priority:
    1. Speaker mapping (if available)
    2. face_x fallback
    """
    # Priority 1: Use speaker mapping
    if active_speaker and active_speaker in speaker_side_mapping:
        side = speaker_side_mapping[active_speaker]

        if side == "LEFT" and scene.get("left_face_x") is not None:
            return scene["left_face_x"]
        elif side == "RIGHT" and scene.get("right_face_x") is not None:
            return scene["right_face_x"]

    # Priority 2: Fallback to face_x
    return scene.get("face_x", scene.get("left_face_x") or scene.get("right_face_x"))
```

### 4. Updated Timeline Generation

```python
def generate_scene_based_crop_timeline(
    scenes: List[Dict],
    video_width: int,
    speaker_segments: List[Dict],
    clip_start_time: float
) -> List[Dict]:
    """
    Generate crop timeline using reliable speaker-side mapping.
    """
    # Step 1: Build mapping from close-up scenes only
    speaker_side_mapping = build_speaker_side_mapping(
        scenes, speaker_segments, clip_start_time
    )
    logger.info(f"Speaker-side mapping: {speaker_side_mapping}")

    keyframes = []

    for scene in scenes:
        # Step 2: Find dominant speaker for this scene
        scene_start = clip_start_time + scene["start_time"]
        scene_end = clip_start_time + scene["end_time"]
        active_speaker = get_dominant_speaker_for_scene(
            scene_start, scene_end, speaker_segments
        )

        # Step 3: Get crop target
        target_x = get_crop_target_x(scene, active_speaker, speaker_side_mapping)

        # Step 4: Create keyframe
        keyframes.append({
            "time": scene["start_time"],
            "x": float(target_x),
            "speaker": f"{active_speaker}_{speaker_side_mapping.get(active_speaker, 'fallback')}"
        })

    # Add final keyframe
    if scenes:
        keyframes.append({
            "time": scenes[-1]["end_time"],
            "x": keyframes[-1]["x"],
            "speaker": keyframes[-1]["speaker"]
        })

    return keyframes
```

## Edge Cases

### 1. No Close-up Scenes

**Scenario**: the video contains only wide shots, no close-ups.

**Handling**:
```python
if not speaker_side_mapping:
    logger.warning("No close-up scenes found, falling back to face_x")
    # Use face_x directly for all scenes
```

### 2. Only One Speaker Detected

**Scenario**: diarization detects only one speaker (monologue or an error).

**Handling**:
```python
if len(speaker_side_mapping) < 2:
    # Single-speaker mode - just follow face_x
    return generate_single_speaker_timeline(scenes)
```

### 3. Close-up Scene but Nobody Is Talking

**Scenario**: a close-up scene while diarization reports silence.

**Handling**:
```python
dominant_speaker = get_dominant_speaker_for_scene(...)
if not dominant_speaker:
    continue  # Skip this scene for the mapping
```

### 4. A Speaker Appears on Both Sides

**Scenario**: speaker 1 appears in BOTH left and right close-ups (they may have moved, or it is a detection error).

**Handling**:
```python
# Use duration-weighted voting
left_dur = speaker_left_duration.get(speaker, 0)
right_dur = speaker_right_duration.get(speaker, 0)

if left_dur > right_dur:
    mapping[speaker] = "LEFT"
elif right_dur > left_dur:
    mapping[speaker] = "RIGHT"
else:
    # Equal - leave them out of the mapping (use the fallback)
    pass
```

### 5. Wide Shot but left_face_x or right_face_x Is None

**Scenario**: a wide shot where one of the faces was not detected.

**Handling**:
```python
if side == "LEFT" and scene.get("left_face_x") is not None:
    return scene["left_face_x"]
elif side == "RIGHT" and scene.get("right_face_x") is not None:
    return scene["right_face_x"]
else:
    # Fallback to face_x
    return scene.get("face_x")
```

## Implementation Plan

### Phase 1: Refactor Mapping Logic
1. Add `is_closeup_scene()` helper function
2. Rewrite `_build_speaker_position_map()` → `build_speaker_side_mapping()`
3. Change output format from `{Speaker: x_pos}` to `{Speaker: "LEFT"/"RIGHT"}`

### Phase 2: Update Crop Target Logic
1. Simplify `get_crop_target_x()`
2. Remove cluster matching logic
3. Direct lookup: side → left_face_x or right_face_x

### Phase 3: Update Timeline Generation
1. Update `generate_scene_based_crop_timeline()`
2. Use new mapping function
3. Update logging for debugging

### Phase 4: Testing
1. Test with clip_02 from job f5facf24 (a known failure case)
2. Test with clip_02 from job b59c7b04 (a previous failure case)
3. Test with a video containing only wide shots
4. Test with a single-speaker video

## Testing Checklist

- [ ] Close-up LEFT + Speaker 1 talking → Speaker 1 = LEFT
- [ ] Close-up RIGHT + Speaker 2 talking → Speaker 2 = RIGHT
- [ ] Wide shot + Speaker 1 talking → crop to left_face_x
- [ ] Wide shot + Speaker 2 talking → crop to right_face_x
- [ ] No close-up scenes → fallback to face_x
- [ ] Single speaker video → follow face_x
- [ ] Speaker conflict (appears both sides) → use duration voting

## Rollback Plan

If the new approach causes new problems:
1. Revert ke commit sebelum perubahan
2. Set the `USE_NEW_SPEAKER_MAPPING = False` flag in config
3. Fall back to the old logic

## Success Metrics

1. **Consistency**: the same scene crops to the same target when reprocessed
2. **Accuracy**: the speaking face is visible in ≥95% of frames
3. **No regression**: close-up scenes keep working as before
