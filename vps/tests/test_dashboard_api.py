# vps/tests/test_dashboard_api.py
"""Task 1 (dashboard plan 2026-10-03) — build_summary/build_system + GET routes.

Runs from both vps/ and the repo root (conftest.py pins config/core/main_pipeline
to the vps/ copies). All filesystem access goes through tmp_path + monkeypatch —
no network, no real /app paths, no agent-code imports.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from werkzeug.datastructures import FileStorage

import config
import dashboard_service


@pytest.fixture(autouse=True)
def _reset_dashboard_caches():
    """Dashboard caches are module-level; reset around every test so cache-TTL
    assertions never leak state in either direction. (The TEBAR_*/UPLOAD_BACKEND/
    MAX_DAILY_UPLOADS env vars are pinned empty for the whole suite by the
    autouse fixture in vps/conftest.py — the single place per review pass 1.)"""
    def _reset():
        dashboard_service._history_cache["at"] = 0.0
        dashboard_service._history_cache["data"] = []
        dashboard_service._folder_sizes_cache["at"] = 0.0
        dashboard_service._folder_sizes_cache["data"] = None
        dashboard_service._tebar_cache["at"] = 0.0
        dashboard_service._tebar_cache["data"] = None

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


def test_summary_uploads_today_aggregates_profile_scoped_keys(tmp_path):
    """daily_uploads.json now stores profile-scoped keys
    ("<profile_id>:<YYYY-MM-DD>"); the legacy format was a bare date key.
    uploads.today sums both (spec acceptance: 2 + 1 = 3) and ignores other
    days / non-numeric values."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    today_key = dashboard_service._today_key()
    (data_dir / "daily_uploads.json").write_text(json.dumps({"counts": {
        f"main-upload:{today_key}": 2,   # profile-scoped (agent format)
        today_key: 1,                    # legacy bare-date key
        f"other-profile:{today_key}": 4, # second profile today — also counted
        "main-upload:2026-01-01": 99,    # different day — ignored
    }}), encoding="utf-8")

    summary = dashboard_service.build_summary(
        {}, agent_data_dir=str(tmp_path),
        output_dir=str(tmp_path / "no-output"),
        spool_dir=str(tmp_path / "no-spool"))

    assert summary["uploads"]["today"] == 2 + 1 + 4


def test_summary_daily_cap_env_policy_times_profile_count(tmp_path, monkeypatch):
    """daily_cap mirrors the agent resolution (MAX_DAILY_UPLOADS env wins,
    else policy.max_daily_uploads, else 3) multiplied by the number of upload
    profiles (min 1): the agent caps per profile, the badge sums across them —
    never a hardcoded 3."""
    channels_path = tmp_path / "channels.json"
    channels_path.write_text(json.dumps({
        "policy": {"max_daily_uploads": 5},
        "upload_profiles": [
            {"profile_id": "main-upload"},
            {"profile_id": "second-upload"},
        ],
    }), encoding="utf-8")

    def _build(path=channels_path):
        return dashboard_service.build_summary(
            {}, agent_data_dir=str(tmp_path),
            output_dir=str(tmp_path / "no-output"),
            spool_dir=str(tmp_path / "no-spool"),
            channels_path=str(path))["uploads"]["daily_cap"]

    # policy 5 x 2 profiles -> 10
    assert _build() == 10
    # env override 7 x 2 profiles -> 14
    monkeypatch.setenv("MAX_DAILY_UPLOADS", "7")
    assert _build() == 14
    # invalid env keeps the policy value (agent parity): 5 x 2
    monkeypatch.setenv("MAX_DAILY_UPLOADS", "abc")
    assert _build() == 10
    # no channels.json at all -> 3 x 1 (min one profile)
    monkeypatch.delenv("MAX_DAILY_UPLOADS", raising=False)
    assert _build(path=tmp_path / "missing.json") == 3
    # channels.json without upload_profiles -> still min 1
    empty_cfg = tmp_path / "channels_empty.json"
    empty_cfg.write_text(json.dumps({"policy": {"max_daily_uploads": 2}}),
                         encoding="utf-8")
    assert _build(path=empty_cfg) == 2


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
# Tebar upload backend status (spec-vps-tebar-uploader, CAP-5)
# ============================================================

