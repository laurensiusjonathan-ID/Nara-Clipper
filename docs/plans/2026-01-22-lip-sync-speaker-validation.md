# Lip Sync Speaker Validation Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add lip sync validation to close-up scenes to accurately determine which speaker is on which side, eliminating false mappings from reaction shots.

**Architecture:** Create a `LipSyncValidator` service that correlates audio energy with mouth region motion. During mapping phase, only close-up scenes with high lip sync scores (>0.4) will contribute to speaker-side mapping. This validated mapping is then used for cropping all scenes including wide shots.

**Tech Stack:** OpenCV (frame differencing), librosa (audio RMS), numpy (correlation), existing YOLO face detection for mouth region extraction.

---

## Problem Summary

Current close-up-based speaker mapping fails when:
1. **Reaction shots** show the listener (right side) while speaker (left side) talks
2. Duration-weighted voting causes the longer reaction shot to dominate
3. Result: Speaker 1 mapped to RIGHT when they're actually on LEFT

**Solution:** Validate each close-up with lip sync before adding to mapping votes.

```
Close-up LEFT + Speaker 1 + lip_sync=0.85  → CONFIRMED: Speaker 1 = LEFT ✓
Close-up RIGHT + Speaker 1 + lip_sync=0.12 → REJECTED: reaction shot ✗
```

---

## Task 1: Create LipSyncValidator Service

**Files:**
- Create: `services/lip_sync_validator.py`

**Step 1: Create the service file with core structure**

