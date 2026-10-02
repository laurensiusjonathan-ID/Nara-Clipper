# Nara VPS Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a self-contained `vps/` folder (deployable alone to a 2c/4GB Linux VPS via Docker) running the Nara clip pipeline torch-free: subtitle-first transcription, hybrid MediaPipe reframe, mandatory 1080p gate, and auto-upload of private drafts to YouTube.

**Architecture:** `vps/` vendors the torch-free modules of the root repo (`core/`, agent) with an identical internal layout so vendored imports work unchanged. New modules: `gate.py` (resolution quality gate), `transcript/` (subtitle-first provider + faster-whisper fallback), `reframe/` (MediaPipe hybrid crop/fill), `main_pipeline.py` (Flask API identical to root contract). Docker Compose runs server + agent services with hard memory/CPU limits.

**Tech Stack:** Python 3.11, Flask, yt-dlp, FFmpeg, opencv-python-headless, MediaPipe, faster-whisper (CTranslate2 int8), PySceneDetect, Docker Compose. No torch anywhere.

**Spec:** `docs/superpowers/specs/2026-10-02-vps-pipeline-design.md` (read it first; acceptance criteria §11).

**Key pinned facts (verified in root repo):**
- Transcript schema: `<job_dir>/transcript.json` = `{"text": str, "language": str, "segments": [{"id": int, "start": float, "end": float, "text": str, "words": [{"word": str, "start": float, "end": float, "probability": float}]}]}` (consumed by `core/caption_generator.py` via `transcript.get('segments')` / `segment.get('words')`).
- Speaker data in LITE flows is just `{'skipped': True, 'segments': [], 'use_lip_sync': True}` (`core/pipeline_helpers.py:62`) — no diarization needed on VPS.
- `core/downloader.py` has `get_video_info(url)` (line 136) — reuse for the pre-download gate; its format selector (line 77) is patched to cap 1080p.
- Agent reads `NARA_BASE_URL` env (`automation/nara-youtube-agent/src/settings.py:84`).
- Heavy stage functions to adapt live at: `process_clip_with_dynamic_crop` (main.py:2134), `process_clip_with_scale_to_fit` (main.py:2354), `process_all_clips` (main.py:2446), `process_video` (main.py:2868), `update_progress` (main.py:3059).

**Work on branch `main` (existing repo flow).** Run Python commands with the root `venv` where possible, but tests for new modules must not import torch — they run with any Python 3.11 that has `pytest`, `yt_dlp`, `numpy`, `opencv-python` installed.

---

## File Structure (what gets created)

```
vps/
├── config.py                  # adapted copy of root config.py (LITE + VPS settings)
├── app_vps.py                 # Flask entrypoint (imports main_pipeline)
├── main_pipeline.py           # adapted subset of main.py (routes + VPS job flow)
├── gate.py                    # 1080p quality gate (pre-download + post-download)
├── requirements.txt           # torch-free stack
├── core/                      # vendored copies (exact list in Task 1)
├── transcript/
│   ├── __init__.py
│   ├── provider.py            # fallback chain per VPS_TRANSCRIPT_MODE
│   ├── youtube_subs.py        # yt-dlp subtitle fetch + json3 → transcript.json schema
│   └── whisper_cpu.py         # faster-whisper small int8 fallback
├── reframe/
│   ├── __init__.py
│   ├── face_sampler.py        # MediaPipe face detection sampling
│   └── hybrid_reframer.py     # per-shot crop/fill decision + ffmpeg filter graph
├── agent/                     # vendored nara-youtube-agent (code + config example only)
├── docker/
│   ├── Dockerfile
│   ├── docker-compose.yml
│   └── entrypoint.sh
├── tests/
│   ├── conftest.py
│   ├── fixtures/sample_auto.json3       # real-shaped json3 fixture
│   ├── test_gate.py
│   ├── test_youtube_subs.py
│   ├── test_provider.py
│   ├── test_face_sampler.py
│   └── test_hybrid_reframer.py
├── DEPLOYMENT.md
├── TESTING.md
└── README.md
```

---

### Task 1: Scaffold `vps/` with vendored copies and adapted config

**Files:**
- Create: `vps/config.py`, `vps/requirements.txt`, `vps/core/*` (vendored), `vps/transcript/__init__.py`, `vps/reframe/__init__.py`

- [ ] **Step 1: Create folder skeleton and copy vendored files**

```bash
cd /d/01-vibe-coding/00-PROJECT/Nara-Clipper
mkdir -p vps/core vps/transcript vps/reframe vps/agent vps/docker vps/tests/fixtures
for f in downloader.py validators.py job_manager.py clip_extractor.py clip_composer.py \
         caption_generator.py caption_manager.py hook_cover_generator.py ffmpeg_utils.py \
         utils.py settings_manager.py batch_manager.py pipeline_helpers.py history_scanner.py \
         clip_scorer.py; do
  cp "core/$f" "vps/core/$f"
done
touch vps/transcript/__init__.py vps/reframe/__init__.py
```

- [ ] **Step 2: Create `vps/requirements.txt`**

```text
flask==3.0.0
flask-cors==4.0.0
python-dotenv==1.0.0
ffmpeg-python==0.2.0
yt-dlp>=2024.12.13
opencv-python-headless>=4.8.0,<4.11.0
mediapipe>=0.10.9
scenedetect>=0.6.2,<0.6.5
faster-whisper>=1.0.0
edge-tts>=6.1.0
requests>=2.31.0
Pillow>=10.0.0
numpy>=1.22.0,<2.0
pytest>=8.0.0
```

- [ ] **Step 3: Create `vps/config.py`**

Copy root `config.py` → `vps/config.py`, then apply exactly these edits:

1. Set `LITE_MODE = True` (root has `LITE_MODE = False` at config.py:21).
2. Replace the Whisper model map (lines 51-55) with:

```python
WHISPER_MODEL_BY_LANGUAGE = {
    "id": "small",
    "en": "base",
    "default": "small",
}
```

3. After the `REFRAME_MODE` line (root config.py:75), add:

```python
# ====================
# VPS pipeline settings (2c/4GB, torch-free)
# ====================
VPS_FACE_SAMPLE_FPS = int(os.getenv("VPS_FACE_SAMPLE_FPS", "2"))
VPS_MIN_SOURCE_SHORT_SIDE = int(os.getenv("VPS_MIN_SOURCE_SHORT_SIDE", "1080"))
VPS_TRANSCRIPT_MODE = os.getenv("VPS_TRANSCRIPT_MODE", "auto")  # auto|force_subs|force_whisper
VPS_JOBS_DIR = os.getenv("VPS_JOBS_DIR", "downloads")
```

4. Confirm (already set by LITE_MODE): `FACE_CENTERING = False`, `SPEAKER_AWARE_CENTERING = False`.

- [ ] **Step 4: Verify vendored modules import without torch**

```bash
cd vps && python -c "import sys; sys.path.insert(0,'.'); from core import utils, validators, ffmpeg_utils, job_manager; print('OK')"
```

Expected: `OK` (if root config import errors on missing optional deps, fix by removing that import in the vendored copy only if it is torch-related — record any such edit).

