# vps/tests/test_dashboard_api.py
"""Task 1 (dashboard plan 2026-10-03) — build_summary/build_system + GET routes.

Runs from both vps/ and the repo root (conftest.py pins config/core/main_pipeline
to the vps/ copies). All filesystem access goes through tmp_path + monkeypatch —
no network, no real /app paths, no agent-code imports.
"""
import json
import os
import sys
import time
from datetime import datetime, timezone
from io import BytesIO

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from werkzeug.datastructures import FileStorage

import config
import dashboard_service


@pytest.fixture(autouse=True)
def _reset_dashboard_caches():
    """Dashboard caches are module-level; reset around every test so cache-TTL
    assertions never leak state in either direction."""
    def _reset():
        dashboard_service._history_cache["at"] = 0.0
        dashboard_service._history_cache["data"] = []
        dashboard_service._folder_sizes_cache["at"] = 0.0
        dashboard_service._folder_sizes_cache["data"] = None

    _reset()
    yield
    _reset()


class _FakeDu:
    """Stands in for subprocess.run: `du -sk <dir>` emulation (KB output)."""

    def __init__(self, fail=False, stdout="204800\t/some/dir"):
        self.calls = 0
        self.fail = fail
        self.stdout = stdout
        self.argvs = []

    def run(self, *args, **kwargs):
        self.calls += 1
        self.argvs.append(args[0] if args else None)
        if self.fail:
            raise FileNotFoundError("du not available")
        return _FakeCompleted(0, self.stdout)


class _FakeCompleted:
    def __init__(self, returncode, stdout):
        self.returncode = returncode
        self.stdout = stdout


# ============================================================
# build_summary
# ============================================================

def test_summary_active_jobs_from_memory(tmp_path):
    """active_jobs mirrors the in-memory job dict (job_flow.jobs shape)."""
    jobs = {
        "job-a": {"state": "TRANSCRIBING", "progress": 42, "message": "Whisper..."},
        # Legacy route-created entry (main_pipeline download): 'status', no 'state'
        "job-b": {"status": "downloading", "progress": 0, "message": "Starting download..."},
    }
    summary = dashboard_service.build_summary(
        jobs, agent_data_dir=str(tmp_path),
        output_dir=str(tmp_path / "no-output"),
        spool_dir=str(tmp_path / "no-spool"))

    active = summary["active_jobs"]
    assert [j["job_id"] for j in active] == ["job-a", "job-b"]
    assert active[0]["state"] == "TRANSCRIBING"
    assert active[0]["progress"] == 42
    assert active[0]["message"] == "Whisper..."
    # state falls back to the legacy 'status' key set by main_pipeline routes
    assert active[1]["state"] == "downloading"


def test_summary_history_cached(monkeypatch, tmp_path):
    """scan_output_folder runs once per TTL; force_refresh bypasses the cache."""
    calls = []

    def fake_scan(output_base_path=None):
        calls.append(output_base_path)
        return [{"job_id": "j1", "clips_count": 3}]

    monkeypatch.setattr(
        dashboard_service.history_scanner, "scan_output_folder", fake_scan)
    out_dir = str(tmp_path / "output")

    s1 = dashboard_service.build_summary({}, output_dir=out_dir)
    s2 = dashboard_service.build_summary({}, output_dir=out_dir)
    assert len(calls) == 1
    assert s1["history"]["count"] == 1
    assert s1["history"]["jobs"] == [{"job_id": "j1", "clips_count": 3}]

    s3 = dashboard_service.build_summary({}, output_dir=out_dir, force_refresh=True)
    assert len(calls) == 2
    assert s3["history"]["count"] == 1


def test_summary_history_capped_and_sorted(monkeypatch, tmp_path):
    """Payload caps the jobs list at the 100 most recent; `count` stays full."""
    jobs = [
        {"job_id": f"j{i:03d}", "processing_date": f"{9999 - i:04d}"}
        for i in range(150)
    ]
    monkeypatch.setattr(
        dashboard_service.history_scanner, "scan_output_folder",
        lambda path=None: list(jobs))

    summary = dashboard_service.build_summary({}, output_dir=str(tmp_path / "out"))

    assert summary["history"]["count"] == 150
    assert len(summary["history"]["jobs"]) == 100
    # newest (highest processing_date) first
    assert [j["job_id"] for j in summary["history"]["jobs"]] == \
        [f"j{i:03d}" for i in range(100)]


