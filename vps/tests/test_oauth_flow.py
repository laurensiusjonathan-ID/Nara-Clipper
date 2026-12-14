# vps/tests/test_oauth_flow.py
"""Task 3 (dashboard plan 2026-10-03) — loopback-paste OAuth flow.

InstalledAppFlow and YouTubeUploader are monkeypatched — NO network, no real
Google calls. Runs from both vps/ and the repo root (conftest.py pins the vps/
copies).
"""
import json
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import oauth_flow


@pytest.fixture(autouse=True)
def _clear_active_flows():
    """One-active-flow-per-profile state is module-level; reset per test."""
    oauth_flow._ACTIVE_FLOWS.clear()
    yield
    oauth_flow._ACTIVE_FLOWS.clear()


@pytest.fixture
def agent_files(tmp_path):
    """channels.json with two profiles + a tokens dir holding the client secret
    for the first profile only."""
    tokens_dir = tmp_path / "tokens"
    tokens_dir.mkdir()
    (tokens_dir / "client_secret_main.json").write_text(
        '{"installed": {"client_id": "x"}}', encoding="utf-8")
    channels_path = tmp_path / "channels.json"
    channels_path.write_text(json.dumps({
        "upload_profiles": [
            {"profile_id": "main-upload", "label": "Main",
             "client_secret_file": "tokens/client_secret_main.json"},
            {"profile_id": "second-upload", "label": "Second",
             "client_secret_file": "tokens/client_secret_second.json"},
        ],
    }), encoding="utf-8")
    return {"channels_path": str(channels_path), "tokens_dir": str(tokens_dir)}


class FakeInstalledAppFlow:
    """Captures from_client_secrets_file/authorization_url kwargs."""

    instances = []

    def __init__(self):
        self.secret_args = None
        self.auth_kwargs = None
        FakeInstalledAppFlow.instances.append(self)

    @classmethod
    def from_client_secrets_file(cls, path, scopes, redirect_uri=None):
        instance = cls()
        instance.secret_args = (path, list(scopes))
        instance.redirect_uri_arg = redirect_uri
        return instance

    def authorization_url(self, **kwargs):
        self.auth_kwargs = kwargs
        auth_url = (
            "https://accounts.google.com/o/oauth2/auth"
            "?redirect_uri=http%3A%2F%2Flocalhost%3A1"
            "&access_type=offline&prompt=consent"
        )
        return auth_url, "state123"


class FakeCredentials:
    def to_json(self):
        return '{"x": 1}'


class FakeFlowFinished:
    """Post-authorization_url flow: fetch_token captures kwargs."""

    def __init__(self, credentials=None, fail=False):
        self.credentials = credentials or FakeCredentials()
        self.fail = fail
        self.fetch_kwargs = None

    def fetch_token(self, **kwargs):
        if self.fail:
            raise RuntimeError("invalid grant")
        self.fetch_kwargs = kwargs


class FakeUploader:
    def __init__(self, tokens_dir, root_dir):
        self.tokens_dir = tokens_dir
        self.root_dir = root_dir

    def get_authenticated_channel_info(self, upload_profile):
        assert upload_profile["profile_id"] == "main-upload"
        return {"channel_id": "UC123", "title": "Chan", "custom_url": "@chan"}


class FakeUploaderUnreachable(FakeUploader):
    """Verification backend that fails at call time (token already saved)."""

    def get_authenticated_channel_info(self, upload_profile):
        raise RuntimeError("youtube api down")


# ============================================================
# start_oauth
# ============================================================

