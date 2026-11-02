# vps/tests/test_detect_shots.py
import sys, os, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import job_flow


class FakeTC:
    def __init__(self, sec):
        self._sec = sec
    def get_seconds(self):
        return self._sec


class FakeAdaptive:
    def __init__(self):
        pass


class FakeContent:
    def __init__(self, threshold=0.0):
        self.threshold = threshold


def _scenes(pairs):
    return [(FakeTC(a), FakeTC(b)) for a, b in pairs]


def make_fake_scenedetect(adaptive_scenes, content_scenes, adaptive_raises=False):
    """Module stand-in keyed on detector class: AdaptiveDetector() call and
    ContentDetector(threshold=27.0) call return different scene lists. With
    adaptive_raises the stub RAISES for the adaptive detector (decode crash),
    exercising the retry-then-fallback chain; detector call order is recorded
    in mod.calls."""
    mod = types.ModuleType("scenedetect")
    mod.calls = []

    def fake_detect(video, detector):
        mod.calls.append(type(detector).__name__)
        if isinstance(detector, FakeAdaptive):
            if adaptive_raises:
                raise RuntimeError("adaptive decode boom")
            return adaptive_scenes
        return content_scenes

    mod.detect = fake_detect
    mod.AdaptiveDetector = FakeAdaptive
    mod.ContentDetector = FakeContent
    return mod


def test_adaptive_result_used(monkeypatch):
    """Adaptive shots win when non-empty and get clamped to the ffprobe duration."""
    scenes = _scenes([(0.0, 36.2), (36.2, 63.9), (63.9, 89.99)])
    monkeypatch.setitem(sys.modules, "scenedetect", make_fake_scenedetect(scenes, []))
    monkeypatch.setattr(job_flow, "_probe_duration", lambda p: 90.0)
    shots = job_flow._detect_shots("v.mp4")
    assert shots == [(0.0, 36.2), (36.2, 63.9), (63.9, 90.0)]


def test_falls_back_to_content_when_adaptive_empty(monkeypatch):
    """Empty Adaptive output (crossfades dodging its sensitivity) retries with
    ContentDetector(27) before giving up."""
    content = _scenes([(0.0, 50.0), (50.0, 89.0)])
    monkeypatch.setitem(sys.modules, "scenedetect", make_fake_scenedetect([], content))
    monkeypatch.setattr(job_flow, "_probe_duration", lambda p: 90.0)
    assert job_flow._detect_shots("v.mp4") == [(0.0, 50.0), (50.0, 90.0)]


def test_both_detectors_empty_yields_single_shot(monkeypatch):
    """No shots from either detector: single (0, duration) shot fallback."""
    monkeypatch.setitem(sys.modules, "scenedetect", make_fake_scenedetect([], []))
    monkeypatch.setattr(job_flow, "_probe_duration", lambda p: 90.0)
    assert job_flow._detect_shots("v.mp4") == [(0.0, 90.0)]


def test_adaptive_exception_retries_content_before_single_shot(monkeypatch):
    """AdaptiveDetector RAISING (not just returning empty) must still retry
    ContentDetector(27) — only when that fails too does the single-shot
    fallback take over."""
    content = _scenes([(0.0, 50.0), (50.0, 89.0)])
    mod = make_fake_scenedetect([], content, adaptive_raises=True)
    monkeypatch.setitem(sys.modules, "scenedetect", mod)
    monkeypatch.setattr(job_flow, "_probe_duration", lambda p: 90.0)

    shots = job_flow._detect_shots("v.mp4")

    # attempt order: adaptive first, content second — content produced shots
    assert mod.calls == ["FakeAdaptive", "FakeContent"]
    assert shots == [(0.0, 50.0), (50.0, 90.0)]


def test_adaptive_exception_and_content_empty_yields_single_shot(monkeypatch):
    """Adaptive raises AND ContentDetector returns nothing: single-shot fallback."""
    mod = make_fake_scenedetect([], [], adaptive_raises=True)
    monkeypatch.setitem(sys.modules, "scenedetect", mod)
    monkeypatch.setattr(job_flow, "_probe_duration", lambda p: 90.0)

    shots = job_flow._detect_shots("v.mp4")

    assert mod.calls == ["FakeAdaptive", "FakeContent"]
    assert shots == [(0.0, 90.0)]