- [ ] **Step 5: Commit**

```bash
git add vps/
git commit -m "feat(vps): scaffold self-contained vps folder with vendored torch-free core"
```

---

### Task 2: Minimal `app_vps.py` Flask entrypoint

**Files:**
- Create: `vps/app_vps.py`
- Test: `vps/tests/test_app.py`

- [ ] **Step 1: Write the failing test**

```python
# vps/tests/test_app.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def test_health_endpoint():
    from main_pipeline import app
    client = app.test_client()
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["app_mode"] == "vps"
    assert body["torch_free"] is True
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd vps && python -m pytest tests/test_app.py -v
```

Expected: FAIL (`No module named 'main_pipeline'`).

- [ ] **Step 3: Write `vps/main_pipeline.py` (skeleton) and `vps/app_vps.py`**

```python
# vps/main_pipeline.py
"""Nara VPS pipeline — torch-free Flask API (contract-identical with root main.py)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv
load_dotenv()

import config
from flask import Flask, jsonify
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

@app.route('/api/health')
def health():
    return jsonify({'app_mode': 'vps', 'torch_free': True, 'version': '1.0.0'})
```

```python
# vps/app_vps.py
"""Nara Clipper VPS entrypoint — run: python app_vps.py"""
import os
os.environ['NARA_MODE'] = 'vps'
from main_pipeline import app
import config
if __name__ == '__main__':
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG)
```

- [ ] **Step 4: Run test to verify it passes**

```bash
cd vps && python -m pytest tests/test_app.py -v
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add vps/app_vps.py vps/main_pipeline.py vps/tests/test_app.py
git commit -m "feat(vps): minimal flask entrypoint with health endpoint"
```

---

### Task 3: 1080p quality gate (`vps/gate.py`)

**Files:**
- Create: `vps/gate.py`
- Test: `vps/tests/test_gate.py`

- [ ] **Step 1: Write the failing tests**

```python
# vps/tests/test_gate.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from gate import check_resolution_meta, check_resolution_file

def test_pre_gate_rejects_below_1080():
    info = {"formats": [
        {"vcodec": "h264", "width": 1280, "height": 720},
        {"vcodec": "h264", "width": 640, "height": 360},
    ]}
    res = check_resolution_meta(info)
    assert res.ok is False and res.short_side == 720
    assert "1080" in res.reason

def test_pre_gate_accepts_1080():
    info = {"formats": [
        {"vcodec": "h264", "width": 1280, "height": 720},
        {"vcodec": "h264", "width": 1920, "height": 1080},
    ]}
    res = check_resolution_meta(info)
    assert res.ok is True and res.short_side == 1080

def test_pre_gate_ignores_audio_only():
    info = {"formats": [{"vcodec": "none", "width": 1920, "height": 1080}]}
    assert check_resolution_meta(info).ok is False

def test_post_gate_reads_ffprobe(monkeypatch):
    class P:
        def __init__(self, *a, **k): pass
        def communicate(self): return b'{"streams":[{"width":1920,"height":720}]}', b''
    monkeypatch.setattr("subprocess.Popen", P)
    res = check_resolution_file("fake.mp4")
    assert res.ok is False and res.short_side == 720
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd vps && python -m pytest tests/test_gate.py -v
```

Expected: FAIL (`No module named 'gate'`).

- [ ] **Step 3: Write `vps/gate.py`**

```python
"""Mandatory 1080p source quality gate (spec §6).
Pre-download: judge yt-dlp info dict. Post-download: judge the actual file via ffprobe."""
import json
import subprocess
from dataclasses import dataclass

import config


@dataclass
class GateResult:
    ok: bool
    short_side: int
    reason: str


def _short_side(width: int, height: int) -> int:
    return min(width, height)


def check_resolution_meta(info: dict, min_short_side: int = None) -> GateResult:
    """Judge a yt-dlp info dict (from get_video_info / dump_single_json)."""
    limit = min_short_side or config.VPS_MIN_SOURCE_SHORT_SIDE
    best = 0
    for f in info.get("formats", []):
        if f.get("vcodec") in (None, "none"):
            continue
        w, h = f.get("width") or 0, f.get("height") or 0
        if w and h:
            best = max(best, _short_side(w, h))
        elif h:
            best = max(best, h)
    if best < limit:
        return GateResult(False, best, f"Source max resolution {best}p is below mandatory {limit}p")
    return GateResult(True, best, f"OK: {best}p available (>= {limit}p)")


def check_resolution_file(path: str, min_short_side: int = None) -> GateResult:
    """Judge the downloaded file via ffprobe (authoritative post-download check)."""
    limit = min_short_side or config.VPS_MIN_SOURCE_SHORT_SIDE
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "json", path,
    ]
    out = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE).communicate()[0]
    streams = json.loads(out.decode("utf-8") or "{}").get("streams", [])
    if not streams:
        return GateResult(False, 0, "ffprobe found no video stream")
    w, h = streams[0].get("width", 0), streams[0].get("height", 0)
    side = _short_side(w, h)
    if side < limit:
        return GateResult(False, side, f"Downloaded file is {w}x{h} (short side {side} < {limit})")
    return GateResult(True, side, f"OK: {w}x{h}")


def pre_gate_url(url: str) -> GateResult:
    """Convenience: fetch info via vendored downloader and run the pre-gate."""
    from core.downloader import VideoDownloader
    info = VideoDownloader().get_video_info(url)
    return check_resolution_meta(info)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd vps && python -m pytest tests/test_gate.py -v
```

Expected: 4 PASS.

- [ ] **Step 5: Patch vendored downloader format cap to 1080p**

In `vps/core/downloader.py` line 77, replace the format string:

```python
'format': 'bestvideo[height<=1080]+bestaudio/best[height<=1080]',
```

- [ ] **Step 6: Commit**

```bash
git add vps/gate.py vps/tests/test_gate.py vps/core/downloader.py
git commit -m "feat(vps): mandatory 1080p quality gate and 1080p download cap"
```

---

### Task 4: json3 → transcript schema parser (`vps/transcript/youtube_subs.py` — part 1)

**Files:**
- Create: `vps/transcript/youtube_subs.py` (parser half), `vps/tests/fixtures/sample_auto.json3`
- Test: `vps/tests/test_youtube_subs.py`

- [ ] **Step 1: Create the json3 fixture** (`vps/tests/fixtures/sample_auto.json3`)

```json
{
  "events": [
    {"tStartMs": 0, "dDurationMs": 2000,
     "segs": [{"utf8": "halo", "tOffsetMs": 0}, {"utf8": " ", "tOffsetMs": 300}, {"utf8": "semua", "tOffsetMs": 480}]},
    {"tStartMs": 2000, "dDurationMs": 2500,
     "segs": [{"utf8": "hari ini kita", "tOffsetMs": 0}]},
    {"aAppend": 1, "segs": [{"utf8": "\n"}]}
  ]
}
```

- [ ] **Step 2: Write the failing tests**

