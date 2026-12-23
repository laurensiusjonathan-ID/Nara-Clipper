# vps/tests/test_provider.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import transcript.provider as provider
from transcript.provider import get_transcript

T = {"text": "x", "language": "id", "segments": [], "source": "youtube_subs"}
W = {"text": "y", "language": "id", "segments": [], "source": "faster_whisper"}

def test_auto_mode_prefers_subs(monkeypatch, tmp_path):
    monkeypatch.setattr(provider, "fetch_subtitles", lambda *a, **k: dict(T))
    monkeypatch.setattr(provider, "transcribe_cpu", lambda *a, **k: dict(W))
    monkeypatch.setattr(provider.config, "VPS_TRANSCRIPT_MODE", "auto")
    assert get_transcript("url", "/tmp/a.wav", str(tmp_path))["source"] == "youtube_subs"

def test_auto_mode_falls_back_to_whisper(monkeypatch, tmp_path):
    monkeypatch.setattr(provider, "fetch_subtitles", lambda *a, **k: None)
    monkeypatch.setattr(provider, "transcribe_cpu", lambda *a, **k: dict(W))
    monkeypatch.setattr(provider.config, "VPS_TRANSCRIPT_MODE", "auto")
    assert get_transcript("url", "/tmp/a.wav", str(tmp_path))["source"] == "faster_whisper"

def test_auto_mode_falls_back_to_whisper_when_subtitle_leg_raises(monkeypatch, tmp_path):
    """Advertised-but-empty auto-caption track: yt-dlp raises; auto must degrade to Whisper."""
    monkeypatch.setattr(provider, "fetch_subtitles", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Unable to download video subtitles for 'id': Did not get any data blocks")))
    monkeypatch.setattr(provider, "transcribe_cpu", lambda *a, **k: dict(W))
    monkeypatch.setattr(provider.config, "VPS_TRANSCRIPT_MODE", "auto")
    assert get_transcript("url", "/tmp/a.wav", str(tmp_path))["source"] == "faster_whisper"

def test_force_subs_reraises_subtitle_leg_errors(monkeypatch, tmp_path):
    monkeypatch.setattr(provider, "fetch_subtitles", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Unable to download video subtitles")))
    monkeypatch.setattr(provider.config, "VPS_TRANSCRIPT_MODE", "force_subs")
    try:
        get_transcript("url", "/tmp/a.wav", str(tmp_path))
        assert False, "should have raised"
    except RuntimeError as e:
        assert "subtitles" in str(e).lower()

def test_force_subs_raises_when_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(provider, "fetch_subtitles", lambda *a, **k: None)
    monkeypatch.setattr(provider.config, "VPS_TRANSCRIPT_MODE", "force_subs")
    try:
        get_transcript("url", "/tmp/a.wav", str(tmp_path))
        assert False, "should have raised"
    except RuntimeError as e:
        assert "no subtitle" in str(e).lower()

def test_result_is_saved_to_job_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(provider, "fetch_subtitles", lambda *a, **k: dict(T))
    monkeypatch.setattr(provider.config, "VPS_TRANSCRIPT_MODE", "auto")
    job_dir = str(tmp_path)
    get_transcript("url", "/tmp/a.wav", job_dir)
    assert (tmp_path / "transcript.json").exists()

def test_force_whisper_mode_skips_subs(monkeypatch, tmp_path):
    calls = {"fetch": 0}

    def _no_fetch(*a, **k):
        calls["fetch"] += 1
        return dict(T)

    monkeypatch.setattr(provider, "fetch_subtitles", _no_fetch)
    monkeypatch.setattr(provider, "transcribe_cpu", lambda *a, **k: dict(W))
    monkeypatch.setattr(provider.config, "VPS_TRANSCRIPT_MODE", "force_whisper")
    result = get_transcript("url", "/tmp/a.wav", str(tmp_path))
    assert result["source"] == "faster_whisper"
    assert calls["fetch"] == 0

def test_language_defaults_to_config(monkeypatch, tmp_path):
    captured = {}

    def _fake_fetch(url, dest_dir, **kw):
        captured.update(kw)
        return dict(T)

    monkeypatch.setattr(provider, "fetch_subtitles", _fake_fetch)
    monkeypatch.setattr(provider.config, "VPS_TRANSCRIPT_MODE", "auto")
    get_transcript("url", "/tmp/a.wav", str(tmp_path))
    assert captured["language"] == "id"  # config.WHISPER_LANGUAGE default
    assert captured["cookiefile"] == os.getenv("YTDLP_COOKIEFILE")  # None in test env
