# vps/tests/test_downloader.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from core.downloader import VideoDownloader

def test_default_is_no_player_client_override(monkeypatch):
    # Empty YTDLP_PLAYER_CLIENT -> yt-dlp default client set. The old hardcoded
    # android_vr override collapsed to format 18 (360p) + HTTP 403 once yt-dlp
    # began requiring GVS PO Tokens for that client.
    monkeypatch.setattr(config, "YTDLP_PLAYER_CLIENT", "")
    dl = VideoDownloader()
    assert dl._get_youtube_opts() == {}

def test_configured_player_clients_are_parsed(monkeypatch):
    monkeypatch.setattr(config, "YTDLP_PLAYER_CLIENT", " tv, web ")
    dl = VideoDownloader()
    assert dl._get_youtube_opts() == {
        "extractor_args": {"youtube": {"player_client": ["tv", "web"]}},
    }

def test_default_config_value_is_empty():
    # Shipped default must not override clients (env unset in test runs)
    assert config.YTDLP_PLAYER_CLIENT == ""