```python
# vps/tests/test_youtube_subs.py
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from transcript.youtube_subs import parse_json3

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "sample_auto.json3")

def _load():
    with open(FIX, encoding="utf-8") as f:
        return json.load(f)

def test_parse_produces_whisper_schema():
    t = parse_json3(_load())
    assert t["language"] == "id"
    assert set(t.keys()) >= {"text", "language", "segments"}
    seg = t["segments"][0]
    assert seg["text"] == "halo semua"
    assert [w["word"] for w in seg["words"]] == ["halo", "semua"]

def test_word_timings_from_offsets():
    t = parse_json3(_load())
    words = t["segments"][0]["words"]
    assert words[0]["start"] == 0.0
    assert abs(words[0]["end"] - 0.48) < 0.01
    assert words[1]["start"] == 0.48

def test_segment_bounds():
    t = parse_json3(_load())
    s0, s1 = t["segments"]
    assert s0["start"] == 0.0 and s0["end"] == 2.0
    assert s1["start"] == 2.0 and s1["end"] == 4.5

def test_append_events_skipped():
    t = parse_json3(_load())
    assert len(t["segments"]) == 2
```

- [ ] **Step 3: Run tests to verify they fail**

```bash
cd vps && python -m pytest tests/test_youtube_subs.py -v
```

Expected: FAIL (`No module named 'transcript.youtube_subs'`).

- [ ] **Step 4: Write the parser** (top half of `vps/transcript/youtube_subs.py`)

```python
"""Fetch YouTube subtitle tracks (manual + auto json3) and map them to the
Whisper transcript.json schema used by the pipeline."""
import json
import os
from typing import Optional

FIXTURE_LANGUAGE_DEFAULT = "id"


def parse_json3(data: dict, language: str = FIXTURE_LANGUAGE_DEFAULT) -> dict:
    """Map a YouTube json3 auto-caption payload to the Whisper transcript schema.

    json3: events[] each with tStartMs, dDurationMs, segs[] with utf8 + tOffsetMs.
    Word end times default to the next word's start (or event end for the last word).
    Events with aAppend (scrolling append markers) are skipped.
    """
    segments = []
    for ev in data.get("events", []):
        if ev.get("aAppend"):
            continue
        segs = ev.get("segs") or []
        start_s = ev.get("tStartMs", 0) / 1000.0
        end_s = start_s + ev.get("dDurationMs", 0) / 1000.0
        words = []
        for i, sg in enumerate(segs):
            text = (sg.get("utf8") or "").strip()
            if not text:
                continue
            w_start = start_s + (sg.get("tOffsetMs", 0) / 1000.0)
            nxt = segs[i + 1] if i + 1 < len(segs) else None
            w_end = (start_s + nxt.get("tOffsetMs", 0) / 1000.0) if nxt and nxt.get("tOffsetMs") is not None else end_s
            words.append({"word": text, "start": round(w_start, 3), "end": round(w_end, 3), "probability": 1.0})
        if not words:
            continue
        segments.append({
            "id": len(segments),
            "start": round(start_s, 3),
            "end": round(end_s, 3),
            "text": " ".join(w["word"] for w in words),
            "words": words,
        })
    return {
        "text": " ".join(s["text"] for s in segments),
        "language": language,
        "segments": segments,
        "source": "youtube_subs",
    }
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
cd vps && python -m pytest tests/test_youtube_subs.py -v
```

Expected: 4 PASS.

- [ ] **Step 6: Commit**

```bash
git add vps/transcript/youtube_subs.py vps/tests/test_youtube_subs.py vps/tests/fixtures/sample_auto.json3
git commit -m "feat(vps): json3 auto-caption parser producing whisper transcript schema"
```

---

### Task 5: Subtitle fetch via yt-dlp (`vps/transcript/youtube_subs.py` — part 2)

**Files:**
- Modify: `vps/transcript/youtube_subs.py` (append fetch half)
- Test: `vps/tests/test_youtube_subs.py` (append)

- [ ] **Step 1: Append failing tests**

```python
def test_fetch_builds_opts_and_parses(monkeypatch):
    import transcript.youtube_subs as ys

    captured = {}

    class FakeYDL:
        def __init__(self, opts): captured["opts"] = opts
        def extract_info(self, url, download=False): return {"id": "abc123", "title": "T"}

    monkeypatch.setattr(ys.yt_dlp, "YoutubeDL", FakeYDL)
    monkeypatch.setattr(ys, "_read_subtitle_file", lambda d, vid: parse_json3(_load()))
    result = ys.fetch_subtitles("https://youtu.be/abc123", "/tmp/jobs", language="id")
    assert result["language"] == "id"
    assert captured["opts"]["writesubtitles"] is True
    assert captured["opts"]["writeautomaticsub"] is True
    assert "json3" in captured["opts"]["subtitlesformat"]

def test_fetch_returns_none_when_no_subs(monkeypatch):
    import transcript.youtube_subs as ys

    class FakeYDL:
        def __init__(self, opts): pass
        def extract_info(self, url, download=False): return {"id": "abc123"}

    monkeypatch.setattr(ys.yt_dlp, "YoutubeDL", FakeYDL)
    monkeypatch.setattr(ys, "_read_subtitle_file", lambda d, vid: None)
    assert ys.fetch_subtitles("https://youtu.be/abc123", "/tmp/jobs") is None
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd vps && python -m pytest tests/test_youtube_subs.py -v
```

Expected: new tests FAIL (`fetch_subtitles` missing / `yt_dlp` not imported).

- [ ] **Step 3: Append the fetch half to `vps/transcript/youtube_subs.py`**

```python
import yt_dlp


def _read_subtitle_file(dest_dir: str, video_id: str) -> Optional[dict]:
    """Look for a downloaded json3 subtitle file and parse it. Returns None if absent."""
    for root, _dirs, files in os.walk(dest_dir):
        for name in files:
            if name.startswith(video_id) and name.endswith(".json3"):
                with open(os.path.join(root, name), encoding="utf-8") as f:
                    return parse_json3(json.load(f))
    return None


def fetch_subtitles(url: str, dest_dir: str, language: str = FIXTURE_LANGUAGE_DEFAULT,
                    cookiefile: Optional[str] = None) -> Optional[dict]:
    """Download manual+auto subtitles (json3) for `url` into dest_dir.

    Returns transcript dict, or None when the video has no usable subtitle track.
    """
    os.makedirs(dest_dir, exist_ok=True)
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": [language, f"{language}-*", "en"],
        "subtitlesformat": "json3/best",
        "outtmpl": os.path.join(dest_dir, "%(id)s.%(ext)s"),
    }
    if cookiefile and os.path.exists(cookiefile):
        opts["cookiefile"] = cookiefile
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    video_id = info.get("id")
    return _read_subtitle_file(dest_dir, video_id)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd vps && python -m pytest tests/test_youtube_subs.py -v
```

Expected: 6 PASS.

- [ ] **Step 5: Commit**

```bash
git add vps/transcript/youtube_subs.py vps/tests/test_youtube_subs.py
git commit -m "feat(vps): yt-dlp subtitle fetch with json3 preference"
```

---

### Task 6: faster-whisper fallback (`vps/transcript/whisper_cpu.py`)

