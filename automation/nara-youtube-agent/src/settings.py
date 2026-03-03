from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv


ROOT_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT_DIR.parents[1]


@dataclass(frozen=True)
class AppPaths:
    root: Path
    data_dir: Path
    config_dir: Path
    tokens_dir: Path
    spool_pending: Path
    spool_uploaded: Path
    logs_dir: Path
    lock_file: Path
    state_file: Path
    upload_state_file: Path
    upload_log_file: Path
    daily_uploads_file: Path


def build_paths() -> AppPaths:
    data_dir = ROOT_DIR / "data"
    config_dir = ROOT_DIR / "config"
    tokens_dir = ROOT_DIR / "tokens"
    spool_pending = ROOT_DIR / "spool" / "pending"
    spool_uploaded = ROOT_DIR / "spool" / "uploaded"
    logs_dir = ROOT_DIR / "logs"

    for p in [data_dir, config_dir, tokens_dir, spool_pending, spool_uploaded, logs_dir]:
        p.mkdir(parents=True, exist_ok=True)

    return AppPaths(
        root=ROOT_DIR,
        data_dir=data_dir,
        config_dir=config_dir,
        tokens_dir=tokens_dir,
        spool_pending=spool_pending,
        spool_uploaded=spool_uploaded,
        logs_dir=logs_dir,
        lock_file=data_dir / "agent.lock",
        state_file=data_dir / "state.json",
        upload_state_file=data_dir / "upload_state.json",
        upload_log_file=data_dir / "upload_log.json",
        daily_uploads_file=data_dir / "daily_uploads.json",
    )


def load_channels_config(config_dir: Path) -> Dict[str, Any]:
    candidates = [
        config_dir / "channels.local.json",
        config_dir / "channels.json",
        config_dir / "channels.example.json",
    ]

    for cfg_path in candidates:
        if cfg_path.exists():
            with cfg_path.open("r", encoding="utf-8") as f:
                return json.load(f)

    raise FileNotFoundError(
        "Missing channel config. Expected one of: "
        f"{config_dir / 'channels.local.json'}, "
        f"{config_dir / 'channels.json'}, "
        f"{config_dir / 'channels.example.json'}"
    )


def load_env(root_dir: Path) -> None:
    load_dotenv(dotenv_path=root_dir / ".env", override=False)


def get_nara_base_url() -> str:
    return os.getenv("NARA_BASE_URL", "http://127.0.0.1:5000").rstrip("/")


def get_timezone_name(default_from_config: str | None = None) -> str:
    return os.getenv("AGENT_TIMEZONE", default_from_config or "Asia/Jakarta")


def get_max_daily_uploads(default_from_config: int = 3) -> int:
    raw = os.getenv("MAX_DAILY_UPLOADS")
    if not raw:
        return default_from_config
    try:
        value = int(raw)
    except ValueError:
        return default_from_config
    return max(0, value)


def get_enabled_sources(channels_config: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [s for s in channels_config.get("sources", []) if s.get("enabled", True)]
