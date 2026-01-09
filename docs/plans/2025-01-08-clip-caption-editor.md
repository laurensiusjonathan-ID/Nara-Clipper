# Clip Caption Editor & Selective Reframe Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add user workflow to review, edit captions, and selectively reframe clips before final export.

**Architecture:** Split-screen UI for caption editing (video left, transcript right) with segment-based editing to preserve word-timestamp sync. Caption files generated per clip, editable versions stored separately, reframer consumes edited versions.

**Tech Stack:** Flask (Python), Whisper (OpenAI), FFmpeg, Vanilla JavaScript, HTML5 Video API

---

## Prerequisites

**Existing Knowledge Needed:**
- Whisper transcript format (segments with word timestamps)
- Current clip detection flow (AI_CLIP_DETECTION_ENABLED)
- Video reframing pipeline (reframer.py)
- Caption generation (caption_generator.py)

**Key Files to Understand:**
- `services/transcribe.py` - Whisper wrapper, returns segments with words array
- `services/ai_clip_detector.py` - AI clip detection, produces clip_ai.json
- `services/caption_generator.py` - Current caption generation logic
- `services/reframer.py` - Video reframing, consumes captions
- `main.py` - Flask routes and job orchestration

---

## Task 1: Create Caption Manager Service

**Files:**
- Create: `services/caption_manager.py`
- Test: `tests/test_caption_manager.py`

**Context:** This service handles CRUD operations for caption files. It extracts caption segments for individual clips from the full transcript, saves both original and edited versions, and loads them with preference for edited versions.

**Step 1: Write the failing test**

```python
# tests/test_caption_manager.py
import pytest
import os
import json
from services.caption_manager import CaptionManager

@pytest.fixture
def caption_manager(tmp_path):
    """Create caption manager with temp directory"""
    cm = CaptionManager(base_dir=str(tmp_path))
    return cm

@pytest.fixture
def sample_transcript():
    """Sample full transcript with word timestamps"""
    return {
        "text": "Di college kemarin belajar AI",
        "segments": [
            {
                "id": 0,
                "start": 0.0,
                "end": 2.0,
                "text": "Di college kemarin",
                "words": [
                    {"word": "Di", "start": 0.0, "end": 0.3},
                    {"word": "college", "start": 0.3, "end": 0.8},
                    {"word": "kemarin", "start": 0.8, "end": 1.2}
                ]
            },
            {
                "id": 1,
                "start": 2.0,
                "end": 4.0,
                "text": "belajar AI",
                "words": [
                    {"word": "belajar", "start": 2.0, "end": 2.5},
                    {"word": "AI", "start": 2.5, "end": 3.0}
                ]
            }
        ]
    }

def test_extract_caption_for_clip(caption_manager, sample_transcript):
    """Test extracting caption segments within clip boundaries"""
    clip_start = 0.5
    clip_end = 3.0

    result = caption_manager.extract_caption_for_clip(
        sample_transcript, clip_start, clip_end
    )

    # Should include segment 0 (overlaps) and segment 1 (fully inside)
    assert len(result["segments"]) == 2
    assert result["segments"][0]["text"] == "Di college kemarin"
    assert result["segments"][1]["text"] == "belajar AI"

def test_save_caption_original(caption_manager, sample_transcript):
    """Test saving original caption to captions/ directory"""
    job_id = "test_job"
    clip_id = 1

    caption_manager.save_caption(
        job_id, clip_id, sample_transcript["segments"], edited=False
    )

    # Check file exists in captions/ directory
    expected_path = f"{caption_manager.base_dir}/temp/{job_id}/captions/clip_{clip_id:02d}_caption.json"
    assert os.path.exists(expected_path)

    # Verify content
    with open(expected_path, 'r') as f:
        saved = json.load(f)
    assert len(saved["segments"]) == 2
    assert saved["segments"][0]["text"] == "Di college kemarin"

def test_save_caption_edited(caption_manager, sample_transcript):
    """Test saving edited caption to edits/ directory"""
    job_id = "test_job"
    clip_id = 1

    # Modify text (user edited)
    edited_segments = [
        {
            "start": 0.0,
            "end": 2.0,
            "text": "Di kuliah kemarin"  # Changed from "college"
        }
    ]

    caption_manager.save_caption(
        job_id, clip_id, edited_segments, edited=True
    )

    # Check file exists in edits/ directory
    expected_path = f"{caption_manager.base_dir}/temp/{job_id}/edits/clip_{clip_id:02d}_caption.json"
    assert os.path.exists(expected_path)

    # Verify edited content
    with open(expected_path, 'r') as f:
        saved = json.load(f)
    assert saved["segments"][0]["text"] == "Di kuliah kemarin"

def test_load_caption_prefers_edited(caption_manager, sample_transcript):
    """Test that load_caption prefers edited version over original"""
    job_id = "test_job"
    clip_id = 1

    # Save original
    caption_manager.save_caption(
        job_id, clip_id, sample_transcript["segments"], edited=False
    )

    # Save edited version
    edited_segments = [
        {
            "start": 0.0,
            "end": 2.0,
            "text": "Di kuliah kemarin"
        }
    ]
    caption_manager.save_caption(
        job_id, clip_id, edited_segments, edited=True
    )

    # Load should prefer edited
    loaded = caption_manager.load_caption(job_id, clip_id, prefer_edited=True)
    assert loaded["segments"][0]["text"] == "Di kuliah kemarin"

def test_load_caption_falls_back_to_original(caption_manager, sample_transcript):
    """Test fallback to original if edited doesn't exist"""
    job_id = "test_job"
    clip_id = 1

    # Only save original
    caption_manager.save_caption(
        job_id, clip_id, sample_transcript["segments"], edited=False
    )

    # Load should fall back to original
    loaded = caption_manager.load_caption(job_id, clip_id, prefer_edited=True)
    assert loaded["segments"][0]["text"] == "Di college kemarin"
```

**Step 2: Run tests to verify they fail**

```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
pytest tests/test_caption_manager.py -v
```

Expected: All tests FAIL with "CaptionManager not defined"

**Step 3: Write minimal implementation**

```python
# services/caption_manager.py
import json
import os
from typing import Dict, List
from utils import logger

class CaptionManager:
    """Manages caption files for clips - extraction, saving, loading"""

    def __init__(self, base_dir: str = None):
        """
        Initialize caption manager

        Args:
            base_dir: Base directory for temp files (defaults to config.BASE_DIR)
        """
        import config
        self.base_dir = base_dir or config.BASE_DIR
        logger.info("CaptionManager initialized")

    def extract_caption_for_clip(
        self,
        transcript: Dict,
        clip_start: float,
        clip_end: float
    ) -> Dict:
        """
        Extract caption segments for a clip from full transcript

        Args:
            transcript: Full transcript with segments
            clip_start: Clip start time in seconds
            clip_end: Clip end time in seconds

        Returns:
            Dictionary with segments that overlap with clip boundaries
        """
        segments = []

        for seg in transcript.get("segments", []):
            # Include segment if it overlaps with clip boundaries
            seg_start = seg["start"]
            seg_end = seg["end"]

            # Overlap condition: segment starts before clip ends AND ends after clip starts
            if seg_start < clip_end and seg_end > clip_start:
                segments.append({
                    "start": seg_start,
                    "end": seg_end,
                    "text": seg["text"].strip(),
                    "words": seg.get("words", [])  # Preserve word timestamps
                })

        return {"segments": segments}

    def save_caption(
        self,
        job_id: str,
        clip_id: int,
        segments: List[Dict],
        edited: bool = False
    ) -> str:
        """
        Save caption to file (original or edited)

        Args:
            job_id: Job identifier
            clip_id: Clip ID (integer)
            segments: List of segment dictionaries
            edited: True to save to edits/, False to save to captions/

        Returns:
            Path to saved file
        """
        # Determine directory
        subdir = "edits" if edited else "captions"
        save_dir = os.path.join(self.base_dir, "temp", job_id, subdir)
        os.makedirs(save_dir, exist_ok=True)

        # Generate filename
        filename = f"clip_{clip_id:02d}_caption.json"
        filepath = os.path.join(save_dir, filename)

        # Save caption data
        caption_data = {"segments": segments}
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(caption_data, f, ensure_ascii=False, indent=2)

        logger.info(f"Caption saved to: {filepath} (edited={edited})")
        return filepath

    def load_caption(
        self,
        job_id: str,
        clip_id: int,
        prefer_edited: bool = True
    ) -> Dict:
        """
        Load caption for a clip

        Args:
            job_id: Job identifier
            clip_id: Clip ID (integer)
            prefer_edited: If True, try edits/ first, fall back to captions/

        Returns:
            Dictionary with segments

        Raises:
            FileNotFoundError: If caption file not found
        """
        filename = f"clip_{clip_id:02d}_caption.json"

        # Try to load from preferred location first
        if prefer_edited:
            edited_path = os.path.join(self.base_dir, "temp", job_id, "edits", filename)
            if os.path.exists(edited_path):
                return self._load_caption_file(edited_path)

        # Fall back to original
        original_path = os.path.join(self.base_dir, "temp", job_id, "captions", filename)
        if os.path.exists(original_path):
            return self._load_caption_file(original_path)

        # If prefer_edited is False, only look in captions/
        if not prefer_edited and os.path.exists(original_path):
            return self._load_caption_file(original_path)

        raise FileNotFoundError(
            f"Caption not found for job={job_id}, clip={clip_id}"
        )

    def _load_caption_file(self, filepath: str) -> Dict:
        """Load caption from JSON file"""
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)

    def caption_exists(self, job_id: str, clip_id: int) -> bool:
        """
        Check if caption file exists (original or edited)

        Args:
            job_id: Job identifier
            clip_id: Clip ID (integer)

        Returns:
            True if caption file exists
        """
        filename = f"clip_{clip_id:02d}_caption.json"
        edited_path = os.path.join(self.base_dir, "temp", job_id, "edits", filename)
        original_path = os.path.join(self.base_dir, "temp", job_id, "captions", filename)

        return os.path.exists(edited_path) or os.path.exists(original_path)
```

