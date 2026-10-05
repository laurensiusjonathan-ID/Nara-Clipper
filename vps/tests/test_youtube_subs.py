# vps/tests/test_youtube_subs.py
import sys, os, json
import yt_dlp
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from transcript.youtube_subs import parse_json3, _read_subtitle_file

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "sample_auto.json3")

def _load():
    with open(FIX, encoding="utf-8") as f:
        return json.load(f)

def _fake_ydl(captured, info):
    """Build a yt_dlp.YoutubeDL stand-in that records opts and returns `info`."""
    class FakeYDL:
        def __init__(self, opts):
            captured["opts"] = opts

        def extract_info(self, url, download=False):
            return info

    return FakeYDL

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

def test_last_word_end_clamped_to_next_event_start():
    data = {"events": [
        {"tStartMs": 0, "dDurationMs": 5000, "segs": [{"utf8": "word_a", "tOffsetMs": 0}]},
        {"tStartMs": 2000, "dDurationMs": 2500, "segs": [{"utf8": "word_b", "tOffsetMs": 0}]},
    ]}
    t = parse_json3(data)
    assert t["segments"][0]["words"][0]["end"] == 2.0
    assert t["segments"][1]["words"][0]["end"] == 4.5

def test_null_offset_treated_as_zero():
    data = {"events": [
        {"tStartMs": 1000, "dDurationMs": 2000,
         "segs": [{"utf8": "alpha", "tOffsetMs": 0}, {"utf8": "beta", "tOffsetMs": None}]},
    ]}
    t = parse_json3(data)
    words = t["segments"][0]["words"]
    assert words[0]["start"] == 1.0
    assert words[0]["end"] == 1.0
    assert words[1]["start"] == 1.0
    assert words[1]["end"] == 3.0

def test_read_subtitle_file_language_priority(tmp_path):
    # yt-dlp downloads every requested language that exists (e.g. abc123.id.json3
    # next to abc123.en.json3): the requested language must win over alphabetical
    # order, and must thread into parse_json3 instead of its default.
    (tmp_path / "abc123.en.json3").write_text('{"events": []}', encoding="utf-8")
    (tmp_path / "abc123.id.json3").write_text(json.dumps({"events": [
        {"tStartMs": 0, "dDurationMs": 1000, "segs": [{"utf8": "bahasa", "tOffsetMs": 0}]},
    ]}), encoding="utf-8")

    t = _read_subtitle_file(str(tmp_path), "abc123", language="id")
    assert t["language"] == "id"
    assert t["text"] == "bahasa"  # abc123.id.json3 wins over alphabetically-first .en

    t_en = _read_subtitle_file(str(tmp_path), "abc123", language="en")
    assert t_en["language"] == "en"  # language threads into parse_json3
    assert t_en["text"] == ""        # empty .en payload proves that file was picked

def test_fetch_builds_opts_and_parses(monkeypatch, tmp_path):
    import transcript.youtube_subs as ys

    captured = {}

    def fake_read(dest_dir, video_id, language):
        captured["read_language"] = language
        return parse_json3(_load(), language)

    monkeypatch.setattr(ys.yt_dlp, "YoutubeDL", _fake_ydl(captured, {"id": "abc123", "title": "T"}))
    monkeypatch.setattr(ys, "_read_subtitle_file", fake_read)
    result = ys.fetch_subtitles("https://youtu.be/abc123", str(tmp_path), language="id")
    assert result["language"] == "id"
    assert captured["read_language"] == "id"  # language threads from fetch into the reader
    assert captured["opts"]["writesubtitles"] is True
    assert captured["opts"]["writeautomaticsub"] is True
    assert "json3" in captured["opts"]["subtitlesformat"]
    assert captured["opts"]["noplaylist"] is True

def test_fetch_returns_none_when_no_subs(monkeypatch, tmp_path):
    import transcript.youtube_subs as ys

    captured = {}
    monkeypatch.setattr(ys.yt_dlp, "YoutubeDL", _fake_ydl(captured, {"id": "abc123"}))
    monkeypatch.setattr(ys, "_read_subtitle_file", lambda d, vid, language: None)
    assert ys.fetch_subtitles("https://youtu.be/abc123", str(tmp_path)) is None

