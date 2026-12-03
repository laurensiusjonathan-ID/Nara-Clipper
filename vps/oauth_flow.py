"""OAuth loopback-paste flow (plan 2026-10-03-vps-dashboard, Task 3).

The VPS has no browser: the dashboard builds the Google auth URL with a
loopback redirect (http://localhost:1 — connection refused by design), the
user opens it on their PC, Google redirects there and FAILS to connect, and
the user pastes the full redirect URL back. The server exchanges the code and
writes the token file in the exact format/location the agent's uploader loads
(`tokens/token_<profile_id>.json`, `creds.to_json()` — see
agent/src/youtube_uploader.py), so the agent picks it up without a restart.

One active flow per profile, in memory (`_ACTIVE_FLOWS`, `_LOCK`). start
replaces any old flow; finish is one-shot (the flow is consumed). Verification
against the YouTube API is best-effort — the token is already saved when it
fails, so a network hiccup never loses the login.

No google imports at module scope beyond SCOPES (tolerated missing): the server
routes import this module unconditionally, and dev machines may lack the google
stack.
"""
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

from dashboard_service import DEFAULT_CHANNELS_PATH

try:
    # Single source of truth: the vendored agent's uploader scopes.
    from agent.src.youtube_uploader import SCOPES
except ImportError:
    # google libs absent on this machine — the import of the uploader module
    # itself failed. Fall back to the literal it defines (copy, keep in sync;
    # test_scopes_match_agent_single_source pins it wherever the agent package
    # IS importable).
    SCOPES = [
        "https://www.googleapis.com/auth/youtube.upload",
        "https://www.googleapis.com/auth/youtube.readonly",
    ]

try:
    from google_auth_oauthlib.flow import InstalledAppFlow
except ImportError:  # dev machine without google libs — start_oauth reports it
    InstalledAppFlow = None

# The agent root in-image (channels.json + tokens live under it). Derived from
# the channels path so the two container defaults cannot drift apart.
AGENT_ROOT = os.path.dirname(os.path.dirname(DEFAULT_CHANNELS_PATH))
DEFAULT_TOKENS_DIR = os.path.join(AGENT_ROOT, "tokens")

REDIRECT_URI = "http://localhost:1"

_LOCK = threading.Lock()
_ACTIVE_FLOWS: Dict[str, Any] = {}  # profile_id -> InstalledAppFlow (one per profile)


def _find_profile(channels_path: str, profile_id: str) -> Dict[str, Any]:
    """Load channels.json and return the matching upload_profiles entry.

    Raises ValueError with the caller-facing message (ok False payloads).
    """
    if not os.path.isfile(channels_path):
        raise ValueError(f"channels.json not found at {channels_path}")
    with open(channels_path, "r", encoding="utf-8") as fh:
        channels = json.load(fh)
    profiles = channels.get("upload_profiles") or []
    for profile in profiles:
        if isinstance(profile, dict) and profile.get("profile_id") == profile_id:
            return profile
    raise ValueError(f"unknown profile: {profile_id}")


def _import_youtube_uploader(agent_root: str = AGENT_ROOT):
    """Lazy import of the vendored uploader (pulls the google stack).

    Separate function so tests can stub verification without google libs.
    """
    if agent_root not in sys.path:
        sys.path.insert(0, agent_root)
    from src.youtube_uploader import YouTubeUploader
    return YouTubeUploader


def start_oauth(
    profile_id: str,
    channels_path: str = None,
    tokens_dir: str = None,
) -> Dict[str, Any]:
    """Build the paste-flow auth URL for a profile and store its flow.

    channels_path/tokens_dir resolve the container defaults at call time (a
    def-time default would freeze the path — same pattern as
    dashboard_service.save_cookies).
    """
    if channels_path is None:
        channels_path = DEFAULT_CHANNELS_PATH
    if tokens_dir is None:
        tokens_dir = DEFAULT_TOKENS_DIR
    try:
        profile = _find_profile(channels_path, profile_id)

        # Same resolution as YouTubeUploader._load_credentials: the profile's
        # client_secret_file is relative to the agent root and its basename
        # lives in the tokens dir.
        declared = profile.get("client_secret_file")
        secret_path = (
            os.path.join(tokens_dir, os.path.basename(str(declared)))
            if declared else None)
        if not secret_path or not os.path.isfile(secret_path):
            return {"ok": False, "error": f"client_secret file missing for {profile_id}"}
        if InstalledAppFlow is None:
            return {"ok": False, "error": "google oauth libraries unavailable"}

        with _LOCK:
            flow = InstalledAppFlow.from_client_secrets_file(
                secret_path, SCOPES, redirect_uri=REDIRECT_URI)
            auth_url, _state = flow.authorization_url(
                access_type="offline",
                prompt="consent",
            )
            # start baru membuang yang lama — one active flow per profile
            _ACTIVE_FLOWS[profile_id] = flow

        return {"ok": True, "auth_url": auth_url, "redirect_uri": REDIRECT_URI}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def finish_oauth(
    profile_id: str,
    redirected_url: str,
    channels_path: str = None,
    tokens_dir: str = None,
) -> Dict[str, Any]:
    """Exchange the pasted redirect URL's code, save the token, verify.

    The flow is consumed (popped) before the exchange — a failed paste means
    the user clicks Login again. Token is written BEFORE verification, so a
    verification failure still returns ok True with verified False.
    """
    if channels_path is None:
        channels_path = DEFAULT_CHANNELS_PATH
    if tokens_dir is None:
        tokens_dir = DEFAULT_TOKENS_DIR
    try:
        code = _extract_code(redirected_url)
        if not code:
            return {"ok": False, "error": "no code found in the pasted URL"}

        with _LOCK:
            # pop under the lock — past this point the flow is exclusively
            # owned, so the network call below needs no lock
            flow = _ACTIVE_FLOWS.pop(profile_id, None)
        if flow is None:
            return {
                "ok": False,
                "error": f"no active OAuth flow for {profile_id} — click Login first",
            }

        # fetch_token is a network call (potentially seconds) — deliberately
        # OUTSIDE _LOCK so a slow exchange cannot block other profiles' flows.
        # redirect_uri comes from the flow itself (set at from_client_secrets_file);
        # passing it again makes oauthlib raise duplicate-kwarg.
        flow.fetch_token(code=code)
        token_json = flow.credentials.to_json()
        token_path = os.path.join(tokens_dir, f"token_{profile_id}.json")
        # atomic write (save_cookies pattern): the agent never sees a partial
        # token file if the write is interrupted.
        tmp_path = token_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            fh.write(token_json)
        os.replace(tmp_path, token_path)

        # Best-effort verification (real Google call) — never loses the token.
        result: Dict[str, Any] = {"ok": True, "verified": False}
        try:
            YouTubeUploader = _import_youtube_uploader(AGENT_ROOT)
            profile = _find_profile(channels_path, profile_id)
            uploader = YouTubeUploader(
                tokens_dir=Path(tokens_dir), root_dir=Path(AGENT_ROOT))
            info = uploader.get_authenticated_channel_info(profile)
            result["verified"] = True
            result["channel"] = info
        except ImportError:
            result["note"] = "google libs unavailable"
        except Exception as exc:
            result["error"] = str(exc)
        return result
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _extract_code(redirected_url: str) -> Optional[str]:
    """`code` query parameter of the pasted loopback URL (None if absent)."""
    try:
        values = parse_qs(urlparse(redirected_url).query).get("code", [])
        return values[0] if values else None
    except (ValueError, AttributeError):
        return None
