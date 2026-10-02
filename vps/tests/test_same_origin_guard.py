# vps/tests/test_same_origin_guard.py
"""Task 11: same-origin guard ported verbatim from root main.py (0aaf4e3).

Root main.py protects every browser-facing POST route with _require_same_origin;
vps/main_pipeline.py now ports the same functions and applies them to its six
POST routes. Contract under test:

- request from a non-local remote_addr without Origin/Referer  -> 403 Forbidden origin
- request from 127.0.0.1 without Origin/Referer                -> allowed (this is the
  vendored agent's shape: `requests` sends no Origin header and, via
  docker-compose network_mode: service:nara-vps, it originates from 127.0.0.1)
- local remote_addr with a mismatched Origin header            -> 403 (Origin
  comparison branch)
- local remote_addr with the exact same-origin Origin header   -> allowed

Flask's test_client sets environ REMOTE_ADDR per call via environ_base, so no
socket binding is needed.
"""
import pytest

from main_pipeline import app


@pytest.fixture
def client():
    app.config['TESTING'] = True
    return app.test_client()


# /api/batch/clear is a POST route inside root's guard scope with no side
# effects beyond clearing the batch queue; the guard must reject before any
# route logic runs. /api/download-video additionally proves the agent-facing
# route is guarded before the pre-gate/network legs.
GUARDED_POST_ROUTES = ['/api/batch/clear', '/api/download-video']


def test_non_local_without_origin_is_403(client):
    for route in GUARDED_POST_ROUTES:
        resp = client.post(route, json={}, environ_base={'REMOTE_ADDR': '203.0.113.7'})
        assert resp.status_code == 403, route
        assert resp.get_json() == {'success': False, 'error': 'Forbidden origin'}


def test_local_no_origin_allowed(client):
    # The agent's exact shape: no Origin/Referer, remote_addr 127.0.0.1.
    resp = client.post('/api/batch/clear', environ_base={'REMOTE_ADDR': '127.0.0.1'})
    assert resp.status_code == 200
    assert resp.get_json()['success'] is True


def test_local_mismatched_origin_is_403(client):
    # Hostname is an allowed local host, but the origin differs from
    # request.host_url (test client base_url = http://localhost) -> reject.
    resp = client.post(
        '/api/batch/clear',
        headers={'Origin': 'http://127.0.0.1:8000'},
        environ_base={'REMOTE_ADDR': '127.0.0.1'},
    )
    assert resp.status_code == 403


def test_local_same_origin_allowed(client):
    resp = client.post(
        '/api/batch/clear',
        headers={'Origin': 'http://localhost'},
        environ_base={'REMOTE_ADDR': '127.0.0.1'},
    )
    assert resp.status_code == 200


def test_local_referer_same_origin_allowed(client):
    # Referer branch: no Origin header, but a Referer that parses back to the
    # server's own origin (test client base_url = http://localhost) is allowed.
    resp = client.post(
        '/api/batch/clear',
        headers={'Referer': 'http://localhost/page'},
        environ_base={'REMOTE_ADDR': '127.0.0.1'},
    )
    assert resp.status_code == 200


def test_non_local_with_local_origin_still_403(client):
    # Precedence: the local-source check runs first — a non-local remote_addr
    # is rejected even when it presents a well-formed local Origin header.
    resp = client.post(
        '/api/batch/clear',
        headers={'Origin': 'http://localhost'},
        environ_base={'REMOTE_ADDR': '203.0.113.7'},
    )
    assert resp.status_code == 403
    assert resp.get_json() == {'success': False, 'error': 'Forbidden origin'}
