# vps/tests/test_gate.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from gate import check_resolution_meta, check_resolution_file, pre_gate_url


def _install_fake_popen(monkeypatch, stdout=b'{}', stderr=b'', returncode=0):
    """Swap subprocess.Popen for a fake that records the command and returns canned output."""
    calls = {}

    class P:
        def __init__(self, cmd, *args, **kwargs):
            calls["cmd"] = cmd

        def communicate(self):
            return stdout, stderr

    P.returncode = returncode
    monkeypatch.setattr("subprocess.Popen", P)
    return calls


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

def test_pre_gate_min_short_side_override():
    info = {"formats": [{"vcodec": "h264", "width": 1280, "height": 720}]}
    res = check_resolution_meta(info, min_short_side=720)
    assert res.ok is True and res.short_side == 720

def test_pre_gate_uses_raw_info_formats(monkeypatch):
    class FakeDownloader:
        def get_raw_info(self, url):
            return {"formats": [{"vcodec": "h264", "width": 1920, "height": 1080}]}

        def get_video_info(self, url):
            return {"title": "t"}

    monkeypatch.setattr("core.downloader.VideoDownloader", FakeDownloader)
    res = pre_gate_url("url")
    assert res.ok is True and res.short_side == 1080

def test_post_gate_reads_ffprobe(monkeypatch):
    calls = _install_fake_popen(monkeypatch, stdout=b'{"streams":[{"width":1920,"height":720}]}')
    res = check_resolution_file("fake.mp4")
    assert res.ok is False and res.short_side == 720
    assert all(flag in calls["cmd"] for flag in ("-select_streams", "v:0", "-of", "json"))

def test_post_gate_accepts_1080(monkeypatch):
    _install_fake_popen(monkeypatch, stdout=b'{"streams":[{"width":1920,"height":1080}]}')
    res = check_resolution_file("fake.mp4")
    assert res.ok is True and res.short_side == 1080

def test_post_gate_ffprobe_failure(monkeypatch):
    _install_fake_popen(monkeypatch, stdout=b'', stderr=b'boom', returncode=1)
    res = check_resolution_file("fake.mp4")
    assert res.ok is False and res.short_side == 0
    assert res.reason.startswith("ffprobe failed:")