**Step 4: Run tests to verify they pass**

```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
pytest tests/test_caption_manager.py -v
```

Expected: All tests PASS

**Step 5: Commit**

```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
git add services/caption_manager.py tests/test_caption_manager.py
git commit -m "feat: add CaptionManager service for caption CRUD operations"
```

---

## Task 2: Create Clip Video Extractor Service

**Files:**
- Create: `services/clip_extractor.py`
- Test: `tests/test_clip_extractor.py`

**Context:** This service extracts individual clip videos from the source video using FFmpeg. Each clip needs its own video file for the editor to play without loading the entire source video.

**Step 1: Write the failing test**

```python
# tests/test_clip_extractor.py
import pytest
import os
from services.clip_extractor import ClipExtractor

@pytest.fixture
def clip_extractor(tmp_path):
    """Create clip extractor with temp directory"""
    ce = ClipExtractor(base_dir=str(tmp_path))
    return ce

def test_extract_clip_creates_file(clip_extractor, sample_video_path):
    """Test that extract_clip creates a new video file"""
    job_id = "test_job"
    clip_id = 1
    source_video = sample_video_path
    start_time = 10.0
    end_time = 20.0

    output_path = clip_extractor.extract_clip(
        job_id, clip_id, source_video, start_time, end_time
    )

    # Verify file exists
    assert os.path.exists(output_path)
    assert output_path.endswith(".mp4")

    # Verify it's in the clips directory
    assert "clips" in output_path
    assert "clip_01" in output_path

def test_extract_clip_correct_duration(clip_extractor, sample_video_path):
    """Test that extracted clip has correct duration"""
    import cv2

    job_id = "test_job"
    clip_id = 1
    source_video = sample_video_path
    start_time = 10.0
    end_time = 15.0  # 5 second clip

    output_path = clip_extractor.extract_clip(
        job_id, clip_id, source_video, start_time, end_time
    )

    # Check video duration
    cap = cv2.VideoCapture(output_path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    frame_count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
    duration = frame_count / fps if fps > 0 else 0
    cap.release()

    # Should be approximately 5 seconds (allow small tolerance)
    assert 4.5 <= duration <= 5.5
```

**Step 2: Run tests to verify they fail**

```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
pytest tests/test_clip_extractor.py -v
```

Expected: Tests FAIL with "ClipExtractor not defined"

**Step 3: Write minimal implementation**

```python
# services/clip_extractor.py
import os
import subprocess
from typing import Dict
from utils import logger

class ClipExtractor:
    """Extracts individual clip videos from source video using FFmpeg"""

    def __init__(self, base_dir: str = None):
        """
        Initialize clip extractor

        Args:
            base_dir: Base directory for temp files
        """
        import config
        self.base_dir = base_dir or config.BASE_DIR
        logger.info("ClipExtractor initialized")

    def extract_clip(
        self,
        job_id: str,
        clip_id: int,
        source_video: str,
        start_time: float,
        end_time: float
    ) -> str:
        """
        Extract clip from source video

        Args:
            job_id: Job identifier
            clip_id: Clip ID (integer)
            source_video: Path to source video file
            start_time: Clip start time in seconds
            end_time: Clip end time in seconds

        Returns:
            Path to extracted clip video

        Raises:
            FileNotFoundError: If source video doesn't exist
            RuntimeError: If FFmpeg fails
        """
        if not os.path.exists(source_video):
            raise FileNotFoundError(f"Source video not found: {source_video}")

        # Create clips directory
        clips_dir = os.path.join(self.base_dir, "temp", job_id, "clips")
        os.makedirs(clips_dir, exist_ok=True)

        # Generate output filename
        output_filename = f"clip_{clip_id:02d}.mp4"
        output_path = os.path.join(clips_dir, output_filename)

        # Calculate duration
        duration = end_time - start_time

        # FFmpeg command to extract clip
        # -ss: start time
        # -t: duration
        # -c copy: copy streams without re-encoding (fast)
        cmd = [
            "ffmpeg",
            "-ss", str(start_time),
            "-i", source_video,
            "-t", str(duration),
            "-c", "copy",
            "-avoid_negative_ts", "1",
            output_path,
            "-y"  # Overwrite if exists
        ]

        logger.info(f"Extracting clip {clip_id}: {start_time}s -> {end_time}s")

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True
            )
            logger.info(f"Clip extracted successfully: {output_path}")
            return output_path

        except subprocess.CalledProcessError as e:
            logger.error(f"FFmpeg failed: {e.stderr}")
            raise RuntimeError(f"Failed to extract clip: {e.stderr}")

    def extract_all_clips(
        self,
        job_id: str,
        source_video: str,
        clips: list[Dict]
    ) -> Dict[int, str]:
        """
        Extract all clips for a job

        Args:
            job_id: Job identifier
            source_video: Path to source video
            clips: List of clip dictionaries with 'id', 'start', 'end'

        Returns:
            Dictionary mapping clip_id to output path
        """
        results = {}

        for clip in clips:
            clip_id = clip["id"]
            start_time = clip["start"]
            end_time = clip["end"]

            try:
                output_path = self.extract_clip(
                    job_id, clip_id, source_video, start_time, end_time
                )
                results[clip_id] = output_path

            except Exception as e:
                logger.error(f"Failed to extract clip {clip_id}: {e}")
                # Continue with other clips

        return results
```

**Step 4: Run tests to verify they pass**

```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
pytest tests/test_clip_extractor.py -v
```

Expected: Tests PASS (may need sample video fixture)

**Step 5: Commit**

```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
git add services/clip_extractor.py tests/test_clip_extractor.py
git commit -m "feat: add ClipExtractor service for extracting clip videos"
```

---

## Task 3: Integrate Caption Generation into Clip Detection Flow

**Files:**
- Modify: `main.py` (update process_video function)
- Modify: `services/ai_clip_detector.py` (optional, for integration)

**Context:** After AI clip detection completes, we need to generate caption files for each detected clip. This happens automatically before showing clips to user.

**Step 1: Add caption generation to job processing**

