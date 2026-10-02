# vps/tests/test_face_sampler.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cv2
import pytest
from reframe.face_sampler import sample_faces


class FakeBox:
    def __init__(self, xmin, width):
        self.xmin, self.width = xmin, width

class FakeLoc:
    def __init__(self, xmin, width):
        self.relative_bounding_box = FakeBox(xmin, width)

class FakeDet:
    def __init__(self, xmin, width=0.1):
        self.location_data = FakeLoc(xmin, width)

class FakeResult:
    def __init__(self, dets):
        self.detections = dets

class FakeDetector:
    """Returns dets_per_call[i] detections on the i-th processed frame,
    clamped to the last entry once exhausted."""
    def __init__(self, dets_per_call):
        self.calls = 0
        self.dets_per_call = dets_per_call
    def process(self, frame):
        i = min(self.calls, len(self.dets_per_call) - 1)
        n = self.dets_per_call[i]
        self.calls += 1
        return FakeResult([FakeDet(0.4, 0.1) for _ in range(n)])
    def __enter__(self): return self
    def __exit__(self, *a): return False

class FakeCap:
    """Stands in for cv2.VideoCapture with controllable fps/total and a real
    sequential grab()/retrieve() flow, so the sampler's cheap-decode path is
    exercised. Fail-at knobs simulate mid-stream failures."""
    def __init__(self, fps, total, opened=True, fail_grab_at=None, fail_retrieve_at=None):
        self.fps, self.total = fps, total
        self.opened = opened
        self.fail_grab_at = fail_grab_at          # grab() returns False at this frame index
        self.fail_retrieve_at = fail_retrieve_at  # retrieve() returns (False, None) at this frame index
        self.grab_index = -1  # index of last grabbed frame
        self.released = False
    def get(self, prop):
        # cv2.CAP_PROP_FPS / cv2.CAP_PROP_FRAME_COUNT (literals vary by build)
        return {cv2.CAP_PROP_FPS: self.fps, cv2.CAP_PROP_FRAME_COUNT: self.total}.get(prop, 0.0)
    def isOpened(self):
        return self.opened
    def grab(self):
        nxt = self.grab_index + 1
        if nxt >= self.total or nxt == self.fail_grab_at:
            return False
        self.grab_index = nxt
        return True
    def retrieve(self):
        if self.grab_index == self.fail_retrieve_at:
            return False, None
        return True, [self.grab_index]  # trivial non-None frame
    def release(self):
        self.released = True


@pytest.fixture(autouse=True)
def _lazy_detector_reset():
    """Keep the module-level detector cache from leaking a fake across tests."""
    import reframe.face_sampler as fs
    fs._FACE_DETECTION = None
    yield
    fs._FACE_DETECTION = None


def test_sampling_counts_and_centers(monkeypatch):
    import reframe.face_sampler as fs
    monkeypatch.setattr(fs.mp.solutions.face_detection, "FaceDetection", lambda **k: FakeDetector([1, 2, 1]))
    monkeypatch.setattr(fs.cv2, "VideoCapture", lambda path: FakeCap(fps=30.0, total=300))
    monkeypatch.setattr(fs.cv2, "cvtColor", lambda frame, code: frame)
    samples = sample_faces("fake.mp4", sample_fps=2)
    # interval = max(1, round(30/2)) = 15 -> frames 0,15,...,285 = 20 samples
    assert len(samples) == 20
    assert samples[0]["n"] == 1 and samples[1]["n"] == 2
    assert samples[5]["n"] == 1  # dets_per_call clamped to last entry
    assert abs(samples[0]["cx"][0] - 0.45) < 0.001  # 0.4 + 0.1/2
    assert samples[0]["t"] == 0.0 and samples[1]["t"] == 0.5


def test_sample_interval(monkeypatch):
    import reframe.face_sampler as fs
    monkeypatch.setattr(fs.mp.solutions.face_detection, "FaceDetection", lambda **k: FakeDetector([1]))
    monkeypatch.setattr(fs.cv2, "VideoCapture", lambda path: FakeCap(fps=30.0, total=300))
    monkeypatch.setattr(fs.cv2, "cvtColor", lambda frame, code: frame)
    samples = sample_faces("fake.mp4", sample_fps=2)
    # interval = round(30/2) = 15 -> frames 0,15,...,285 = 20 samples
    assert len(samples) == 20
    assert samples[1]["t"] == 0.5


def test_zero_faces_recorded(monkeypatch):
    import reframe.face_sampler as fs
    monkeypatch.setattr(fs.mp.solutions.face_detection, "FaceDetection", lambda **k: FakeDetector([0]))
    monkeypatch.setattr(fs.cv2, "VideoCapture", lambda path: FakeCap(fps=25.0, total=50))
    monkeypatch.setattr(fs.cv2, "cvtColor", lambda frame, code: frame)
    # interval = max(1, round(25/5)) = 5 -> frames 0,5,...,45 = 10 samples
    # (sample_fps=5 keeps the plan's 10-sample intent; 25/2 would hit
    # round(12.5) banker's rounding and yield 5 samples)
    samples = sample_faces("fake.mp4", sample_fps=5)
    assert len(samples) == 10
    assert samples[0]["n"] == 0 and samples[0]["cx"] == []
    assert samples[3]["t"] == 0.6  # frame 15 / 25 fps


def test_grab_failure_stops_early(monkeypatch):
    import reframe.face_sampler as fs
    monkeypatch.setattr(fs.mp.solutions.face_detection, "FaceDetection", lambda **k: FakeDetector([1]))
    monkeypatch.setattr(fs.cv2, "VideoCapture", lambda path: FakeCap(fps=30.0, total=300, fail_grab_at=100))
    monkeypatch.setattr(fs.cv2, "cvtColor", lambda frame, code: frame)
    samples = sample_faces("fake.mp4", sample_fps=2)
    # interval 15: sampled frames 0,15,...,90 before grab dies at 100 -> 7 samples
    assert len(samples) == 7
    assert samples[-1]["t"] == 3.0


def test_retrieve_failure_skips_sample(monkeypatch):
    import reframe.face_sampler as fs
    monkeypatch.setattr(fs.mp.solutions.face_detection, "FaceDetection", lambda **k: FakeDetector([1]))
    monkeypatch.setattr(fs.cv2, "VideoCapture", lambda path: FakeCap(fps=30.0, total=300, fail_retrieve_at=30))
    monkeypatch.setattr(fs.cv2, "cvtColor", lambda frame, code: frame)
    samples = sample_faces("fake.mp4", sample_fps=2)
    # 20 sampled frames minus frame 30 (retrieve fails) = 19
    assert len(samples) == 19
    assert all(s["t"] != 1.0 for s in samples)


def test_sample_fps_above_fps_clamps_interval(monkeypatch):
    import reframe.face_sampler as fs
    monkeypatch.setattr(fs.mp.solutions.face_detection, "FaceDetection", lambda **k: FakeDetector([1]))
    monkeypatch.setattr(fs.cv2, "VideoCapture", lambda path: FakeCap(fps=30.0, total=10))
    monkeypatch.setattr(fs.cv2, "cvtColor", lambda frame, code: frame)
    # interval = max(1, round(30/60)) = max(1, 0) = 1 -> every frame sampled
    samples = sample_faces("fake.mp4", sample_fps=60)
    assert len(samples) == 10
    assert samples[3]["t"] == 0.1
