# vps/tests/test_hook_cover_fonts.py
"""Regression tests for VPS hook cover font bundling, cross-platform fallback,
WYSIWYG style preview rendering, and dashboard hook-style picker API.

Guards against the Linux container bug where all font paths pointed to
C:/Windows/Fonts/... and Pillow fell back to the tiny 10px bitmap default font.
"""
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from PIL import Image

import config
import dashboard_service
from core.ffmpeg_utils import build_source_overlay_filter
from core.hook_cover_generator import HookCoverGenerator


@pytest.fixture(autouse=True)
def _restore_hook_style():
    original = config.HOOK_TEXT_STYLE
    yield
    config.HOOK_TEXT_STYLE = original


@pytest.fixture
def client():
    from main_pipeline import app
    app.config["TESTING"] = True
    return app.test_client()


# ============================================================
# Font bundling & Pillow rendering size guards
# ============================================================

def test_all_preset_fonts_bundled_and_resolved():
    gen = HookCoverGenerator()
    expected = {
        "viral_pop": "Bangers-Regular.ttf",
        "neon_energy": "FredokaOne-Regular.ttf",
        "clean_pro": "Poppins-Black.ttf",
        "cinematic": "Oswald-Bold.ttf",
    }
    assert set(expected) <= set(config.HOOK_TEXT_STYLE_PRESETS)

    for key, filename in expected.items():
        info = gen.resolve_font_info(key)
        assert info["font_found"] is True, f"{key} preset font missing"
        assert info["font_file"] == filename
        assert os.path.isfile(info["font_path"])


@pytest.mark.parametrize("style_key", ["viral_pop", "neon_energy", "clean_pro", "cinematic"])
def test_render_text_layer_produces_large_readable_glyphs(style_key):
    """Rendered text bounding box must be full-size (>= 70px tall), never 10px bitmap."""
    gen = HookCoverGenerator()
    img, bottom_y = gen._render_text_layer(
        text='"TIKTOK SHOP TUTUP"',
        style=config.HOOK_TYPE_STYLES["quote"],
        width=1080,
        height=1920,
        text_style_key=style_key,
    )
    assert img.size == (1080, 1920)
    bbox = img.getbbox()
    assert bbox is not None
    rendered_w = bbox[2] - bbox[0]
    rendered_h = bbox[3] - bbox[1]
    assert rendered_w >= 400, f"{style_key}: text width too small ({rendered_w}px)"
    assert rendered_h >= 70, f"{style_key}: text height too small ({rendered_h}px)"
    assert bottom_y > 900


def test_fallback_without_any_ttf_still_respects_font_size(monkeypatch):
    """Even if zero TTF files exist on the host, Pillow must not fall back to 10px bitmap."""
    gen = HookCoverGenerator()
    monkeypatch.setattr(os.path, "isfile", lambda _p: False)

    img, _ = gen._render_text_layer(
        text='"TIKTOK SHOP TUTUP"',
        style=config.HOOK_TYPE_STYLES["quote"],
        width=1080,
        height=1920,
        text_style_key="viral_pop",
    )
    bbox = img.getbbox()
    assert bbox is not None
    rendered_h = bbox[3] - bbox[1]
    # Pillow >= 10.1 load_default(size=95) renders at full requested size (~80+px)
    assert rendered_h >= 50, f"fallback text collapsed to tiny bitmap ({rendered_h}px)"


def test_source_overlay_filter_omits_missing_windows_fontfile(monkeypatch):
    monkeypatch.setattr(os.path, "isfile", lambda _p: False)
    filt = build_source_overlay_filter("SUARA BERKELAS", target_height=1920, font_size=36)
    assert "drawtext=text='Source\\: SUARA BERKELAS':" in filt
    assert "Windows/Fonts" not in filt
    assert "fontfile=" not in filt
    assert "fontsize=36:" in filt


