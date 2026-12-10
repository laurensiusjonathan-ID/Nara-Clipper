# vps/tests/test_tebar_uploader.py
"""Offline unit tests for the Tebar upload backend (spec-vps-tebar-uploader).

Covers CAP-1..CAP-4 + the edge-case matrix + review-pass-1 guards:
- backend auto-detection / override (settings.resolve_upload_backend)
- build_uploader factory (Tebar vs YouTube OAuth fallback)
- explicit account binding + fail-fast listing (resolve_account, cached)
- quota/pause pre-check (check_ready): paused, quota exhausted, fail-closed
  on empty/incomplete payloads, non-boolean paused tolerated ("true"/"1")
- raw vs chunked media upload (mocked transport, exact part sizes, byte
  total verified before complete)
- deterministic Idempotency-Key (UUIDv5) + weak-dedupe fallback
- sanitization incl. change logging; posts 2xx without id -> ClipUploadError
- OSError (stat/open) wrapped into ClipUploadError
- fatal (UploaderError) vs per-clip (ClipUploadError) error mapping
- 429 retry honoring Retry-After (capped at 120 s)
- state_store dedupe fix + backward-compatible upload_log round-trip
- upload_only_runner per-clip isolation, bookkeeping isolation (archive
  failure != clip failure), summary.failed_clips, checkpoint
- run_once contract (the production path): per-clip isolation, fatal abort,
  idempotency_seed = dedupe key + backend log fields
- run_profile_whoami readable error output

Everything is offline: the HTTP layer is replaced by FakeTebarAPI wired onto
the uploader's requests.Session, and vps/conftest.py additionally rejects any
socket connection to api.tebar.app — no real network traffic is possible.
"""
import json
import logging
import os
import sys
import types
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests

AGENT_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agent"
)
if AGENT_DIR not in sys.path:
    sys.path.insert(0, AGENT_DIR)


def _ensure_module(name: str) -> None:
    """Test-env shim: src.runner imports channel_checker -> feedparser, which
    the repo-local test venv does not install. Stub the module (its code is
    never executed — the run_once tests monkeypatch
    fetch_new_videos_for_source) so the contract tests stay runnable offline
    on fresh clones. The real module wins where it IS installed."""
    try:
        __import__(name)
    except ImportError:
        sys.modules[name] = types.ModuleType(name)


_ensure_module("feedparser")

import run_profile_whoami as whoami_module  # noqa: E402
from src import runner as runner_module  # noqa: E402
from src import tebar_uploader as tebar_uploader_module  # noqa: E402
from src import upload_only_runner  # noqa: E402
from src.models import ClipCandidate, SourceVideo, UploadOutcome  # noqa: E402
from src.settings import (  # noqa: E402
    AppPaths,
    get_tebar_api_base_url,
    get_tebar_api_key,
    get_upload_backend,
    resolve_upload_backend,
)
from src.state_store import StateStore  # noqa: E402
from src.tebar_uploader import TebarUploader  # noqa: E402
from src.upload_only_runner import run_upload_only  # noqa: E402
from src.upload_output_scanner import OutputClipCandidate  # noqa: E402
from src.uploader_base import (  # noqa: E402
    ClipUploadError,
    TebarBackend,
    UploaderError,
    YouTubeBackend,
    build_uploader,
)
from src.runner import run_once  # noqa: E402

TEBAR_BASE = "https://api.tebar.app/v1"

ACCOUNTS = [
    {"id": "uuid-yt-1", "platform": "youtube", "username": "obrolangenzi",
     "display_name": "Obrolan Enzi", "status": "active"},
    {"id": "uuid-tt-1", "platform": "tiktok", "username": "obrolangenzi",
     "status": "active"},
    {"id": "uuid-yt-2", "platform": "youtube", "username": "second-yt",
     "display_name": "Second", "status": "inactive"},
]


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    """Never actually sleep in tests (429 backoff, complete retries)."""
    sleeps = []
    monkeypatch.setattr(tebar_uploader_module.time, "sleep",
                        lambda s: sleeps.append(s))
    return sleeps


# ============================================================
# fake transport
# ============================================================

class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None):
        self.status_code = status_code
        self.headers = headers or {}
        self._payload = payload
        self.content = (
            json.dumps(payload).encode("utf-8") if payload is not None else b""
        )
        self.reason = "fake"

    def json(self):
        if self._payload is None:
            raise ValueError("no json body")
        return self._payload


class FakeTebarAPI:
    """Stands in for requests.Session.request. Routes: (method, path) ->
    FakeResponse | list of FakeResponses (popped in order) | callable(call) ->
    FakeResponse. Every call is recorded for assertions."""

    def __init__(self, routes=None):
        self.routes = routes or {}
        self.calls = []

    def __call__(self, method, url, params=None, json=None, data=None,
                 headers=None, timeout=None):
        path = url[len(TEBAR_BASE):] if url.startswith(TEBAR_BASE) else url
        call = {"method": method, "path": path, "params": params, "json": json,
                "data": data, "headers": headers or {}, "timeout": timeout}
        self.calls.append(call)
        route = self.routes.get((method, path))
        if route is None:
            raise AssertionError(f"unexpected Tebar call: {method} {path}")
        if isinstance(route, list):
            return route.pop(0)
        if callable(route):
            return route(call)
        return route


def _uploader(routes=None) -> tuple:
    uploader = TebarUploader(api_key="tb_live_test", base_url=TEBAR_BASE)
    fake = FakeTebarAPI(routes)
    uploader._session.request = fake
    return uploader, fake


# ============================================================
# CAP-1: backend detection + factory
# ============================================================

def test_resolve_backend_auto_detect(monkeypatch):
    assert resolve_upload_backend({}) == "youtube"
    monkeypatch.setenv("TEBAR_API_KEY", "  tb_live_x  ")
    assert resolve_upload_backend({}) == "tebar"
    assert get_tebar_api_key() == "tb_live_x"  # stripped, ready for Bearer
    monkeypatch.setenv("UPLOAD_BACKEND", "auto")
    assert resolve_upload_backend({}) == "tebar"