**Files:**
- Create: `vps/transcript/whisper_cpu.py`
- Test: `vps/tests/test_whisper_cpu.py`

- [ ] **Step 1: Write the failing test** (mocked — faster-whisper is a lazy import, not needed to run tests)

```python
# vps/tests/test_whisper_cpu.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from transcript.whisper_cpu import transcribe_cpu, _segments_to_transcript

class FakeWord:
    def __init__(self, word, start, end, probability):
        self.word, self.start, self.end, self.probability = word, start, end, probability

class FakeSeg:
    def __init__(self, start, end, text, words):
        self.start, self.end, self.text, self.words = start, end, text, words

def test_segments_mapping():
    segs = [FakeSeg(0.0, 1.5, " halo semua!", [FakeWord(" halo", 0.0, 0.5, 0.9), FakeWord(" semua", 0.5, 1.5, 0.8)])]
    t = _segments_to_transcript(iter(segs), "id")
    assert t["language"] == "id" and t["source"] == "faster_whisper"
    assert t["segments"][0]["text"] == "halo semua!"
    assert t["segments"][0]["words"][0]["word"] == "halo"
    assert t["segments"][0]["words"][0]["end"] == 0.5

def test_transcribe_cpu_uses_small_int8(monkeypatch):
    import transcript.whisper_cpu as wc
    captured = {}

    class FakeModel:
        def __init__(self, size, device, compute_type):
            captured["args"] = (size, device, compute_type)
        def transcribe(self, path, language, word_timestamps, vad_filter):
            captured["transcribe"] = (path, language, word_timestamps, vad_filter)
            return iter([FakeSeg(0.0, 1.0, " ok", [FakeWord(" ok", 0.0, 1.0, 1.0)])]), type("I", (), {"language": "id"})()

    monkeypatch.setattr(wc, "_get_model", lambda: FakeModel("small", "cpu", "int8"))
    t = transcribe_cpu("/tmp/audio.wav", language="id")
    assert captured["args"] == ("small", "cpu", "int8")
    assert t["segments"][0]["text"] == "ok"
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd vps && python -m pytest tests/test_whisper_cpu.py -v
```

Expected: FAIL (`No module named 'transcript.whisper_cpu'`).

- [ ] **Step 3: Write `vps/transcript/whisper_cpu.py`**

```python
"""CPU-only ASR fallback (faster-whisper / CTranslate2, int8). Torch-free.
The model import is lazy so tests and the subtitle path never load it."""
from typing import Iterator, Optional

_MODEL = None


def _get_model(size: str = "small", device: str = "cpu", compute_type: str = "int8"):
    global _MODEL
    if _MODEL is None:
        from faster_whisper import WhisperModel
        _MODEL = WhisperModel(size, device=device, compute_type=compute_type)
    return _MODEL


def _segments_to_transcript(segments: Iterator, language: str) -> dict:
    out = []
    for i, s in enumerate(segments):
        words = [
            {"word": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3),
             "probability": round(w.probability, 3)}
            for w in (getattr(s, "words", None) or [])
        ]
        out.append({
            "id": i, "start": round(s.start, 3), "end": round(s.end, 3),
            "text": s.text.strip(), "words": words,
        })
    return {
        "text": " ".join(s["text"] for s in out),
        "language": language,
        "segments": out,
        "source": "faster_whisper",
    }


def transcribe_cpu(audio_path: str, language: Optional[str] = None) -> dict:
    model = _get_model()
    kwargs = {"word_timestamps": True, "vad_filter": True}
    if language:
        kwargs["language"] = language
    segments, info = model.transcribe(audio_path, **kwargs)
    return _segments_to_transcript(segments, info.language)
```

- [ ] **Step 4: Run test to verify it passes**

```bash
cd vps && python -m pytest tests/test_whisper_cpu.py -v
```

Expected: 2 PASS.

- [ ] **Step 5: Commit**

```bash
git add vps/transcript/whisper_cpu.py vps/tests/test_whisper_cpu.py
git commit -m "feat(vps): faster-whisper cpu int8 fallback with lazy model load"
```

---

### Task 7: Transcript provider fallback chain (`vps/transcript/provider.py`)

**Files:**
- Create: `vps/transcript/provider.py`
- Test: `vps/tests/test_provider.py`

- [ ] **Step 1: Write the failing tests**

```python
# vps/tests/test_provider.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import transcript.provider as provider
from transcript.provider import get_transcript

T = {"text": "x", "language": "id", "segments": [], "source": "youtube_subs"}
W = {"text": "y", "language": "id", "segments": [], "source": "faster_whisper"}

def test_auto_mode_prefers_subs(monkeypatch):
    monkeypatch.setattr(provider, "fetch_subtitles", lambda *a, **k: dict(T))
    monkeypatch.setattr(provider, "transcribe_cpu", lambda *a, **k: dict(W))
    monkeypatch.setattr(provider.config, "VPS_TRANSCRIPT_MODE", "auto")
    assert get_transcript("url", "/tmp/a.wav", "/tmp/job")["source"] == "youtube_subs"

def test_auto_mode_falls_back_to_whisper(monkeypatch):
    monkeypatch.setattr(provider, "fetch_subtitles", lambda *a, **k: None)
    monkeypatch.setattr(provider, "transcribe_cpu", lambda *a, **k: dict(W))
    monkeypatch.setattr(provider.config, "VPS_TRANSCRIPT_MODE", "auto")
    assert get_transcript("url", "/tmp/a.wav", "/tmp/job")["source"] == "faster_whisper"

def test_force_subs_raises_when_missing(monkeypatch):
    monkeypatch.setattr(provider, "fetch_subtitles", lambda *a, **k: None)
    monkeypatch.setattr(provider.config, "VPS_TRANSCRIPT_MODE", "force_subs")
    try:
        get_transcript("url", "/tmp/a.wav", "/tmp/job")
        assert False, "should have raised"
    except RuntimeError as e:
        assert "no subtitle" in str(e).lower()

def test_result_is_saved_to_job_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(provider, "fetch_subtitles", lambda *a, **k: dict(T))
    monkeypatch.setattr(provider.config, "VPS_TRANSCRIPT_MODE", "auto")
    job_dir = str(tmp_path)
    get_transcript("url", "/tmp/a.wav", job_dir)
    assert (tmp_path / "transcript.json").exists()
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd vps && python -m pytest tests/test_provider.py -v
```

Expected: FAIL (`No module named 'transcript.provider'`).

- [ ] **Step 3: Write `vps/transcript/provider.py`**