def test_summary_uploads_graceful_when_missing(tmp_path):
    """Empty agent_data_dir (the normal dev case — no compose mount yet) → zeros."""
    summary = dashboard_service.build_summary(
        {}, agent_data_dir=str(tmp_path),
        output_dir=str(tmp_path / "no-output"),
        spool_dir=str(tmp_path / "no-spool"))

    uploads = summary["uploads"]
    assert uploads["today"] == 0
    assert uploads["recent"] == []
    assert uploads["total"] == 0
    assert summary["pending_spool"] == 0


def test_summary_uploads_corrupt_json(tmp_path):
    """Corrupt JSON files degrade to zeros/empty, never raise."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "upload_log.json").write_text("{not json", encoding="utf-8")
    (data_dir / "daily_uploads.json").write_text("]]]bad", encoding="utf-8")

    summary = dashboard_service.build_summary(
        {}, agent_data_dir=str(tmp_path),
        output_dir=str(tmp_path / "no-output"),
        spool_dir=str(tmp_path / "no-spool"))

    assert summary["uploads"]["total"] == 0
    assert summary["uploads"]["recent"] == []
    assert summary["uploads"]["today"] == 0
    assert summary["pending_spool"] == 0


def test_summary_uploads_parsed(tmp_path):
    """Real agent file shapes are parsed: totals, today count, newest-first recent, spool."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "upload_log.json").write_text(json.dumps({"uploads": [
        {"video_id": "vid-a", "title": "first", "uploaded_at": "2026-10-01T01:00:00"},
        {"video_id": "vid-b", "title": "second", "uploaded_at": "2026-10-02T02:00:00"},
        {"video_id": "vid-c", "title": "third", "uploaded_at": "2026-10-03T03:00:00"},
    ]}), encoding="utf-8")

    today_key = dashboard_service._today_key()  # pins the tz-aware agent key
    (data_dir / "daily_uploads.json").write_text(json.dumps(
        {"counts": {today_key: 2, "2026-09-30": 1}}), encoding="utf-8")

    spool = tmp_path / "spool" / "pending"
    spool.mkdir(parents=True)
    (spool / "job1_upload_manifest.json").write_text("{}", encoding="utf-8")
    (spool / "job2_upload_manifest.json").write_text("{}", encoding="utf-8")
    (spool / "notes.txt").write_text("not a manifest", encoding="utf-8")

    summary = dashboard_service.build_summary(
        {}, agent_data_dir=str(tmp_path),
        output_dir=str(tmp_path / "no-output"),
        spool_dir=str(spool))

    uploads = summary["uploads"]
    assert uploads["total"] == 3
    assert uploads["today"] == 2
    assert uploads["daily_cap"] == 3
    # newest first (agent appends, so last entry is newest), capped at 5
    assert [u["video_id"] for u in uploads["recent"]] == ["vid-c", "vid-b", "vid-a"]
    assert summary["pending_spool"] == 2


# ============================================================
# build_system
# ============================================================

def test_system_cookies_states(monkeypatch, tmp_path):
    """(a) real file → exists+size; (b) missing → exists False; (c) directory at
    path → the Docker footgun flagged via is_dir."""
    # (a) real file at config.COOKIES_FILE
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text("*.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tx", encoding="utf-8")
    monkeypatch.setattr(config, "COOKIES_FILE", str(cookie_file))
    system = dashboard_service.build_system()
    entry = system["cookies"][0]
    assert entry["path"] == str(cookie_file)
    assert entry["exists"] is True
    assert entry["is_dir"] is False
    assert entry["size_bytes"] == cookie_file.stat().st_size
    assert entry["age_days"] is not None

    # (b) missing file (vps/cookies.txt absent on a fresh checkout)
    missing = tmp_path / "missing_cookies.txt"
    monkeypatch.setattr(config, "COOKIES_FILE", str(missing))
    system = dashboard_service.build_system()
    entry = system["cookies"][0]
    assert entry["exists"] is False
    assert entry["is_dir"] is False
    assert entry["size_bytes"] is None
    assert entry["age_days"] is None

    # (c) THE FOOTGUN: Docker created a directory where the file should be
    footgun = tmp_path / "cookies_dir" / "cookies.txt"
    footgun.mkdir(parents=True)
    monkeypatch.setattr(
        dashboard_service, "CONTAINER_COOKIES_PATH", str(footgun))
    system = dashboard_service.build_system()
    entry = system["cookies"][1]
    assert entry["exists"] is True
    assert entry["is_dir"] is True
    assert entry["size_bytes"] is None


