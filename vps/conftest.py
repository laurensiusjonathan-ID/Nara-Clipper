"""Ensure vps/ modules resolve to the vps/ copies even when pytest is invoked
from the repo root (root tests/ import root config/core into sys.modules)."""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for _name in ("config", "core", "main_pipeline", "job_flow", "metadata_gen",
              "dashboard_service", "oauth_flow"):
    sys.modules.pop(_name, None)

import socket

import pytest


@pytest.fixture(autouse=True)
def _offline_tebar_env(monkeypatch):
    """spec-vps-tebar-uploader hygiene — SINGLE place for the whole vps suite
    (per-file duplicates removed per review pass 1):

    1. Pin the upload-backend env vars empty for every test so neither the
       dashboard nor the agent code activates the Tebar backend / reads
       machine-specific caps. Individual tests opt back in via
       monkeypatch.setenv (which layers cleanly on top of this deletion).
    2. Structural offline guarantee: socket.create_connection rejects
       api.tebar.app, so any accidental real HTTP attempt to the Tebar API
       fails loudly instead of silently hitting the network.
    """
    for _name in ("TEBAR_API_KEY", "UPLOAD_BACKEND", "TEBAR_YOUTUBE_ACCOUNT_ID",
                  "TEBAR_API_BASE_URL", "MAX_DAILY_UPLOADS"):
        monkeypatch.delenv(_name, raising=False)

    real_create_connection = socket.create_connection

    def _guarded_create_connection(address, *args, **kwargs):
        raw_host = address[0] if isinstance(address, tuple) else address
        if isinstance(raw_host, (bytes, bytearray)):
            # hostname can arrive as bytes (IDNA/low-level callers)
            raw_host = raw_host.decode("utf-8", errors="replace")
        if isinstance(raw_host, str) and "api.tebar.app" in raw_host.lower():
            raise AssertionError(
                f"offline test guard: connection to {raw_host!r} is forbidden "
                "(mock the Tebar API instead of hitting the network)")
        return real_create_connection(address, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", _guarded_create_connection)