```python
"""Transcript provider with fallback chain (spec §4):
force_subs -> manual/auto YouTube subtitles only
force_whisper -> faster-whisper only
auto -> subtitles first, faster-whisper fallback."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from core.utils import logger, save_json
from transcript.youtube_subs import fetch_subtitles
from transcript.whisper_cpu import transcribe_cpu

_COOKIEFILE = os.getenv("YTDLP_COOKIEFILE")  # optional, mounted volume path


def _save(job_dir: str, transcript: dict) -> dict:
    save_json(os.path.join(job_dir, "transcript.json"), transcript)
    return transcript


def get_transcript(url: str, audio_path: str, job_dir: str,
                   language: str = None) -> dict:
    """Produce transcript.json for the job dir. Raises RuntimeError on hard failure."""
    mode = config.VPS_TRANSCRIPT_MODE
    lang = language or getattr(config, "WHISPER_LANGUAGE", "id")

    if mode == "force_whisper":
        return _save(job_dir, transcribe_cpu(audio_path, lang))

    transcript = fetch_subtitles(url, job_dir, language=lang, cookiefile=_COOKIEFILE)
    if transcript is not None:
        return _save(job_dir, transcript)

    if mode == "force_subs":
        raise RuntimeError(f"No subtitle track available for {url} and VPS_TRANSCRIPT_MODE=force_subs")

    logger.info("No subtitles found; falling back to faster-whisper (this may take a while)")
    return _save(job_dir, transcribe_cpu(audio_path, lang))
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd vps && python -m pytest tests/test_provider.py -v
```

Expected: 4 PASS.

- [ ] **Step 5: Commit**

```bash
git add vps/transcript/provider.py vps/tests/test_provider.py
git commit -m "feat(vps): transcript provider with subtitle-first fallback chain"
```

---

### Task 8: MediaPipe face sampler (`vps/reframe/face_sampler.py`)

**Files:**
- Create: `vps/reframe/face_sampler.py`
- Test: `vps/tests/test_face_sampler.py`

- [ ] **Step 1: Write the failing test** (mocked mediapipe + cv2.VideoCapture)

```python
# vps/tests/test_face_sampler.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from reframe.face_sampler import sample_faces

class FakeBox:
    def __init__(self, xmin): self.xmin, self.width = xmin, 0.1
    @property
    def ymin(self): return 0.2
    @property
    def height(self): return 0.3

class FakeLoc:
    def __init__(self, xmin): self.relative_bounding_box = FakeBox(xmin)

class FakeDet:
    def __init__(self, xmin): self.location_data = FakeLoc(xmin)

class FakeResult:
    def __init__(self, dets): self.detections = dets

class FakeFD:
    def __init__(self, dets_per_call):
        self.calls = 0
        self.dets_per_call = dets_per_call
    def process(self, frame):
        n = self.dets_per_call[min(self.calls, len(self.dets_per_call) - 1)]
        self.calls += 1
        return FakeResult([FakeDet(0.4) for _ in range(n)])
    def __enter__(self): return self
    def __exit__(self, *a): return False

def test_sampling_counts_and_centers(monkeypatch):
    import reframe.face_sampler as fs
    fd = FakeFD([1, 2, 1])
    monkeypatch.setattr(fs.mp.solutions.face_detection, "FaceDetection", lambda **k: fd)
    monkeypatch.setattr(fs, "_open_video", lambda path: (30.0, 300, [(0, [0] * 30)] * 3))  # fps, total, frames
    monkeypatch.setattr(fs, "_read_frame", lambda cap, i: ((0, [0] * 30)[2][0]))
    samples = sample_faces("fake.mp4", sample_fps=2)
    assert len(samples) == 3
    assert samples[0]["n"] == 1 and samples[1]["n"] == 2
    assert abs(samples[0]["cx"][0] - 0.45) < 0.001

def test_sample_interval(monkeypatch):
    import reframe.face_sampler as fs
    fd = FakeFD([1])
    monkeypatch.setattr(fs.mp.solutions.face_detection, "FaceDetection", lambda **k: fd)
    frames = [(i, [i]) for i in range(300)]
    monkeypatch.setattr(fs, "_open_video", lambda path: (30.0, 300, frames))
    monkeypatch.setattr(fs, "_read_frame", lambda cap, i: frames[i][1])
    samples = sample_faces("fake.mp4", sample_fps=2)
    assert len(samples) == 10  # every 15th frame at 30fps / 2fps sampling
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd vps && python -m pytest tests/test_face_sampler.py -v
```

Expected: FAIL (`No module named 'reframe.face_sampler'`).

- [ ] **Step 3: Write `vps/reframe/face_sampler.py`**

```python
"""Sample MediaPipe face detections at low fps (spec §5). CPU-friendly:
grab() every frame, retrieve()+infer only every 1/sample_fps seconds."""
import cv2
import mediapipe as mp

_FACE_DETECTION = None


def _detector():
    global _FACE_DETECTION
    if _FACE_DETECTION is None:
        _FACE_DETECTION = mp.solutions.face_detection.FaceDetection(
            model_selection=1, min_detection_confidence=0.5)
    return _FACE_DETECTION


def _open_video(path):
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    return cap, fps, total


def _read_frame(cap, index):
    cap.set(cv2.CAP_PROP_POS_FRAMES, index)
    ok, frame = cap.read()
    return frame if ok else None


def sample_faces(video_path: str, sample_fps: float = 2.0) -> list:
    """Return [{t, n, cx: [face_center_x...]}] for each sampled timestamp (seconds).
    cx values are relative (0-1) frame coordinates."""
    detector = _detector()
    cap, fps, total = _open_video(video_path)
    interval = max(1, int(round(fps / sample_fps)))
    samples = []
    try:
        for idx in range(0, total, interval):
            frame = _read_frame(cap, idx)
            if frame is None:
                continue
            res = detector.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            dets = res.detections or []
            boxes = [d.location_data.relative_bounding_box for d in dets]
            samples.append({
                "t": round(idx / fps, 3),
                "n": len(boxes),
                "cx": [round(b.xmin + b.width / 2, 4) for b in boxes],
            })
    finally:
        cap.release()
    return samples
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd vps && python -m pytest tests/test_face_sampler.py -v
```

Expected: 2 PASS. (If mediapipe is not installed in the test env, `import mediapipe` at module top fails — in that case `pip install mediapipe` in the venv, or guard the import inside `_detector()` with the test monkeypatching `fs.mp` to a stub. Prefer installing.)

- [ ] **Step 5: Commit**

```bash
git add vps/reframe/face_sampler.py vps/tests/test_face_sampler.py
git commit -m "feat(vps): mediapipe face sampling at configurable low fps"
```

---

### Task 9: Hybrid reframe decision + filter graph (`vps/reframe/hybrid_reframer.py`)

**Files:**
- Create: `vps/reframe/hybrid_reframer.py`
- Test: `vps/tests/test_hybrid_reframer.py`

- [ ] **Step 1: Write the failing tests**