```python
# In main.py, update the process_video background task

# After AI clip detection completes, add this code:

def generate_captions_for_clips(job_id: str, transcript: Dict, clips: List[Dict]):
    """
    Generate caption files for all detected clips

    Args:
        job_id: Job identifier
        transcript: Full transcript with word timestamps
        clips: List of detected clips from AI
    """
    from services.caption_manager import CaptionManager
    from services.clip_extractor import ClipExtractor

    caption_manager = CaptionManager()
    clip_extractor = ClipExtractor()

    # Get source video path
    source_video = os.path.join(config.TEMP_DIR, job_id, "video.mp4")

    logger.info(f"Generating captions for {len(clips)} clips")

    for clip in clips:
        clip_id = clip["id"]
        start_time = clip["start"]
        end_time = clip["end"]

        try:
            # Extract caption segments for this clip
            caption_data = caption_manager.extract_caption_for_clip(
                transcript, start_time, end_time
            )

            # Save original caption
            caption_manager.save_caption(
                job_id, clip_id, caption_data["segments"], edited=False
            )

            # Extract clip video
            clip_extractor.extract_clip(
                job_id, clip_id, source_video, start_time, end_time
            )

            logger.info(f"Generated caption for clip {clip_id}")

        except Exception as e:
            logger.error(f"Failed to generate caption for clip {clip_id}: {e}")

    logger.info("Caption generation complete")
```

**Step 2: Update process_video to call caption generation**

```python
# In main.py, find the process_video function and modify:

# After AI clip detection succeeds:
if ai_clips:
    # NEW: Generate captions for all clips
    update_job_status(job_id, {
        'status': 'generating_captions',
        'progress': 70,
        'message': 'Generating captions for clips...'
    })

    generate_captions_for_clips(job_id, transcript, ai_clips)

    update_job_status(job_id, {
        'status': 'completed',
        'progress': 100,
        'message': f'{len(ai_clips)} clips ready for review',
        'clips': ai_clips
    })
```

**Step 3: Test manually**

Run the application and upload a video. Verify that:
1. Clips are detected
2. Caption files are created in `temp/{job_id}/captions/`
3. Clip videos are created in `temp/{job_id}/clips/`

**Step 4: Commit**

```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
git add main.py
git commit -m "feat: integrate caption generation into clip detection flow"
```

---

## Task 4: Add API Routes for Clip Management

**Files:**
- Modify: `main.py`

**Context:** Add Flask routes to serve clips data, individual clips with captions, and save edited captions.

**Step 1: Add GET /api/clips/<job_id> route**

```python
@app.route('/api/clips/<job_id>', methods=['GET'])
def get_clips(job_id):
    """
    Get all clips for a job

    Returns clip metadata including edit status
    """
    try:
        from services.caption_manager import CaptionManager

        # Load clip_ai.json
        clip_ai_path = os.path.join(config.TEMP_DIR, job_id, 'clip_ai.json')
        if not os.path.exists(clip_ai_path):
            return jsonify({'error': 'Clips not found'}), 404

        clips = load_json(clip_ai_path)
        caption_manager = CaptionManager()

        # Add edit status for each clip
        for clip in clips:
            clip_id = clip['id']
            clip['edited'] = caption_manager.caption_exists(job_id, clip_id) and \
                           os.path.exists(os.path.join(
                               config.BASE_DIR, 'temp', job_id, 'edits',
                               f'clip_{clip_id:02d}_caption.json'
                           ))

        return jsonify({'clips': clips})

    except Exception as e:
        logger.error(f"Error getting clips: {e}")
        return jsonify({'error': str(e)}), 500
```

**Step 2: Add GET /api/clips/<job_id>/<clip_id> route**

```python
@app.route('/api/clips/<job_id>/<int:clip_id>', methods=['GET'])
def get_clip(job_id, clip_id):
    """
    Get clip video and caption for editing

    Returns video URL and caption segments
    """
    try:
        from services.caption_manager import CaptionManager

        caption_manager = CaptionManager()

        # Load caption
        try:
            caption = caption_manager.load_caption(job_id, clip_id, prefer_edited=False)
        except FileNotFoundError:
            return jsonify({'error': 'Caption not found'}), 404

        # Get clip video path
        clip_video_path = os.path.join(
            config.BASE_DIR, 'temp', job_id, 'clips', f'clip_{clip_id:02d}.mp4'
        )

        if not os.path.exists(clip_video_path):
            return jsonify({'error': 'Clip video not found'}), 404

        # Return video URL and caption
        return jsonify({
            'video_url': f'/temp/{job_id}/clips/clip_{clip_id:02d}.mp4',
            'caption': caption
        })

    except Exception as e:
        logger.error(f"Error getting clip: {e}")
        return jsonify({'error': str(e)}), 500
```

**Step 3: Add POST /api/clips/<job_id>/<clip_id>/caption route**

```python
@app.route('/api/clips/<job_id>/<int:clip_id>/caption', methods=['POST'])
def save_clip_caption(job_id, clip_id):
    """
    Save edited caption for a clip

    Expects JSON: {'segments': [{'start': 0.0, 'end': 2.0, 'text': '...'}]}
    """
    try:
        from services.caption_manager import CaptionManager

        data = request.get_json()
        segments = data.get('segments', [])

        if not segments:
            return jsonify({'error': 'No segments provided'}), 400

        caption_manager = CaptionManager()

        # Save edited caption
        saved_path = caption_manager.save_caption(
            job_id, clip_id, segments, edited=True
        )

        return jsonify({
            'success': True,
            'saved_to': saved_path
        })

    except Exception as e:
        logger.error(f"Error saving caption: {e}")
        return jsonify({'error': str(e)}), 500
```

**Step 4: Add POST /api/reframe/<job_id> route**

```python
@app.route('/api/reframe/<job_id>', methods=['POST'])
def start_reframe(job_id):
    """
    Start batch reframe for selected clips

    Expects JSON:
    {
        'selected_clips': [1, 3, 5],
        'resolutions': ['9:16'],
        'reframe_mode': 'scale_to_fit',
        'caption_enabled': true
    }
    """
    try:
        data = request.get_json()
        selected_clips = data.get('selected_clips', [])
        resolutions = data.get('resolutions', ['9:16'])
        reframe_mode = data.get('reframe_mode', 'scale_to_fit')
        caption_enabled = data.get('caption_enabled', True)

        if not selected_clips:
            return jsonify({'error': 'No clips selected'}), 400

        # Create reframe job
        reframe_job_id = f"reframe_{job_id}_{uuid.uuid4().hex[:8]}"

        # Store job config
        jobs[reframe_job_id] = {
            'type': 'reframe',
            'status': 'processing',
            'job_id': job_id,
            'selected_clips': selected_clips,
            'resolutions': resolutions,
            'reframe_mode': reframe_mode,
            'caption_enabled': caption_enabled,
            'progress': 0,
            'completed_clips': 0,
            'total_clips': len(selected_clips) * len(resolutions)
        }

        # Start background processing
        thread = threading.Thread(
            target=process_reframe_job,
            args=(reframe_job_id, job_id, selected_clips, resolutions, reframe_mode, caption_enabled)
        )
        thread.start()

        return jsonify({
            'job_id': reframe_job_id,
            'status': 'processing',
            'clips_to_process': jobs[reframe_job_id]['total_clips']
        })

    except Exception as e:
        logger.error(f"Error starting reframe: {e}")
        return jsonify({'error': str(e)}), 500
```

**Step 5: Add GET /api/reframe/<job_id>/status route**

```python
@app.route('/api/reframe/<reframe_job_id>/status', methods=['GET'])
def get_reframe_status(reframe_job_id):
    """Get reframe job status and results"""
    try:
        if reframe_job_id not in jobs:
            return jsonify({'error': 'Job not found'}), 404

        job = jobs[reframe_job_id]

        return jsonify({
            'status': job['status'],
            'progress': job.get('progress', 0),
            'completed_clips': job.get('completed_clips', 0),
            'total_clips': job.get('total_clips', 0),
            'results': job.get('results', [])
        })

    except Exception as e:
        logger.error(f"Error getting reframe status: {e}")
        return jsonify({'error': str(e)}), 500
```

**Step 6: Test routes manually**

Use Postman or curl to test each route:

```bash
# Get clips
curl http://localhost:5000/api/clips/test_job_id

# Get specific clip
curl http://localhost:5000/api/clips/test_job_id/1

# Save caption
curl -X POST http://localhost:5000/api/clips/test_job_id/1/caption \
  -H "Content-Type: application/json" \
  -d '{"segments": [{"start": 0.0, "end": 2.0, "text": "test"}]}'
```

**Step 7: Commit**

```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
git add main.py
git commit -m "feat: add API routes for clip management and reframe"
```

