# vps/tests/test_config_defaults.py
"""Pin shipped defaults for env-driven knobs (config import-time values) and
regression-guard recent manual tweaks: boundary snap ON with standard
lookbacks, and the caption block at margin_v=518 (moved from 672 to sit below
the face zone / above the TikTok bottom UI)."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config


# ============================================================
# Boundary snap knobs (config.py _env_flag / _env_float defaults)
# ============================================================

def test_boundary_snap_defaults_on_with_standard_lookbacks():
    assert config.VPS_BOUNDARY_SNAP is True
    assert config.VPS_SNAP_END_LOOKBACK_S == 8.0
    assert config.VPS_SNAP_START_LOOKBACK_S == 3.0


def test_env_flag_off_variants(monkeypatch):
    from config import _env_flag
    for raw in ("0", "false", "FALSE", "False", "off", "OFF", "no", "NO", "", "   ", " 0 "):
        monkeypatch.setenv("VPS_TEST_FLAG", raw)
        assert _env_flag("VPS_TEST_FLAG", "1") is False, repr(raw)


def test_env_flag_on_variants_and_default(monkeypatch):
    from config import _env_flag
    for raw in ("1", "true", "TRUE", "yes", "on", " 1 "):
        monkeypatch.setenv("VPS_TEST_FLAG", raw)
        assert _env_flag("VPS_TEST_FLAG", "1") is True, repr(raw)
    monkeypatch.delenv("VPS_TEST_FLAG", raising=False)
    assert _env_flag("VPS_TEST_FLAG", "1") is True  # unset -> default wins


def test_env_float_rejects_unparsable_and_non_positive(monkeypatch):
    from config import _env_float
    for raw in ("abc", "", "   ", "nan", "NaN", "inf", "-inf", "1e999",
                "-1", "-8.0", "0", "0.0"):
        monkeypatch.setenv("VPS_TEST_FLOAT", raw)
        assert _env_float("VPS_TEST_FLOAT", 8.0) == 8.0, repr(raw)


def test_env_float_accepts_positive_values(monkeypatch):
    from config import _env_float
    monkeypatch.setenv("VPS_TEST_FLOAT", " 12.5 ")
    assert _env_float("VPS_TEST_FLOAT", 8.0) == 12.5
    monkeypatch.setenv("VPS_TEST_FLOAT", "3")
    assert _env_float("VPS_TEST_FLOAT", 8.0) == 3.0


# ============================================================
# Caption positioning (CAPTION_POSITION_BY_MODE margin_v = 518)
# ============================================================

def test_caption_position_margin_v_pinned_to_518():
    """Regression guard: the caption block moved from 65% (672) to 70% from
    top (518) to stay below the face zone; pin all three modes."""
    for mode in ("scale_to_fit", "crop", "default"):
        entry = config.CAPTION_POSITION_BY_MODE[mode]
        assert entry["alignment"] == 2, mode
        assert entry["margin_v"] == 518, mode


def test_hormozi_ass_crop_style_carries_margin_518(tmp_path):
    """The generated hormozi ASS for the crop mode actually carries 518 in its
    Style line (config value reaches the burned-in output)."""
    from core.caption_generator import CaptionGenerator
    transcript = {"segments": [
        {"id": "0", "start": 0.0, "end": 2.0, "text": "uji coba margin",
         "words": [
             {"word": "uji", "start": 0.0, "end": 1.0},
             {"word": "coba", "start": 1.0, "end": 1.5},
             {"word": "margin", "start": 1.5, "end": 2.0},
         ]},
    ]}
    out_path = str(tmp_path / "uji.ass")
    CaptionGenerator().generate_captions(
        transcript=transcript, output_path=out_path,
        video_width=1080, video_height=1920, style="hormozi",
        clip_start=0.0, clip_end=2.0, reframe_mode="crop", language="id")

    style_lines = [line for line in open(out_path, encoding="utf-8").read().splitlines()
                   if line.startswith("Style:")]
    assert style_lines, "no ASS Style line generated"
    assert "518" in style_lines[0]


# ============================================================
# Clip moments + opening (docs/plans/2026-12-17-clip-quality-and-content-map-design.md)
# ============================================================

def test_clip_quality_flag_defaults():
    """Content map, gate, masking, frame-0 check, head trim, topic ranking,
    the cold open and the TTS hook cover are ON; only the topic sticker is
    OFF (it stays an opt-in experiment)."""
    assert config.VPS_CONTENT_MAP is True
    assert config.VPS_CLIP_GATE is True
    assert config.VPS_MASK_TRANSCRIPT is True
    assert config.VPS_CONTENT_MAP_LLM is True
    assert config.VPS_COLD_OPEN is True
    assert config.VPS_TOPIC_STICKER is False
    assert config.VPS_FRAME0_CHECK is True
    assert config.VPS_HEAD_TRIM is True
    assert config.VPS_TOPIC_SCORE is True
    assert config.HOOK_COVER_ENABLED is True


def test_clip_supply_and_rank_weights():
    assert (config.AI_CLIP_TARGET_RATIO, config.AI_CLIP_MIN_COUNT, config.AI_CLIP_MAX_COUNT) == (10, 3, 8)
    weights = config.CLIP_RANK_WEIGHTS
    assert abs(weights["viral"] + weights["topic"] - 1.0) < 1e-9
    assert weights["editor_highlight_bonus"] > 0
    # core/settings_manager mirrors the supply defaults (dashboard "reset to defaults")
    from core.settings_manager import DEFAULT_SETTINGS
    assert (DEFAULT_SETTINGS['AI_CLIP_TARGET_RATIO'], DEFAULT_SETTINGS['AI_CLIP_MIN_COUNT'],
            DEFAULT_SETTINGS['AI_CLIP_MAX_COUNT']) == (10, 3, 8)


def test_opening_configs_are_consistent():
    cold = config.COLD_OPEN_CONFIG
    assert 0 < cold["min_sec"] < cold["max_sec"] <= 10
    sticker = config.TOPIC_STICKER_CONFIG
    assert sticker["text_color"].endswith("202020") and sticker["box_color"].endswith("FFFFFF")
    assert 0 < sticker["fade_out_sec"] < sticker["duration_sec"]
    assert 0.15 < sticker["margin_v"] / 1920 < 0.40       # clear of top and bottom UI
