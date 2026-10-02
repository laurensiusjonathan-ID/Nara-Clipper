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
    assert captured["transcribe"] == ("/tmp/audio.wav", "id", True, True)
    assert t["segments"][0]["text"] == "ok"

def test_transcribe_cpu_omits_language_when_none(monkeypatch):
    # Pins the auto-detect contract: language=None must NOT be passed to
    # model.transcribe so faster-whisper auto-detects the language.
    import transcript.whisper_cpu as wc
    captured = {}

    class FakeModel:
        def transcribe(self, path, **kwargs):
            captured["kwargs"] = kwargs
            return iter([FakeSeg(0.0, 1.0, " halo", [FakeWord(" halo", 0.0, 1.0, 1.0)])]), type("I", (), {"language": "ja"})()

    monkeypatch.setattr(wc, "_get_model", lambda: FakeModel())
    t = transcribe_cpu("/tmp/audio.wav", language=None)
    assert "language" not in captured["kwargs"]
    assert t["language"] == "ja"  # detected language read off info, not the arg

def test_get_model_builds_small_int8_cpu(monkeypatch):
    import sys, types
    import transcript.whisper_cpu as wc
    captured = {}
    fake_mod = types.ModuleType("faster_whisper")
    class FakeWM:
        def __init__(self, size, device=None, compute_type=None):
            captured.update(size=size, device=device, compute_type=compute_type)
    fake_mod.WhisperModel = FakeWM
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_mod)
    monkeypatch.setattr(wc, "_MODEL", None)
    wc._get_model()
    assert captured == {"size": "small", "device": "cpu", "compute_type": "int8"}