---

## Task 5: Add Frontend - Clips Selection Section

**Files:**
- Modify: `templates/index.html`
- Create: `static/css/clips.css`
- Modify: `static/js/app.js`

**Context:** Add UI section to display all clips as cards/grid after caption generation completes.

**Step 1: Add HTML section**

```html
<!-- In templates/index.html, after results section: -->

<!-- Clips Selection Section -->
<section class="clips-selection-section" id="clipsSelectionSection" style="display: none;">
    <div class="card">
        <h2>🎬 Review & Edit Clips</h2>
        <p class="section-description">
            Select clips to edit captions, then choose which ones to reframe.
        </p>

        <div class="clips-grid" id="clipsGrid">
            <!-- Clip cards will be dynamically inserted here -->
        </div>

        <div class="selection-actions">
            <span id="selectedCount">0 clips selected</span>
            <button onclick="showReframeConfig()" class="btn btn-primary" id="proceedToReframeBtn" disabled>
                Next: Configure Reframe →
            </button>
        </div>
    </div>
</section>
```

**Step 2: Add CSS styles**

```css
/* In static/css/clips.css (create new file) */

.clips-selection-section {
    margin-top: 2rem;
}

.section-description {
    color: #666;
    margin-bottom: 1.5rem;
}

.clips-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
    gap: 1.5rem;
    margin-bottom: 2rem;
}

.clip-card {
    border: 2px solid #e0e0e0;
    border-radius: 12px;
    padding: 1.25rem;
    cursor: pointer;
    transition: all 0.2s ease;
    position: relative;
    background: white;
}

.clip-card:hover {
    border-color: #4CAF50;
    box-shadow: 0 4px 12px rgba(76, 175, 80, 0.15);
    transform: translateY(-2px);
}

.clip-card.selected {
    border-color: #4CAF50;
    background: #f0f9f0;
}

.clip-card.selected::after {
    content: '✓';
    position: absolute;
    top: 10px;
    right: 10px;
    background: #4CAF50;
    color: white;
    width: 28px;
    height: 28px;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: bold;
}

.clip-card-header {
    display: flex;
    justify-content: space-between;
    align-items: start;
    margin-bottom: 1rem;
}

.clip-title {
    font-weight: 600;
    font-size: 1.1rem;
    color: #333;
    margin: 0;
}

.clip-score {
    background: #FFC107;
    color: white;
    padding: 0.25rem 0.5rem;
    border-radius: 4px;
    font-size: 0.85rem;
    font-weight: 600;
}

.clip-info {
    display: flex;
    gap: 1rem;
    font-size: 0.9rem;
    color: #666;
    margin-bottom: 0.75rem;
}

.clip-duration {
    display: flex;
    align-items: center;
    gap: 0.25rem;
}

.clip-time {
    display: flex;
    align-items: center;
    gap: 0.25rem;
}

.clip-status {
    font-size: 0.85rem;
    padding: 0.25rem 0.5rem;
    border-radius: 4px;
    display: inline-block;
}

.clip-status.edited {
    background: #e3f2fd;
    color: #1976d2;
}

.clip-status.not-edited {
    background: #f5f5f5;
    color: #757575;
}

.clip-actions {
    display: flex;
    gap: 0.5rem;
    margin-top: 1rem;
}

.clip-actions button {
    flex: 1;
    padding: 0.5rem;
    font-size: 0.9rem;
}

.selection-actions {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 1rem;
    background: #f9f9f9;
    border-radius: 8px;
}

#selectedCount {
    font-weight: 600;
    color: #4CAF50;
}

.btn:disabled {
    opacity: 0.5;
    cursor: not-allowed;
}
```

**Step 3: Add JavaScript functions**

```javascript
// In static/js/app.js, add these functions:

let currentJobId = null;
let allClips = [];
let selectedClipIds = new Set();

// Function to load and display clips
async function loadClips(jobId) {
    currentJobId = jobId;

    try {
        const response = await fetch(`/api/clips/${jobId}`);
        const data = await response.json();

        if (data.error) {
            showNotification(data.error, 'error');
            return;
        }

        allClips = data.clips;
        displayClipsGrid(allClips);

        // Show clips section
        document.getElementById('clipsSelectionSection').style.display = 'block';
        document.getElementById('clipsSelectionSection').scrollIntoView({ behavior: 'smooth' });

    } catch (error) {
        console.error('Error loading clips:', error);
        showNotification('Failed to load clips', 'error');
    }
}

// Display clips as grid of cards
function displayClipsGrid(clips) {
    const grid = document.getElementById('clipsGrid');
    grid.innerHTML = clips.map(clip => `
        <div class="clip-card" data-clip-id="${clip.id}" onclick="toggleClipSelection(${clip.id})">
            <div class="clip-card-header">
                <h3 class="clip-title">${clip.title || `Clip #${clip.id}`}</h3>
                <span class="clip-score">${clip.score || 'N/A'}</span>
            </div>

            <div class="clip-info">
                <span class="clip-duration">⏱️ ${formatDuration(clip.end - clip.start)}</span>
                <span class="clip-time">🕐 ${formatTime(clip.start)} - ${formatTime(clip.end)}</span>
            </div>

            <span class="clip-status ${clip.edited ? 'edited' : 'not-edited'}">
                ${clip.edited ? '✏️ Edited' : '📝 Not Edited'}
            </span>

            <div class="clip-actions">
                <button class="btn btn-secondary" onclick="event.stopPropagation(); openClipEdit(${clip.id})">
                    📝 Edit Caption
                </button>
            </div>
        </div>
    `).join('');
}

// Toggle clip selection
function toggleClipSelection(clipId) {
    const card = document.querySelector(`.clip-card[data-clip-id="${clipId}"]`);

    if (selectedClipIds.has(clipId)) {
        selectedClipIds.delete(clipId);
        card.classList.remove('selected');
    } else {
        selectedClipIds.add(clipId);
        card.classList.add('selected');
    }

    updateSelectionUI();
}

// Update selection count and button state
function updateSelectionUI() {
    const count = selectedClipIds.size;
    document.getElementById('selectedCount').textContent = `${count} clip${count !== 1 ? 's' : ''} selected`;
    document.getElementById('proceedToReframeBtn').disabled = count === 0;
}

// Format duration in seconds to MM:SS
function formatDuration(seconds) {
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    return `${mins}:${secs.toString().padStart(2, '0')}`;
}

// Format time in seconds to MM:SS
function formatTime(seconds) {
    return formatDuration(seconds);
}

// Show reframe config section
function showReframeConfig() {
    // Hide clips section
    document.getElementById('clipsSelectionSection').style.display = 'none';

    // Show reframe config section
    document.getElementById('reframeConfigSection').style.display = 'block';

    // Display selected clips
    displaySelectedClips();
}
```

**Step 4: Update existing flow to show clips section**

```javascript
// In the existing progress completion handler, add:

if (status === 'completed' && jobData.clips) {
    // Hide progress section
    document.getElementById('progressSection').style.display = 'none';

    // Load clips
    loadClips(jobId);
}
```

**Step 5: Test manually**

1. Upload a video
2. Wait for processing to complete
3. Verify clips are displayed as cards
4. Click cards to select/deselect
5. Verify selection count updates

**Step 6: Commit**

```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
git add templates/index.html static/css/clips.css static/js/app.js
git commit -m "feat: add clips selection UI"
```

---

## Task 6: Add Frontend - Clip Edit Mode (Split Screen)

**Files:**
- Modify: `templates/index.html`
- Create: `static/css/editor.css`
- Modify: `static/js/app.js`

**Context:** Implement the split-screen editor with video player on left and caption editor on right.

**Step 1: Add HTML for clip edit section**