def test_resolve_backend_override(monkeypatch):
    monkeypatch.setenv("TEBAR_API_KEY", "k")
    monkeypatch.setenv("UPLOAD_BACKEND", "youtube")
    assert resolve_upload_backend({}) == "youtube"  # override beats the key

    monkeypatch.setenv("UPLOAD_BACKEND", "tebar")
    assert resolve_upload_backend({}) == "tebar"

    # tebar override without a key = fatal configuration error
    monkeypatch.delenv("TEBAR_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="TEBAR_API_KEY"):
        resolve_upload_backend({})

    # unknown value = fatal configuration error too
    monkeypatch.setenv("UPLOAD_BACKEND", "nonsense")
    assert get_upload_backend() == "nonsense"
    with pytest.raises(RuntimeError, match="UPLOAD_BACKEND"):
        resolve_upload_backend({})


def test_tebar_base_url_default_and_strip_guard(monkeypatch):
    assert get_tebar_api_base_url() == TEBAR_BASE
    monkeypatch.setenv("TEBAR_API_BASE_URL", "http://127.0.0.1:9999/v1/")
    assert get_tebar_api_base_url() == "http://127.0.0.1:9999/v1"
    # guard: whitespace-only override must NOT yield an empty base URL
    monkeypatch.setenv("TEBAR_API_BASE_URL", "   ")
    assert get_tebar_api_base_url() == TEBAR_BASE


def _make_paths(tmp_path: Path) -> AppPaths:
    root = tmp_path / "agent"
    for sub in ("data", "config", "tokens", "spool/pending", "spool/uploaded",
                "logs", "clips"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    return AppPaths(
        root=root,
        data_dir=root / "data",
        config_dir=root / "config",
        tokens_dir=root / "tokens",
        spool_pending=root / "spool" / "pending",
        spool_uploaded=root / "spool" / "uploaded",
        logs_dir=root / "logs",
        lock_file=root / "data" / "agent.lock",
        state_file=root / "data" / "state.json",
        upload_state_file=root / "data" / "upload_state.json",
        upload_log_file=root / "data" / "upload_log.json",
        daily_uploads_file=root / "data" / "daily_uploads.json",
    )


def test_build_uploader_selects_backend(tmp_path, monkeypatch):
    paths = _make_paths(tmp_path)
    assert build_uploader(paths, {}).backend == "youtube"
    assert isinstance(build_uploader(paths, {}), YouTubeBackend)

    monkeypatch.setenv("TEBAR_API_KEY", "k")
    backend = build_uploader(paths, {})
    assert isinstance(backend, TebarBackend)
    assert backend.backend == "tebar"
    # no HTTP was touched (the factory only constructs the client)


# ============================================================
# CAP-3: quota/pause pre-check (incl. fail-closed guards)
# ============================================================

def _quota_routes(quota_payload):
    return {("GET", "/accounts/youtube/upload-quota"): FakeResponse(200, quota_payload)}


def test_check_ready_ok(monkeypatch):
    uploader, fake = _uploader(_quota_routes({
        "used": 3, "limit": 1750, "user_used": 2, "user_limit": 10,
        "resets_at": "2026-12-11T08:05:00Z", "paused": False,
    }))
    quota = uploader.check_ready()
    assert quota["paused"] is False
    assert fake.calls[0]["headers"]["Authorization"] == "Bearer tb_live_test"
    assert "tb_live_test" not in fake.calls[0]["path"]  # header only


def test_check_ready_paused_blocks_run():
    uploader, _ = _uploader(_quota_routes({
        "used": 0, "limit": 1750, "user_used": 0, "user_limit": 10,
        "resets_at": "2026-12-11T08:05:00Z", "paused": True,
    }))
    with pytest.raises(UploaderError) as excinfo:
        uploader.check_ready()
    assert "paused" in str(excinfo.value)
    assert "resets_at=2026-12-11T08:05:00Z" in str(excinfo.value)


def test_check_ready_paused_non_boolean_tolerated():
    """paused as string "true"/"1" must still pause (fail-closed parsing)."""
    for paused_value in ("true", "True", "1"):
        uploader, _ = _uploader(_quota_routes({
            "used": 0, "limit": 1750, "user_used": 0, "user_limit": 10,
            "resets_at": "2026-12-11T08:05:00Z", "paused": paused_value,
        }))
        with pytest.raises(UploaderError, match="paused"):
            uploader.check_ready()


def test_check_ready_empty_payload_fail_closed():
    """Empty quota payload -> run-level failure, never 'assume quota ok'."""
    uploader, _ = _uploader(_quota_routes({}))
    with pytest.raises(UploaderError, match="empty"):
        uploader.check_ready()


def test_check_ready_incomplete_payload_fail_closed():
    for incomplete in (
        {"used": 0, "limit": 100},                          # user fields missing
        {"used": 0, "limit": 100, "user_used": 0},          # user_limit missing
        {"user_used": 0, "user_limit": 10},                 # global fields missing
    ):
        uploader, _ = _uploader(_quota_routes(incomplete))
        with pytest.raises(UploaderError, match="incomplete"):
            uploader.check_ready()


def test_check_ready_zero_limit_fail_closed():
    """Guard (g, review pass 2): limit 0 / user_limit 0 is a BLOCKED quota —
    fail closed, never 'no cap enforced'."""
    uploader, _ = _uploader(_quota_routes({
        "used": 0, "limit": 0, "user_used": 0, "user_limit": 10,
        "resets_at": "2026-12-11T08:05:00Z", "paused": False,
    }))
    with pytest.raises(UploaderError, match="blocked"):
        uploader.check_ready()

    uploader, _ = _uploader(_quota_routes({
        "used": 0, "limit": 1750, "user_used": 0, "user_limit": 0,
        "resets_at": "2026-12-11T08:05:00Z", "paused": False,
    }))
    with pytest.raises(UploaderError, match="blocked"):
        uploader.check_ready()


def test_check_ready_user_quota_exhausted_blocks_run():
    uploader, _ = _uploader(_quota_routes({
        "used": 0, "limit": 1750, "user_used": 10, "user_limit": 10,
        "resets_at": "2026-12-11T08:05:00Z", "paused": False,
    }))
    with pytest.raises(UploaderError, match="10/10"):
        uploader.check_ready()


def test_check_ready_global_quota_exhausted_blocks_run():
    uploader, _ = _uploader(_quota_routes({
        "used": 1750, "limit": 1750, "user_used": 0, "user_limit": 10,
        "resets_at": "2026-12-11T08:05:00Z", "paused": False,
    }))
    with pytest.raises(UploaderError, match="global"):
        uploader.check_ready()


def test_check_ready_unreachable_blocks_run():
    """An unverifiable Tebar connection pauses the run too — never a silent
    OAuth fallback (5xx maps to a per-clip error, promoted to run-level here)."""
    uploader, _ = _uploader({
        ("GET", "/accounts/youtube/upload-quota"): FakeResponse(
            503, {"error": {"code": "unavailable"}}),
    })
    with pytest.raises(UploaderError, match="pre-check failed"):
        uploader.check_ready()


# ============================================================
# CAP-2: explicit account binding (no auto-pick) + cache
# ============================================================

def test_resolve_account_from_profile_binding():
    uploader, fake = _uploader({("GET", "/accounts"): FakeResponse(
        200, {"accounts": ACCOUNTS})})
    account = uploader.resolve_account(
        {"profile_id": "main-upload", "tebar_account_id": "uuid-yt-1"})
    assert account["id"] == "uuid-yt-1"
    assert account["username"] == "obrolangenzi"
    assert len(fake.calls) == 1


def test_resolve_account_env_fallback(monkeypatch):
    monkeypatch.setenv("TEBAR_YOUTUBE_ACCOUNT_ID", "uuid-yt-1")
    uploader, _ = _uploader({("GET", "/accounts"): FakeResponse(
        200, {"accounts": ACCOUNTS})})
    account = uploader.resolve_account({"profile_id": "main-upload"})
    assert account["id"] == "uuid-yt-1"


def test_resolve_account_missing_binding_fail_fast_with_account_list():
    uploader, _ = _uploader({("GET", "/accounts"): FakeResponse(
        200, {"accounts": ACCOUNTS})})
    with pytest.raises(UploaderError) as excinfo:
        uploader.resolve_account({"profile_id": "main-upload"})
    message = str(excinfo.value)
    # the operator must be able to copy the right UUID from the message
    assert "uuid-yt-1" in message
    assert "obrolangenzi" in message
    assert "tebar_account_id" in message


def test_resolve_account_unknown_or_inactive_id_fail_fast():
    uploader, _ = _uploader({("GET", "/accounts"): FakeResponse(
        200, {"accounts": ACCOUNTS})})
    for bad_id in ("uuid-unknown", "uuid-yt-2"):  # unknown id + inactive account
        with pytest.raises(UploaderError, match="uuid-yt-1"):
            uploader.resolve_account(
                {"profile_id": "main-upload", "tebar_account_id": bad_id})


def test_resolve_account_cached_per_instance():
    """Guard (d): resolving the binding for N clips performs ONE GET /accounts
    per uploader instance (per run)."""
    uploader, fake = _uploader({("GET", "/accounts"): FakeResponse(
        200, {"accounts": ACCOUNTS})})
    for clip_number in range(1, 4):
        account = uploader.resolve_account(
            {"profile_id": "main-upload", "tebar_account_id": "uuid-yt-1"})
        assert account["id"] == "uuid-yt-1"
    account_calls = [c for c in fake.calls if c["path"] == "/accounts"]
    assert len(account_calls) == 1


# ============================================================
# CAP-2: media upload (raw + chunked, mocked, with guards)
# ============================================================

def test_upload_media_raw_small_file(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x" * 1024)
    uploader, fake = _uploader({
        ("POST", "/media/upload"): FakeResponse(201, {"id": "media-1"}),
    })
    assert uploader.upload_media(clip) == "media-1"
    call = fake.calls[0]
    assert call["method"] == "POST"
    assert call["params"] == {"name": "clip.mp4"}
    assert call["headers"]["Content-Type"] == "video/mp4"
    assert call["data"] == b"x" * 1024  # raw binary body, not JSON/multipart


def test_upload_media_missing_file_wraps_oserror():
    """Guard (e): stat OSError on a missing file -> ClipUploadError (per-clip),
    never a raw OSError leaking through the runner contract."""
    uploader, _ = _uploader({})
    with pytest.raises(ClipUploadError, match="Cannot stat"):
        uploader.upload_media(Path("Z:/definitely/missing/clip.mp4"))


def test_upload_media_chunked_exact_part_sizes(tmp_path, monkeypatch):
    monkeypatch.setattr(tebar_uploader_module, "RAW_UPLOAD_MAX_BYTES", 10)
    payload = b"A" * 20 + b"B" * 5  # 25 bytes -> parts 10/10/5
    clip = tmp_path / "big.mp4"
    clip.write_bytes(payload)
    uploader, fake = _uploader({
        ("POST", "/media/uploads"): FakeResponse(
            201, {"id": "media-big", "part_size": 10, "part_count": 3}),
        ("PUT", "/media/media-big/parts/1"): FakeResponse(204),
        ("PUT", "/media/media-big/parts/2"): FakeResponse(204),
        ("PUT", "/media/media-big/parts/3"): FakeResponse(204),
        ("POST", "/media/media-big/complete"): FakeResponse(
            200, {"id": "media-big", "status": "ready"}),
    })
    assert uploader.upload_media(clip) == "media-big"

    initiate = fake.calls[0]
    assert initiate["json"] == {"mime_type": "video/mp4", "size_bytes": 25}
    puts = [c for c in fake.calls if c["method"] == "PUT"]
    assert [c["path"] for c in puts] == [
        "/media/media-big/parts/1",
        "/media/media-big/parts/2",
        "/media/media-big/parts/3",
    ]
    # every part except the last is exactly part_size bytes
    assert [len(c["data"]) for c in puts] == [10, 10, 5]
    assert all(c["headers"]["Content-Type"] == "application/octet-stream"
               for c in puts)
    assert fake.calls[-1]["method"] == "POST"
    assert fake.calls[-1]["path"] == "/media/media-big/complete"


def test_upload_media_chunked_byte_mismatch_refuses_complete(
        tmp_path, monkeypatch):
    """Guard (b): sent bytes < file size -> ClipUploadError and NO complete
    call (never publish a silently truncated video)."""
    monkeypatch.setattr(tebar_uploader_module, "RAW_UPLOAD_MAX_BYTES", 10)
    clip = tmp_path / "big.mp4"
    clip.write_bytes(b"A" * 25)
    # API lies about part_count (2 instead of 3) -> only 20 of 25 bytes sent
    uploader, fake = _uploader({
        ("POST", "/media/uploads"): FakeResponse(
            201, {"id": "media-trunc", "part_size": 10, "part_count": 2}),
        ("PUT", "/media/media-trunc/parts/1"): FakeResponse(204),
        ("PUT", "/media/media-trunc/parts/2"): FakeResponse(204),
    })
    with pytest.raises(ClipUploadError, match="sent 20 of 25 bytes"):
        uploader.upload_media(clip)
    assert not any(c["path"].endswith("/complete") for c in fake.calls)


def test_upload_media_complete_retries_on_media_processing(tmp_path, monkeypatch):
    monkeypatch.setattr(tebar_uploader_module, "RAW_UPLOAD_MAX_BYTES", 10)
    clip = tmp_path / "big.mp4"
    clip.write_bytes(b"A" * 12)
    processing = FakeResponse(409, {"error": {"code": "media_processing"}})
    uploader, fake = _uploader({
        ("POST", "/media/uploads"): FakeResponse(
            201, {"id": "media-r", "part_size": 12, "part_count": 1}),
        ("PUT", "/media/media-r/parts/1"): FakeResponse(204),
        ("POST", "/media/media-r/complete"): [
            processing,
            FakeResponse(409, {"error": {"code": "media_processing"}}),
            FakeResponse(200, {"id": "media-r"}),
        ],
    })
    assert uploader.upload_media(clip) == "media-r"
    assert len(fake.calls) == 5  # initiate + part + 3 complete attempts


def test_upload_media_complete_retries_exhausted_per_clip_fail(
        tmp_path, monkeypatch):
    monkeypatch.setattr(tebar_uploader_module, "RAW_UPLOAD_MAX_BYTES", 10)
    clip = tmp_path / "big.mp4"
    clip.write_bytes(b"A" * 12)
    uploader, fake = _uploader({
        ("POST", "/media/uploads"): FakeResponse(
            201, {"id": "media-x", "part_size": 12, "part_count": 1}),
        ("PUT", "/media/media-x/parts/1"): FakeResponse(204),
        ("POST", "/media/media-x/complete"): [
            FakeResponse(409, {"error": {"code": "media_processing"}})
            for _ in range(5)
        ],
    })
    with pytest.raises(ClipUploadError, match="media_processing"):
        uploader.upload_media(clip)
    # 1 initiate + 1 part + 5 complete attempts, never fatal for the run
    assert len(fake.calls) == 7


# ============================================================
# CAP-3: deterministic Idempotency-Key + sanitization + posts
# ============================================================

def test_idempotency_key_deterministic_uuid5():
    key1 = TebarUploader.build_idempotency_key(
        "output:vid1:job1:1", "main-upload", "uuid-yt-1")
    key2 = TebarUploader.build_idempotency_key(
        "output:vid1:job1:1", "main-upload", "uuid-yt-1")
    assert key1 == key2
    assert key1 == str(uuid.uuid5(
        uuid.NAMESPACE_URL, "output:vid1:job1:1:main-upload:uuid-yt-1"))
    # different clip / profile / account -> different key
    assert key1 != TebarUploader.build_idempotency_key(
        "output:vid1:job1:2", "main-upload", "uuid-yt-1")
    assert key1 != TebarUploader.build_idempotency_key(
        "output:vid1:job1:1", "other-upload", "uuid-yt-1")
    assert key1 != TebarUploader.build_idempotency_key(
        "output:vid1:job1:1", "main-upload", "uuid-yt-2")


def test_sanitize_text_strips_angle_brackets_and_clamps():
    assert TebarUploader._sanitize_text("Hook <Gede>!", 100) == "Hook Gede!"
    assert TebarUploader._sanitize_text(None, 100) == ""
    long = "x" * 6000
    assert len(TebarUploader._sanitize_text(long, 5000)) == 5000
    assert len(TebarUploader._sanitize_text("t" * 200, 100)) == 100


def test_sanitize_text_logs_when_changed(caplog):
    """Guard (f): silent content mutation is logged."""
    with caplog.at_level(logging.WARNING):
        TebarUploader._sanitize_text("Hook <Gede>!", 100)
        TebarUploader._sanitize_text("x" * 6000, 5000)
        assert "Sanitized text" in caplog.text
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        TebarUploader._sanitize_text("clean text", 100)  # unchanged -> no log
        assert "Sanitized text" not in caplog.text


def test_upload_video_happy_path(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x" * 32)
    uploader, fake = _uploader({
        ("GET", "/accounts"): FakeResponse(200, {"accounts": ACCOUNTS}),
        ("POST", "/media/upload"): FakeResponse(201, {"id": "media-9"}),
        ("POST", "/posts"): FakeResponse(201, {"id": "post-9"}),
    })
    outcome = uploader.upload_video(
        {"profile_id": "main-upload", "tebar_account_id": "uuid-yt-1"},
        clip,
        title="Hook <Gede>!",
        description="caption <vip>\n\n#tag",
        privacy_status="private",
        idempotency_seed="output:vid1:job1:1",
    )

    assert isinstance(outcome, UploadOutcome)
    assert outcome.backend == "tebar"
    assert outcome.video_id == ""  # no polling; publish is async on Tebar
    assert outcome.post_id == "post-9"
    assert outcome.media_id == "media-9"
    assert outcome.publish_status == "submitted"
    assert outcome.targets == [
        {"platform": "youtube", "account_id": "uuid-yt-1", "status": "submitted"}
    ]

    post_call = fake.calls[-1]
    assert post_call["headers"]["Idempotency-Key"] == (
        TebarUploader.build_idempotency_key(
            "output:vid1:job1:1", "main-upload", "uuid-yt-1"))
    assert post_call["headers"]["Authorization"] == "Bearer tb_live_test"
    body = post_call["json"]
    assert body["media_ids"] == ["media-9"]
    target = body["targets"][0]
    assert target["account_id"] == "uuid-yt-1"
    assert target["options"] == {
        "title": "Hook Gede!",       # < > stripped
        "made_for_kids": False,       # QC default
        "privacy": "private",         # QC default
        "category_id": "22",
    }
    assert body["content"] == "caption vip\n\n#tag"


def test_upload_video_empty_seed_falls_back_to_file_name(tmp_path, caplog):
    clip = tmp_path / "only-name.mp4"
    clip.write_bytes(b"x")
    uploader, fake = _uploader({
        ("GET", "/accounts"): FakeResponse(200, {"accounts": ACCOUNTS}),
        ("POST", "/media/upload"): FakeResponse(201, {"id": "m"}),
        ("POST", "/posts"): FakeResponse(201, {"id": "p"}),
    })
    with caplog.at_level(logging.WARNING):
        outcome = uploader.upload_video(
            {"profile_id": "main-upload", "tebar_account_id": "uuid-yt-1"},
            clip, title="t", description="d")
    assert outcome.post_id == "p"
    assert fake.calls[-1]["headers"]["Idempotency-Key"] == (
        TebarUploader.build_idempotency_key(
            "only-name.mp4", "main-upload", "uuid-yt-1"))
    assert "weak dedupe" in caplog.text


# ============================================================
# error mapping: run-level fatal vs per-clip
# ============================================================

def _post_route(status, payload):
    return {
        ("POST", "/posts"): FakeResponse(status, payload),
    }


def test_error_mapping_fatal_auth_and_account_codes():
    fatal_cases = [
        (401, {"error": {"code": "invalid_api_key", "message": "bad key"}}),
        (403, {"error": {"code": "insufficient_scope"}}),
        (402, {"error": {"code": "plan_required"}}),
        (422, {"error": {"code": "account_expired"}}),
        (422, {"error": {"code": "permission_missing"}}),
        (422, {"error": {"code": "youtube_channel_required"}}),
        (422, {"error": {"code": "youtube_posting_paused"}}),
    ]
    for status, payload in fatal_cases:
        uploader, _ = _uploader(_post_route(status, payload))
        with pytest.raises(UploaderError):
            uploader.create_post(content="c", media_id="m",
                                 account_id="a", title="t")


def test_youtube_posting_paused_code_is_fatal():
    """Explicit pin (review pass 2, guard i): youtube_posting_paused is a
    run-level fatal, not a per-clip failure."""
    uploader, _ = _uploader(_post_route(
        422, {"error": {"code": "youtube_posting_paused"}}))
    with pytest.raises(UploaderError, match="youtube_posting_paused"):
        uploader.create_post(content="c", media_id="m",
                             account_id="a", title="t")


def test_tebar_logger_is_agent_child(tmp_path):
    """Guard (h): the uploader logs through a child of the agent logger so its
    warnings land in agent.log via setup_logger's handlers. The logging module
    re-parents by name prefix once the parent logger exists — so create it
    (setup_logger) before asserting the hierarchy."""
    from src.logger import setup_logger

    agent_logger = setup_logger(tmp_path / "logs")
    assert agent_logger.name == "nara_youtube_agent"
    assert tebar_uploader_module.LOGGER.name == "nara_youtube_agent.tebar_uploader"
    assert tebar_uploader_module.LOGGER.parent is agent_logger


def test_conftest_socket_guard_rejects_bytes_host():
    """Bytes hostnames are decoded before the offline check (review pass 2)."""
    import socket

    with pytest.raises(AssertionError, match="offline test guard"):
        socket.create_connection((b"api.tebar.app", 443), timeout=1)


def test_error_mapping_per_clip_codes():
    per_clip_cases = [
        (422, {"error": {"code": "invalid_options"}, "message": "bad payload"}),
        (409, {"error": {"code": "idempotency_conflict"}}),
        (415, {"error": {"code": "raw_body_required"}}),
        (500, {"error": {"code": "internal"}}),
    ]
    for status, payload in per_clip_cases:
        uploader, _ = _uploader(_post_route(status, payload))
        with pytest.raises(ClipUploadError):
            uploader.create_post(content="c", media_id="m",
                                 account_id="a", title="t")


def test_error_mapping_idempotency_conflict_carries_code():
    uploader, _ = _uploader(_post_route(
        409, {"error": {"code": "idempotency_conflict"}}))
    with pytest.raises(ClipUploadError) as excinfo:
        uploader.create_post(content="c", media_id="m",
                             account_id="a", title="t")
    assert excinfo.value.code == "idempotency_conflict"
    assert excinfo.value.status == 409


def test_post_2xx_without_id_is_per_clip_failure():
    """Guard (c): a 2xx answer without a post id must NOT count as success."""
    for body in ({"status": "ok"}, [1, 2, 3]):
        uploader, _ = _uploader({("POST", "/posts"): FakeResponse(200, body)})
        with pytest.raises(ClipUploadError, match="no post id"):
            uploader.create_post(content="c", media_id="m",
                                 account_id="a", title="t")


def test_network_timeout_is_per_clip():
    uploader = TebarUploader(api_key="k", base_url=TEBAR_BASE)

    class TimeoutSession:
        def request(self, *args, **kwargs):
            raise requests.Timeout("timed out")

    uploader._session = TimeoutSession()
    with pytest.raises(ClipUploadError, match="request failed"):
        uploader.list_accounts()


def test_conftest_socket_guard_rejects_tebar_host():
    """Structural offline guarantee (vps/conftest.py): any accidental real
    connection attempt to the Tebar API fails loudly inside the test suite."""
    import socket

    with pytest.raises(AssertionError, match="offline test guard"):
        socket.create_connection(("api.tebar.app", 443), timeout=1)


# ============================================================
# 429 rate limit: one retry honoring Retry-After (cap 120 s)
# ============================================================

def test_rate_limit_retry_once_then_success():
    rate_limited = FakeResponse(
        429, {"error": {"code": "rate_limited"}}, headers={"Retry-After": "30"})
    uploader, fake = _uploader({
        ("GET", "/accounts"): [
            rate_limited,
            FakeResponse(200, {"accounts": ACCOUNTS}),
        ],
    })
    accounts = uploader.list_accounts()
    assert [a["id"] for a in accounts] == ["uuid-yt-1", "uuid-tt-1", "uuid-yt-2"]
    assert len(fake.calls) == 2


def test_rate_limit_wait_capped_at_120s(_no_sleep):
    uploader, _ = _uploader({
        ("GET", "/accounts"): [
            FakeResponse(429, {}, headers={"Retry-After": "500"}),
            FakeResponse(200, {"accounts": []}),
        ],
    })
    assert uploader.list_accounts() == []
    assert _no_sleep == [120.0]


def test_rate_limit_body_fallback_and_second_429_fails_clip(_no_sleep):
    uploader, fake = _uploader({
        ("GET", "/accounts"): [
            FakeResponse(429, {"retry_after_seconds": 7}),
            FakeResponse(429, {"retry_after_seconds": 7}),
        ],
    })
    with pytest.raises(ClipUploadError):
        uploader.list_accounts()
    assert len(fake.calls) == 2  # exactly one retry, then per-clip failure
    assert _no_sleep == [7.0]


# ============================================================
# CAP-4: dedupe fix + backward-compatible upload_log
# ============================================================

def _make_store(tmp_path: Path) -> StateStore:
    return StateStore(
        state_file=tmp_path / "state.json",
        upload_state_file=tmp_path / "upload_state.json",
        upload_log_file=tmp_path / "upload_log.json",
        daily_uploads_file=tmp_path / "daily_uploads.json",
        lock_file=tmp_path / "agent.lock",
        timezone_name="Asia/Jakarta",
    )


def _make_store_for_paths(paths: AppPaths) -> StateStore:
    """Same layout the runners use, on the fake AppPaths (for key asserts)."""
    return StateStore(
        state_file=paths.state_file,
        upload_state_file=paths.upload_state_file,
        upload_log_file=paths.upload_log_file,
        daily_uploads_file=paths.daily_uploads_file,
        lock_file=paths.data_dir / "key_check.lock",
        timezone_name="Asia/Jakarta",
    )


def test_has_upload_dedupe_key_profile_aware(tmp_path):
    """Regression: the mis-indented `return True` made every lookup False,
    so re-runs re-uploaded everything. Profile scoping must hold."""
    store = _make_store(tmp_path)
    store.append_upload_log(
        {"dedupe_key": "k1", "upload_profile_id": "main-upload"})
    store.append_upload_log(
        {"dedupe_key": "k2", "upload_profile_id": "other-upload"})

    assert store.has_upload_dedupe_key("k1", upload_profile_id="main-upload")
    assert not store.has_upload_dedupe_key("k2", upload_profile_id="main-upload")
    assert store.has_upload_dedupe_key("k2", upload_profile_id="other-upload")
    assert store.has_upload_dedupe_key("k2")  # unscoped matches any profile
    assert not store.has_upload_dedupe_key("missing")


def test_upload_log_backward_compatible_round_trip(tmp_path):
    """Old (OAuth-only) entries stay readable byte-for-byte; Tebar entries add
    fields without removing uploaded_youtube_video_id (CAP-6)."""
    store = _make_store(tmp_path)
    legacy = {
        "dedupe_key": "vid1:job1:1",
        "upload_profile_id": "main-upload",
        "uploaded_youtube_video_id": "vid-123",
    }
    store.append_upload_log(legacy)
    tebar_entry = {
        "dedupe_key": "output:vid1:job1:2",
        "upload_profile_id": "main-upload",
        "backend": "tebar",
        "uploaded_youtube_video_id": "",
        "tebar_post_id": "post-1",
        "tebar_media_id": "media-1",
        "publish_status": "submitted",
        "targets": [
            {"platform": "youtube", "account_id": "uuid-yt-1",
             "status": "submitted"}
        ],
    }
    store.append_upload_log(tebar_entry)

    rows = json.loads(store.upload_log_file.read_text(encoding="utf-8"))["uploads"]
    assert rows[0] == legacy  # old entry untouched
    assert rows[1]["backend"] == "tebar"
    assert rows[1]["uploaded_youtube_video_id"] == ""
    assert rows[1]["targets"][0]["platform"] == "youtube"
    assert store.has_upload_dedupe_key(
        "output:vid1:job1:2", upload_profile_id="main-upload")


def test_upload_outcome_supports_multi_target():
    outcome = UploadOutcome(
        backend="tebar",
        targets=[
            {"platform": "youtube", "account_id": "a", "status": "submitted"},
            {"platform": "tiktok", "account_id": "b", "status": "submitted"},
        ],
    )
    assert [t["platform"] for t in outcome.targets] == ["youtube", "tiktok"]
    assert outcome.video_id == "" and outcome.permalink == ""


def test_youtube_backend_adapts_legacy_uploader(tmp_path):
    """The OAuth adapter wraps YouTubeUploader verbatim (fallback intact)."""

    class FakeOAuthUploader:
        def upload_video(self, upload_profile, file_path, title, description,
                         privacy_status="private", publish_at=None):
            assert privacy_status == "private"
            return "vid-oauth-1"

    backend = YouTubeBackend(FakeOAuthUploader())
    assert backend.check_ready() == {"backend": "youtube", "ok": True}
    outcome = backend.upload_video(
        {"profile_id": "main-upload"}, Path("clip.mp4"), "t", "d", "private")
    assert outcome.backend == "youtube"
    assert outcome.video_id == "vid-oauth-1"
    assert outcome.publish_status == "published"


# ============================================================
# CAP-4: upload-only runner — isolation, bookkeeping, checkpoint
# ============================================================

class FakeRunnerBackend:
    """Scripted build_uploader replacement: check_ready recorded, upload_video
    pops outcomes-or-exceptions in order and records the seeds."""

    backend = "tebar"

    def __init__(self, outcomes=None):
        self.outcomes = list(outcomes or [])
        self.uploads = []       # idempotency_seed per call
        self.prechecks = 0

    def check_ready(self):
        self.prechecks += 1
        return {"backend": self.backend, "ok": True}

    def upload_video(self, upload_profile, file_path, title, description,
                     privacy_status="private", publish_at=None,
                     idempotency_seed=None):
        self.uploads.append(idempotency_seed)
        result = self.outcomes.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def _candidate(tmp_path: Path, clip_number: int) -> OutputClipCandidate:
    job_id = "job1"
    clip_path = tmp_path / f"clip_{clip_number}_hook.mp4"
    clip_path.write_bytes(b"mp4")
    return OutputClipCandidate(
        dedupe_key=f"output:vid1:{job_id}:{clip_number}",
        source_video_id="vid1",
        source_channel_label="Suara Berkelas",
        job_id=job_id,
        clip_number=clip_number,
        score=90 + clip_number,
        clip_path=clip_path,
        title=f"Clip {clip_number:02d}",
        description=f"caption {clip_number}",
        hashtags=["#tag"],
        output_dir=tmp_path,
    )


CHANNELS_CONFIG = {
    "default_upload_profile_id": "main-upload",
    "policy": {
        "timezone": "Asia/Jakarta",
        "max_daily_uploads": 10,
        "privacy_status": "private",
    },
    "upload_profiles": [
        {"profile_id": "main-upload", "label": "Main",
         "tebar_account_id": "uuid-yt-1"},
    ],
}


def _patch_runner(monkeypatch, paths, backend, candidates):
    monkeypatch.setattr(upload_only_runner, "build_paths", lambda: paths)
    monkeypatch.setattr(upload_only_runner, "load_env", lambda root: None)
    monkeypatch.setattr(upload_only_runner, "load_channels_config",
                        lambda config_dir: CHANNELS_CONFIG)
    monkeypatch.setattr(upload_only_runner, "scan_output_candidates",
                        lambda **kwargs: candidates)
    monkeypatch.setattr(upload_only_runner, "build_uploader",
                        lambda paths_, channels_config: backend)


def _outcome(n: int) -> UploadOutcome:
    return UploadOutcome(
        backend="tebar", post_id=f"post-{n}", media_id=f"media-{n}",
        publish_status="submitted",
        targets=[{"platform": "youtube", "account_id": "uuid-yt-1",
                  "status": "submitted"}],
    )


def test_runner_isolation_one_failed_clip_does_not_abort_batch(
        tmp_path, monkeypatch, caplog):
    """3 clips, the 2nd fails (mock 500): 1 & 3 recorded, failed_clips == 1,
    daily counters updated; the checkpoint is HELD (review pass 2) so the
    failed clip is re-scanned next run; archived_clip_path back-filled for
    the clips whose archive succeeded."""
    paths = _make_paths(tmp_path)
    candidates = [_candidate(tmp_path, 1), _candidate(tmp_path, 2),
                  _candidate(tmp_path, 3)]
    backend = FakeRunnerBackend([
        _outcome(1),
        ClipUploadError("Tebar API error (HTTP 500): boom", status=500),
        _outcome(3),
    ])
    _patch_runner(monkeypatch, paths, backend, candidates)

    with caplog.at_level(logging.WARNING, logger="nara_youtube_agent"):
        summary = run_upload_only(since_hours=1)

    assert summary.scanned_candidates == 3
    assert summary.uploaded_clips == 2
    assert summary.failed_clips == 1
    assert summary.skipped_existing == 0
    assert summary.skipped_quota == 0
    # every clip attempted, in order, seeded with its dedupe key
    assert backend.uploads == [c.dedupe_key for c in candidates]

    rows = json.loads(
        paths.upload_log_file.read_text(encoding="utf-8"))["uploads"]
    assert [r["dedupe_key"] for r in rows] == [
        candidates[0].dedupe_key, candidates[2].dedupe_key]
    tebar_row = rows[0]
    assert tebar_row["backend"] == "tebar"
    assert tebar_row["tebar_post_id"] == "post-1"
    assert tebar_row["tebar_media_id"] == "media-1"
    assert tebar_row["publish_status"] == "submitted"
    assert tebar_row["uploaded_youtube_video_id"] == ""
    assert tebar_row["targets"][0]["status"] == "submitted"
    # back-fill (review pass 2): the archive ran and patched the log row
    assert tebar_row["archived_clip_path"]
    assert Path(tebar_row["archived_clip_path"]).exists()

    today_key = f"main-upload:{_make_store_for_paths(paths).get_today_key()}"
    daily = json.loads(
        paths.daily_uploads_file.read_text(encoding="utf-8"))["counts"]
    assert daily[today_key] == 2

    # checkpoint held because failed_clips > 0 (review pass 2)
    checkpoint = json.loads(
        paths.upload_state_file.read_text(encoding="utf-8"))
    assert checkpoint["last_upload_scan_completed_at"] is None
    assert "checkpoint NOT advanced" in caplog.text


def test_runner_bookkeeping_counter_failure_keeps_dedupe_row(
        tmp_path, monkeypatch, caplog):
    """Split [bookkeeping] cases (review pass 2): a failing daily-counter
    write after a successful log write counts failed_clips via its own
    [bookkeeping:counter] log, while the dedupe row stays written."""
    paths = _make_paths(tmp_path)
    candidates = [_candidate(tmp_path, 1)]
    backend = FakeRunnerBackend([_outcome(1)])
    _patch_runner(monkeypatch, paths, backend, candidates)

    def _boom(self, date_key, increment=1):
        raise OSError("daily_uploads.json unwritable")

    monkeypatch.setattr(upload_only_runner.StateStore,
                        "increment_daily_uploaded_count", _boom)

    with caplog.at_level(logging.ERROR, logger="nara_youtube_agent"):
        summary = run_upload_only(since_hours=1)

    assert summary.uploaded_clips == 0
    assert summary.failed_clips == 1
    assert "[bookkeeping:counter]" in caplog.text
    # the dedupe row IS written — the clip will not be re-uploaded
    rows = json.loads(
        paths.upload_log_file.read_text(encoding="utf-8"))["uploads"]
    assert len(rows) == 1 and rows[0]["tebar_post_id"] == "post-1"


def test_runner_fatal_uploader_error_aborts_run(tmp_path, monkeypatch):
    """401 on the first clip is run-level fatal: nothing else is uploaded and
    the checkpoint is NOT advanced."""
    paths = _make_paths(tmp_path)
    candidates = [_candidate(tmp_path, 1), _candidate(tmp_path, 2)]
    backend = FakeRunnerBackend([
        UploaderError("Tebar API error (HTTP 401): invalid_api_key"),
        _outcome(2),
    ])
    _patch_runner(monkeypatch, paths, backend, candidates)

    with pytest.raises(UploaderError):
        run_upload_only(since_hours=1)

    assert backend.uploads == [candidates[0].dedupe_key]  # no further upload
    assert json.loads(paths.upload_state_file.read_text(
        encoding="utf-8"))["last_upload_scan_completed_at"] is None


def test_runner_dry_run_prechecks_without_uploading(tmp_path, monkeypatch,
                                                    caplog):
    """--dry-run still logs the backend + runs the Tebar pre-check, but no
    media is uploaded (spec acceptance, CAP-1 + CAP-3)."""
    paths = _make_paths(tmp_path)
    candidates = [_candidate(tmp_path, 1)]
    backend = FakeRunnerBackend()
    _patch_runner(monkeypatch, paths, backend, candidates)

    with caplog.at_level(logging.INFO, logger="nara_youtube_agent"):
        summary = run_upload_only(dry_run=True, since_hours=1)

    assert backend.prechecks == 1
    assert backend.uploads == []
    assert summary.uploaded_clips == 0
    assert summary.failed_clips == 0
    assert "tebar" in caplog.text  # backend selection visible in the log


def test_runner_rerun_skips_existing_without_upload(tmp_path, monkeypatch):
    """Fix proof: a logged (key, profile) pair is skipped on re-run instead of
    being uploaded again."""
    paths = _make_paths(tmp_path)
    c1, c2 = _candidate(tmp_path, 1), _candidate(tmp_path, 2)
    paths.upload_log_file.write_text(json.dumps({"uploads": [
        {"dedupe_key": c1.dedupe_key, "upload_profile_id": "main-upload",
         "uploaded_youtube_video_id": "old-vid"},
    ]}), encoding="utf-8")
    backend = FakeRunnerBackend([_outcome(2)])
    _patch_runner(monkeypatch, paths, backend, [c1, c2])

    summary = run_upload_only(since_hours=1)

    assert summary.skipped_existing == 1
    assert summary.uploaded_clips == 1
    assert backend.uploads == [c2.dedupe_key]  # c1 never re-uploaded
    rows = json.loads(
        paths.upload_log_file.read_text(encoding="utf-8"))["uploads"]
    assert len(rows) == 2
    assert rows[0]["uploaded_youtube_video_id"] == "old-vid"  # untouched


def test_runner_quota_pause_precheck_blocks_before_any_upload(
        tmp_path, monkeypatch):
    """A paused Tebar (pre-check) stops the run before any media upload —
    the fatal path surfaces from check_ready, not from clip N."""
    paths = _make_paths(tmp_path)
    candidates = [_candidate(tmp_path, 1)]
    backend = FakeRunnerBackend()
    _patch_runner(monkeypatch, paths, backend, candidates)

    def _paused():
        raise UploaderError(
            "Tebar YouTube posting is paused; run stopped before any upload "
            "(resets_at=2026-12-11T08:05:00Z).")

    monkeypatch.setattr(backend, "check_ready", _paused)

    with pytest.raises(UploaderError, match="resets_at"):
        run_upload_only(since_hours=1)
    assert backend.uploads == []


def test_runner_archive_failure_does_not_fail_the_clip(tmp_path, monkeypatch,
                                                       caplog):
    """Bookkeeping isolation AC: archive fails (mock disk error) AFTER post
    success + log write -> clip counted SUCCESS (log row + counter), only an
    archive warning appears."""
    paths = _make_paths(tmp_path)
    candidates = [_candidate(tmp_path, 1)]
    backend = FakeRunnerBackend([_outcome(1)])
    _patch_runner(monkeypatch, paths, backend, candidates)

    def _boom(paths_, clip):
        raise OSError("disk full")

    monkeypatch.setattr(upload_only_runner, "_archive_uploaded", _boom)

    with caplog.at_level(logging.WARNING, logger="nara_youtube_agent"):
        summary = run_upload_only(since_hours=1)

    assert summary.uploaded_clips == 1
    assert summary.failed_clips == 0
    rows = json.loads(
        paths.upload_log_file.read_text(encoding="utf-8"))["uploads"]
    assert len(rows) == 1 and rows[0]["tebar_post_id"] == "post-1"
    # archive failed -> archived_clip_path stays null, clip still a success
    assert rows[0]["archived_clip_path"] is None
    today_key = f"main-upload:{_make_store_for_paths(paths).get_today_key()}"
    daily = json.loads(
        paths.daily_uploads_file.read_text(encoding="utf-8"))["counts"]
    assert daily[today_key] == 1
    assert "[archive]" in caplog.text and "disk full" in caplog.text


def test_runner_bookkeeping_failure_counts_failed_with_distinct_log(
        tmp_path, monkeypatch, caplog):
    """Bookkeeping isolation: a failing log write after a successful post is
    counted failed_clips with its own [bookkeeping:log-write] error log (NOT
    the upload warning), and the daily counter is not incremented."""
    paths = _make_paths(tmp_path)
    candidates = [_candidate(tmp_path, 1)]
    backend = FakeRunnerBackend([_outcome(1)])
    _patch_runner(monkeypatch, paths, backend, candidates)

    def _boom(self, payload):
        raise OSError("upload_log.json unwritable")

    monkeypatch.setattr(upload_only_runner.StateStore, "append_upload_log", _boom)

    with caplog.at_level(logging.ERROR, logger="nara_youtube_agent"):
        summary = run_upload_only(since_hours=1)

    assert summary.uploaded_clips == 0
    assert summary.failed_clips == 1
    assert "[bookkeeping:log-write]" in caplog.text
    daily = json.loads(
        paths.daily_uploads_file.read_text(encoding="utf-8"))["counts"]
    assert daily == {}  # counter write skipped along with the log row


# ============================================================
# run_once contract (production path — review pass 1 amendment)
# ============================================================

def _make_source_video(video_id: str) -> SourceVideo:
    return SourceVideo(
        source_channel_id="UC1",
        source_channel_label="Suara Berkelas",
        video_id=video_id,
        video_url=f"https://youtu.be/{video_id}",
        title=f"Video {video_id}",
        published_at=datetime(2026, 12, 10, 8, 0, 0, tzinfo=timezone.utc),
    )


def _clip_candidate(tmp_path: Path, video_id: str, job_id: str,
                    clip_number: int) -> ClipCandidate:
    clip_path = tmp_path / f"{video_id}_{job_id}_clip_{clip_number}.mp4"
    clip_path.write_bytes(b"mp4")
    return ClipCandidate(
        source_video_id=video_id,
        source_channel_id="UC1",
        source_channel_label="Suara Berkelas",
        job_id=job_id,
        final_clip_id=clip_number,
        quality_score=90 + clip_number,
        clip_path=clip_path,
        title=f"Clip {clip_number:02d}",
        description=f"caption {clip_number}",
        hashtags=["#tag"],
        raw_clip={},
    )


RUN_ONCE_CHANNELS = {
    "default_upload_profile_id": "main-upload",
    "policy": {
        "timezone": "Asia/Jakarta",
        "max_daily_uploads": 10,
        "max_clips_per_source": 3,
        "privacy_status": "private",
    },
    "sources": [
        {"source_channel_id": "UC1", "label": "Suara Berkelas", "enabled": True},
    ],
    "upload_profiles": [
        {"profile_id": "main-upload", "label": "Main",
         "tebar_account_id": "uuid-yt-1"},
    ],
    "routes": [
        {"source_channel_id": "UC1", "upload_profile_id": "main-upload"},
    ],
}


class FakeNaraClient:
    """Stands in for NaraClient: records started jobs, returns immediately."""

    def __init__(self, *args, **kwargs):
        self.started_jobs = []

    def start_download_job(self, url):
        job_id = f"job-{len(self.started_jobs) + 1}"
        self.started_jobs.append(job_id)
        return job_id

    def wait_until_done(self, job_id, poll_seconds=10):
        return None

    def locate_job_outputs(self, job_id):
        return None, "final_clips.json", None


def _patch_run_once(monkeypatch, paths, backend, channels_config,
                    clip_numbers=(1, 2, 3)):
    """Wire run_once fully offline: fake paths/config/uploader, fake source
    feed (fetch_new_videos_for_source) and fake Nara pipeline (NaraClient),
    fake clip candidate building."""
    fetch_calls = []
    clips_root = paths.root / "clips"

    def fake_fetch(source_channel_id, source_channel_label, since_exclusive,
                   until_inclusive):
        fetch_calls.append(source_channel_id)
        return [_make_source_video(f"vid-{source_channel_id}")]

    def fake_build_clip_candidates(**kwargs):
        return [
            _clip_candidate(clips_root, kwargs["source_video_id"],
                            kwargs["job_id"], n)
            for n in clip_numbers
        ]

    monkeypatch.setattr(runner_module, "build_paths", lambda: paths)
    monkeypatch.setattr(runner_module, "load_env", lambda root: None)
    monkeypatch.setattr(runner_module, "load_channels_config",
                        lambda config_dir: channels_config)
    monkeypatch.setattr(runner_module, "fetch_new_videos_for_source", fake_fetch)
    monkeypatch.setattr(runner_module, "NaraClient", FakeNaraClient)
    monkeypatch.setattr(runner_module, "build_clip_candidates",
                        fake_build_clip_candidates)
    monkeypatch.setattr(runner_module, "select_candidates",
                        lambda candidates, remaining_quota, max_per_source:
                        list(candidates) if remaining_quota > 0 else [])
    monkeypatch.setattr(runner_module, "build_uploader",
                        lambda paths_, channels_cfg: backend)
    return fetch_calls


def test_run_once_clip_failure_isolated_and_counted(tmp_path, monkeypatch):
    """run_once contract (1): ClipUploadError at the middle clip -> clip 3 is
    STILL uploaded and RunSummary.failed_clips == 1. With one clip failed
    (review pass 2), the source is NOT marked processed."""
    paths = _make_paths(tmp_path)
    backend = FakeRunnerBackend([
        _outcome(1),
        ClipUploadError("Tebar API error (HTTP 500): boom", status=500),
        _outcome(3),
    ])
    _patch_run_once(monkeypatch, paths, backend, RUN_ONCE_CHANNELS)

    summary = run_once(backfill_on_first_run=True, poll_seconds=0)

    assert summary.uploaded_clips == 2
    assert summary.failed_clips == 1
    assert summary.completed_jobs == 1

    rows = json.loads(
        paths.upload_log_file.read_text(encoding="utf-8"))["uploads"]
    assert [r["final_clip_id"] for r in rows] == [1, 3]
    assert rows[0]["backend"] == "tebar"
    assert rows[0]["tebar_post_id"] == "post-1"
    assert rows[0]["uploaded_youtube_video_id"] == ""
    today_key = f"main-upload:{_make_store_for_paths(paths).get_today_key()}"
    daily = json.loads(
        paths.daily_uploads_file.read_text(encoding="utf-8"))["counts"]
    assert daily[today_key] == 2

    state = json.loads(paths.state_file.read_text(encoding="utf-8"))
    assert state["processed_source_videos"] == {}  # failed_for_source == 1


def test_run_once_archive_failure_clip_still_success(tmp_path, monkeypatch,
                                                     caplog):
    """run_once bookkeeping isolation (review pass 2, AC): archive fails with
    a mocked disk error AFTER post success + log write -> the clip counts as
    SUCCESS (log row written, counter up), only the [archive] warning shows."""
    paths = _make_paths(tmp_path)
    backend = FakeRunnerBackend([_outcome(1)])
    _patch_run_once(monkeypatch, paths, backend, RUN_ONCE_CHANNELS,
                    clip_numbers=(1,))

    def _boom(paths_, clip):
        raise OSError("disk full")

    monkeypatch.setattr(runner_module, "_archive_uploaded_clip", _boom)

    with caplog.at_level(logging.WARNING, logger="nara_youtube_agent"):
        summary = run_once(backfill_on_first_run=True, poll_seconds=0)

    assert summary.uploaded_clips == 1
    assert summary.failed_clips == 0
    rows = json.loads(
        paths.upload_log_file.read_text(encoding="utf-8"))["uploads"]
    assert len(rows) == 1 and rows[0]["tebar_post_id"] == "post-1"
    assert rows[0]["archived_clip_path"] is None  # stays null on failure
    today_key = f"main-upload:{_make_store_for_paths(paths).get_today_key()}"
    daily = json.loads(
        paths.daily_uploads_file.read_text(encoding="utf-8"))["counts"]
    assert daily[today_key] == 1
    assert "[archive]" in caplog.text and "disk full" in caplog.text
    # clean batch -> source IS marked processed
    state = json.loads(paths.state_file.read_text(encoding="utf-8"))
    assert "vid-UC1" in state["processed_source_videos"]


def test_run_once_all_clips_fail_source_not_marked_processed(
        tmp_path, monkeypatch, caplog):
    """run_once review pass 2 (AC): every clip of a source fails per-clip ->
    the source is NOT marked processed (warning logged) so it is retried next
    run; the run itself still completes."""
    paths = _make_paths(tmp_path)
    backend = FakeRunnerBackend([
        ClipUploadError("Tebar API error (HTTP 500): a", status=500),
        ClipUploadError("Tebar API error (HTTP 500): b", status=500),
        ClipUploadError("Tebar API error (HTTP 500): c", status=500),
    ])
    _patch_run_once(monkeypatch, paths, backend, RUN_ONCE_CHANNELS)

    with caplog.at_level(logging.WARNING, logger="nara_youtube_agent"):
        summary = run_once(backfill_on_first_run=True, poll_seconds=0)

    assert summary.uploaded_clips == 0
    assert summary.failed_clips == 3
    assert backend.uploads == [
        "vid-UC1:job-1:1", "vid-UC1:job-1:2", "vid-UC1:job-1:3"]
    state = json.loads(paths.state_file.read_text(encoding="utf-8"))
    assert state["processed_source_videos"] == {}
    assert "NOT marked processed" in caplog.text
    rows = json.loads(
        paths.upload_log_file.read_text(encoding="utf-8"))["uploads"]
    assert rows == []  # no dedupe rows for failed clips


def test_run_once_fatal_uploader_error_aborts_run(tmp_path, monkeypatch):
    """run_once contract (2): UploaderError (fatal auth) mid-run aborts the
    run — the next source video is NOT processed (no Nara job started)."""
    paths = _make_paths(tmp_path)
    channels = dict(RUN_ONCE_CHANNELS)
    channels["sources"] = [
        {"source_channel_id": "UC1", "label": "Suara Berkelas", "enabled": True},
        {"source_channel_id": "UC2", "label": "Kanal Dua", "enabled": True},
    ]
    backend = FakeRunnerBackend([
        UploaderError("Tebar API error (HTTP 401): invalid_api_key"),
        _outcome(1),
    ])
    fetch_calls = _patch_run_once(monkeypatch, paths, backend, channels)
    nara = FakeNaraClient()
    monkeypatch.setattr(runner_module, "NaraClient", lambda *a, **k: nara)

    with pytest.raises(UploaderError):
        run_once(backfill_on_first_run=True, poll_seconds=0)

    # source 2 never fetched, never started a Nara job; only clip 1 attempted
    assert fetch_calls == ["UC1"]
    assert nara.started_jobs == ["job-1"]
    assert backend.uploads == ["vid-UC1:job-1:1"]
    state = json.loads(paths.state_file.read_text(encoding="utf-8"))
    assert state["last_scan_completed_at"] is None  # checkpoint not advanced


def test_run_once_seeds_idempotency_and_logs_backend_fields(
        tmp_path, monkeypatch):
    """run_once contract (3): the backend receives idempotency_seed == the
    runner's dedupe key for EVERY clip, and log rows carry the backend +
    tebar_post_id fields."""
    paths = _make_paths(tmp_path)
    backend = FakeRunnerBackend([_outcome(1), _outcome(2)])
    _patch_run_once(monkeypatch, paths, backend, RUN_ONCE_CHANNELS,
                    clip_numbers=(1, 2))

    summary = run_once(backfill_on_first_run=True, poll_seconds=0)

    assert summary.uploaded_clips == 2
    assert summary.failed_clips == 0
    assert backend.uploads == ["vid-UC1:job-1:1", "vid-UC1:job-1:2"]

    rows = json.loads(
        paths.upload_log_file.read_text(encoding="utf-8"))["uploads"]
    assert [r["dedupe_key"] for r in rows] == backend.uploads
    assert [r["tebar_post_id"] for r in rows] == ["post-1", "post-2"]
    assert all(r["backend"] == "tebar" for r in rows)
    assert all(r["uploaded_youtube_video_id"] == "" for r in rows)
    # back-fill (review pass 2): archive succeeded -> real archived path
    assert all(r["archived_clip_path"] for r in rows)
    assert all(Path(r["archived_clip_path"]).exists() for r in rows)


def test_run_once_download_only_skips_precheck(tmp_path, monkeypatch):
    """Pre-check must be skipped when no clip will be uploaded
    (download_only / dry_run / no selected clips)."""
    paths = _make_paths(tmp_path)
    backend = FakeRunnerBackend()
    _patch_run_once(monkeypatch, paths, backend, RUN_ONCE_CHANNELS)

    summary = run_once(backfill_on_first_run=True, poll_seconds=0,
                       download_only=True)
    assert backend.prechecks == 0
    assert backend.uploads == []
    assert summary.uploaded_clips == 0


# ============================================================
# run_profile_whoami: readable error output (review pass 1)
# ============================================================

def _patch_whoami(monkeypatch, paths, backend, cfg=None):
    monkeypatch.setattr(whoami_module, "build_paths", lambda: paths)
    monkeypatch.setattr(whoami_module, "load_env", lambda root: None)
    monkeypatch.setattr(whoami_module, "load_channels_config",
                        lambda config_dir: cfg or CHANNELS_CONFIG)
    monkeypatch.setattr(whoami_module, "build_uploader",
                        lambda paths_, cfg_: backend)


def test_whoami_tebar_reports_binding_and_quota(tmp_path, monkeypatch, capsys):
    paths = _make_paths(tmp_path)

    class FakeTebarCliBackend:
        backend = "tebar"

        def resolve_account(self, profile):
            return {"id": "uuid-yt-1", "username": "obrolangenzi",
                    "display_name": "Obrolan Enzi", "status": "active"}

        def youtube_upload_quota(self):
            return {"used": 3, "limit": 1750, "user_used": 2, "user_limit": 10,
                    "resets_at": "2026-12-11T08:05:00Z", "paused": False}

    _patch_whoami(monkeypatch, paths, FakeTebarCliBackend())
    monkeypatch.setattr(sys, "argv",
                        ["run_profile_whoami.py", "--upload-profile-id",
                         "main-upload"])

    whoami_module.main()
    out = capsys.readouterr().out
    assert "backend: tebar" in out
    assert "tebar_account_id: uuid-yt-1" in out
    assert "obrolangenzi" in out
    assert "resets_at" in out


def test_whoami_tebar_error_readable_no_traceback(tmp_path, monkeypatch,
                                                  capsys):
    """Review pass 1: binding/transport failures print a readable message
    (with the account list) and exit non-zero — no raw traceback."""
    paths = _make_paths(tmp_path)

    class FailingTebarCliBackend:
        backend = "tebar"

        def resolve_account(self, profile):
            raise UploaderError(
                "No Tebar YouTube account binding for upload profile "
                "'main-upload'. Active YouTube accounts in Tebar:\n"
                "  - id=uuid-yt-1 username=obrolangenzi")

    _patch_whoami(monkeypatch, paths, FailingTebarCliBackend())
    monkeypatch.setattr(sys, "argv",
                        ["run_profile_whoami.py", "--upload-profile-id",
                         "main-upload"])

    with pytest.raises(SystemExit) as excinfo:
        whoami_module.main()
    assert excinfo.value.code == 1
    out = capsys.readouterr().out
    assert "Tebar check failed" in out
    assert "uuid-yt-1" in out  # the copy-pasteable account list survives


def test_run_once_cli_prints_failed_clips(tmp_path, monkeypatch, capsys):
    """run_once.py CLI prints failed_clips (review pass 2, AC)."""
    import run_once as run_once_cli

    def fake_run_once(**kwargs):
        return runner_module.RunSummary(
            scanned_sources=1, new_source_videos=1, started_jobs=1,
            completed_jobs=1, uploaded_clips=0, skipped_by_quota=0,
            bootstrap_initialized=False, failed_clips=1)

    monkeypatch.setattr(run_once_cli, "run_once", fake_run_once)
    monkeypatch.setattr(sys, "argv", ["run_once.py", "--poll-seconds", "0"])

    run_once_cli.main()
    out = capsys.readouterr().out
    assert "failed_clips: 1" in out


def test_whoami_backend_config_error_readable(tmp_path, monkeypatch, capsys):
    """Review pass 2 parity: a backend-selection config error (RuntimeError
    from build_uploader, e.g. UPLOAD_BACKEND=tebar without a key) prints a
    readable message and exits 1 — no raw traceback."""
    paths = _make_paths(tmp_path)
    monkeypatch.setattr(whoami_module, "build_paths", lambda: paths)
    monkeypatch.setattr(whoami_module, "load_env", lambda root: None)
    monkeypatch.setattr(whoami_module, "load_channels_config",
                        lambda config_dir: CHANNELS_CONFIG)

    def _boom(paths_, cfg_):
        raise RuntimeError("UPLOAD_BACKEND=tebar but TEBAR_API_KEY is empty.")

    monkeypatch.setattr(whoami_module, "build_uploader", _boom)
    monkeypatch.setattr(sys, "argv",
                        ["run_profile_whoami.py", "--upload-profile-id",
                         "main-upload"])

    with pytest.raises(SystemExit) as excinfo:
        whoami_module.main()
    assert excinfo.value.code == 1
    out = capsys.readouterr().out
    assert "configuration error" in out
    assert "TEBAR_API_KEY" in out


def test_whoami_youtube_branch_error_readable(tmp_path, monkeypatch, capsys):
    """Review pass 2 parity: YouTube OAuth branch failures also print a
    readable message and exit 1 (same treatment as the tebar branch)."""
    paths = _make_paths(tmp_path)

    class FailingYouTubeCliBackend:
        backend = "youtube"

        def get_authenticated_channel_info(self, profile):
            raise RuntimeError("refresh token dead (invalid_grant)")

    _patch_whoami(monkeypatch, paths, FailingYouTubeCliBackend())
    monkeypatch.setattr(sys, "argv",
                        ["run_profile_whoami.py", "--upload-profile-id",
                         "main-upload"])

    with pytest.raises(SystemExit) as excinfo:
        whoami_module.main()
    assert excinfo.value.code == 1
    out = capsys.readouterr().out
    assert "YouTube OAuth check failed" in out
    assert "invalid_grant" in out