def test_start_happy_path(agent_files, monkeypatch):
    monkeypatch.setattr(oauth_flow, "InstalledAppFlow", FakeInstalledAppFlow)
    FakeInstalledAppFlow.instances = []

    result = oauth_flow.start_oauth(
        "main-upload", channels_path=agent_files["channels_path"],
        tokens_dir=agent_files["tokens_dir"])

    assert result["ok"] is True
    assert result["redirect_uri"] == "http://localhost:1"
    assert result["auth_url"].startswith("https://accounts.google.com/")
    # auth_url carries the loopback redirect + offline + consent
    assert "redirect_uri=http%3A%2F%2Flocalhost%3A1" in result["auth_url"]
    assert "access_type=offline" in result["auth_url"]
    assert "prompt=consent" in result["auth_url"]

    flow = FakeInstalledAppFlow.instances[0]
    secret_path, scopes = flow.secret_args
    assert secret_path == os.path.join(agent_files["tokens_dir"], "client_secret_main.json")
    assert scopes == oauth_flow.SCOPES
    # loopback redirect rides ON the flow (set at from_client_secrets_file,
    # 067121f) — re-passing it to authorization_url makes oauthlib raise
    # duplicate-kwarg, so the auth call carries only these two
    assert flow.redirect_uri_arg == "http://localhost:1"
    assert flow.auth_kwargs == {"access_type": "offline", "prompt": "consent"}
    # one active flow stored for the profile
    assert oauth_flow._ACTIVE_FLOWS["main-upload"] is flow


def test_start_replaces_old_flow(agent_files, monkeypatch):
    """A new start for the same profile replaces the stored flow."""
    monkeypatch.setattr(oauth_flow, "InstalledAppFlow", FakeInstalledAppFlow)
    FakeInstalledAppFlow.instances = []

    oauth_flow.start_oauth("main-upload", channels_path=agent_files["channels_path"],
                           tokens_dir=agent_files["tokens_dir"])
    first = oauth_flow._ACTIVE_FLOWS["main-upload"]
    oauth_flow.start_oauth("main-upload", channels_path=agent_files["channels_path"],
                           tokens_dir=agent_files["tokens_dir"])
    second = oauth_flow._ACTIVE_FLOWS["main-upload"]
    assert first is not second


def test_start_unknown_profile(agent_files):
    result = oauth_flow.start_oauth(
        "nope", channels_path=agent_files["channels_path"],
        tokens_dir=agent_files["tokens_dir"])

    assert result["ok"] is False
    assert "unknown profile" in result["error"]


def test_start_missing_client_secret(agent_files):
    result = oauth_flow.start_oauth(
        "second-upload", channels_path=agent_files["channels_path"],
        tokens_dir=agent_files["tokens_dir"])

    assert result["ok"] is False
    assert result["error"] == "client_secret file missing for second-upload"


def test_start_missing_channels_json(tmp_path):
    result = oauth_flow.start_oauth(
        "main-upload", channels_path=str(tmp_path / "missing.json"),
        tokens_dir=str(tmp_path / "tokens"))

    assert result["ok"] is False
    assert result["error"].startswith("channels.json not found at")


# ============================================================
# finish_oauth
# ============================================================

def _pasted_url(code="4%2F0AZzbVa"):
    return f"http://localhost:1/?state=state123&code={code}"


def test_finish_no_active_flow(agent_files):
    result = oauth_flow.finish_oauth(
        "main-upload", _pasted_url(), channels_path=agent_files["channels_path"],
        tokens_dir=agent_files["tokens_dir"])

    assert result["ok"] is False
    assert "no active OAuth flow for main-upload" in result["error"]


def test_finish_url_without_code(agent_files):
    oauth_flow._ACTIVE_FLOWS["main-upload"] = FakeFlowFinished()

    result = oauth_flow.finish_oauth(
        "main-upload", "http://localhost:1/?state=state123",
        channels_path=agent_files["channels_path"],
        tokens_dir=agent_files["tokens_dir"])

    assert result["ok"] is False
    assert result["error"] == "no code found in the pasted URL"