class _FakeTebarResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload) if payload is not None else ""

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


@pytest.fixture
def channels_with_profiles(tmp_path):
    """channels.json with one bound + one unbound upload profile."""
    path = tmp_path / "channels.json"
    path.write_text(json.dumps({"upload_profiles": [
        {"profile_id": "main-upload", "label": "Main",
         "client_secret_file": "tokens/c.json", "tebar_account_id": "uuid-yt-1"},
        {"profile_id": "second-upload", "label": "Second",
         "client_secret_file": "tokens/c2.json"},
    ]}), encoding="utf-8")
    return path


ACTIVE_YOUTUBE_ACCOUNTS = [
    {"id": "uuid-yt-1", "platform": "youtube", "username": "obrolangenzi",
     "display_name": "Obrolan Enzi", "status": "active"},
    {"id": "uuid-tt-1", "platform": "tiktok", "username": "obrolangenzi",
     "status": "active"},
]


def test_tebar_status_backend_youtube_without_key(monkeypatch, tmp_path,
                                                  channels_with_profiles):
    """No key + auto mode -> backend youtube, no HTTP at all, binding source
    resolved per profile; the API key value never appears in the payload."""
    calls = []

    def _no_network(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("no HTTP expected when the tebar backend is off")

    monkeypatch.setattr(dashboard_service.requests, "get", _no_network)

    status = dashboard_service._tebar_status(str(channels_with_profiles))
    assert status["backend"] == "youtube"
    assert status["has_api_key"] is False
    assert status["accounts"] == []
    assert status["quota"] is None
    assert status["error"] is None
    assert calls == []
    bindings = status["bindings"]
    assert [b["profile_id"] for b in bindings] == ["main-upload", "second-upload"]
    assert bindings[0]["binding_source"] == "profile"
    assert bindings[0]["tebar_account_id"] == "uuid-yt-1"
    assert bindings[0]["binding_valid"] is None  # accounts not fetched -> unknown
    # unbound profile -> copy-paste snippet, no account to suggest yet
    assert bindings[1]["binding_source"] == "none"
    snippet = json.loads(bindings[1]["snippet"])
    assert snippet == {"profile_id": "second-upload",
                       "tebar_account_id": "<id-akun-youtube-di-tebar>"}


def test_tebar_status_backend_tebar_with_accounts_and_quota(
        monkeypatch, tmp_path, channels_with_profiles):
    """Key set (auto -> tebar) -> GET /accounts + upload-quota feed the payload;
    binding validity flags known vs unknown ids; the snippet suggests the
    active youtube account for unbound profiles; the API key value never leaks
    into the payload."""
    monkeypatch.setenv("TEBAR_API_KEY", "tb_live_secret_123")
    fetched = []

    def fake_get(url, headers=None, timeout=None):
        fetched.append(url)
        if url.endswith("/accounts"):
            return _FakeTebarResponse(200, ACTIVE_YOUTUBE_ACCOUNTS)
        if url.endswith("/accounts/youtube/upload-quota"):
            return _FakeTebarResponse(200, {"used": 3, "limit": 1750,
                                            "user_used": 2, "user_limit": 10,
                                            "resets_at": "2026-12-11T08:05:00Z",
                                            "paused": False})
        raise AssertionError(f"unexpected url {url}")

    monkeypatch.setattr(dashboard_service.requests, "get", fake_get)

    status = dashboard_service._tebar_status(str(channels_with_profiles))
    assert status["backend"] == "tebar"
    assert status["has_api_key"] is True
    assert status["error"] is None
    assert [a["id"] for a in status["accounts"]] == ["uuid-yt-1", "uuid-tt-1"]
    assert status["quota"]["paused"] is False
    bindings = status["bindings"]
    # bound id IS the active youtube account -> valid
    assert bindings[0]["binding_source"] == "profile"
    assert bindings[0]["binding_valid"] is True
    # unbound profile -> copy-paste snippet suggesting the active account
    assert bindings[1]["binding_source"] == "none"
    assert bindings[1]["tebar_account_id"] == ""
    assert bindings[1]["binding_valid"] is None
    assert json.loads(bindings[1]["snippet"]) == {
        "profile_id": "second-upload", "tebar_account_id": "uuid-yt-1"}
    assert fetched == [
        "https://api.tebar.app/v1/accounts",
        "https://api.tebar.app/v1/accounts/youtube/upload-quota",
    ]
    # secret hygiene: the key value must not appear anywhere in the payload
    assert "tb_live_secret_123" not in json.dumps(status)


def test_tebar_status_binding_validity_flags_unknown_id(
        monkeypatch, tmp_path):
    """binding_valid False: the bound id is NOT an active youtube account in
    the fetched list — the operator must see the warning chip before the next
    agent run fails fast."""
    monkeypatch.setenv("TEBAR_API_KEY", "tb_live_secret_123")
    channels = tmp_path / "channels.json"
    channels.write_text(json.dumps({"upload_profiles": [
        {"profile_id": "main-upload", "tebar_account_id": "uuid-gone"},
    ]}), encoding="utf-8")

    def fake_get(url, headers=None, timeout=None):
        return _FakeTebarResponse(200, ACTIVE_YOUTUBE_ACCOUNTS)

    monkeypatch.setattr(dashboard_service.requests, "get", fake_get)

    status = dashboard_service._tebar_status(str(channels))
    binding = status["bindings"][0]
    assert binding["tebar_account_id"] == "uuid-gone"
    assert binding["binding_valid"] is False
    # fetch failures leave validity unknown (None), never a crash
    monkeypatch.setattr(dashboard_service.requests, "get",
                        lambda *a, **k: (_ for _ in ()).throw(ConnectionError("x")))
    status = dashboard_service._tebar_status(str(channels), force_refresh=True)
    assert status["bindings"][0]["binding_valid"] is None
    assert status["error"] and "fetch failed" in status["error"]


def test_tebar_status_env_fallback_binding_labeled(monkeypatch, tmp_path,
                                                   channels_with_profiles):
    """Env fallback resolves an otherwise unbound profile; without the env var
    the profile becomes 'none' with a snippet."""
    monkeypatch.setenv("TEBAR_API_KEY", "tb_live_secret_123")
    monkeypatch.setenv("TEBAR_YOUTUBE_ACCOUNT_ID", "uuid-yt-1")

    monkeypatch.setattr(
        dashboard_service.requests, "get",
        lambda url, headers=None, timeout=None: _FakeTebarResponse(
            200, ACTIVE_YOUTUBE_ACCOUNTS))

    status = dashboard_service._tebar_status(str(channels_with_profiles))
    binding = status["bindings"][1]
    assert binding["binding_source"] == "env"
    assert binding["tebar_account_id"] == "uuid-yt-1"
    assert binding["binding_valid"] is True
    assert binding["snippet"] is None

    monkeypatch.delenv("TEBAR_YOUTUBE_ACCOUNT_ID", raising=False)
    status = dashboard_service._tebar_status(
        str(channels_with_profiles), force_refresh=True)
    binding = status["bindings"][1]
    assert binding["binding_source"] == "none"
    assert json.loads(binding["snippet"])["tebar_account_id"] == "uuid-yt-1"


def test_tebar_env_snapshot_base_url_strips_before_fallback(monkeypatch):
    """Review pass 2: the dashboard mirrors settings.get_tebar_api_base_url
    exactly — strip BEFORE the fallback, so a whitespace-only override uses
    the default URL instead of producing an empty host."""
    monkeypatch.delenv("TEBAR_API_BASE_URL", raising=False)
    assert dashboard_service._tebar_env_snapshot()["base_url"] == \
        "https://api.tebar.app/v1"

    monkeypatch.setenv("TEBAR_API_BASE_URL", "   ")
    assert dashboard_service._tebar_env_snapshot()["base_url"] == \
        "https://api.tebar.app/v1"

    monkeypatch.setenv("TEBAR_API_BASE_URL", " http://127.0.0.1:9999/v1/ ")
    assert dashboard_service._tebar_env_snapshot()["base_url"] == \
        "http://127.0.0.1:9999/v1"


def test_tebar_status_fetch_uses_default_url_on_whitespace_override(
        monkeypatch, tmp_path, channels_with_profiles):
    """AC (review pass 2): whitespace-only TEBAR_API_BASE_URL -> the fetch
    goes to the default host, never an empty URL."""
    monkeypatch.setenv("TEBAR_API_KEY", "tb_live_secret_123")
    monkeypatch.setenv("TEBAR_API_BASE_URL", "   ")
    fetched = []

    def fake_get(url, headers=None, timeout=None):
        fetched.append(url)
        return _FakeTebarResponse(200, ACTIVE_YOUTUBE_ACCOUNTS)

    monkeypatch.setattr(dashboard_service.requests, "get", fake_get)
    status = dashboard_service._tebar_status(str(channels_with_profiles))
    assert status["accounts"]
    assert all(url.startswith("https://api.tebar.app/v1/") for url in fetched)


def test_tebar_status_override_tebar_without_key_is_flagged(
        monkeypatch, tmp_path, channels_with_profiles):
    """UPLOAD_BACKEND=tebar with no key -> backend tebar + explicit error, and
    no HTTP call is attempted."""
    monkeypatch.setenv("UPLOAD_BACKEND", "tebar")
    monkeypatch.delenv("TEBAR_API_KEY", raising=False)

    def _no_network(*args, **kwargs):
        raise AssertionError("no HTTP expected without an api key")

    monkeypatch.setattr(dashboard_service.requests, "get", _no_network)

    status = dashboard_service._tebar_status(str(channels_with_profiles))
    assert status["backend"] == "tebar"
    assert status["has_api_key"] is False
    assert status["error"] and "TEBAR_API_KEY" in status["error"]
    assert status["accounts"] == []


def test_tebar_status_invalid_override_and_fetch_failures_degrade(
        monkeypatch, tmp_path, channels_with_profiles):
    """Invalid UPLOAD_BACKEND -> error text; tebar fetch errors degrade to
    error strings with empty lists — never raise, cached payload returned."""
    monkeypatch.setenv("UPLOAD_BACKEND", "nonsense")
    status = dashboard_service._tebar_status(str(channels_with_profiles))
    assert status["backend"] is None
    assert status["error"] and "UPLOAD_BACKEND" in status["error"]

    # key present but the API fails -> graceful error, no raise
    monkeypatch.setenv("UPLOAD_BACKEND", "")
    monkeypatch.setenv("TEBAR_API_KEY", "tb_live_secret_123")
    dashboard_service._tebar_cache["at"] = 0.0  # expire the cached payload
    dashboard_service._tebar_cache["data"] = None

    def failing_get(url, headers=None, timeout=None):
        raise ConnectionError("tebar unreachable")

    monkeypatch.setattr(dashboard_service.requests, "get", failing_get)
    status = dashboard_service._tebar_status(str(channels_with_profiles))
    assert status["backend"] == "tebar"
    assert status["accounts"] == []
    assert status["quota"] is None
    assert status["error"] and "fetch failed" in status["error"]
    # error paths still produced bindings from channels.json
    assert len(status["bindings"]) == 2

    # cache: the second call within the TTL reuses the payload without HTTP
    again = dashboard_service._tebar_status(str(channels_with_profiles))
    assert again == status


def test_system_payload_includes_tebar(monkeypatch, tmp_path):
    """build_system exposes the tebar key and degrades without channels.json."""
    system = dashboard_service.build_system(
        agent_data_dir=str(tmp_path),
        tokens_dir=str(tmp_path / "tokens"),
        channels_path=str(tmp_path / "missing_channels.json"))
    tebar = system["tebar"]
    assert tebar["backend"] == "youtube"
    assert tebar["has_api_key"] is False
    assert tebar["accounts"] == []
    assert tebar["bindings"] == []


def test_tebar_dashboard_payload_contract(tmp_path, channels_with_profiles,
                                          monkeypatch):
    """Payload-contract guard (review pass 1): pins the EXACT field names the
    dashboard.html JS reads (renderUploads + renderTebar), so a silent payload
    rename can never break the UI while the suite stays green. Each pinned
    name must exist in the served payloads AND still be referenced by the
    shipped dashboard.html."""
    dashboard_html = Path(os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "dashboard.html")).read_text(encoding="utf-8")

    # --- summary side: uploads.recent[] entry fields read by renderUploads ---
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "upload_log.json").write_text(json.dumps({"uploads": [{
        "dedupe_key": "output:v1:j1:1",
        "upload_profile_id": "main-upload",
        "backend": "tebar",
        "uploaded_youtube_video_id": "",
        "tebar_post_id": "post-abc-123",
        "tebar_media_id": "media-1",
        "publish_status": "submitted",
        "targets": [],
        "uploaded_at": "2026-12-10T10:00:00Z",
        "title": "Clip 01",
        "job_id": "j1",
        "quality_score": 91,
    }]}), encoding="utf-8")

    monkeypatch.setenv("TEBAR_API_KEY", "tb_live_secret_123")
    monkeypatch.setattr(
        dashboard_service.requests, "get",
        lambda url, headers=None, timeout=None: _FakeTebarResponse(
            200, ACTIVE_YOUTUBE_ACCOUNTS) if url.endswith("/accounts")
        else _FakeTebarResponse(200, {"used": 0, "limit": 1750,
                                      "user_used": 0, "user_limit": 10,
                                      "resets_at": "2026-12-11T08:05:00Z",
                                      "paused": False}))

    summary = dashboard_service.build_summary(
        {}, agent_data_dir=str(tmp_path),
        output_dir=str(tmp_path / "no-output"),
        spool_dir=str(tmp_path / "no-spool"),
        channels_path=str(channels_with_profiles))
    system = dashboard_service.build_system(
        agent_data_dir=str(tmp_path),
        tokens_dir=str(tmp_path / "tokens"),
        channels_path=str(channels_with_profiles),
        force_refresh=True)

    # pinned paths: (payload dict, exact key)
    pinned = [
        # renderUploads: u.backend / u.tebar_post_id / u.uploaded_youtube_video_id
        (summary["uploads"]["recent"][0], "backend"),
        (summary["uploads"]["recent"][0], "tebar_post_id"),
        (summary["uploads"]["recent"][0], "uploaded_youtube_video_id"),
        (summary["uploads"], "daily_cap"),
        (summary["uploads"], "today"),
        # renderTebar: t.backend / t.has_api_key / t.upload_backend_env /
        # t.error / t.accounts / t.quota(.paused) / t.bindings(...)
        (system["tebar"], "backend"),
        (system["tebar"], "has_api_key"),
        (system["tebar"], "upload_backend_env"),
        (system["tebar"], "error"),
        (system["tebar"], "accounts"),
        (system["tebar"], "quota"),
        (system["tebar"], "bindings"),
        (system["tebar"]["bindings"][0], "tebar_account_id"),
        (system["tebar"]["bindings"][0], "binding_source"),
        (system["tebar"]["bindings"][0], "binding_valid"),
        (system["tebar"]["bindings"][0], "snippet"),
        (system["tebar"]["bindings"][1], "snippet_note"),
        (system["tebar"]["quota"], "paused"),
        (system["tebar"]["quota"], "resets_at"),
    ]
    for container, key in pinned:
        assert key in container, (
            f"dashboard payload contract broken: key {key!r} missing; "
            "dashboard.html reads it — update both together")

    # structural guard: the html actually references every pinned field name
    for _, key in pinned:
        assert key in dashboard_html, f"dashboard.html no longer reads {key!r}"