```python
"""
Lip Sync Validation Service
Validates if a visible face is actually speaking by correlating
audio energy with mouth region motion.
"""

import cv2
import numpy as np
from typing import Dict, List, Tuple, Optional
from utils import logger


class LipSyncValidator:
    """
    Validates speaker identity by correlating audio energy with lip motion.

    For each close-up scene, computes:
    1. Audio energy (RMS) per frame window
    2. Mouth region motion (frame differencing)
    3. Correlation between the two signals

    High correlation (>0.4) = face is speaking
    Low correlation (<0.4) = reaction shot (face is listening)
    """

    # Mouth region is bottom 40% of face bounding box
    MOUTH_REGION_TOP_RATIO = 0.6

    # Minimum correlation to confirm speaker
    MIN_SYNC_THRESHOLD = 0.4

    # Frame window for analysis (20ms matches typical audio frame)
    FRAME_WINDOW_MS = 20

    def __init__(self, sample_rate: int = 16000):
        """
        Initialize lip sync validator.

        Args:
            sample_rate: Audio sample rate in Hz
        """
        self.sample_rate = sample_rate
        logger.info("LipSyncValidator initialized")

    def validate_speaker_sync(
        self,
        video_path: str,
        audio_data: np.ndarray,
        face_bbox: Tuple[int, int, int, int],
        start_time: float,
        end_time: float,
        video_fps: float = 30.0
    ) -> float:
        """
        Validate if the face in bbox is speaking during the time window.

        Args:
            video_path: Path to video file
            audio_data: Audio waveform as numpy array (mono, 16kHz)
            face_bbox: Face bounding box (x, y, width, height)
            start_time: Start time in seconds
            end_time: End time in seconds
            video_fps: Video frame rate

        Returns:
            Sync score 0.0-1.0 (higher = more likely speaking)
        """
        if end_time - start_time < 0.5:
            logger.debug("Segment too short for lip sync validation")
            return 0.5  # Neutral score for very short segments

        # Extract audio energy series
        audio_energy = self._compute_audio_energy(
            audio_data, start_time, end_time
        )

        if len(audio_energy) < 5:
            logger.debug("Not enough audio frames for analysis")
            return 0.5

        # Extract lip motion series
        lip_motion = self._compute_lip_motion(
            video_path, face_bbox, start_time, end_time, video_fps
        )

        if len(lip_motion) < 5:
            logger.debug("Not enough video frames for analysis")
            return 0.5

        # Align lengths
        min_len = min(len(audio_energy), len(lip_motion))
        audio_energy = audio_energy[:min_len]
        lip_motion = lip_motion[:min_len]

        # Normalize both signals to 0-1
        audio_norm = self._normalize(audio_energy)
        motion_norm = self._normalize(lip_motion)

        # Compute correlation
        if np.std(audio_norm) < 0.01 or np.std(motion_norm) < 0.01:
            # One signal is nearly constant - can't compute correlation
            logger.debug("Signal variance too low for correlation")
            return 0.3  # Low confidence

        correlation = np.corrcoef(audio_norm, motion_norm)[0, 1]

        # Clamp to 0-1 range
        sync_score = max(0.0, min(1.0, correlation))

        logger.debug(f"Lip sync score: {sync_score:.2f} "
                    f"(audio frames: {len(audio_energy)}, motion frames: {len(lip_motion)})")

        return float(sync_score)

    def _compute_audio_energy(
        self,
        audio_data: np.ndarray,
        start_time: float,
        end_time: float
    ) -> np.ndarray:
        """
        Compute RMS energy per frame window.

        Args:
            audio_data: Full audio waveform
            start_time: Start time in seconds
            end_time: End time in seconds

        Returns:
            Array of RMS energy values per frame
        """
        start_sample = int(start_time * self.sample_rate)
        end_sample = int(end_time * self.sample_rate)

        # Clamp to valid range
        start_sample = max(0, start_sample)
        end_sample = min(len(audio_data), end_sample)

        audio_segment = audio_data[start_sample:end_sample]

        # Frame length for 20ms window
        frame_length = int(self.sample_rate * self.FRAME_WINDOW_MS / 1000)

        energies = []
        for i in range(0, len(audio_segment) - frame_length, frame_length):
            frame = audio_segment[i:i + frame_length]
            rms = np.sqrt(np.mean(frame ** 2))
            energies.append(rms)

        return np.array(energies)

    def _compute_lip_motion(
        self,
        video_path: str,
        face_bbox: Tuple[int, int, int, int],
        start_time: float,
        end_time: float,
        video_fps: float
    ) -> np.ndarray:
        """
        Compute mouth region motion using frame differencing.

        Args:
            video_path: Path to video file
            face_bbox: Face bounding box (x, y, width, height)
            start_time: Start time in seconds
            end_time: End time in seconds
            video_fps: Video frame rate

        Returns:
            Array of motion intensity values per frame
        """
        cap = cv2.VideoCapture(video_path)

        start_frame = int(start_time * video_fps)
        end_frame = int(end_time * video_fps)

        cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)

        x, y, w, h = face_bbox

        # Mouth region is bottom 40% of face
        mouth_y = y + int(h * self.MOUTH_REGION_TOP_RATIO)
        mouth_h = h - int(h * self.MOUTH_REGION_TOP_RATIO)

        prev_gray = None
        motions = []

        for frame_idx in range(start_frame, end_frame):
            ret, frame = cap.read()
            if not ret:
                break

            # Clamp coordinates to frame bounds
            frame_h, frame_w = frame.shape[:2]
            x1 = max(0, x)
            y1 = max(0, mouth_y)
            x2 = min(frame_w, x + w)
            y2 = min(frame_h, y + h)

            if x2 <= x1 or y2 <= y1:
                motions.append(0.0)
                continue

            mouth_region = frame[y1:y2, x1:x2]

            if mouth_region.size == 0:
                motions.append(0.0)
                continue

            gray = cv2.cvtColor(mouth_region, cv2.COLOR_BGR2GRAY)

            if prev_gray is None:
                prev_gray = gray
                motions.append(0.0)
                continue

            # Resize if dimensions changed
            if gray.shape != prev_gray.shape:
                prev_gray = cv2.resize(prev_gray, (gray.shape[1], gray.shape[0]))

            # Frame difference
            diff = cv2.absdiff(gray, prev_gray)
            motion = float(np.mean(diff))
            motions.append(motion)

            prev_gray = gray

        cap.release()
        return np.array(motions)

    def _normalize(self, signal: np.ndarray) -> np.ndarray:
        """Normalize signal to 0-1 range."""
        if len(signal) == 0:
            return signal

        min_val = np.min(signal)
        max_val = np.max(signal)

        if max_val - min_val < 1e-6:
            return np.zeros_like(signal)

        return (signal - min_val) / (max_val - min_val)

    def is_speaking(self, sync_score: float) -> bool:
        """
        Determine if sync score indicates active speaking.

        Args:
            sync_score: Lip sync correlation score 0-1

        Returns:
            True if score indicates the face is speaking
        """
        return sync_score >= self.MIN_SYNC_THRESHOLD
```