```html
<!-- In templates/index.html, add after clips selection section: -->

<!-- Clip Edit Section -->
<section class="clip-edit-section" id="clipEditSection" style="display: none;">
    <div class="editor-container">
        <!-- Back button and header -->
        <div class="editor-header">
            <button onclick="backToClips()" class="btn btn-secondary">← Back to Clips</button>
            <h2 id="editorClipTitle">Edit Caption</h2>
            <button onclick="saveCaptionChanges()" class="btn btn-primary">💾 Save Changes</button>
        </div>

        <div class="split-view">
            <!-- Left: Video Panel -->
            <div class="video-panel">
                <video id="editorVideo" controls loop>
                    Your browser does not support video.
                </video>

                <div class="video-controls">
                    <div class="control-group">
                        <label>
                            <input type="checkbox" id="loopToggle" checked>
                            Loop
                        </label>
                    </div>

                    <div class="control-group">
                        <label for="speedSelect">Speed:</label>
                        <select id="speedSelect">
                            <option value="0.5">0.5x</option>
                            <option value="0.75">0.75x</option>
                            <option value="1.0" selected>1.0x</option>
                            <option value="1.25">1.25x</option>
                            <option value="1.5">1.5x</option>
                            <option value="2.0">2.0x</option>
                        </select>
                    </div>

                    <div class="control-group">
                        <label>
                            <input type="checkbox" id="syncToggle" checked>
                            Auto-sync Video
                        </label>
                    </div>
                </div>

                <div class="video-info">
                    <span id="currentTime">00:00</span>
                    <span id="duration">00:00</span>
                </div>
            </div>

            <!-- Right: Transcript Panel -->
            <div class="transcript-panel">
                <div class="panel-header">
                    <h3>📝 Caption Segments</h3>
                    <span id="segmentCount">0 segments</span>
                </div>

                <div class="segments-list" id="segmentsList">
                    <!-- Segments will be dynamically inserted here -->
                </div>

                <div class="panel-footer">
                    <button onclick="saveCaptionChanges()" class="btn btn-success btn-large">
                        💾 Save All Changes
                    </button>
                </div>
            </div>
        </div>
    </div>
</section>
```

**Step 2: Add CSS for editor**

```css
/* In static/css/editor.css (create new file) */

.clip-edit-section {
    position: fixed;
    top: 0;
    left: 0;
    right: 0;
    bottom: 0;
    background: white;
    z-index: 1000;
    overflow-y: auto;
}

.editor-container {
    max-width: 1800px;
    margin: 0 auto;
    padding: 1rem;
}

.editor-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 1rem;
    background: #f5f5f5;
    border-radius: 8px;
    margin-bottom: 1.5rem;
}

.editor-header h2 {
    margin: 0;
    font-size: 1.5rem;
}

.split-view {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 2rem;
    height: calc(100vh - 120px);
}

/* Video Panel */
.video-panel {
    display: flex;
    flex-direction: column;
    gap: 1rem;
}

#editorVideo {
    width: 100%;
    max-height: 60vh;
    background: black;
    border-radius: 8px;
}

.video-controls {
    display: flex;
    gap: 1.5rem;
    padding: 1rem;
    background: #f9f9f9;
    border-radius: 8px;
    flex-wrap: wrap;
}

.control-group {
    display: flex;
    align-items: center;
    gap: 0.5rem;
}

.control-group label {
    font-size: 0.9rem;
    color: #555;
}

.control-group select {
    padding: 0.4rem;
    border: 1px solid #ddd;
    border-radius: 4px;
    font-size: 0.9rem;
}

.video-info {
    display: flex;
    justify-content: space-between;
    padding: 0.5rem 1rem;
    background: #f0f0f0;
    border-radius: 4px;
    font-family: monospace;
    font-size: 1.1rem;
}

/* Transcript Panel */
.transcript-panel {
    display: flex;
    flex-direction: column;
    background: #fafafa;
    border-radius: 8px;
    overflow: hidden;
}

.panel-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 1rem;
    background: white;
    border-bottom: 1px solid #e0e0e0;
}

.panel-header h3 {
    margin: 0;
    font-size: 1.2rem;
}

#segmentCount {
    font-size: 0.9rem;
    color: #666;
}

.segments-list {
    flex: 1;
    overflow-y: auto;
    padding: 1rem;
}

.segment-item {
    background: white;
    border: 2px solid #e0e0e0;
    border-radius: 8px;
    padding: 1rem;
    margin-bottom: 1rem;
    transition: all 0.2s ease;
}

.segment-item:hover {
    border-color: #4CAF50;
}

.segment-item.active {
    border-color: #4CAF50;
    background: #f0f9f0;
}

.segment-time {
    font-family: monospace;
    font-size: 0.85rem;
    color: #666;
    margin-bottom: 0.75rem;
    padding: 0.25rem 0.5rem;
    background: #f0f0f0;
    border-radius: 4px;
    display: inline-block;
}

.segment-text {
    width: 100%;
    min-height: 80px;
    padding: 0.75rem;
    border: 1px solid #ddd;
    border-radius: 6px;
    font-size: 1rem;
    font-family: inherit;
    resize: vertical;
    margin-bottom: 0.5rem;
}

.segment-text:focus {
    outline: none;
    border-color: #4CAF50;
    box-shadow: 0 0 0 3px rgba(76, 175, 80, 0.1);
}

.segment-text.changed {
    background: #fff9e6;
    border-color: #ffc107;
}

.panel-footer {
    padding: 1rem;
    background: white;
    border-top: 1px solid #e0e0e0;
}

.btn-large {
    padding: 0.75rem 1.5rem;
    font-size: 1rem;
}

/* Responsive */
@media (max-width: 1200px) {
    .split-view {
        grid-template-columns: 1fr;
        height: auto;
    }

    #editorVideo {
        max-height: 50vh;
    }
}
```

**Step 3: Add JavaScript for editor functionality**

```javascript
// In static/js/app.js, add these functions:

let currentClipId = null;
let currentSegments = [];
let originalSegmentTexts = new Map();

// Open clip edit mode
async function openClipEdit(clipId) {
    currentClipId = clipId;

    try {
        // Fetch clip data
        const response = await fetch(`/api/clips/${currentJobId}/${clipId}`);
        const data = await response.json();

        if (data.error) {
            showNotification(data.error, 'error');
            return;
        }

        // Set video source
        const video = document.getElementById('editorVideo');
        video.src = data.video_url;

        // Store segments
        currentSegments = data.caption.segments;
        originalSegmentTexts.clear();

        // Display segments
        displaySegments(currentSegments);

        // Set title
        const clip = allClips.find(c => c.id === clipId);
        document.getElementById('editorClipTitle').textContent =
            clip?.title || `Edit Caption - Clip #${clipId}`;

        // Show editor section
        document.getElementById('clipsSelectionSection').style.display = 'none';
        document.getElementById('clipEditSection').style.display = 'block';

        // Setup video listeners
        setupVideoListeners();

    } catch (error) {
        console.error('Error loading clip:', error);
        showNotification('Failed to load clip', 'error');
    }
}

// Display segments
function displaySegments(segments) {
    const container = document.getElementById('segmentsList');
    container.innerHTML = '';

    segments.forEach((seg, index) => {
        // Store original text
        originalSegmentTexts.set(index, seg.text);

        const segmentEl = document.createElement('div');
        segmentEl.className = 'segment-item';
        segmentEl.dataset.index = index;
        segmentEl.dataset.start = seg.start;
        segmentEl.dataset.end = seg.end;

        segmentEl.innerHTML = `
            <div class="segment-time">
                [${formatTime(seg.start)} - ${formatTime(seg.end)}]
            </div>
            <textarea
                class="segment-text"
                data-index="${index}"
                placeholder="Enter caption text..."
            >${seg.text}</textarea>
        `;

        // Add click listener to jump video to timestamp
        segmentEl.addEventListener('click', (e) => {
            if (e.target.classList.contains('segment-text')) {
                return; // Don't jump if clicking textarea
            }
            jumpToSegment(seg.start, seg.end);
        });

        // Add change listener to track changes
        const textarea = segmentEl.querySelector('.segment-text');
        textarea.addEventListener('input', () => {
            if (textarea.value !== originalSegmentTexts.get(index)) {
                textarea.classList.add('changed');
            } else {
                textarea.classList.remove('changed');
            }
        });

        container.appendChild(segmentEl);
    });

    // Update segment count
    document.getElementById('segmentCount').textContent =
        `${segments.length} segment${segments.length !== 1 ? 's' : ''}`;
}