# --- optional: real render of renderUploads/renderTebar via node ------------
# The whole dashboard <script> is executed inside a Function whose parameters
# shadow document/fetch/setInterval with stubs, so no function extraction
# (fragile) is needed. Skipped when node is not installed.

_NODE_HARNESS = r"""
const fs = require("fs");
const scriptSrc = fs.readFileSync(0, "utf8");
const els = {};
function makeEl(id) {
  return {
    id, innerHTML: "", textContent: "", className: "", value: "",
    style: {}, files: [],
    classList: { add() {}, remove() {} },
    addEventListener() {}, focus() {},
    querySelectorAll() { return []; },
    querySelector() { return null; },
    insertAdjacentHTML() {},
  };
}
const documentStub = { getElementById: (id) => (els[id] = els[id] || makeEl(id)) };
const fetchStub = async () => ({ ok: false, status: 500, json: async () => ({}) });
const setIntervalStub = () => 0;
const factory = new Function(
  "document", "fetch", "setInterval",
  scriptSrc + "\nreturn { renderUploads, renderTebar };");
const api = factory(documentStub, fetchStub, setIntervalStub);
api.renderUploads({
  uploads: {
    today: 1, daily_cap: 6, total: 2,
    recent: [
      { backend: "tebar", tebar_post_id: "post-abcdef12-3456",
        uploaded_youtube_video_id: "", uploaded_at: "2026-12-10T10:00:00Z",
        title: "Clip 01", job_id: "j1", quality_score: 91 },
      { backend: "youtube", uploaded_youtube_video_id: "vidXYZ",
        uploaded_at: "2026-12-09T10:00:00Z", title: "Old entry", job_id: "j0" },
    ],
  },
  pending_spool: 0,
});
api.renderTebar({ tebar: {
  backend: null, upload_backend_env: "nonsense", has_api_key: false,
  error: "UPLOAD_BACKEND='nonsense' is not valid",
  accounts: [],
  quota: { paused: "true", user_used: 1, user_limit: 10, used: 2,
           limit: 1750, resets_at: "2026-12-11T08:05:00Z" },
  bindings: [{ profile_id: "p1", tebar_account_id: "", binding_source: "none",
               binding_valid: null, snippet: "{}",
               snippet_note: "saran: terurut UUID" }],
}});
process.stdout.write(JSON.stringify({
  uploadsHtml: els["uploads-recent"].innerHTML,
  tebarHtml: els["tebar-status"].innerHTML,
}));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_dashboard_tebar_render_via_node(tmp_path):
    """Execute the real dashboard.html <script> against stubbed DOM and assert
    the rendered markup (tebar link wins over youtu.be; null backend -> red
    'UPLOAD_BACKEND tidak valid' chip, not a healthy youtube chip; string
    paused parsed; snippet note shown)."""
    html_path = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) / "dashboard.html"
    script = html_path.read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
    harness = tmp_path / "dashboard_render_harness.cjs"
    harness.write_text(_NODE_HARNESS, encoding="utf-8")

    proc = subprocess.run(
        ["node", str(harness)],
        input=script, capture_output=True, text=True, timeout=60,
        cwd=str(tmp_path))
    assert proc.returncode == 0, f"node harness failed: {proc.stderr}"
    payload = json.loads(proc.stdout)

    uploads_html = payload["uploadsHtml"]
    # tebar entry links publish.tebar.app with the truncated id + full title attr
    assert "https://publish.tebar.app" in uploads_html
    assert "post-abcdef12" in uploads_html
    assert 'title="post-abcdef12-3456"' in uploads_html
    # legacy youtube entry still links youtu.be — exactly one occurrence
    assert uploads_html.count("youtu.be") == 1
    assert "youtu.be/vidXYZ" in uploads_html

    tebar_html = payload["tebarHtml"]
    # null backend (invalid override) -> red chip, NOT a healthy youtube chip
    assert "UPLOAD_BACKEND tidak valid" in tebar_html
    assert "youtube (OAuth)" not in tebar_html
    # string "true" paused parsed tolerantly
    assert "paused" in tebar_html
    # snippet + arbitrary-suggestion label rendered
    assert "saran: terurut UUID" in tebar_html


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