def test_finish_happy_path(agent_files, monkeypatch):
    monkeypatch.setattr(
        oauth_flow, "_import_youtube_uploader", lambda agent_root: FakeUploader)
    flow = FakeFlowFinished()
    oauth_flow._ACTIVE_FLOWS["main-upload"] = flow

    result = oauth_flow.finish_oauth(
        "main-upload", _pasted_url(), channels_path=agent_files["channels_path"],
        tokens_dir=agent_files["tokens_dir"])

    assert result["ok"] is True
    assert result["verified"] is True
    assert result["channel"] == {"channel_id": "UC123", "title": "Chan",
                                 "custom_url": "@chan"}
    # fetch_token gets only the parsed code — redirect_uri comes from the
    # flow itself; passing it again makes oauthlib raise duplicate-kwarg
    assert flow.fetch_kwargs == {"code": "4/0AZzbVa"}
    # token written in the uploader's expected format at the expected name
    token_path = os.path.join(agent_files["tokens_dir"], "token_main-upload.json")
    with open(token_path, encoding="utf-8") as fh:
        assert fh.read() == '{"x": 1}'
    # one-shot: flow consumed
    assert "main-upload" not in oauth_flow._ACTIVE_FLOWS


def test_finish_fetch_token_raises(agent_files, monkeypatch):
    monkeypatch.setattr(
        oauth_flow, "_import_youtube_uploader", lambda agent_root: FakeUploader)
    flow = FakeFlowFinished(fail=True)
    oauth_flow._ACTIVE_FLOWS["main-upload"] = flow

    result = oauth_flow.finish_oauth(
        "main-upload", _pasted_url(), channels_path=agent_files["channels_path"],
        tokens_dir=agent_files["tokens_dir"])

    assert result["ok"] is False
    assert "invalid grant" in result["error"]
    assert not os.path.exists(
        os.path.join(agent_files["tokens_dir"], "token_main-upload.json"))


def test_finish_verification_raises(agent_files, monkeypatch):
    """Token is already saved when verification fails → still ok True."""
    monkeypatch.setattr(
        oauth_flow, "_import_youtube_uploader",
        lambda agent_root: FakeUploaderUnreachable)
    oauth_flow._ACTIVE_FLOWS["main-upload"] = FakeFlowFinished()

    result = oauth_flow.finish_oauth(
        "main-upload", _pasted_url(), channels_path=agent_files["channels_path"],
        tokens_dir=agent_files["tokens_dir"])

    assert result["ok"] is True
    assert result["verified"] is False
    assert "youtube api down" in result["error"]
    assert os.path.exists(
        os.path.join(agent_files["tokens_dir"], "token_main-upload.json"))


def test_finish_import_unavailable(agent_files, monkeypatch):
    """google libs unavailable → token still saved, verification skipped."""
    def _no_libs(agent_root):
        raise ImportError("No module named 'google_auth_oauthlib'")

    monkeypatch.setattr(oauth_flow, "_import_youtube_uploader", _no_libs)
    oauth_flow._ACTIVE_FLOWS["main-upload"] = FakeFlowFinished()

    result = oauth_flow.finish_oauth(
        "main-upload", _pasted_url(), channels_path=agent_files["channels_path"],
        tokens_dir=agent_files["tokens_dir"])

    assert result["ok"] is True
    assert result["verified"] is False
    assert result["note"] == "google libs unavailable"
    assert os.path.exists(
        os.path.join(agent_files["tokens_dir"], "token_main-upload.json"))


def test_scopes_match_agent_single_source():
    """SCOPES equals the vendored agent uploader's list (single source of truth;
    the fallback literal in oauth_flow must stay in sync)."""
    # bare dev machines without the google stack take the module-level fallback
    # literal — there is nothing to pin there, so skip instead of erroring
    pytest.importorskip("google_auth_oauthlib")
    from agent.src.youtube_uploader import SCOPES as AGENT_SCOPES
    assert oauth_flow.SCOPES == AGENT_SCOPES


