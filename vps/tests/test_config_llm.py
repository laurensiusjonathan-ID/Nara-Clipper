# vps/tests/test_config_llm.py
"""LLM provider/key resolution (config.get_llm_api_* — call-time reads)."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config


def test_default_provider_is_zai():
    # vibede's codex.zumy.dev stopped resolving; zai is the shipped default
    assert config.LLM_API_PROVIDER == "zai"
    assert config.get_llm_api_url() == "https://api.z.ai/api/anthropic/v1/messages"
    assert config.get_llm_model() == "glm-4.7"


def test_key_falls_back_to_provider_specific_var(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("ZAI_API_KEY", raising=False)
    monkeypatch.setattr(config, "LLM_API_PROVIDER", "zai")
    assert config.get_llm_api_key() == ""
    # ZAI_API_KEY alone (the full pipeline's .env var name) is enough
    monkeypatch.setenv("ZAI_API_KEY", "zai-key")
    assert config.get_llm_api_key() == "zai-key"
    # provider-specific var WINS when both are set: a stale generic key
    # (e.g. an old vibede-era LLM_API_KEY) must not shadow the real one
    monkeypatch.setenv("LLM_API_KEY", "stale-generic-key")
    assert config.get_llm_api_key() == "zai-key"


def test_keyless_provider_uses_default_key(monkeypatch):
    monkeypatch.setattr(config, "LLM_API_PROVIDER", "clipoxy")
    assert config.get_llm_api_key() == config.LLM_API_PROVIDERS["clipoxy"]["default_key"]
