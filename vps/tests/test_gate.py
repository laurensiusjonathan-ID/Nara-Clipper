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
