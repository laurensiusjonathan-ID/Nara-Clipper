"""Hook cover TTS retry: the Edge endpoint blips silently — live (2026-12-19)
it left a 0-byte mp3 and the cover shipped with echo'd clip audio instead of
the voice over. _generate_tts must retry and only accept a file that actually
carries audio."""
import os
import sys
import types

import pytest

from core.hook_cover_generator import HookCoverGenerator


@pytest.fixture
def fake_edge(monkeypatch):
    """A stub edge_tts module whose save() can be scripted per test."""
    mod = types.ModuleType("edge_tts")
    state = {"calls": 0, "script": []}   # each entry: "raise" | "empty" | "ok"

    class FakeCommunicate:
        def __init__(self, text, voice, rate=None, pitch=None, volume=None):
            state["calls"] += 1

        async def save(self, path):
            step = state["script"][min(state["calls"] - 1, len(state["script"]) - 1)]
            if step == "raise":
                raise RuntimeError("network blip")
            with open(path, "wb") as fh:
                if step == "ok":
                    fh.write(b"\xff" * 4096)          # "real" audio
                # "empty" leaves a 0-byte file behind

    mod.Communicate = FakeCommunicate
    monkeypatch.setitem(sys.modules, "edge_tts", mod)
    return state


@pytest.fixture
def gen():
    g = HookCoverGenerator()
    monkey_patch = lambda path: 2.5
    g._get_audio_duration = monkey_patch            # stub ffprobe; not under test
    return g


def test_tts_retries_a_silent_failure(fake_edge, gen, tmp_path):
    fake_edge["script"] = ["raise", "ok"]
    out = str(tmp_path / "tts.mp3")
    duration = gen._generate_tts("Every master is once a", out, hook_type="quote", language="id")
    assert duration == 2.5
    assert fake_edge["calls"] == 2
    assert os.path.getsize(out) > 1024


def test_tts_rejects_a_zero_byte_file_and_retries(fake_edge, gen, tmp_path):
    fake_edge["script"] = ["empty", "empty", "ok"]
    out = str(tmp_path / "tts.mp3")
    duration = gen._generate_tts("Kok bisa?", out, hook_type="question", language="id")
    assert duration == 2.5
    assert fake_edge["calls"] == 3                  # empty outputs are retried too


def test_tts_gives_up_after_three_attempts(fake_edge, gen, tmp_path):
    fake_edge["script"] = ["raise"]
    out = str(tmp_path / "tts.mp3")
    duration = gen._generate_tts("Kok bisa?", out, hook_type="question", language="id")
    assert duration is None
    assert fake_edge["calls"] == 3
    assert not os.path.exists(out)                  # no 0-byte husk left behind
