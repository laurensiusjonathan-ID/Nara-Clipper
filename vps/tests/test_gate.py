# vps/tests/test_gate.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
from gate import check_resolution_meta, check_source_meta, check_resolution_file, pre_gate_url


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


def _episode_info(**extra):
    info = {"formats": [{"vcodec": "h264", "width": 1920, "height": 1080}], "duration": 1500.0}
    info.update(extra)
    return info


def test_source_gate_rejects_shorts_by_duration():
    res = check_source_meta(_episode_info(duration=59.0))
    assert res.ok is False
    assert "Short" in res.reason and "59s" in res.reason

def test_source_gate_accepts_long_videos():
    assert check_source_meta(_episode_info(duration=1200)).ok is True

def test_source_gate_unknown_duration_does_not_reject():
    assert check_source_meta(_episode_info(duration=None)).ok is True

def test_source_gate_rejects_subscriber_only_availability():
    res = check_source_meta(_episode_info(availability="subscriber_only"))
    assert res.ok is False and "members-only" in res.reason

def test_pre_gate_maps_members_only_extraction_error_to_a_permanent_reject(monkeypatch):
    class MembersOnlyDownloader:
        def get_raw_info(self, url):
            raise Exception(
                "ERROR: [youtube] AkF13ihTTIY: Join this channel to get access to "
                "members-only content like this video, and other exclusive perks."
            )

    monkeypatch.setattr("core.downloader.VideoDownloader", MembersOnlyDownloader)
    res = pre_gate_url("url")
    assert res.ok is False and "members-only" in res.reason

def test_pre_gate_other_extraction_errors_still_raise(monkeypatch):
    # Non-members-only failures stay exceptions -> the API answers 500 and the
    # daily operator keeps treating them as transient (retry, probe, cookies).
    class BotCheckDownloader:
        def get_raw_info(self, url):
            raise Exception("Sign in to confirm you're not a bot")

    monkeypatch.setattr("core.downloader.VideoDownloader", BotCheckDownloader)
    with pytest.raises(Exception, match="not a bot"):
        pre_gate_url("url")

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
