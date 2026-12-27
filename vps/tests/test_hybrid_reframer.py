# vps/tests/test_hybrid_reframer.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from reframe.hybrid_reframer import (
    decide_shot_modes,
    build_filter_complex,
    reframe_clip,
    _build_ffmpeg_cmd,
)

SAMPLES = [
    {"t": 0.0, "n": 1, "cx": [0.30]},
    {"t": 0.5, "n": 1, "cx": [0.32]},
    {"t": 1.0, "n": 2, "cx": [0.2, 0.8]},
    {"t": 1.5, "n": 2, "cx": [0.2, 0.8]},
]


def test_single_face_shot_gets_crop():
    shots = [(0.0, 1.0), (1.0, 2.0)]
    modes = decide_shot_modes(SAMPLES, shots, out_w=1080, src_w=1920)
    assert modes[0]["mode"] == "crop"
    # crop_w = round(1080*1080/1920) = 608 (even);
    # median cx 0.31 -> 0.31*1920 - 608/2 = 595.2 - 304 = 291.2 -> int 291
    assert modes[0]["crop_x"] == 291


def test_multi_face_shot_gets_fill():
    shots = [(0.0, 1.0), (1.0, 2.0)]
    modes = decide_shot_modes(SAMPLES, shots, out_w=1080, out_h=1920, src_w=1920, src_h=1080)
    assert modes[1]["mode"] == "fill"


def test_no_faces_falls_back_to_center_crop():
    shots = [(0.0, 1.0)]
    modes = decide_shot_modes([{"t": 0.2, "n": 0, "cx": []}], shots, out_w=1080, src_w=1920)
    # cx=0.5 -> 0.5*1920 - 304 = 656, within [0, 1920-608]
    assert modes[0]["mode"] == "crop" and modes[0]["crop_x"] == 656


def test_filter_complex_crop_only():
    modes = [{"mode": "crop", "crop_x": 100, "start": 0.0, "end": 2.0}]
    graph, out_label = build_filter_complex(modes, out_w=1080, out_h=1920)
    assert "crop=608:1080:100:0" in graph
    # setsar=1 after scale: without it the 608x1080 crop carries SAR 1216:1215
    # into the encode (and concat rejects mismatched SAR against fill segments)
    assert "setsar=1" in graph
    # single segment: no concat, just a null passthrough to [vout]
    assert "null[vout]" in graph
    assert "concat" not in graph
    assert out_label == "[vout]"


def test_filter_complex_fill_only():
    modes = [{"mode": "fill", "start": 0.0, "end": 2.0}]
    graph, out_label = build_filter_complex(modes, out_w=1080, out_h=1920)
    assert "boxblur" in graph and "overlay" in graph
    # the scale-increase+crop background path yields SAR 10240:10239; setsar=1
    # forces square pixels so the encode does not carry non-square SAR
    assert "setsar=1" in graph
    assert "null[vout]" in graph and "concat" not in graph
    assert out_label == "[vout]"


def test_filter_complex_mixed():
    modes = [
        {"mode": "crop", "crop_x": 100, "start": 0.0, "end": 1.0},
        {"mode": "fill", "start": 1.0, "end": 2.0},
    ]
    graph, out_label = build_filter_complex(modes, out_w=1080, out_h=1920)
    assert "split" in graph and "boxblur" in graph and "overlay" in graph
    assert "concat=n=2" in graph
    # one setsar=1 per branch (crop scale + fill overlay): concat rejects
    # mismatched SAR between the two segment outputs otherwise
    assert graph.count("setsar=1") == 2
    assert out_label == "[vout]"


def test_crop_x_clamped_to_bounds():
    shots = [(0.0, 1.0)]
    left = decide_shot_modes([{"t": 0.0, "n": 1, "cx": [0.0]}], shots, out_w=1080, src_w=1920)
    assert left[0]["mode"] == "crop" and left[0]["crop_x"] == 0
    right = decide_shot_modes([{"t": 0.0, "n": 1, "cx": [1.0]}], shots, out_w=1080, src_w=1920)
    assert right[0]["mode"] == "crop" and right[0]["crop_x"] == 1920 - 608  # max_x = 1312


def test_multiple_faces_sampled_separately():
    # any sample with >=2 faces in a shot forces fill, even if single-face
    # samples bracket it
    shots = [(0.0, 1.5)]
    samples = [
        {"t": 0.0, "n": 1, "cx": [0.5]},
        {"t": 0.5, "n": 2, "cx": [0.2, 0.8]},
        {"t": 1.0, "n": 1, "cx": [0.5]},
    ]
    modes = decide_shot_modes(samples, shots, out_w=1080, src_w=1920)
    assert modes[0]["mode"] == "fill"