def test_system_oauth_profiles(monkeypatch, tmp_path):
    """channels.json upload_profiles → per-profile token/expiry/client_secret status;
    missing channels.json → []."""
    tokens_dir = tmp_path / "tokens"
    tokens_dir.mkdir()
    (tokens_dir / "token_main-upload.json").write_text(json.dumps(
        {"expiry": "2026-10-03T00:00:00+00:00"}), encoding="utf-8")
    (tokens_dir / "client_secret_main.json").write_text("{}", encoding="utf-8")

    channels_path = tmp_path / "channels.json"
    channels_path.write_text(json.dumps({
        "upload_profiles": [{
            "profile_id": "main-upload",
            "label": "Main Upload Channel",
            "client_secret_file": "tokens/client_secret_main.json",
        }],
    }), encoding="utf-8")

    system = dashboard_service.build_system(
        agent_data_dir=str(tmp_path),
        tokens_dir=str(tokens_dir),
        channels_path=str(channels_path))

    profiles = system["oauth"]
    assert len(profiles) == 1
    profile = profiles[0]
    assert profile["profile_id"] == "main-upload"
    assert profile["token_file_exists"] is True
    assert profile["expiry"] == "2026-10-03T00:00:00+00:00"
    assert profile["client_secret_exists"] is True

    # token file missing for the profile → exists False, no expiry
    system = dashboard_service.build_system(
        agent_data_dir=str(tmp_path / "empty-agent"),
        tokens_dir=str(tmp_path / "no-tokens"),
        channels_path=str(channels_path))
    profile = system["oauth"][0]
    assert profile["token_file_exists"] is False
    assert profile["expiry"] is None

    # missing channels.json → empty list (never raises)
    system = dashboard_service.build_system(
        agent_data_dir=str(tmp_path),
        tokens_dir=str(tokens_dir),
        channels_path=str(tmp_path / "missing_channels.json"))
    assert system["oauth"] == []


def test_system_config_sanity(monkeypatch):
    """llm_api_key_set flips with the env var; transcript/clip-scoring mirror config."""
    monkeypatch.setenv("LLM_API_KEY", "sk-test-123")
    system = dashboard_service.build_system()
    assert system["config"]["llm_api_key_set"] is True

    # get_llm_api_key falls back to provider-specific vars (ZAI_API_KEY,
    # loaded into os.environ by dotenv), so clear those too
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("ZAI_API_KEY", raising=False)
    monkeypatch.delenv("VIBEDE_API_KEY", raising=False)
    system = dashboard_service.build_system()
    assert system["config"]["llm_api_key_set"] is False

    assert system["config"]["transcript_mode"] == config.VPS_TRANSCRIPT_MODE
    assert system["config"]["ai_clip_detection_enabled"] == config.AI_CLIP_DETECTION_ENABLED
    assert system["config"]["clip_scoring_enabled"] == config.CLIP_SCORING_ENABLED


def test_system_folder_sizes_du(monkeypatch, tmp_path):
    """`du -sk` output (KB) is floored to MB per folder and cached 60s;
    du unavailable → None."""
    fake = _FakeDu(stdout="204800\t/some/dir")  # 204800 KB = 200 MB
    # Patch subprocess.run (module attribute, auto-restored) rather than
    # rebinding the module name — dashboard_service still needs the real
    # subprocess.SubprocessError for its except clause.
    monkeypatch.setattr(dashboard_service.subprocess, "run", fake.run)
    monkeypatch.setattr(config, "DOWNLOAD_DIR", str(tmp_path / "downloads"))
    monkeypatch.setattr(config, "TEMP_DIR", str(tmp_path / "temp"))
    monkeypatch.setattr(config, "OUTPUT_DIR", str(tmp_path / "output"))

    s1 = dashboard_service.build_system()
    assert s1["folder_sizes"] == {"downloads": 200, "temp": 200, "output": 200}
    assert fake.calls == 3  # one du per folder
    # portable flags: -k (KB, GNU/BSD/BusyBox), not the GNU-only -sm
    for argv in fake.argvs:
        assert argv[:2] == ["du", "-sk"]

    # cached: second call performs no new subprocess work
    dashboard_service.build_system()
    assert fake.calls == 3

    # force_refresh bypasses the cache
    dashboard_service.build_system(force_refresh=True)
    assert fake.calls == 6

    # du unavailable (plain Windows) → every folder None, never raises
    fake_fail = _FakeDu(fail=True)
    monkeypatch.setattr(dashboard_service.subprocess, "run", fake_fail.run)
    dashboard_service._folder_sizes_cache["at"] = 0.0  # expire cache
    s2 = dashboard_service.build_system()
    assert s2["folder_sizes"] == {"downloads": None, "temp": None, "output": None}