// Setup video event listeners
function setupVideoListeners() {
    const video = document.getElementById('editorVideo');
    const loopToggle = document.getElementById('loopToggle');
    const speedSelect = document.getElementById('speedSelect');
    const syncToggle = document.getElementById('syncToggle');

    // Loop toggle
    loopToggle.addEventListener('change', () => {
        video.loop = loopToggle.checked;
    });

    // Speed select
    speedSelect.addEventListener('change', () => {
        video.playbackRate = parseFloat(speedSelect.value);
    });

    // Update time display
    video.addEventListener('timeupdate', () => {
        document.getElementById('currentTime').textContent =
            formatTime(video.currentTime);

        // Auto-highlight active segment
        if (syncToggle.checked) {
            highlightActiveSegment(video.currentTime);
        }
    });

    // Update duration display
    video.addEventListener('loadedmetadata', () => {
        document.getElementById('duration').textContent =
            formatTime(video.duration);
    });
}

// Jump video to segment timestamp
function jumpToSegment(start, end) {
    const video = document.getElementById('editorVideo');
    video.currentTime = start;
    video.play();
}

// Highlight active segment based on video time
function highlightActiveSegment(currentTime) {
    const segments = document.querySelectorAll('.segment-item');

    segments.forEach(seg => {
        const start = parseFloat(seg.dataset.start);
        const end = parseFloat(seg.dataset.end);

        if (currentTime >= start && currentTime <= end) {
            seg.classList.add('active');
            // Scroll into view if needed
            seg.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        } else {
            seg.classList.remove('active');
        }
    });
}

// Save caption changes
async function saveCaptionChanges() {
    if (!currentClipId || !currentJobId) {
        showNotification('No clip to save', 'error');
        return;
    }

    // Collect updated segments
    const updatedSegments = [];
    const segmentElements = document.querySelectorAll('.segment-item');

    segmentElements.forEach(el => {
        const textarea = el.querySelector('.segment-text');
        updatedSegments.push({
            start: parseFloat(el.dataset.start),
            end: parseFloat(el.dataset.end),
            text: textarea.value
        });
    });

    try {
        const response = await fetch(`/api/clips/${currentJobId}/${currentClipId}/caption`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ segments: updatedSegments })
        });

        const data = await response.json();

        if (data.success) {
            showNotification('Caption saved successfully!', 'success');

            // Update original texts and remove changed indicators
            updatedSegments.forEach((seg, index) => {
                originalSegmentTexts.set(index, seg.text);
            });
            document.querySelectorAll('.segment-text').forEach(el => {
                el.classList.remove('changed');
            });

            // Reload clips to update edited status
            await loadClips(currentJobId);
        } else {
            showNotification(data.error || 'Failed to save', 'error');
        }

    } catch (error) {
        console.error('Error saving caption:', error);
        showNotification('Failed to save caption', 'error');
    }
}

// Back to clips selection
function backToClips() {
    // Pause video
    const video = document.getElementById('editorVideo');
    video.pause();
    video.src = '';

    // Hide editor
    document.getElementById('clipEditSection').style.display = 'none';

    // Show clips selection
    document.getElementById('clipsSelectionSection').style.display = 'block';

    // Reset state
    currentClipId = null;
    currentSegments = [];
    originalSegmentTexts.clear();
}
```

**Step 4: Add to index.html head**

```html
<!-- In templates/index.html, add to head section -->
<link rel="stylesheet" href="{{ url_for('static', filename='css/editor.css') }}">
```

**Step 5: Test manually**

1. Upload video and wait for processing
2. Click "Edit Caption" on a clip
3. Verify split-screen editor opens
4. Play video and verify segments highlight
5. Edit segment text
6. Save changes
7. Go back and verify clip shows "Edited" status

**Step 6: Commit**

```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
git add templates/index.html static/css/editor.css static/js/app.js
git commit -m "feat: add split-screen caption editor"
```

---

## Task 7: Add Frontend - Reframe Configuration Section

**Files:**
- Modify: `templates/index.html`
- Modify: `static/js/app.js`

**Context:** Add UI for users to configure reframing options (resolution, mode, caption toggle) and start batch processing.

**Step 1: Add HTML section**

```html
<!-- In templates/index.html, add after clip edit section: -->

<!-- Reframe Config Section -->
<section class="reframe-config-section" id="reframeConfigSection" style="display: none;">
    <div class="card">
        <div class="config-header">
            <button onclick="backToClipsFromConfig()" class="btn btn-secondary">← Back</button>
            <h2>⚙️ Configure Reframe</h2>
        </div>

        <!-- Selected Clips Display -->
        <div class="config-section">
            <h3>Selected Clips (<span id="configSelectedCount">0</span>)</h3>
            <div class="selected-clips-list" id="selectedClipsList">
                <!-- Selected clips will be shown here -->
            </div>
        </div>

        <!-- Configuration Options -->
        <div class="config-section">
            <h3>Output Settings</h3>

            <div class="config-options-grid">
                <!-- Resolution -->
                <div class="config-option">
                    <label class="config-label">
                        <input type="checkbox" id="res9x16" checked>
                        9:16 (TikTok, YouTube Shorts)
                    </label>
                    <label class="config-label">
                        <input type="checkbox" id="res4x5">
                        4:5 (Instagram Feed)
                    </label>
                    <label class="config-label">
                        <input type="checkbox" id="res1x1">
                        1:1 (Square)
                    </label>
                </div>

                <!-- Reframe Mode -->
                <div class="config-option">
                    <label class="config-label">Reframe Mode:</label>
                    <div class="radio-group">
                        <label class="radio-label">
                            <input type="radio" name="reframeMode" value="scale_to_fit" checked>
                            <strong>Scale to Fit</strong> - Video dengan blur background
                        </label>
                        <label class="radio-label">
                            <input type="radio" name="reframeMode" value="speaker_center">
                            <strong>Speaker Center</strong> - Face tracking & centering
                        </label>
                    </div>
                </div>

                <!-- Caption Toggle -->
                <div class="config-option">
                    <label class="config-label">
                        <input type="checkbox" id="captionEnabled" checked>
                        Enable Caption
                    </label>
                    <p class="config-hint">
                        Uses edited captions. Some clips may not have captions.
                    </p>
                </div>
            </div>
        </div>

        <!-- Start Button -->
        <div class="config-actions">
            <div class="summary">
                <p>
                    Will generate <strong id="totalOutputCount">0</strong> videos
                    (<span id="summaryClipCount">0</span> clips ×
                    <span id="summaryResCount">1</span> resolutions)
                </p>
            </div>
            <button onclick="startReframeProcess()" class="btn btn-success btn-large">
                🚀 Generate Videos
            </button>
        </div>
    </div>
</section>

<!-- Reframe Progress Section -->
<section class="reframe-progress-section" id="reframeProgressSection" style="display: none;">
    <div class="card">
        <h2>🎬 Generating Videos...</h2>

        <div class="progress-info">
            <p class="status-text" id="reframeStatusText">Initializing...</p>
            <div class="progress-bar">
                <div class="progress-fill" id="reframeProgressFill"></div>
            </div>
            <p class="progress-percent" id="reframeProgressPercent">0%</p>
        </div>

        <div class="progress-details">
            <p>Completed: <span id="completedCount">0</span> / <span id="totalCount">0</span> videos</p>
        </div>
    </div>
</section>
```

**Step 2: Add CSS styles**

```css
/* Add to static/css/style.css or create new file */

.config-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 2rem;
}

.config-section {
    margin-bottom: 2rem;
    padding-bottom: 2rem;
    border-bottom: 1px solid #e0e0e0;
}

.config-section:last-child {
    border-bottom: none;
}

.config-section h3 {
    margin-bottom: 1rem;
    color: #333;
}

.selected-clips-list {
    display: flex;
    flex-wrap: wrap;
    gap: 0.75rem;
}

.selected-clip-chip {
    background: #e3f2fd;
    color: #1976d2;
    padding: 0.5rem 1rem;
    border-radius: 20px;
    font-size: 0.9rem;
    display: flex;
    align-items: center;
    gap: 0.5rem;
}

.selected-clip-chip .remove-btn {
    background: none;
    border: none;
    color: #1976d2;
    cursor: pointer;
    font-size: 1.2rem;
    padding: 0;
    line-height: 1;
}

.selected-clip-chip .remove-btn:hover {
    color: #d32f2f;
}

.config-options-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
    gap: 2rem;
}

.config-option {
    display: flex;
    flex-direction: column;
    gap: 0.75rem;
}

.config-label {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    cursor: pointer;
    font-size: 0.95rem;
}