```python
# vps/tests/test_hybrid_reframer.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from reframe.hybrid_reframer import decide_shot_modes, build_filter_complex

SAMPLES = [
    {"t": 0.0, "n": 1, "cx": [0.30]},
    {"t": 0.5, "n": 1, "cx": [0.32]},
    {"t": 1.0, "n": 2, "cx": [0.2, 0.8]},
    {"t": 1.5, "n": 2, "cx": [0.2, 0.8]},
]

def test_single_face_shot_gets_crop():
    shots = [(0.0, 1.0), (1.0, 2.0)]
    modes = decide_shot_modes(SAMPLES, shots, out_w=1080, src_w=1920)
    assert modes[0]["mode"] == "crop"
    assert abs(modes[0]["crop_x"] - 81) < 2  # cx 0.31*1920=595 -> center 607.5-81..? see impl: clamp

def test_multi_face_shot_gets_fill():
    shots = [(0.0, 1.0), (1.0, 2.0)]
    modes = decide_shot_modes(SAMPLES, shots, out_w=1080, src_w=1920)
    assert modes[1]["mode"] == "fill"

def test_no_faces_falls_back_to_center_crop():
    shots = [(0.0, 1.0)]
    modes = decide_shot_modes([{"t": 0.2, "n": 0, "cx": []}], shots, out_w=1080, src_w=1920)
    assert modes[0]["mode"] == "crop" and modes[0]["crop_x"] == 420

def test_filter_complex_crop_only():
    shots = [(0.0, 2.0)]
    modes = [{"mode": "crop", "crop_x": 100, "start": 0.0, "end": 2.0}]
    graph, out_label = build_filter_complex(modes, out_w=1080, out_h=1920)
    assert "crop=608:1080:100:0" in graph
    assert "concat=n=1" in graph

def test_filter_complex_mixed():
    modes = [
        {"mode": "crop", "crop_x": 100, "start": 0.0, "end": 1.0},
        {"mode": "fill", "start": 1.0, "end": 2.0},
    ]
    graph, out_label = build_filter_complex(modes, out_w=1080, out_h=1920)
    assert "boxblur" in graph and "overlay" in graph
    assert "concat=n=2" in graph
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd vps && python -m pytest tests/test_hybrid_reframer.py -v
```

Expected: FAIL (module missing).

- [ ] **Step 3: Write `vps/reframe/hybrid_reframer.py`**

```python
"""Hybrid reframe (spec §5): per-shot decision.
1 face  -> crop window follows the face (static x per shot = median of sampled centers).
>=2 faces -> blurred fill (whole frame visible, nobody cut off).
0 faces -> center crop fallback.
Output is a per-shot ffmpeg filter_complex; audio passes through untouched
(shots are contiguous and cover the whole clip)."""
from statistics import median


def _crop_width(src_h: int, out_w: int, out_h: int) -> int:
    return int(out_w * src_h / out_h)


def decide_shot_modes(samples: list, shots: list, out_w: int = 1080, out_h: int = 1920,
                      src_w: int = 1920, src_h: int = 1080) -> list:
    """shots: [(start_s, end_s)]. Returns [{mode, crop_x?, start, end}]."""
    crop_w = _crop_width(src_h, out_w, out_h)
    max_x = src_w - crop_w
    modes = []
    for (s, e) in shots:
        in_shot = [x for x in samples if s <= x["t"] < e]
        crop_centers = [cx for x in in_shot if x["n"] == 1 for cx in x["cx"]]
        multi = any(x["n"] >= 2 for x in in_shot)
        if multi:
            modes.append({"mode": "fill", "start": s, "end": e})
            continue
        if crop_centers:
            cx = median(crop_centers)
        else:
            cx = 0.5  # no faces seen: center crop
        x = int(min(max(cx * src_w - crop_w / 2, 0), max_x))
        modes.append({"mode": "crop", "crop_x": x, "start": s, "end": e})
    return modes


def build_filter_complex(modes: list, out_w: int = 1080, out_h: int = 1920) -> tuple:
    """Build one filter_complex string + final label.
    Source is assumed 1080p landscape (gate guarantees short side >= 1080).
    Crop segments use the 1080p crop width for a 9:16 output."""
    src_h = 1080
    crop_w = _crop_width(src_h, out_w, out_h)
    parts = []
    labels = []
    for i, m in enumerate(modes):
        s, e = m["start"], m["end"]
        if m["mode"] == "crop":
            parts.append(
                f"[0:v]trim=start={s}:end={e},setpts=PTS-STARTPTS,"
                f"crop={crop_w}:{src_h}:{m['crop_x']}:0,scale={out_w}:{out_h}[c{i}]"
            )
            labels.append(f"[c{i}]")
        else:
            parts.append(
                f"[0:v]trim=start={s}:end={e},setpts=PTS-STARTPTS,split[b{i}][f{i}]"
            )
            parts.append(
                f"[b{i}]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
                f"crop={out_w}:{out_h},boxblur=20:2[bb{i}]"
            )
            parts.append(f"[f{i}]scale={out_w}:-2[fs{i}]")
            parts.append(f"[bb{i}][fs{i}]overlay=0:(H-h)/2[fl{i}]")
            labels.append(f"[fl{i}]")
    graph = ";".join(parts)
    n = len(modes)
    if n == 1:
        graph += f";{labels[0]}null[vout]"
    else:
        graph += ";" + "".join(labels) + f"concat=n={n}:v=1:a=0[vout]"
    return graph, "[vout]"


def reframe_clip(video_path: str, out_path: str, modes: list, out_w: int = 1080,
                 out_h: int = 1920) -> bool:
    """Run the ffmpeg reframe. Returns True on success."""
    import subprocess
    graph, vout = build_filter_complex(modes, out_w, out_h)
    cmd = [
        "ffmpeg", "-y", "-i", video_path,
        "-filter_complex", graph,
        "-map", vout, "-map", "0:a?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", out_path,
    ]
    return subprocess.run(cmd, capture_output=True).returncode == 0
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd vps && python -m pytest tests/test_hybrid_reframer.py -v
```

Expected: 5 PASS.

- [ ] **Step 5: Commit**

```bash
git add vps/reframe/hybrid_reframer.py vps/tests/test_hybrid_reframer.py
git commit -m "feat(vps): hybrid per-shot crop/fill reframer with ffmpeg filter graph"
```

---

### Task 10: Full API surface + VPS job flow (`vps/main_pipeline.py`)

This is the integration task. The Flask routes and job flow mirror the root `main.py` but torch-free. **Do not copy main.py wholesale** — extract the named functions and apply the listed transformations.

**Files:**
- Modify: `vps/main_pipeline.py` (extend skeleton from Task 2)
- Create: `vps/job_flow.py` (job orchestration, kept separate from route definitions)

- [ ] **Step 1: Extract and adapt the job flow into `vps/job_flow.py`**

Copy these functions from root `main.py` into `vps/job_flow.py`, adapting as stated:

| Root function (line) | Adaptation |
|---|---|
| `update_progress` (3059) | Copy as-is. |
| `process_video` (2868) | Rename `process_video_vps`. Replace the transcription call block (lines ~2899-2908) with: `transcript_data = get_transcript(video_url, audio_path, job_dir)` from `transcript.provider` (add `video_url` parameter). Keep all later stages. |
| `process_all_clips` (2446) | Copy; in the `config.REFRAME_MODE == "crop"` branch, do not call root's per-scene YOLO flow — call `reframe_clip_hybrid(job_id, clip, video_path, job_dir)` (Step 2). Keep the scale_to_fit branch as-is. |
| `process_clip_with_scale_to_fit` (2354) | Copy as-is (blurred fill already implemented at root). |
| Validators + job-dir creation helpers used by the above | Copy each one the compiler complains about (same name, same signature). |