def test_filter_complex_preserves_audio_plan():
    modes = [
        {"mode": "crop", "crop_x": 100, "start": 0.0, "end": 1.0},
        {"mode": "fill", "start": 1.0, "end": 2.0},
    ]
    graph, vout = build_filter_complex(modes, out_w=1080, out_h=1920)
    cmd = _build_ffmpeg_cmd("in.mp4", "out.mp4", graph, vout)
    # video map first, then optional audio passthrough; audio never enters the
    # filtergraph (concat is video-only, a=0)
    maps = [cmd[i + 1] for i, c in enumerate(cmd) if c == "-map"]
    assert maps == [vout, "0:a?"]
    assert ":a=0" in graph
    assert "libx264" in cmd and "veryfast" in cmd and "+faststart" in cmd
    assert "aac" in cmd


def test_reframe_clip_returns_false_on_ffmpeg_failure(monkeypatch):
    import reframe.hybrid_reframer as hr

    class FakeCompleted:
        returncode = 1

    monkeypatch.setattr("subprocess.run", lambda *a, **k: FakeCompleted())
    modes = [{"mode": "crop", "crop_x": 100, "start": 0.0, "end": 1.0}]
    assert hr.reframe_clip("in.mp4", "out.mp4", modes) is False


# ============================================================
# Caption burn-in (spec §5) — controller follow-up Task 10
# ============================================================

def test_filter_complex_burns_caption(tmp_path):
    """ass= appended AFTER the final concat/null step, on the [vout] chain."""
    ass = tmp_path / "clip_01_caption.ass"
    ass.write_text("[Script Info]\n", encoding="utf-8")
    modes = [{"mode": "crop", "crop_x": 100, "start": 0.0, "end": 2.0}]
    graph, out_label = build_filter_complex(modes, out_w=1080, out_h=1920, caption_file=str(ass))
    # escaping copied from vendored core/reframer.py (:93/:307):
    # backslashes -> forward slashes, ':' escaped for the filtergraph
    escaped = str(ass).replace("\\", "/").replace(":", "\\:")
    assert f",ass='{escaped}'" in graph
    # single mode: null passthrough output -> ass -> [vout]
    assert f"null,ass='{escaped}'[vout]" in graph
    assert out_label == "[vout]"


def test_filter_complex_caption_burned_after_concat(tmp_path):
    """Multi-shot: concat output -> ass -> [vout] (captions follow the final geometry)."""
    ass = tmp_path / "clip_02_caption.ass"
    ass.write_text("[Script Info]\n", encoding="utf-8")
    modes = [
        {"mode": "crop", "crop_x": 100, "start": 0.0, "end": 1.0},
        {"mode": "fill", "start": 1.0, "end": 2.0},
    ]
    graph, out_label = build_filter_complex(modes, out_w=1080, out_h=1920, caption_file=str(ass))
    escaped = str(ass).replace("\\", "/").replace(":", "\\:")
    assert f"concat=n=2:v=1:a=0,ass='{escaped}'[vout]" in graph
    assert out_label == "[vout]"


def test_filter_complex_without_caption_has_no_ass():
    modes = [{"mode": "crop", "crop_x": 100, "start": 0.0, "end": 2.0}]
    graph, _ = build_filter_complex(modes, out_w=1080, out_h=1920)
    assert "ass=" not in graph

    graph, _ = build_filter_complex(modes, out_w=1080, out_h=1920, caption_file=None)
    assert "ass=" not in graph


def test_filter_complex_missing_caption_file_is_noop(tmp_path):
    """Missing ASS file falls back to caption-free output (root's if-exists behavior)."""
    modes = [{"mode": "crop", "crop_x": 100, "start": 0.0, "end": 2.0}]
    graph, _ = build_filter_complex(modes, caption_file=str(tmp_path / "missing.ass"))
    assert "ass=" not in graph