.config-label input[type="checkbox"],
.config-label input[type="radio"] {
    width: 18px;
    height: 18px;
    cursor: pointer;
}

.radio-group {
    display: flex;
    flex-direction: column;
    gap: 0.75rem;
}

.radio-label {
    display: flex;
    align-items: flex-start;
    gap: 0.5rem;
    cursor: pointer;
    padding: 0.75rem;
    border: 2px solid #e0e0e0;
    border-radius: 8px;
    transition: all 0.2s ease;
}

.radio-label:hover {
    border-color: #4CAF50;
    background: #f9f9f9;
}

.radio-label input[type="radio"]:checked + strong {
    color: #4CAF50;
}

.radio-label:has(input:checked) {
    border-color: #4CAF50;
    background: #f0f9f0;
}

.config-hint {
    font-size: 0.85rem;
    color: #757575;
    margin: 0;
    padding-left: 1.5rem;
}

.config-actions {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 1.5rem;
    background: #f9f9f9;
    border-radius: 8px;
    margin-top: 2rem;
}

.summary p {
    margin: 0;
    font-size: 1rem;
    color: #555;
}

.summary strong {
    color: #4CAF50;
    font-size: 1.2rem;
}

.btn-success {
    background: #4CAF50;
    color: white;
}

.btn-success:hover {
    background: #45a049;
}
```

**Step 3: Add JavaScript functions**

```javascript
// In static/js/app.js, add these functions:

let reframeJobId = null;
let reframeCheckInterval = null;

// Display selected clips in config
function displaySelectedClips() {
    const container = document.getElementById('selectedClipsList');
    const countEl = document.getElementById('configSelectedCount');

    container.innerHTML = '';

    selectedClipIds.forEach(clipId => {
        const clip = allClips.find(c => c.id === clipId);
        if (!clip) return;

        const chip = document.createElement('div');
        chip.className = 'selected-clip-chip';
        chip.innerHTML = `
            <span>Clip #${clipId}: ${clip.title || 'Untitled'}</span>
            <button class="remove-btn" onclick="removeFromSelection(${clipId})">×</button>
        `;
        container.appendChild(chip);
    });

    countEl.textContent = selectedClipIds.size;

    // Update summary
    updateReframeSummary();
}

// Remove clip from selection
function removeFromSelection(clipId) {
    selectedClipIds.delete(clipId);
    displaySelectedClips();

    // Also uncheck in grid
    const card = document.querySelector(`.clip-card[data-clip-id="${clipId}"]`);
    if (card) {
        card.classList.remove('selected');
    }
}

// Update reframe summary
function updateReframeSummary() {
    const clipCount = selectedClipIds.size;
    const resCount = getSelectedResolutions().length;
    const total = clipCount * resCount;

    document.getElementById('summaryClipCount').textContent = clipCount;
    document.getElementById('summaryResCount').textContent = resCount;
    document.getElementById('totalOutputCount').textContent = total;
}

// Get selected resolutions
function getSelectedResolutions() {
    const resolutions = [];

    if (document.getElementById('res9x16')?.checked) resolutions.push('9:16');
    if (document.getElementById('res4x5')?.checked) resolutions.push('4:5');
    if (document.getElementById('res1x1')?.checked) resolutions.push('1:1');

    // Default to 9:16 if none selected
    if (resolutions.length === 0) {
        resolutions.push('9:16');
    }

    return resolutions;
}

// Get selected reframe mode
function getReframeMode() {
    const selected = document.querySelector('input[name="reframeMode"]:checked');
    return selected ? selected.value : 'scale_to_fit';
}

// Back to clips from config
function backToClipsFromConfig() {
    document.getElementById('reframeConfigSection').style.display = 'none';
    document.getElementById('clipsSelectionSection').style.display = 'block';
}

// Start reframe process
async function startReframeProcess() {
    if (selectedClipIds.size === 0) {
        showNotification('Please select at least one clip', 'warning');
        return;
    }

    const resolutions = getSelectedResolutions();
    const reframeMode = getReframeMode();
    const captionEnabled = document.getElementById('captionEnabled')?.checked ?? true;

    try {
        const response = await fetch(`/api/reframe/${currentJobId}`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                selected_clips: Array.from(selectedClipIds),
                resolutions: resolutions,
                reframe_mode: reframeMode,
                caption_enabled: captionEnabled
            })
        });

        const data = await response.json();

        if (data.error) {
            showNotification(data.error, 'error');
            return;
        }

        reframeJobId = data.job_id;

        // Show progress section
        document.getElementById('reframeConfigSection').style.display = 'none';
        document.getElementById('reframeProgressSection').style.display = 'block';

        // Start checking progress
        startReframeProgressCheck();

    } catch (error) {
        console.error('Error starting reframe:', error);
        showNotification('Failed to start reframe process', 'error');
    }
}

// Start checking reframe progress
function startReframeProgressCheck() {
    if (reframeCheckInterval) {
        clearInterval(reframeCheckInterval);
    }

    checkReframeProgress();
    reframeCheckInterval = setInterval(checkReframeProgress, 2000);
}

// Check reframe progress
async function checkReframeProgress() {
    try {
        const response = await fetch(`/api/reframe/${reframeJobId}/status`);
        const data = await response.json();

        if (data.error) {
            showNotification(data.error, 'error');
            stopReframeProgressCheck();
            return;
        }

        // Update UI
        document.getElementById('reframeStatusText').textContent =
            data.status === 'completed' ? 'Processing complete!' : 'Generating videos...';
        document.getElementById('reframeProgressFill').style.width = `${data.progress}%`;
        document.getElementById('reframeProgressPercent').textContent = `${data.progress}%`;
        document.getElementById('completedCount').textContent = data.completed_clips;
        document.getElementById('totalCount').textContent = data.total_clips;

        // Check if complete
        if (data.status === 'completed') {
            stopReframeProgressCheck();
            showReframeResults(data.results);
        }

    } catch (error) {
        console.error('Error checking progress:', error);
    }
}

// Stop checking reframe progress
function stopReframeProgressCheck() {
    if (reframeCheckInterval) {
        clearInterval(reframeCheckInterval);
        reframeCheckInterval = null;
    }
}

// Show reframe results
function showReframeResults(results) {
    // Hide progress section
    document.getElementById('reframeProgressSection').style.display = 'none';

    // Show results section (reuse existing results section or create new)
    showNotification(
        `Successfully generated ${results.length} videos! Check the downloads folder.`,
        'success'
    );

    // Optionally provide download link
    const downloadUrl = `/api/download/${currentJobId}`;
    window.location.href = downloadUrl;
}
```

**Step 4: Add download route helper**

```javascript
// Add download function
async function downloadReframedClips(jobId) {
    try {
        const response = await fetch(`/api/download/${jobId}`);

        if (response.ok) {
            // Trigger download
            const blob = await response.blob();
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `clips_${jobId}.zip`;
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            window.URL.revokeObjectURL(url);
        }

    } catch (error) {
        console.error('Error downloading:', error);
        showNotification('Failed to download clips', 'error');
    }
}
```

**Step 5: Test manually**

1. Select multiple clips
2. Click "Next: Configure Reframe"
3. Verify selected clips are displayed
4. Choose resolutions and mode
5. Start reframe process
6. Monitor progress
7. Verify completion

**Step 6: Commit**

```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
git add templates/index.html static/css/style.css static/js/app.js
git commit -m "feat: add reframe configuration UI"
```

---

## Task 8: Implement Reframe Background Processing

**Files:**
- Modify: `main.py`
- Modify: `services/reframer.py`

**Context:** Implement the background job that processes selected clips through the reframing pipeline using edited captions.

**Step 1: Add reframe processing function**

```python
# In main.py, add this function:

def process_reframe_job(
    reframe_job_id: str,
    job_id: str,
    selected_clips: List[int],
    resolutions: List[str],
    reframe_mode: str,
    caption_enabled: bool
):
    """
    Background job to process reframing for selected clips

    Args:
        reframe_job_id: Unique ID for this reframe job
        job_id: Original job ID
        selected_clips: List of clip IDs to process
        resolutions: List of resolution formats (e.g., ['9:16', '4:5'])
        reframe_mode: 'scale_to_fit' or 'speaker_center'
        caption_enabled: Whether to include captions
    """
    from services.caption_manager import CaptionManager
    from services.reframer import VideoReframer

    caption_manager = CaptionManager()
    video_reframer = VideoReframer()

    source_video = os.path.join(config.TEMP_DIR, job_id, "video.mp4")
    output_dir = os.path.join(config.TEMP_DIR, job_id, "final")
    os.makedirs(output_dir, exist_ok=True)

    total_tasks = len(selected_clips) * len(resolutions)
    completed = 0
    results = []

    logger.info(f"Starting reframe job: {reframe_job_id}")
    logger.info(f"Processing {len(selected_clips)} clips × {len(resolutions)} resolutions")

    for clip_id in selected_clips:
        for resolution in resolutions:
            try:
                # Load edited caption if exists
                try:
                    caption_data = caption_manager.load_caption(job_id, clip_id, prefer_edited=True)
                except FileNotFoundError:
                    if caption_enabled:
                        logger.warning(f"No caption found for clip {clip_id}, skipping captions")
                        caption_data = None
                    else:
                        caption_data = None

                # Get clip info from clip_ai.json
                clip_ai_path = os.path.join(config.TEMP_DIR, job_id, "clip_ai.json")
                all_clips = load_json(clip_ai_path)
                clip_info = next((c for c in all_clips if c["id"] == clip_id), None)

                if not clip_info:
                    logger.error(f"Clip {clip_id} not found in clip_ai.json")
                    continue

                # Generate output filename
                mode_suffix = "speaker" if reframe_mode == "speaker_center" else "scale"
                caption_suffix = "cap" if caption_enabled else "nocap"
                res_suffix = resolution.replace(":", "")
                output_filename = f"clip_{clip_id:02d}_{res_suffix}_{mode_suffix}_{caption_suffix}.mp4"
                output_path = os.path.join(output_dir, output_filename)

                # Reframe the clip
                logger.info(f"Reframing clip {clip_id} to {resolution} ({reframe_mode})")

                # Extract clip segment from source video
                clip_start = clip_info["start"]
                clip_end = clip_info["end"]

                # Call reframer with caption data
                # Note: This assumes reframer.py can accept caption_data
                # Modify as needed based on actual reframer API
                video_reframer.reframe_clip(
                    input_video=source_video,
                    output_video=output_path,
                    start_time=clip_start,
                    end_time=clip_end,
                    target_format=resolution,
                    reframe_mode=reframe_mode,
                    caption_data=caption_data if caption_enabled else None
                )

                completed += 1
                progress = int((completed / total_tasks) * 100)

                # Update job status
                jobs[reframe_job_id].update({
                    'progress': progress,
                    'completed_clips': completed
                })

                results.append({
                    'clip_id': clip_id,
                    'resolution': resolution,
                    'path': output_path
                })

                logger.info(f"Completed {completed}/{total_tasks}: {output_filename}")

            except Exception as e:
                logger.error(f"Failed to reframe clip {clip_id} ({resolution}): {e}")
                completed += 1  # Still increment to avoid infinite loop

    # Mark job as completed
    jobs[reframe_job_id].update({
        'status': 'completed',
        'progress': 100,
        'completed_clips': completed,
        'results': results
    })

    logger.info(f"Reframe job {reframe_job_id} completed. Generated {len(results)} videos.")
```

**Step 2: Modify reframer to accept caption data**

```python
# In services/reframer.py, modify reframe_clip method:

def reframe_clip(
    self,
    input_video: str,
    output_video: str,
    start_time: float,
    end_time: float,
    target_format: str = "9:16",
    reframe_mode: str = "scale_to_fit",
    caption_data: Dict = None
):
    """
    Reframe a video clip with optional caption

    Args:
        input_video: Source video path
        output_video: Output video path
        start_time: Clip start time
        end_time: Clip end time
        target_format: Target aspect ratio (9:16, 4:5, 1:1)
        reframe_mode: 'scale_to_fit' or 'speaker_center'
        caption_data: Optional caption data with segments
    """
    # Existing reframing logic...
    # Then add caption rendering if caption_data is provided

    if caption_data and config.CAPTION_ENABLED:
        # Render caption using edited caption data
        # Pass caption_data['segments'] to caption renderer
        from services.caption_renderer import CaptionRenderer

        renderer = CaptionRenderer()
        renderer.render_caption(
            video_path=output_video,  # or intermediate file
            output_path=output_video,
            segments=caption_data['segments']
        )
```

**Step 3: Test manually**

1. Run the application
2. Select clips and configure reframe
3. Start processing
4. Monitor logs
5. Verify output files in `temp/{job_id}/final/`

**Step 4: Commit**

```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
git add main.py services/reframer.py
git commit -m "feat: implement background reframe processing with edited captions"
```

---

## Task 9: Add Download Endpoint

**Files:**
- Modify: `main.py`

**Context:** Add endpoint to download all reframed clips as a ZIP file.

**Step 1: Add download route**

```python
@app.route('/api/download/<job_id>', methods=['GET'])
def download_reframed_clips(job_id):
    """
    Download all reframed clips as a ZIP file

    Args:
        job_id: Job identifier

    Returns:
        ZIP file containing all videos from temp/{job_id}/final/
    """
    try:
        import zipfile
        import io

        final_dir = os.path.join(config.TEMP_DIR, job_id, "final")

        if not os.path.exists(final_dir):
            return jsonify({'error': 'No reframed clips found'}), 404

        # Create ZIP file in memory
        memory_file = io.BytesIO()
        with zipfile.ZipFile(memory_file, 'w', zipfile.ZIP_DEFLATED) as zf:
            for root, dirs, files in os.walk(final_dir):
                for file in files:
                    if file.endswith('.mp4'):
                        file_path = os.path.join(root, file)
                        arcname = os.path.basename(file_path)
                        zf.write(file_path, arcname)

        memory_file.seek(0)

        return send_file(
            memory_file,
            mimetype='application/zip',
            as_attachment=True,
            download_name=f'clips_{job_id}.zip'
        )

    except Exception as e:
        logger.error(f"Error creating download: {e}")
        return jsonify({'error': str(e)}), 500
```

**Step 2: Test manually**

1. Generate reframed clips
2. Navigate to `/api/download/{job_id}`
3. Verify ZIP file downloads
4. Extract and verify contents

**Step 3: Commit**

```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
git add main.py
git commit -m "feat: add download endpoint for reframed clips"
```

---

## Task 10: Update Caption Generator for New Format

**Files:**
- Modify: `services/caption_generator.py`

**Context:** Ensure caption generator outputs the segment format expected by the editor.

**Step 1: Verify caption output format**

```python
# In services/caption_generator.py, ensure generate_caption returns:

{
    "segments": [
        {
            "start": 0.0,
            "end": 2.5,
            "text": "Caption text here",
            "words": [...]  # Optional: word-level timestamps
        }
    ]
}
```

**Step 2: Test caption generation**

```python
# Write a quick test to verify format
def test_caption_format():
    from services.caption_generator import CaptionGenerator
    from services.caption_manager import CaptionManager

    cg = CaptionGenerator()
    cm = CaptionManager()

    # Generate caption for a test clip
    # ... (setup test data)

    # Verify format
    assert "segments" in caption_data
    assert all("start" in s and "end" in s and "text" in s for s in caption_data["segments"])
```

**Step 3: Commit if changes made**

```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
git add services/caption_generator.py
git commit -m "fix: ensure caption generator outputs expected format"
```

---

## Summary

This implementation plan adds a complete clip caption editing workflow:

1. **Caption Management Service** - CRUD for caption files
2. **Clip Video Extraction** - Individual clip videos for editor
3. **Integration** - Auto-generate captions after clip detection
4. **API Routes** - REST endpoints for clip management
5. **Frontend UI** - Clip selection, split-screen editor, reframe config
6. **Background Processing** - Batch reframing with edited captions
7. **Download** - ZIP file of final outputs

**Total estimated implementation time:** 8-12 hours

**Key files created:**
- `services/caption_manager.py`
- `services/clip_extractor.py`
- `static/css/clips.css`
- `static/css/editor.css`
- `tests/test_caption_manager.py`
- `tests/test_clip_extractor.py`

**Key files modified:**
- `main.py`
- `services/reframer.py`
- `templates/index.html`
- `static/js/app.js`