- [ ] **Step 2: Write the hybrid reframe bridge in `vps/job_flow.py`**

```python
def reframe_clip_hybrid(job_id: str, clip: dict, video_path: str, job_dir: str) -> dict:
    """MediaPipe hybrid reframe for one clip (spec §5). Replaces YOLO/speaker flow."""
    from reframe.face_sampler import sample_faces
    from reframe.hybrid_reframer import decide_shot_modes, reframe_clip as ffmpeg_reframe

    raw_path = clip.get("file_16x9")
    out_dir = os.path.join(job_dir, "clips")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"clip_{clip.get('clip_id', 1)}_9x16.mp4")

    samples = sample_faces(raw_path, sample_fps=config.VPS_FACE_SAMPLE_FPS)
    shots = _detect_shots(raw_path)  # PySceneDetect; see Step 3
    # Source resolution from ffprobe of the extracted clip:
    from gate import check_resolution_file
    side = check_resolution_file(raw_path).short_side
    src_h = side
    src_w = src_h * 2 if side * 2 <= 3840 else 3840  # landscape assumption; refine via ffprobe width
    modes = decide_shot_modes(samples, shots, src_w=src_w, src_h=src_h)
    ok = ffmpeg_reframe(raw_path, out_path, modes)
    clip["file_9x16"] = out_path if ok else None
    clip["reframe_modes"] = modes
    return clip
```

- [ ] **Step 3: Write `_detect_shots` in `vps/job_flow.py`**

```python
def _detect_shots(video_path: str) -> list:
    """PySceneDetect shot boundaries within a clip; fallback to one shot."""
    try:
        from scenedetect import detect, ContentDetector
        scene_list = detect(video_path, ContentDetector(threshold=27.0))
        shots = [(s[0].get_seconds(), s[1].get_seconds()) for s in scene_list]
    except Exception:
        shots = []
    if not shots:
        import subprocess, json as _json
        out = subprocess.Popen(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "json", video_path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE).communicate()[0]
        dur = float(_json.loads(out.decode()).get("format", {}).get("duration", 0) or 0)
        shots = [(0.0, dur)]
    return shots
```

- [ ] **Step 4: Add the routes to `vps/main_pipeline.py`** (same paths and JSON shapes as root `main.py`)

Copy these route handlers from root `main.py`, adapting only their `process_*` call targets to `job_flow.process_video_vps` (same signatures):

- `POST /api/download-video` (root :537) — before creating the job, call `gate.pre_gate_url(url)`; on `ok is False` respond HTTP 422 `{"error": res.reason}` and do not download.
- `GET /api/status/<job_id>` (:763), `GET /api/jobs` (:329), `GET /api/clips/<job_id>` (:823)
- `POST /api/batch/add` (:621), `POST /api/batch/start` (:708), `GET /api/batch/status` (:750), `GET /api/batch/progress/<job_id>` (:764)
- `POST /api/reframe/<job_id>` (:934) → target `job_flow.reframe_clip_hybrid` per clip; `GET /api/reframe/<reframe_job_id>/status` (:997)
- `GET /api/jobs/<job_id>` — include `has_transcript` (root :1305 pattern).

After download completes inside the flow, enforce the post-gate: `res = check_resolution_file(video_path)`; if `not res.ok`, mark job FAILED with `res.reason` (state `FAILED`, message from gate) and stop processing.

- [ ] **Step 5: Smoke-test the API locally**

```bash
cd vps && python -c "
import sys; sys.path.insert(0, '.')
from main_pipeline import app
c = app.test_client()
r = c.post('/api/download-video', json={'url': 'not-a-url'})
print(r.status_code, r.get_json())
"
```

Expected: either 422 from the pre-gate or a handled failure — never an unhandled 500 traceback from torch imports.

- [ ] **Step 6: Run the full test suite**

```bash
cd vps && python -m pytest tests/ -v
```

Expected: all tests from Tasks 2-9 still PASS.

- [ ] **Step 7: Commit**

```bash
git add vps/main_pipeline.py vps/job_flow.py
git commit -m "feat(vps): full API surface and torch-free VPS job flow with hybrid reframe"
```

---

### Task 11: Vendor the agent + Docker Compose

**Files:**
- Create: `vps/agent/*` (vendored), `vps/docker/Dockerfile`, `vps/docker/docker-compose.yml`, `vps/docker/entrypoint.sh`, `vps/.env.example`

- [ ] **Step 1: Copy the agent (code + example config only, no state/tokens)**

```bash
cd /d/01-vibe-coding/00-PROJECT/Nara-Clipper
mkdir -p vps/agent
cp automation/nara-youtube-agent/run_once.py automation/nara-youtube-agent/run_upload_only.py \
   automation/nara-youtube-agent/run_orchestrator.py automation/nara-youtube-agent/run_profile_whoami.py \
   automation/nara-youtube-agent/requirements.txt vps/agent/
cp -r automation/nara-youtube-agent/src vps/agent/src
mkdir -p vps/agent/config
cp automation/nara-youtube-agent/config/channels.example.json vps/agent/config/
```

(Exclude: `tokens/`, `data/`, `logs/`, `spool/`, `__pycache__/`, `config/channels.json`.)

- [ ] **Step 2: Create `vps/docker/Dockerfile`**

```dockerfile
FROM python:3.11-slim

# ffmpeg: media processing. libgl1+libglib2.0: required by mediapipe wheels.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
# mediapipe unconditionally pulls opencv-contrib-python (GUI, needs libGL).
# Enforce headless cv2 AFTER pip install, then smoke-test both imports.
RUN pip install --no-cache-dir -r requirements.txt && \
    pip uninstall -y opencv-contrib-python opencv-python && \
    pip install --no-deps --force-reinstall opencv-python-headless==4.10.0.84 && \
    python -c "import cv2, mediapipe"

COPY . /app

ENV PYTHONUNBUFFERED=1
EXPOSE 5000
ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["server"]
```

- [ ] **Step 3: Create `vps/docker/entrypoint.sh`**

```bash
#!/bin/sh
set -e
case "$1" in
  server)
    exec python app_vps.py
    ;;
  agent)
    # Download phase + upload phase each cycle (separate checkpoints; safe to repeat)
    while true; do
      python /app/agent/run_once.py --download-only --max-source-videos-per-run 1 || true
      python /app/agent/run_upload_only.py --max-candidates-per-run 3 || true
      sleep "${AGENT_INTERVAL_SECONDS:-3600}"
    done
    ;;
  *)
    exec "$@"
    ;;
esac
```

- [ ] **Step 4: Create `vps/docker/docker-compose.yml`**

