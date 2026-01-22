# Adaptive Face Size Threshold Design

## Problem

Wide shot scenes (2 speakers) have smaller faces (~90px width) that get filtered out by the fixed `MIN_FACE_WIDTH = 100` threshold. This causes:
- `faces=0.0` detection in wide shots
- Fallback to video center (960px) instead of speaker position
- Wrong crop area showing blank space between speakers

**Evidence from clip_01_raw.mp4 (15-22s):**
```
t=16s: 2 faces detected
    (497, w=88x137)  ← filtered out (88 < 100)
    (1359, w=93x119) ← filtered out (93 < 100)
Result: faces=0.0, fallback to center
```

## Solution: Adaptive Threshold

Use different minimum face sizes based on detected scene type:

| Scene Type | MIN_FACE_WIDTH | Rationale |
|------------|----------------|-----------|
| Wide shot (2+ faces) | 80px | Faces are smaller when zoomed out |
| Close-up (1 face) | 100px | Filter logos/thumbnails/PiP |

## Algorithm

```
Two-pass detection per scene:

PASS 1 (Discovery):
  - Detect all faces with LOW threshold (80px)
  - Count faces that pass low threshold
  - Determine scene type: wide (≥2) or close-up (1)

PASS 2 (Filtering):
  - If wide shot → keep all faces ≥ 80px
  - If close-up → re-filter, keep only faces ≥ 100px
```

## Implementation

### File: `services/face_detector.py`

#### 1. Add new constants (line ~17-20)

```python
# Existing
MIN_FACE_WIDTH = 100
MIN_FACE_HEIGHT = 100

# New - for wide shots
MIN_FACE_WIDTH_WIDE = 80
MIN_FACE_HEIGHT_WIDE = 80
```

#### 2. Modify `detect_faces_per_scene()` method

**Current logic (single threshold):**
```python
for i in range(num_faces):
    box = boxes.xyxy[i].cpu().numpy()
    w = box[2] - box[0]
    h = box[3] - box[1]
    if w >= self.MIN_FACE_WIDTH and h >= self.MIN_FACE_HEIGHT:
        valid_faces.append(...)
```

**New logic (adaptive threshold):**
```python
# PASS 1: Count faces with LOW threshold
faces_low_threshold = []
for i in range(num_faces):
    box = boxes.xyxy[i].cpu().numpy()
    w = box[2] - box[0]
    h = box[3] - box[1]
    if w >= self.MIN_FACE_WIDTH_WIDE and h >= self.MIN_FACE_HEIGHT_WIDE:
        center_x = (box[0] + box[2]) / 2
        conf = boxes.conf[i].cpu().numpy()
        faces_low_threshold.append((i, box, center_x, conf, w, h))

# PASS 2: Determine threshold based on face count
is_wide_shot_frame = len(faces_low_threshold) >= 2

if is_wide_shot_frame:
    # Wide shot: use all faces from low threshold
    valid_faces = faces_low_threshold
else:
    # Close-up: re-filter with HIGH threshold
    valid_faces = [
        f for f in faces_low_threshold
        if f[4] >= self.MIN_FACE_WIDTH and f[5] >= self.MIN_FACE_HEIGHT
    ]
```

#### 3. Also update `detect_positions()` method

Same adaptive logic for the main face detection method used in static reframing.

## Testing

### Test Case 1: clip_01_raw.mp4 (15-22s)
- **Before:** faces=0.0, face_x=960 (center)
- **After:** faces=2.0, left_face_x=~500, right_face_x=~1358

### Test Case 2: Close-up with logo
- Verify logos/thumbnails (< 100px) still filtered in close-up scenes

### Verification Command
```bash
python -c "
from services.face_detector import FaceDetector
fd = FaceDetector()
scenes = fd.detect_scene_cuts('clip_01_raw.mp4')
enhanced = fd.detect_faces_per_scene('clip_01_raw.mp4', scenes)
for s in enhanced:
    if 12 <= s['start_time'] <= 25:
        print(f\"Scene {s['scene_num']}: faces={s['avg_face_count']}, L={s.get('left_face_x')}, R={s.get('right_face_x')}\")
"
```

**Expected output:**
```
Scene 2: faces=2.0, L=~500, R=~1358
```

## Risks & Mitigations

| Risk | Mitigation |
|------|------------|
| More false positives in wide shots | 80px still filters most logos (typically 50-70px) |
| Edge case: 2 logos detected as "wide shot" | Logos rarely have 2 instances at left/right positions |

## Rollback

If issues arise, revert to fixed threshold by setting:
```python
MIN_FACE_WIDTH_WIDE = MIN_FACE_WIDTH  # Back to 100
```