def test_concurrent_starts_different_profiles(agent_files, monkeypatch):
    """Two threads starting flows for different profiles → both stored."""
    # the fixture only ships the FIRST profile's secret (missing-secret is a
    # separate test) — create the second one so both starts can succeed
    second_secret = os.path.join(
        agent_files["tokens_dir"], "client_secret_second.json")
    with open(second_secret, "w", encoding="utf-8") as fh:
        fh.write('{"installed": {}}')

    monkeypatch.setattr(oauth_flow, "InstalledAppFlow", FakeInstalledAppFlow)
    FakeInstalledAppFlow.instances = []

    def run(profile_id):
        oauth_flow.start_oauth(profile_id,
                               channels_path=agent_files["channels_path"],
                               tokens_dir=agent_files["tokens_dir"])

    threads = [threading.Thread(target=run, args=("main-upload",)),
               threading.Thread(target=run, args=("second-upload",))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert "main-upload" in oauth_flow._ACTIVE_FLOWS
    assert "second-upload" in oauth_flow._ACTIVE_FLOWS


# ============================================================
# Routes
# ============================================================

@pytest.fixture
def client():
    from main_pipeline import app
    app.config['TESTING'] = True
    return app.test_client()


def test_route_oauth_start_200(client, monkeypatch):
    monkeypatch.setattr(
        oauth_flow, "start_oauth",
        lambda profile_id, **kw: {"ok": True, "auth_url": "https://accounts.google.com/x",
                                  "redirect_uri": oauth_flow.REDIRECT_URI})
    resp = client.post("/api/dashboard/oauth/start",
                       json={"profile_id": "main-upload"},
                       environ_base={"REMOTE_ADDR": "127.0.0.1"})
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True


def test_route_oauth_start_missing_profile_400(client):
    resp = client.post("/api/dashboard/oauth/start", json={},
                       environ_base={"REMOTE_ADDR": "127.0.0.1"})
    assert resp.status_code == 400
    assert resp.get_json()["ok"] is False


def test_route_oauth_start_delegate_failure_400(client, monkeypatch):
    monkeypatch.setattr(
        oauth_flow, "start_oauth",
        lambda profile_id, **kw: {"ok": False, "error": "unknown profile: x"})
    resp = client.post("/api/dashboard/oauth/start",
                       json={"profile_id": "x"},
                       environ_base={"REMOTE_ADDR": "127.0.0.1"})
    assert resp.status_code == 400


def test_route_oauth_finish_200(client, monkeypatch):
    monkeypatch.setattr(
        oauth_flow, "finish_oauth",
        lambda profile_id, url, **kw: {
            "ok": True, "verified": True,
            "channel": {"channel_id": "UC1", "title": "T", "custom_url": "@t"}})
    resp = client.post("/api/dashboard/oauth/finish",
                       json={"profile_id": "main-upload",
                             "redirected_url": "http://localhost:1/?code=abc"},
                       environ_base={"REMOTE_ADDR": "127.0.0.1"})
    assert resp.status_code == 200
    assert resp.get_json()["verified"] is True


def test_route_oauth_finish_missing_fields_400(client):
    resp = client.post("/api/dashboard/oauth/finish",
                       json={"profile_id": "main-upload"},
                       environ_base={"REMOTE_ADDR": "127.0.0.1"})
    assert resp.status_code == 400


def test_route_oauth_guard_non_local_403(client, monkeypatch):
    """Same-origin guard active on both new POSTs; rejects before delegating."""
    def _fail(*a, **kw):
        raise AssertionError("must not be called when the guard rejects")

    monkeypatch.setattr(oauth_flow, "start_oauth", _fail)
    monkeypatch.setattr(oauth_flow, "finish_oauth", _fail)

    resp_start = client.post("/api/dashboard/oauth/start", json={"profile_id": "x"},
                             environ_base={"REMOTE_ADDR": "203.0.113.7"})
    resp_finish = client.post("/api/dashboard/oauth/finish", json={},
                              environ_base={"REMOTE_ADDR": "203.0.113.7"})
    assert resp_start.status_code == 403
    assert resp_finish.status_code == 403
    assert resp_start.get_json() == {"success": False, "error": "Forbidden origin"}