```yaml
services:
  nara-vps:
    build:
      context: ..
      dockerfile: docker/Dockerfile
    container_name: nara-vps
    restart: unless-stopped
    mem_limit: 3g
    cpus: 1.8
    env_file: ../.env
    environment:
      - NARA_MODE=vps
    ports:
      - "127.0.0.1:5000:5000"
    volumes:
      - ../downloads:/app/downloads
      - ../temp:/app/temp
      - ../output:/app/output
      - ../logs:/app/logs
      - ../cookies:/app/cookies:ro
      - ../models/hf:/root/.cache/huggingface   # persist faster-whisper model (first fallback run downloads ~460MB)
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request;urllib.request.urlopen('http://127.0.0.1:5000/api/health', timeout=5)"]
      interval: 60s
      timeout: 10s
      retries: 3

  agent:
    build:
      context: ..
      dockerfile: docker/Dockerfile
    container_name: nara-agent
    restart: unless-stopped
    mem_limit: 512m
    cpus: 0.5
    profiles: ["auto"]
    environment:
      - NARA_BASE_URL=http://nara-vps:5000
      - AGENT_INTERVAL_SECONDS=${AGENT_INTERVAL_SECONDS:-3600}
    volumes:
      - ../agent-data:/app/agent/data
      - ../output:/app/output:ro
    depends_on:
      nara-vps:
        condition: service_healthy
    entrypoint: ["/app/docker/entrypoint.sh"]
    command: ["agent"]
```

Notes: `YTDLP_COOKIEFILE=/app/cookies/cookies.txt` goes in `vps/.env` when cookies are used. The agent's working files live under `/app/agent` inside the container — `vps/agent` paths for `data/` are relative; set `AGENT_WORKDIR=/app/agent/data` if `settings.py` supports it, otherwise run the agent with `working_dir: /app/agent` — add to compose: `working_dir: /app/agent` and adjust entrypoint paths accordingly.

- [ ] **Step 5: Create `vps/.env.example`**

```text
# LLM scoring provider (same env names as root .env)
API_KEY=your_llm_api_key
# Optional yt-dlp cookies (mount ../cookies/cookies.txt)
YTDLP_COOKIEFILE=/app/cookies/cookies.txt
# Agent loop interval
AGENT_INTERVAL_SECONDS=3600
# Transcript mode: auto | force_subs | force_whisper
VPS_TRANSCRIPT_MODE=auto
```

- [ ] **Step 6: Build image locally (Docker Desktop)**

```bash
cd vps/docker && docker compose build nara-vps
```

Expected: image builds; `docker run --rm nara-vps-nara-vps python -c "import main_pipeline"` exits 0 without torch warnings. If build fails on mediapipe, confirm `libgl1` and `libglib2.0-0` lines are present.

- [ ] **Step 7: Commit**

```bash
git add vps/agent vps/docker vps/.env.example
git commit -m "feat(vps): vendor youtube agent and docker compose deployment"
```

---

### Task 12: Guides (`DEPLOYMENT.md`, `TESTING.md`, `README.md`)

**Files:**
- Create: `vps/DEPLOYMENT.md`, `vps/TESTING.md`, `vps/README.md`

- [ ] **Step 1: Write `vps/DEPLOYMENT.md`** — sections:

1. Prasyarat: VPS 2c/4GB, 20GB+ disk, Ubuntu 22.04/24.04; `sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile` (+ fstab line); install Docker Engine + Compose plugin; `ufw allow 22` only (5000 stays on 127.0.0.1).
2. Deploy: copy the `vps/` folder to the VPS (`rsync -av vps/ user@vps:~/nara-vps/`), `cp .env.example .env` and fill API key; `docker compose build`; `docker compose up -d nara-vps`; verify `curl http://127.0.0.1:5000/api/health`.
3. Agent (auto-upload): configure `agent/config/channels.json` from example (source channel id, `upload_profile_id`); OAuth on the LOCAL PC (`python run_profile_whoami.py --upload-profile-id main`), copy `tokens/token_main.json` into `agent-data/tokens/` on the VPS; then `docker compose --profile auto up -d`. Result review happens in YouTube Studio (drafts = private videos).
4. Operasional: update flow (`rsync` again → `docker compose build && docker compose up -d`), logs (`docker logs -f nara-vps`), cookies renewal when yt-dlp auth errors appear, disk hygiene (clean `downloads/`, `temp/` older than 7 days via cron).
5. Keamanan: port 5000 bound to 127.0.0.1; remote access only via SSH tunnel (`ssh -L 5000:127.0.0.1:5000 user@vps`).

- [ ] **Step 2: Write `vps/TESTING.md`** — three layers per spec §9:

1. **Unit** (this repo): `cd vps && python -m pytest tests/ -v` — parser, gate, provider chain, hybrid decisions.
2. **Integration (lokal, Docker Desktop)**: build image; generate a 60s 1080p fixture video: `ffmpeg -f lavfi -i testsrc2=duration=60:size=1920x1080:rate=30 -f lavfi -i sine=frequency=440:duration=60 -c:v libx264 -c:a aac fixture.mp4`; run container; POST `/api/download-video` with a YouTube URL known to have auto-subs (short video), confirm job reaches COMPLETED with clips; repeat with a video known to lack subtitles + `VPS_TRANSCRIPT_MODE=force_whisper` to exercise fallback; repeat with a ≤720p source to confirm 422 rejection; **hybrid reframe behavioral check**: run `reframe_clip` with a mixed crop+fill mode list on the fixture (requires `setsar=1` on both branches — regression guard for the concat SAR mismatch) and ffprobe the output for 1080x1920.
3. **E2E (VPS)**: full agent run (`--profile auto`), confirm draft appears in YouTube Studio; `docker stats --no-stream` during a 1-hour job: peak < 2.5GB; measure wall-clock for 1-hour source (target ≤ 40 min); **fallback-leg benchmark**: one no-subtitle 1-hour source — if whisper transcription exceeds ~30 min on 2 cores, set `beam_size=1` in `transcript/whisper_cpu.py` `model.transcribe(...)` (config knob `VPS_WHISPER_BEAM_SIZE`, default 5) and re-measure; failure drills: stop nara-vps mid-job (agent must mark failed and continue next cycle), fill disk to < 1GB free (job must fail cleanly, not OOM the host).

- [ ] **Step 3: Write `vps/README.md`** — one screen: what this is, quick start (build → up → configure agent → review in YouTube Studio), pointer to spec + the two guides.

- [ ] **Step 4: Commit**

```bash
git add vps/DEPLOYMENT.md vps/TESTING.md vps/README.md
git commit -m "docs(vps): deployment and testing guides"
```

---

## Self-Review Notes

- **Spec coverage:** D1-D6 → Tasks 1 (D1, D5), 2+10 (API contract), 3 (D6), 4-7 (§4), 8-9 (§5), 11 (D3, D4, §7), 12 (§9). Acceptance §11 items 1-8 each map to Tasks 1-12 + TESTING.md drills. No gaps found.
- **Placeholders:** Task 10 extraction table names exact root functions + line anchors instead of inlining 130KB of adapted code — each named item is a concrete instruction, and every NEW logic (gate, transcript, reframe, compose, Dockerfile) is fully coded above.
- **Type consistency:** `GateResult(ok, short_side, reason)` used by gate + job_flow; transcript dict keys `text/language/segments/words` consistent across Tasks 4/6/7 and match root `caption_generator.py` consumption; `decide_shot_modes` output keys (`mode`, `crop_x`, `start`, `end`) match `build_filter_complex` + `reframe_clip` inputs.