def test_today_key_honors_agent_timezone(monkeypatch):
    """_today_key follows AGENT_TIMEZONE (the agent's policy tz), not the
    server-local clock; unknown zone falls back without raising."""
    try:
        from zoneinfo import ZoneInfo
        datetime.now(ZoneInfo("UTC"))  # only resolves with a tz database
    except Exception:
        pytest.skip("tz database unavailable for zoneinfo")

    monkeypatch.setenv("AGENT_TIMEZONE", "UTC")
    assert dashboard_service._today_key() == datetime.now(
        timezone.utc).strftime("%Y-%m-%d")

    monkeypatch.setenv("AGENT_TIMEZONE", "Not/AZone")
    assert dashboard_service._today_key() == time.strftime("%Y-%m-%d")


def test_system_disk_shape():
    """disk_usage on BASE_DIR → rounded GB/pct numbers (real call, no mocking)."""
    system = dashboard_service.build_system()
    disk = system["disk"]
    assert disk is not None
    assert disk["total_gb"] > 0
    assert disk["free_gb"] >= 0
    assert 0 <= disk["used_pct"] <= 100


# ============================================================
# Routes
# ============================================================

@pytest.fixture
def client():
    from main_pipeline import app
    app.config['TESTING'] = True
    return app.test_client()


def test_routes_shape(client, monkeypatch):
    """GET /api/dashboard/summary + /system → 200 JSON dicts (no same-origin guard
    on GETs, matching the other read routes)."""
    # deterministic: no real du subprocess (PATH-dependent on dev machines)
    monkeypatch.setattr(dashboard_service.subprocess, "run", _FakeDu(fail=True).run)

    resp = client.get("/api/dashboard/summary")
    assert resp.status_code == 200
    data = resp.get_json()
    assert isinstance(data, dict)
    assert {"active_jobs", "history", "uploads", "pending_spool"} <= set(data)
    assert isinstance(data["active_jobs"], list)
    assert isinstance(data["history"], dict)
    assert isinstance(data["uploads"], dict)
    assert isinstance(data["pending_spool"], int)

    resp = client.get("/api/dashboard/system")
    assert resp.status_code == 200
    data = resp.get_json()
    assert isinstance(data, dict)
    assert {"disk", "folder_sizes", "cookies", "oauth", "config"} <= set(data)
    assert len(data["cookies"]) == 2  # config.COOKIES_FILE + container path


# ============================================================
# Cookies upload (plan Task 2) — save_cookies + POST route
# ============================================================

NETSCAPE_HEADER = "# Netscape HTTP Cookie File\n"
VALID_LINE = ".youtube.com\tTRUE\t/\tTRUE\t1770000000\tSID\tabc123\n"


@pytest.fixture
def cookies_target(tmp_path, monkeypatch):
    """Redirect the container cookies path at tmp. save_cookies resolves
    CONTAINER_COOKIES_PATH at call time, so the monkeypatch is honored."""
    target = tmp_path / "cookies" / "cookies.txt"
    monkeypatch.setattr(dashboard_service, "CONTAINER_COOKIES_PATH", str(target))
    return target


def _fs(data: bytes, name="cookies.txt"):
    return FileStorage(stream=BytesIO(data), filename=name, content_type="text/plain")


def test_save_cookies_valid_netscape(cookies_target):
    """Header-validated file → ok, byte-identical write."""
    content = (NETSCAPE_HEADER + VALID_LINE).encode("utf-8")
    result = dashboard_service.save_cookies(_fs(content))

    assert result["ok"] is True
    assert result["size_bytes"] == len(content)
    assert "note" in result
    assert cookies_target.read_bytes() == content  # identical content