@pytest.mark.parametrize("style_key", ["viral_pop", "neon_energy", "clean_pro", "cinematic"])
def test_render_style_preview_png_valid_dimensions(style_key):
    gen = HookCoverGenerator()
    png_bytes = gen.render_style_preview_png(style_key, sample_text='"CONTOH HOOK MANTAP"')
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    im = Image.open(io.BytesIO(png_bytes))
    assert im.size == (540, 250)


def test_render_style_preview_unknown_raises():
    gen = HookCoverGenerator()
    with pytest.raises(KeyError):
        gen.render_style_preview_png("does_not_exist")


# ============================================================
# Persistence & Dashboard API
# ============================================================

def test_save_and_load_persisted_hook_style(tmp_path):
    res = dashboard_service.save_hook_style("cinematic", agent_data_dir=str(tmp_path))
    assert res["ok"] is True
    assert res["active_style"] == "cinematic"
    assert config.HOOK_TEXT_STYLE == "cinematic"

    saved_file = tmp_path / dashboard_service.SETTINGS_FILENAME
    assert saved_file.is_file()
    assert json.loads(saved_file.read_text(encoding="utf-8"))["hook_text_style"] == "cinematic"

    # Simulate fresh process boot with default style, then restore from disk
    config.HOOK_TEXT_STYLE = "viral_pop"
    dashboard_service.load_persisted_settings(agent_data_dir=str(tmp_path))
    assert config.HOOK_TEXT_STYLE == "cinematic"


def test_save_hook_style_rejects_unknown_without_writing(tmp_path):
    res = dashboard_service.save_hook_style("nonexistent", agent_data_dir=str(tmp_path))
    assert res["ok"] is False
    assert config.HOOK_TEXT_STYLE == "viral_pop"
    assert not (tmp_path / dashboard_service.SETTINGS_FILENAME).exists()


def test_hook_style_routes_get_post_preview_and_guard(client, monkeypatch, tmp_path):
    monkeypatch.setattr(dashboard_service, "DEFAULT_AGENT_DATA_DIR", str(tmp_path))

    # GET list
    resp = client.get("/api/dashboard/hook-style")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["active_style"] == "viral_pop"
    keys = [p["key"] for p in body["presets"]]
    assert keys == ["viral_pop", "neon_energy", "clean_pro", "cinematic"]
    assert all(p["font_found"] is True for p in body["presets"])

    # POST same-origin guard blocks non-local
    resp = client.post(
        "/api/dashboard/hook-style",
        json={"style": "clean_pro"},
        environ_base={"REMOTE_ADDR": "203.0.113.7"},
    )
    assert resp.status_code == 403
    assert config.HOOK_TEXT_STYLE == "viral_pop"

    # POST valid style from local
    resp = client.post(
        "/api/dashboard/hook-style",
        json={"style": "clean_pro"},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    )
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True
    assert config.HOOK_TEXT_STYLE == "clean_pro"

    # POST invalid style -> 400
    resp = client.post(
        "/api/dashboard/hook-style",
        json={"style": "bogus"},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    )
    assert resp.status_code == 400
    assert config.HOOK_TEXT_STYLE == "clean_pro"

    # GET preview PNG valid + custom text
    resp = client.get("/api/dashboard/hook-style/preview/viral_pop?text=TES%20FONT")
    assert resp.status_code == 200
    assert resp.mimetype == "image/png"
    assert resp.data[:8] == b"\x89PNG\r\n\x1a\n"

    # GET preview unknown -> 404
    resp = client.get("/api/dashboard/hook-style/preview/unknown_style")
    assert resp.status_code == 404

    # /api/dashboard/system exposes hook_styles + active config
    resp = client.get("/api/dashboard/system")
    assert resp.status_code == 200
    sys_body = resp.get_json()
    assert sys_body["config"]["hook_text_style"] == "clean_pro"
    assert sys_body["hook_styles"]["active_style"] == "clean_pro"

    # Dashboard HTML contains the picker panel
    html_resp = client.get("/dashboard")
    assert b"panel-hook-style" in html_resp.data
    assert b"hook-style-grid" in html_resp.data