**Step 2: Commit**

```bash
git add services/lip_sync_validator.py
git commit -m "feat: add LipSyncValidator service for speaker validation"
```

---

## Task 2: Add Audio Loading Utility

**Files:**
- Modify: `services/lip_sync_validator.py`

**Step 1: Add audio loading method to LipSyncValidator**

Add this method to the `LipSyncValidator` class:

```python
    def load_audio_from_video(self, video_path: str) -> np.ndarray:
        """
        Extract audio from video file as numpy array.

        Args:
            video_path: Path to video file

        Returns:
            Audio waveform as mono numpy array at self.sample_rate
        """
        try:
            import librosa

            audio, _ = librosa.load(video_path, sr=self.sample_rate, mono=True)
            logger.info(f"Loaded audio from video: {len(audio)} samples "
                       f"({len(audio)/self.sample_rate:.1f}s)")
            return audio

        except ImportError:
            logger.error("librosa not installed. Run: pip install librosa")
            raise
        except Exception as e:
            logger.error(f"Failed to load audio from {video_path}: {e}")
            raise
```

**Step 2: Commit**

```bash
git add services/lip_sync_validator.py
git commit -m "feat: add audio loading utility to LipSyncValidator"
```

---

## Task 3: Integrate Lip Sync into Speaker-Side Mapping

**Files:**
- Modify: `services/speaker_face_matcher.py:885-951` (the `_build_speaker_side_mapping` method)

**Step 1: Add import and instance variable**

At top of file, add import:

```python
from services.lip_sync_validator import LipSyncValidator
```

In `SpeakerFaceMatcher.__init__`, add:

```python
        self.lip_sync_validator = LipSyncValidator()
        self._cached_audio = None
        self._cached_video_path = None
```

**Step 2: Create helper method for getting face bbox from scene**

Add this method to `SpeakerFaceMatcher` class:

```python
    def _get_face_bbox_for_scene(
        self,
        video_path: str,
        scene: Dict,
        side: str
    ) -> Optional[Tuple[int, int, int, int]]:
        """
        Get face bounding box for a close-up scene.

        Args:
            video_path: Path to video file
            scene: Scene dictionary with face data
            side: "LEFT" or "RIGHT"

        Returns:
            (x, y, width, height) or None if not available
        """
        # Get the face X position for this side
        if side == "LEFT":
            face_x = scene.get("left_face_x")
        else:
            face_x = scene.get("right_face_x")

        if face_x is None:
            return None

        # Estimate bbox from face_x (typical podcast face size)
        # Face width ~300px, height ~400px for 1080p close-up
        estimated_width = 300
        estimated_height = 400

        x = int(face_x - estimated_width / 2)
        y = 200  # Typical face Y position in 1080p

        return (x, y, estimated_width, estimated_height)
```

**Step 3: Update `_build_speaker_side_mapping` to use lip sync validation**

Replace the `_build_speaker_side_mapping` method:

```python
    def _build_speaker_side_mapping(
        self,
        scenes: List[Dict],
        speaker_segments: List[Dict],
        clip_start_time: float,
        video_path: str = None
    ) -> Dict[str, str]:
        """
        Build speaker to side mapping from close-up scenes ONLY,
        validated by lip sync correlation.

        Close-up scenes have only 1 face visible (high confidence).
        Lip sync validation filters out reaction shots where the
        visible face is not the one speaking.

        Args:
            scenes: Scene list with face data
            speaker_segments: Pyannote diarization segments
            clip_start_time: Clip start time in original video
            video_path: Path to video for lip sync analysis

        Returns:
            {"Speaker 1": "LEFT", "Speaker 2": "RIGHT"}
        """
        if not scenes or not speaker_segments:
            return {}

        # Track duration per speaker per side (only from validated close-ups)
        speaker_left_duration: Dict[str, float] = {}
        speaker_right_duration: Dict[str, float] = {}

        # Load audio once for lip sync validation
        audio_data = None
        if video_path:
            try:
                audio_data = self.lip_sync_validator.load_audio_from_video(video_path)
            except Exception as e:
                logger.warning(f"Could not load audio for lip sync: {e}")

        for scene in scenes:
            is_closeup, side = is_closeup_scene(scene)

            if not is_closeup:
                continue  # Skip wide shots

            # Find dominant speaker during this scene
            scene_start = clip_start_time + scene["start_time"]
            scene_end = clip_start_time + scene["end_time"]
            dominant_speaker = self._get_dominant_speaker_for_scene(
                scene_start, scene_end, speaker_segments
            )

            if not dominant_speaker:
                continue

            # === LIP SYNC VALIDATION ===
            if audio_data is not None and video_path:
                face_bbox = self._get_face_bbox_for_scene(video_path, scene, side)

                if face_bbox:
                    # Get video FPS
                    import cv2
                    cap = cv2.VideoCapture(video_path)
                    video_fps = cap.get(cv2.CAP_PROP_FPS)
                    cap.release()

                    sync_score = self.lip_sync_validator.validate_speaker_sync(
                        video_path=video_path,
                        audio_data=audio_data,
                        face_bbox=face_bbox,
                        start_time=scene_start,
                        end_time=scene_end,
                        video_fps=video_fps
                    )

                    if not self.lip_sync_validator.is_speaking(sync_score):
                        logger.info(f"Scene {scene.get('scene_num', '?')}: "
                                   f"REJECTED (lip_sync={sync_score:.2f}, side={side})")
                        continue  # Skip this scene - it's a reaction shot

                    logger.info(f"Scene {scene.get('scene_num', '?')}: "
                               f"VALIDATED (lip_sync={sync_score:.2f}, side={side})")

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
                logger.info(f"Speaker '{speaker}' -> LEFT (dur: L={left_dur:.1f}s, R={right_dur:.1f}s)")
            elif right_dur > left_dur:
                mapping[speaker] = "RIGHT"
                logger.info(f"Speaker '{speaker}' -> RIGHT (dur: L={left_dur:.1f}s, R={right_dur:.1f}s)")
            else:
                logger.warning(f"Speaker '{speaker}' has equal duration L={left_dur:.1f}s R={right_dur:.1f}s, skipping")

        return mapping
```

**Step 4: Commit**

```bash
git add services/speaker_face_matcher.py
git commit -m "feat: integrate lip sync validation into speaker mapping"
```

---

## Task 4: Update Caller to Pass video_path

**Files:**
- Modify: `services/speaker_face_matcher.py:721-727`

**Step 1: Update generate_scene_based_crop_timeline signature and call**

Find and update the method to accept and pass video_path:

```python
    def generate_scene_based_crop_timeline(
        self,
        scenes: List[Dict],
        video_width: int = 1920,
        speaker_segments: List[Dict] = None,
        clip_start_time: float = 0.0,
        video_path: str = None  # NEW PARAMETER
    ) -> List[Dict]:
```

Then update the call to `_build_speaker_side_mapping`:

```python
        # Step 1: Build speaker-side mapping from CLOSE-UP scenes only
        speaker_side_mapping = {}
        if speaker_segments:
            speaker_side_mapping = self._build_speaker_side_mapping(
                scenes, speaker_segments, clip_start_time, video_path
            )
```

**Step 2: Commit**

```bash
git add services/speaker_face_matcher.py
git commit -m "feat: pass video_path through for lip sync validation"
```

---

## Task 5: Update Callers in Pipeline

**Files:**
- Grep for: `generate_scene_based_crop_timeline`

**Step 1: Find all callers**

Run grep to identify files that call this method:

```bash
grep -r "generate_scene_based_crop_timeline" services/
```

**Step 2: Update each caller to pass video_path**

For each file found, add the `video_path` parameter. Example pattern:

```python
# Before
crop_timeline = matcher.generate_scene_based_crop_timeline(
    scenes=scenes,
    video_width=video_width,
    speaker_segments=speaker_segments,
    clip_start_time=clip_start
)

# After
crop_timeline = matcher.generate_scene_based_crop_timeline(
    scenes=scenes,
    video_width=video_width,
    speaker_segments=speaker_segments,
    clip_start_time=clip_start,
    video_path=video_path  # ADD THIS
)
```

**Step 3: Commit**

```bash
git add services/*.py
git commit -m "feat: update pipeline to pass video_path for lip sync"
```

---

## Task 6: Add Precise Face BBox Detection

**Files:**
- Modify: `services/face_detector.py`
- Modify: `services/lip_sync_validator.py`

**Step 1: Add method to FaceDetector for getting bbox at specific time**

Add to `FaceDetector` class:

```python
    def get_face_bbox_at_time(
        self,
        video_path: str,
        timestamp: float,
        expected_side: str = None
    ) -> Optional[Tuple[int, int, int, int]]:
        """
        Get precise face bounding box at a specific timestamp.

        Args:
            video_path: Path to video file
            timestamp: Time in seconds
            expected_side: "LEFT" or "RIGHT" to filter by position

        Returns:
            (x, y, width, height) or None
        """
        self._load_model()

        cap = cv2.VideoCapture(video_path)
        fps = cap.get(cv2.CAP_PROP_FPS)
        video_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))

        target_frame = int(timestamp * fps)
        cap.set(cv2.CAP_PROP_POS_FRAMES, target_frame)

        ret, frame = cap.read()
        cap.release()

        if not ret:
            return None

        results = self.model(frame, verbose=False)

        if not results or len(results) == 0 or results[0].boxes is None:
            return None

        boxes = results[0].boxes
        center_threshold = video_width / 2

        best_box = None
        best_conf = 0

        for i in range(len(boxes)):
            box = boxes.xyxy[i].cpu().numpy()
            conf = float(boxes.conf[i].cpu().numpy())

            x1, y1, x2, y2 = box
            center_x = (x1 + x2) / 2
            width = x2 - x1
            height = y2 - y1

            # Filter by minimum size
            if width < self.MIN_FACE_WIDTH_WIDE or height < self.MIN_FACE_HEIGHT_WIDE:
                continue

            # Filter by side if specified
            if expected_side == "LEFT" and center_x > center_threshold:
                continue
            if expected_side == "RIGHT" and center_x < center_threshold:
                continue

            if conf > best_conf:
                best_conf = conf
                best_box = (int(x1), int(y1), int(width), int(height))

        return best_box
```

**Step 2: Update LipSyncValidator to use FaceDetector**

Update `_get_face_bbox_for_scene` in speaker_face_matcher.py:

```python
    def _get_face_bbox_for_scene(
        self,
        video_path: str,
        scene: Dict,
        side: str
    ) -> Optional[Tuple[int, int, int, int]]:
        """
        Get face bounding box for a close-up scene using YOLO detection.
        """
        from services.face_detector import FaceDetector

        # Sample from middle of scene for most stable detection
        mid_time = (scene["start_time"] + scene["end_time"]) / 2

        detector = FaceDetector()
        return detector.get_face_bbox_at_time(video_path, mid_time, side)
```

**Step 3: Commit**

```bash
git add services/face_detector.py services/speaker_face_matcher.py
git commit -m "feat: add precise face bbox detection for lip sync"
```

---

## Task 7: Manual Testing

**Files:**
- Test with: `temp/9775c509-cec2-450e-b6d3-2355dde57dc3/`

**Step 1: Create test script**

Create `test_lip_sync.py` in project root:

```python
"""Test lip sync validation on known failure case."""

import sys
sys.path.insert(0, '.')

from services.lip_sync_validator import LipSyncValidator
from services.face_detector import FaceDetector
import json

# Test data
VIDEO_PATH = "temp/9775c509-cec2-450e-b6d3-2355dde57dc3/clips/clip_02_raw.mp4"
SCENES_PATH = "temp/9775c509-cec2-450e-b6d3-2355dde57dc3/clips/clip_02_scenes.json"

def main():
    # Load scenes
    with open(SCENES_PATH) as f:
        scenes = json.load(f)

    validator = LipSyncValidator()
    detector = FaceDetector()

    # Load audio
    audio = validator.load_audio_from_video(VIDEO_PATH)

    print("Testing lip sync validation on clip_02 scenes:\n")

    import cv2
    cap = cv2.VideoCapture(VIDEO_PATH)
    fps = cap.get(cv2.CAP_PROP_FPS)
    cap.release()

    for scene in scenes:
        # Determine side
        has_left = scene.get("left_face_x") is not None
        has_right = scene.get("right_face_x") is not None

        if has_left and not has_right:
            side = "LEFT"
        elif has_right and not has_left:
            side = "RIGHT"
        else:
            side = "WIDE"
            print(f"Scene {scene['scene_num']}: WIDE SHOT (skipped)")
            continue

        # Get bbox
        mid_time = (scene["start_time"] + scene["end_time"]) / 2
        bbox = detector.get_face_bbox_at_time(VIDEO_PATH, mid_time, side)

        if not bbox:
            print(f"Scene {scene['scene_num']}: No face detected")
            continue

        # Validate
        score = validator.validate_speaker_sync(
            video_path=VIDEO_PATH,
            audio_data=audio,
            face_bbox=bbox,
            start_time=scene["start_time"],
            end_time=scene["end_time"],
            video_fps=fps
        )

        is_speaking = validator.is_speaking(score)
        status = "SPEAKING" if is_speaking else "LISTENING"

        print(f"Scene {scene['scene_num']}: {side:5s} | "
              f"sync={score:.2f} | {status} | "
              f"{scene['start_time']:.1f}-{scene['end_time']:.1f}s")

if __name__ == "__main__":
    main()
```

**Step 2: Run test**

```bash
python test_lip_sync.py
```

**Expected output:**
```
Scene 1: LEFT  | sync=0.72 | SPEAKING | 0.0-3.0s
Scene 2: RIGHT | sync=0.18 | LISTENING | 3.0-31.0s  <- reaction shot detected!
Scene 3: WIDE SHOT (skipped)
```

**Step 3: Commit test**

```bash
git add test_lip_sync.py
git commit -m "test: add lip sync validation test script"
```

---

## Task 8: End-to-End Integration Test

**Step 1: Reprocess clip_02 with new code**

Run the full pipeline on the failing clip to verify the fix.

**Step 2: Verify results**

Check that:
1. Scene 1 (close-up LEFT) is VALIDATED
2. Scene 2 (close-up RIGHT, reaction shot) is REJECTED
3. Speaker 1 is mapped to LEFT only
4. Wide shot at 31s+ crops to LEFT when Speaker 1 talks

**Step 3: Final commit**

```bash
git add -A
git commit -m "feat: complete lip sync speaker validation integration"
```

---

## Summary

| Task | Description | Est. LOC |
|------|-------------|----------|
| 1 | Create LipSyncValidator service | ~150 |
| 2 | Add audio loading utility | ~20 |
| 3 | Integrate into speaker mapping | ~60 |
| 4 | Update caller signature | ~5 |
| 5 | Update pipeline callers | ~10 |
| 6 | Add precise face bbox detection | ~50 |
| 7 | Manual testing | ~60 |
| 8 | E2E integration test | - |

**Total:** ~355 lines of new/modified code

---

## Rollback Plan

If issues arise:
1. Remove lip sync validation call in `_build_speaker_side_mapping`
2. Revert to original duration-based voting
3. Set `ENABLE_LIP_SYNC_VALIDATION = False` in config

---

## Dependencies

Ensure installed:
```bash
pip install librosa numpy opencv-python
```

librosa is likely already installed for audio processing.