def test_save_cookies_valid_seven_tab_no_header(cookies_target):
    """No Netscape header, but a 7-tab-field line passes validation."""
    result = dashboard_service.save_cookies(_fs(VALID_LINE.encode("utf-8")))

    assert result["ok"] is True
    assert cookies_target.exists()


def test_save_cookies_garbage_rejected(cookies_target):
    """Neither header nor tab lines → validation error, nothing written."""
    result = dashboard_service.save_cookies(_fs(b"hello world\nnot a cookie file\n"))

    assert result["ok"] is False
    assert result["error"] == "file does not look like a Netscape cookies.txt export"
    assert not cookies_target.exists()


def test_save_cookies_too_large(cookies_target):
    """Payload over the 1MB cap → too-large error, nothing written."""
    result = dashboard_service.save_cookies(_fs(b"x" * (1_000_000 + 1)))

    assert result["ok"] is False
    assert result["error"] == "cookies file too large (max 1MB)"
    assert not cookies_target.exists()


def test_save_cookies_footgun_directory(cookies_target):
    """THE FOOTGUN: directory at the target → ok False + footgun flag."""
    cookies_target.parent.mkdir(parents=True)
    cookies_target.mkdir()  # Docker created a dir where the file should be

    result = dashboard_service.save_cookies(
        _fs((NETSCAPE_HEADER + VALID_LINE).encode("utf-8")))

    assert result["ok"] is False
    assert result["footgun"] is True
    assert result["error"].startswith("target path is a directory")
    assert not cookies_target.is_file()  # directory untouched


def test_save_cookies_atomic_write_failure(cookies_target, monkeypatch):
    """os.replace failing → ok False and no partial file at the final path."""
    def _boom(src, dst):
        raise OSError("disk on fire")

    monkeypatch.setattr(os, "replace", _boom)
    result = dashboard_service.save_cookies(
        _fs((NETSCAPE_HEADER + VALID_LINE).encode("utf-8")))

    assert result["ok"] is False
    assert not cookies_target.exists()


def test_dashboard_route(client):
    """GET /dashboard serves the single-file UI (plan Task 4)."""
    resp = client.get("/dashboard")
    assert resp.status_code == 200
    assert resp.content_type.startswith("text/html")
    assert b"Nara VPS Dashboard" in resp.data


def test_cookies_route_upload_ok(client, cookies_target):
    """Multipart upload (local source) → 200 + file written with same bytes."""
    content = (NETSCAPE_HEADER + VALID_LINE).encode("utf-8")
    resp = client.post(
        "/api/dashboard/cookies",
        data={"cookiesfile": (BytesIO(content), "cookies.txt")},
        content_type="multipart/form-data",
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    )

    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True
    assert cookies_target.read_bytes() == content


def test_cookies_route_missing_file_400(client, cookies_target):
    resp = client.post(
        "/api/dashboard/cookies",
        data={},
        content_type="multipart/form-data",
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    )

    assert resp.status_code == 400
    assert resp.get_json() == {"ok": False, "error": "no file provided"}
    assert not cookies_target.exists()


def test_cookies_route_non_local_403(client, cookies_target):
    """Same-origin guard is active on the new POST: non-local remote → 403
    before any route logic (no file written)."""
    resp = client.post(
        "/api/dashboard/cookies",
        data={"cookiesfile": (BytesIO(b"# Netscape HTTP Cookie File\n"), "cookies.txt")},
        content_type="multipart/form-data",
        environ_base={"REMOTE_ADDR": "203.0.113.7"},
    )

    assert resp.status_code == 403
    assert resp.get_json() == {"success": False, "error": "Forbidden origin"}
    assert not cookies_target.exists()


def test_cookies_route_local_no_origin_200(client, cookies_target):
    """The agent's exact shape: no Origin/Referer header, remote 127.0.0.1."""
    content = (NETSCAPE_HEADER + VALID_LINE).encode("utf-8")
    resp = client.post(
        "/api/dashboard/cookies",
        data={"cookiesfile": (BytesIO(content), "cookies.txt")},
        content_type="multipart/form-data",
        environ_base={"REMOTE_ADDR": "127.0.0.1"},  # test client sends no Origin
    )

    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True