def test_reframe_clip_threads_caption_to_ffmpeg(monkeypatch, tmp_path):
    """reframe_clip passes caption_file through into the ffmpeg filter_complex."""
    import reframe.hybrid_reframer as hr

    ass = tmp_path / "c.ass"
    ass.write_text("[Script Info]\n", encoding="utf-8")
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = list(cmd)

        class FakeCompleted:
            returncode = 0
        return FakeCompleted()

    monkeypatch.setattr("subprocess.run", fake_run)
    modes = [{"mode": "crop", "crop_x": 0, "start": 0.0, "end": 1.0}]
    assert hr.reframe_clip("in.mp4", "out.mp4", modes, caption_file=str(ass)) is True
    graph = captured["cmd"][captured["cmd"].index("-filter_complex") + 1]
    assert ",ass='" in graph
    escaped = str(ass).replace("\\", "/").replace(":", "\\:")
    assert f"ass='{escaped}'" in graph


def test_reframe_clip_without_caption_keeps_pure_cmd(monkeypatch, tmp_path):
    """_build_ffmpeg_cmd stays pure: no caption -> graph unchanged, no ass=."""
    import reframe.hybrid_reframer as hr

    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = list(cmd)

        class FakeCompleted:
            returncode = 0
        return FakeCompleted()

    monkeypatch.setattr("subprocess.run", fake_run)
    modes = [{"mode": "crop", "crop_x": 0, "start": 0.0, "end": 1.0}]
    assert hr.reframe_clip("in.mp4", "out.mp4", modes) is True
    graph = captured["cmd"][captured["cmd"].index("-filter_complex") + 1]
    assert "ass=" not in graph
    assert graph.endswith("[vout]")


# ============================================================
# Cold open: ordered source spans (core/timeline.py)
# ============================================================

TWO_SHOTS = [
    {"mode": "crop", "crop_x": 100, "start": 0.0, "end": 10.0},
    {"mode": "fill", "start": 10.0, "end": 20.0},
]


def test_timeline_graph_intersects_shots_with_spans_in_output_order():
    # cold open 15-17.5 (fill shot), then the body 0-12 (crop shot + start of fill)
    graph, out_label = build_filter_complex(TWO_SHOTS, timeline=[(15.0, 17.5), (0.0, 12.0)])
    parts = graph.split(";")
    # every piece keeps its shot's own crop / fill block — the frame's look
    # is decided by the shot it belongs to, never by the span
    assert parts[0] == "[0:v]trim=start=15.0:end=17.5,setpts=PTS-STARTPTS,split[b0][f0]"
    assert "[1:v]trim=start=0.0:end=10.0,setpts=PTS-STARTPTS,crop=608:1080:100:0" in parts[4]
    assert "[1:v]trim=start=10.0:end=12.0,setpts=PTS-STARTPTS,split[b2][f2]" in parts[5]
    assert "concat=n=3:v=1:a=0" in graph            # 3 pieces, video only
    # audio follows the same cuts: one atrim per span, then an audio concat
    assert "[0:a]atrim=start=15.000000:end=17.500000,asetpts=PTS-STARTPTS[a0]" in parts
    assert "[1:a]atrim=start=0.000000:end=12.000000,asetpts=PTS-STARTPTS[a1]" in parts
    assert parts[-1] == "[a0][a1]concat=n=2:v=0:a=1[aout]"
    assert out_label == "[vout]"                     # return shape unchanged
    # video chain ends on [vout] BEFORE the audio chain starts
    assert graph.index("concat=n=3:v=1:a=0[vout]") < graph.index("[0:a]atrim")


def test_timeline_captions_still_ride_on_the_video_chain(tmp_path):
    ass = tmp_path / "c.ass"
    ass.write_text("[Script Info]\n", encoding="utf-8")
    graph, _ = build_filter_complex(TWO_SHOTS[:1], caption_file=str(ass), timeline=[(5.0, 7.0), (0.0, 10.0)])
    escaped = str(ass).replace("\\", "/").replace(":", "\\:")
    # ass= binds the VIDEO chain ([vout]); the audio concat is a separate chain
    assert f"concat=n=2:v=1:a=0,ass='{escaped}'[vout];[0:a]atrim" in graph
    assert "[aout],ass=" not in graph


def test_contiguous_graph_is_untouched_by_the_new_arguments():
    plain, vout = build_filter_complex(TWO_SHOTS, caption_file=None)
    for kwargs in ({}, {"timeline": None}, {"timeline": [], "has_audio": False, "fontsdir": None}):
        assert build_filter_complex(TWO_SHOTS, caption_file=None, **kwargs) == (plain, vout)
    assert "atrim" not in plain