def test_fetch_returns_none_when_info_lacks_id(monkeypatch, tmp_path):
    import transcript.youtube_subs as ys

    captured = {}
    monkeypatch.setattr(ys.yt_dlp, "YoutubeDL", _fake_ydl(captured, {}))
    read_calls = []
    monkeypatch.setattr(ys, "_read_subtitle_file", lambda d, vid, language: read_calls.append(vid))
    assert ys.fetch_subtitles("https://youtu.be/abc123", str(tmp_path)) is None
    assert read_calls == []  # guard short-circuits before any subtitle read

def test_fetch_sets_cookiefile_when_present(monkeypatch, tmp_path):
    import transcript.youtube_subs as ys

    captured = {}
    cookiefile = tmp_path / "cookies.txt"
    cookiefile.touch()  # real file: no os.path.exists patching needed
    monkeypatch.setattr(ys.yt_dlp, "YoutubeDL", _fake_ydl(captured, {"id": "abc123"}))
    ys.fetch_subtitles("https://youtu.be/abc123", str(tmp_path / "jobs"), cookiefile=str(cookiefile))
    assert captured["opts"]["cookiefile"] == str(cookiefile)

def test_fetch_omits_cookiefile_when_none(monkeypatch, tmp_path):
    import transcript.youtube_subs as ys

    captured = {}
    monkeypatch.setattr(ys.yt_dlp, "YoutubeDL", _fake_ydl(captured, {"id": "abc123"}))
    ys.fetch_subtitles("https://youtu.be/abc123", str(tmp_path / "jobs"), cookiefile=None)
    assert "cookiefile" not in captured["opts"]

def _raising_ydl(captured, fixture, video_id):
    """Fake YoutubeDL that mimics the observed 429 failure: writes the
    requested-language json3 to dest_dir, then raises DownloadError on the
    trailing fallback-language leg."""
    class RaisingYDL:
        def __init__(self, opts):
            captured["opts"] = opts
            self._opts = opts

        def extract_info(self, url, download=False):
            dest_dir = os.path.dirname(self._opts["outtmpl"])
            with open(os.path.join(dest_dir, f"{video_id}.id.json3"),
                      "w", encoding="utf-8") as f:
                json.dump(fixture, f)
            raise yt_dlp.utils.DownloadError(
                "Unable to download video subtitles for 'en': HTTP Error 429")

    return RaisingYDL

def test_fetch_salvages_subtitles_when_ytdlp_raises(monkeypatch, tmp_path):
    import transcript.youtube_subs as ys

    captured = {}
    monkeypatch.setattr(ys.yt_dlp, "YoutubeDL",
                        _raising_ydl(captured, _load(), "abc123defgh"))
    result = ys.fetch_subtitles("https://www.youtube.com/watch?v=abc123defgh&pp=x",
                                str(tmp_path), language="id")
    # Salvaged from the id.json3 that landed before the 429 killed the en.* leg
    assert result is not None
    assert result["language"] == "id"
    assert result["source"] == "youtube_subs"
    assert result["segments"], "salvaged transcript must have segments"

def test_fetch_reraises_when_nothing_salvageable(monkeypatch, tmp_path):
    import transcript.youtube_subs as ys

    class EmptyRaisingYDL:
        def __init__(self, opts):
            pass

        def extract_info(self, url, download=False):
            raise yt_dlp.utils.DownloadError("HTTP Error 429: Too Many Requests")

    monkeypatch.setattr(ys.yt_dlp, "YoutubeDL", EmptyRaisingYDL)
    import pytest
    with pytest.raises(yt_dlp.utils.DownloadError):
        ys.fetch_subtitles("https://www.youtube.com/watch?v=abc123defgh",
                           str(tmp_path), language="id")

def test_fetch_reraises_when_url_has_no_youtube_id(monkeypatch, tmp_path):
    import transcript.youtube_subs as ys

    class EmptyRaisingYDL:
        def __init__(self, opts):
            pass

        def extract_info(self, url, download=False):
            raise yt_dlp.utils.DownloadError("boom")

    monkeypatch.setattr(ys.yt_dlp, "YoutubeDL", EmptyRaisingYDL)
    import pytest
    with pytest.raises(yt_dlp.utils.DownloadError):
        # Non-YouTube URL: salvage can't derive a video id, must propagate
        ys.fetch_subtitles("https://example.com/video", str(tmp_path), language="id")
