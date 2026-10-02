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
