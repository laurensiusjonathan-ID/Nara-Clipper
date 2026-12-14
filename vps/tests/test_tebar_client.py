"""TebarSchedulerClient: the scheduler's calls on top of the QC uploader's
transport, against a scripted requests session (no network).

The transport itself (auth, the single 429 retry, media upload) is
TebarUploader's and is covered by tests/test_tebar_uploader.py; these tests
cover what the scheduler adds and how the uploader's two error classes map
onto the one the scheduler's state machine reasons about.
"""
import json
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))

import src.tebar_uploader as tebar_uploader  # noqa: E402
from src.tebar_client import TebarError, TebarSchedulerClient  # noqa: E402

BASE = "https://api.tebar.app/v1"


class FakeSession:
    """Stands in for requests.Session: answers from a scripted list, records every call."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, params=None, json=None, data=None, headers=None, timeout=None):
        self.calls.append(
            {"method": method, "url": url, "params": params, "json": json, "data": data, "headers": dict(headers or {})}
        )
        if not self.responses:
            raise AssertionError(f"unexpected request {method} {url}")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def response(status, payload=None, headers=None):
    resp = requests.Response()
    resp.status_code = status
    resp.reason = "fake"
    resp._content = b"" if payload is None else json.dumps(payload).encode("utf-8")
    resp.headers.update(headers or {})
    return resp


_SLEEPS: list = []


def make_client(*responses):
    session = FakeSession(*responses)
    client = TebarSchedulerClient(api_key="tb_live_test", base_url=BASE)
    client._session.request = session.request
    return client, session, _SLEEPS


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    """Never actually sleep (the uploader's 429 backoff); record the waits instead."""
    _SLEEPS.clear()
    monkeypatch.setattr(tebar_uploader.time, "sleep", _SLEEPS.append)


BODY = {
    "content": "caption",
    "media_ids": ["m1"],
    "scheduled_at": "2026-12-15T20:00:00+07:00",
    "targets": [
        {"account_id": "yt-1", "content": "caption", "options": {"title": "T", "made_for_kids": False, "privacy": "public"}},
        {"account_id": "tt-1", "content": "caption", "options": {"post_mode": "direct"}},
    ],
}


# ============================================================
# error mapping (the uploader's classes -> the scheduler's one)
# ============================================================

def test_rejected_request_is_definitive_with_status_and_code():
    client, session, _ = make_client(response(400, {"error": {"code": "validation_failed", "message": "bad"}}))

    with pytest.raises(TebarError) as excinfo:
        client.create_scheduled_post(BODY, "k")

    error = excinfo.value
    assert (error.status_code, error.code) == (400, "validation_failed")
    assert error.definitive is True and error.ambiguous is False and error.fatal is False
    assert len(session.calls) == 1


def test_5xx_is_ambiguous_and_not_retried():
    client, session, _ = make_client(response(502, None))

    with pytest.raises(TebarError) as excinfo:
        client.create_scheduled_post(BODY, "k")

    assert excinfo.value.ambiguous is True and excinfo.value.definitive is False
    assert len(session.calls) == 1  # the scheduler replays with the same key instead


def test_network_error_is_ambiguous():
    client, _, _ = make_client(requests.ConnectionError("reset"))

    with pytest.raises(TebarError) as excinfo:
        client.get_post("p1")

    error = excinfo.value
    assert (error.ambiguous, error.status_code, error.fatal) == (True, None, False)


def test_rate_limit_is_retried_once_honouring_retry_after_then_rejected():
    client, session, sleeps = make_client(
        response(429, {"error": {"code": "rate_limited", "message": "slow down"}}, {"Retry-After": "7"}),
        response(200, {"id": "p1", "status": "scheduled"}),
    )

    post = client.create_scheduled_post(BODY, "k")

    assert post["id"] == "p1"
    assert sleeps == [7.0]
    assert len(session.calls) == 2

    client2, _, _ = make_client(response(429, None), response(429, None))
    with pytest.raises(TebarError) as excinfo:
        client2.get_post("p1")
    # a second 429 is a rejection (never processed), not an unknown outcome
    assert (excinfo.value.status_code, excinfo.value.ambiguous) == (429, False)


@pytest.mark.parametrize("status, code", [(401, "invalid_api_key"), (403, "plan_required"), (403, "insufficient_scope")])
def test_auth_and_plan_errors_are_fatal(status, code):
    client, _, _ = make_client(response(status, {"error": {"code": code, "message": "no"}}))

    with pytest.raises(TebarError) as excinfo:
        client.list_posts()

    error = excinfo.value
    assert error.fatal is True
    assert (error.status_code, error.code) == (status, code)


# ============================================================
# the calls the scheduler adds
# ============================================================

def test_create_scheduled_post_sends_bearer_key_and_body():
    client, session, _ = make_client(response(201, {"id": "p1", "status": "scheduled"}))

    post = client.create_scheduled_post(BODY, "nara-main-20261215T2000-abc-1")

    assert post == {"id": "p1", "status": "scheduled"}
    call = session.calls[0]
    assert (call["method"], call["url"]) == ("POST", f"{BASE}/posts")
    assert call["headers"]["Authorization"] == "Bearer tb_live_test"
    assert call["headers"]["Idempotency-Key"] == "nara-main-20261215T2000-abc-1"
    assert call["json"] == BODY


def test_create_scheduled_post_answer_without_id_is_ambiguous():
    client, _, _ = make_client(response(201, {"status": "scheduled"}))

    with pytest.raises(TebarError) as excinfo:
        client.create_scheduled_post(BODY, "k")

    assert excinfo.value.ambiguous is True  # never a fake success: the post id is the only handle


def test_key_comes_from_settings(monkeypatch):
    monkeypatch.setenv("TEBAR_API_KEY", "  tb_live_from_env  ")
    monkeypatch.delenv("TEBAR_API_BASE_URL", raising=False)
    session = FakeSession(response(201, {"id": "p1"}))
    client = TebarSchedulerClient()
    client._session.request = session.request

    client.cancel_post("p1")

    assert session.calls[0]["headers"]["Authorization"] == "Bearer tb_live_from_env"


def test_get_post():
    client, session, _ = make_client(response(200, {"id": "p1", "status": "scheduled", "targets": []}))

    assert client.get_post("p1")["status"] == "scheduled"
    assert (session.calls[0]["method"], session.calls[0]["url"]) == ("GET", f"{BASE}/posts/p1")

    client2, _, _ = make_client(response(200, {}))
    with pytest.raises(TebarError) as excinfo:
        client2.get_post("p1")
    assert excinfo.value.ambiguous is True


def test_not_found_keeps_its_status():
    client, _, _ = make_client(response(404, {"error": {"code": "not_found", "message": "gone"}}))

    with pytest.raises(TebarError) as excinfo:
        client.get_post("p1")

    assert (excinfo.value.status_code, excinfo.value.definitive) == (404, True)


def test_cancel_post_uses_delete():
    client, session, _ = make_client(response(200, {"id": "p1", "status": "canceled"}))

    assert client.cancel_post("p1")["status"] == "canceled"
    assert (session.calls[0]["method"], session.calls[0]["url"]) == ("DELETE", f"{BASE}/posts/p1")


def test_list_posts_follows_next_cursor():
    client, session, _ = make_client(
        response(200, {"data": [{"id": "p1"}, {"id": "p2"}], "next_cursor": "c1"}),
        response(200, {"data": [{"id": "p3"}], "next_cursor": None}),
    )

    posts = client.list_posts()

    assert [post["id"] for post in posts] == ["p1", "p2", "p3"]
    assert session.calls[0]["params"] == {"limit": 100}
    assert session.calls[1]["params"] == {"limit": 100, "cursor": "c1"}


def test_list_posts_with_an_unexpected_shape_is_ambiguous():
    client, _, _ = make_client(response(200, {"posts": []}))

    with pytest.raises(TebarError) as excinfo:
        client.list_posts()

    assert excinfo.value.ambiguous is True


def test_list_scheduled_posts_filters_by_account_and_time():
    client, session, _ = make_client(response(200, {"data": [{"id": "p1"}], "next_cursor": None}), response(200, {"data": []}))

    posts = client.list_scheduled_posts("2026-12-14T06:30:00+07:00", "2026-12-15T13:01:00+07:00", ["yt-1", "tt-1"])

    assert posts == [{"id": "p1"}]
    assert session.calls[0]["params"] == {
        "status": "scheduled",
        "account_id": "yt-1",
        "from": "2026-12-14T06:30:00+07:00",
        "to": "2026-12-15T13:01:00+07:00",
        "limit": 100,
    }
    assert session.calls[1]["params"]["account_id"] == "tt-1"


def test_list_scheduled_posts_falls_back_to_the_plain_list_on_a_rejected_filter():
    client, session, _ = make_client(
        response(400, {"error": {"code": "validation_failed", "message": "unknown query parameter"}}),
        response(200, {"data": [{"id": "p1"}], "next_cursor": None}),
    )

    assert client.list_scheduled_posts("2026-12-14T06:30:00+07:00", "2026-12-15T13:01:00+07:00", ["yt-1"]) == [{"id": "p1"}]
    assert session.calls[1]["params"] == {"limit": 100}  # the documented bare form


@pytest.mark.parametrize("first", [response(403, {"error": {"code": "plan_required", "message": "x"}}), response(429, None), response(503, None)])
def test_list_scheduled_posts_does_not_fall_back_on_fatal_rate_limited_or_unclear_answers(first):
    client, session, _ = make_client(first, response(429, None))

    with pytest.raises(TebarError):
        client.list_scheduled_posts("2026-12-14T06:30:00+07:00", "2026-12-15T13:01:00+07:00", ["yt-1"])

    assert all(call["params"].get("status") == "scheduled" for call in session.calls)  # never the bare list


# ============================================================
# inherited calls keep the mapping
# ============================================================

def test_media_upload_is_the_qc_uploaders_raw_upload(tmp_path):
    video = tmp_path / "clip_01_score95_60s.mp4"
    video.write_bytes(b"0123456789")
    client, session, _ = make_client(response(201, {"id": "m1", "status": "ready"}))

    assert client.upload_media(video) == "m1"
    call = session.calls[0]
    assert (call["method"], call["url"], call["params"]) == ("POST", f"{BASE}/media/upload", {"name": video.name})
    assert call["data"] == b"0123456789"


def test_media_upload_errors_keep_the_mapping(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    client, _, _ = make_client(response(500, None))

    with pytest.raises(TebarError) as excinfo:
        client.upload_media(video)

    assert excinfo.value.ambiguous is True


def test_account_and_quota_errors_keep_the_mapping():
    client, _, _ = make_client(response(403, {"error": {"code": "plan_required", "message": "x"}}))

    with pytest.raises(TebarError) as excinfo:
        client.youtube_upload_quota()

    assert excinfo.value.fatal is True