def test_audio_map_follows_the_timeline_only_when_there_is_audio():
    from reframe.hybrid_reframer import _audio_out_label
    assert _audio_out_label(None) == "0:a?"
    assert _audio_out_label([(5.0, 7.0), (0.0, 10.0)]) == "[aout]"
    assert _audio_out_label([(5.0, 7.0), (0.0, 10.0)], has_audio=False) == "0:a?"
    graph, vout = build_filter_complex(TWO_SHOTS[:1], timeline=[(5.0, 7.0), (0.0, 10.0)])
    cmd = _build_ffmpeg_cmd("in.mp4", "out.mp4", graph, vout, audio=_audio_out_label([(0, 1), (2, 3)]))
    maps = [cmd[i + 1] for i, c in enumerate(cmd) if c == "-map"]
    assert maps == ["[vout]", "[aout]"]


def test_reframe_clip_timeline_probes_audio_and_threads_the_spans(monkeypatch):
    import reframe.hybrid_reframer as hr

    seen = {}

    def fake_run(cmd, **kwargs):
        if cmd[0] == "ffprobe":
            seen["probe"] = cmd
            seen["audio"] = True
            return type("R", (), {"returncode": 0, "stdout": "1\n"})()

        seen["cmd"] = list(cmd)
        return type("R", (), {"returncode": 0})()

    monkeypatch.setattr("subprocess.run", fake_run)
    ok = hr.reframe_clip("in.mp4", "out.mp4", TWO_SHOTS, timeline=[(5.0, 7.0), (0.0, 10.0)],
                         fontsdir="/fonts")
    assert ok is True
    assert seen["probe"][0] == "ffprobe" and "-select_streams" in seen["probe"]
    graph = seen["cmd"][seen["cmd"].index("-filter_complex") + 1]
    assert "[aout]" in graph and "atrim=start=5.000000:end=7.000000" in graph
    maps = [seen["cmd"][i + 1] for i, c in enumerate(seen["cmd"]) if c == "-map"]
    assert maps == ["[vout]", "[aout]"]
    # one input per span: a shared input buffers the whole body in memory
    assert [seen["cmd"][i + 1] for i, c in enumerate(seen["cmd"]) if c == "-i"] == ["in.mp4", "in.mp4"]


def test_reframe_clip_without_timeline_never_probes(monkeypatch):
    import reframe.hybrid_reframer as hr

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd[0])
        return type("R", (), {"returncode": 0})()

    monkeypatch.setattr("subprocess.run", fake_run)
    hr.reframe_clip("in.mp4", "out.mp4", TWO_SHOTS)
    assert calls == ["ffmpeg"]                        # the old path: no extra process


def test_reframe_clip_source_without_audio_is_rendered_video_only(monkeypatch):
    import reframe.hybrid_reframer as hr

    def fake_run(cmd, **kwargs):
        if cmd[0] == "ffprobe":
            return type("R", (), {"returncode": 0, "stdout": ""})()   # no audio stream
        seen.append(list(cmd))
        return type("R", (), {"returncode": 0})()

    seen = []
    monkeypatch.setattr("subprocess.run", fake_run)
    assert hr.reframe_clip("in.mp4", "out.mp4", TWO_SHOTS, timeline=[(5.0, 7.0), (0.0, 10.0)]) is True
    cmd = seen[0]
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "atrim" not in graph
    maps = [cmd[i + 1] for i, c in enumerate(cmd) if c == "-map"]
    assert maps == ["[vout]", "0:a?"]               # optional map: nothing to take


def test_caption_filter_adds_fontsdir_only_for_an_existing_dir(tmp_path):
    from reframe.hybrid_reframer import _caption_filter
    ass = tmp_path / "c.ass"
    ass.write_text("[Script Info]\n", encoding="utf-8")
    fonts = tmp_path / "fonts"
    assert "fontsdir" not in _caption_filter(str(ass))
    assert "fontsdir" not in _caption_filter(str(ass), str(tmp_path / "missing"))
    fonts.mkdir()
    assert f":fontsdir='{fonts}'" in _caption_filter(str(ass), str(fonts))



def test_failed_render_leaves_no_partial_file(monkeypatch, tmp_path):
    import reframe.hybrid_reframer as hr

    out = tmp_path / "clip_1_9x16.mp4"

    def killed(cmd, **kwargs):
        out.write_bytes(b"half an mp4")
        return type("R", (), {"returncode": -9, "stderr": b"Killed"})()

    monkeypatch.setattr("subprocess.run", killed)
    assert hr.reframe_clip("in.mp4", str(out), TWO_SHOTS) is False
    assert not out.exists()                          # the composer would pick it up as a clip
