"""Dashboard aggregation service (plan 2026-10-03-vps-dashboard, Task 1).

Read-only aggregation behind GET /api/dashboard/summary and
/api/dashboard/system — the thin Flask routes live in main_pipeline.py, this
module holds the logic so it stays testable without an app context.

Data sources, all read-only:
- the in-memory job tracker (job_flow.jobs — passed in by the route)
- the output folder (core.history_scanner.scan_output_folder)
- the agent's data dir: upload_log.json / daily_uploads.json / spool manifests
  / OAuth token files — read as PLAIN FILES. No agent-code imports, no network.

Every path is an injectable parameter whose default is the path the container
WILL have (BASE_DIR-derived agent-data + /app automation dir). The compose
mount ../agent-data:/app/agent-data lands in Task 5, and dev machines have no
/app at all — so a missing or corrupt anything degrades to zeros/nulls/empty
lists and never raises.
"""
import glob
import json
import os
import shutil
import subprocess
import time
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import requests

import config
from core import history_scanner
from core.utils import logger

# Container layout defaults (plan D3): ../agent-data mounted at /app/agent-data
# in the server container. Injectable so tests use tmp_path.
DEFAULT_AGENT_DATA_DIR = os.path.join(config.BASE_DIR, "agent-data")

# The cookies file the dashboard uploads to / the agent reads (plan Task 2
# writes here; footgun detection exists because a Docker mount can materialize
# a DIRECTORY at this path). Injectable via module attr for tests.
CONTAINER_COOKIES_PATH = "/app/cookies/cookies.txt"

# channels.json is COPIED into the server image at the agent's path (plan
# Endpoint Spec); read-only, missing outside the container.
DEFAULT_CHANNELS_PATH = "/app/automation/nara-youtube-agent/config/channels.json"

SUMMARY_CACHE_TTL = 60  # seconds
SYSTEM_CACHE_TTL = 60   # seconds

# History list is capped client-facing; `count` stays the full total.
HISTORY_JOBS_LIMIT = 100

# Module-level timestamp caches for the expensive parts (folder walk / du
# subprocess / Tebar API reads). Shape: {"at": epoch_seconds, "data": ...}.
_history_cache: Dict[str, Any] = {"at": 0.0, "data": []}
_folder_sizes_cache: Dict[str, Any] = {"at": 0.0, "data": None}
_tebar_cache: Dict[str, Any] = {"at": 0.0, "data": None}

# The daily upload cap is read per-request via _daily_cap(): the agent
# enforces its own MAX_DAILY_UPLOADS env / channels.json policy per upload
# profile (agent process reads them — NOT this one, do not import agent
# settings); the dashboard mirrors the number aggregated over ALL upload
# profiles (× profile count) so the "today" badge is honest. Fallback when
# neither is set: 3/day per profile (the channels.json policy default).
DAILY_UPLOAD_CAP_FALLBACK = 3

# Persistent dashboard-managed runtime settings inside agent-data (mounted RW
# in docker-compose so selections survive container rebuilds/restarts).
SETTINGS_FILENAME = "dashboard_settings.json"

_RECENT_UPLOADS_LIMIT = 5


# ============================================================
# helpers
# ============================================================

def _read_json_file(path: str) -> Dict[str, Any]:
    """Read a JSON object file; missing/corrupt → {} (the normal dev case)."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError) as exc:
        logger.debug(f"dashboard: unreadable/missing JSON {path}: {exc}")
        return {}


def _today_key() -> str:
    """Match the agent's daily-cap date key (policy tz, default Asia/Jakarta).

    The agent counts daily uploads by policy tz (state_store uses
    datetime.now(tz); AGENT_TIMEZONE, documented in vps/.env.example:19 and
    resolved by agent settings.get_timezone_name). The server container runs
    UTC — a naive time.strftime() reads the wrong daily_uploads.json row for
    17:00-24:00 UTC.
    """
    tz_name = os.getenv("AGENT_TIMEZONE", "Asia/Jakarta")
    try:
        return datetime.now(ZoneInfo(tz_name)).strftime("%Y-%m-%d")
    except Exception:  # ZoneInfoNotFoundError on Windows dev without tzdata
        return time.strftime("%Y-%m-%d")


def _history(output_dir: str, force_refresh: bool = False) -> List[Dict]:
    """scan_output_folder with a 60s module-level cache; error → [].

    Cache is not keyed by path: first caller wins for 60s.
    """
    now = time.time()
    if not force_refresh and now - _history_cache["at"] < SUMMARY_CACHE_TTL:
        return _history_cache["data"]
    try:
        data = history_scanner.scan_output_folder(output_dir)
        # Defensive re-sort (scanner already sorts processing_date desc) so the
        # payload contract holds regardless of scanner changes; newest first.
        data.sort(key=lambda job: job.get("processing_date") or "", reverse=True)
        _history_cache["at"] = now
        _history_cache["data"] = data
    except Exception as exc:  # never raise from a dashboard GET
        logger.warning(f"dashboard: history scan failed: {exc}")
        data = []
    return data


def _du_size_mb(path: str) -> Optional[int]:
    """`du -sk <dir>` → kilobytes, floored to MB; du unavailable → None.

    -k (not GNU-only -sm) keeps this portable across GNU/BSD/BusyBox du.
    """
    try:
        result = subprocess.run(
            ["du", "-sk", path], capture_output=True, text=True, timeout=30)
    except (FileNotFoundError, OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    try:
        return int(result.stdout.split()[0]) // 1024
    except (IndexError, ValueError):
        return None


def _folder_sizes(force_refresh: bool = False) -> Dict[str, Optional[int]]:
    """Per-folder sizes for downloads/temp/output, cached SYSTEM_CACHE_TTL."""
    now = time.time()
    if (not force_refresh and _folder_sizes_cache["data"] is not None
            and now - _folder_sizes_cache["at"] < SYSTEM_CACHE_TTL):
        return _folder_sizes_cache["data"]
    data = {
        "downloads": _du_size_mb(config.DOWNLOAD_DIR),
        "temp": _du_size_mb(config.TEMP_DIR),
        "output": _du_size_mb(config.OUTPUT_DIR),
    }
    _folder_sizes_cache["at"] = now
    _folder_sizes_cache["data"] = data
    return data


def _cookie_entry(path: str) -> Dict[str, Any]:
    """Status of one cookies path. is_dir=True is THE footgun: a Docker mount
    can create a directory where the agent expects the cookies FILE."""
    entry: Dict[str, Any] = {
        "path": path,
        "exists": False,
        "is_dir": False,
        "size_bytes": None,
        "age_days": None,
    }
    try:
        if os.path.isdir(path):
            # Footgun: directory at the file path — upload/validation must 409.
            entry["exists"] = True
            entry["is_dir"] = True
        elif os.path.isfile(path):
            stat = os.stat(path)
            entry["exists"] = True
            entry["size_bytes"] = stat.st_size
            # clamp: future mtimes (clock skew / freshly copied files) → 0.0
            entry["age_days"] = round(
                max(0.0, (time.time() - stat.st_mtime) / 86400.0), 1)
    except OSError as exc:
        logger.warning(f"dashboard: cookies stat failed for {path}: {exc}")
    return entry


def _oauth_profiles(channels_path: str, tokens_dir: str) -> List[Dict[str, Any]]:
    """Per-upload-profile token status, file-level only (no Google calls).

    Mirrors YouTubeUploader._resolve_token_file naming: tokens/token_<profile_id>.json
    (creds.to_json() format, whose "expiry" is an ISO string). The client
    secret is the profile's client_secret_file basename inside tokens_dir; any
    client_secret_*.json counts too (agent resolves the field relative to its
    root, which shares the tokens dir).
    """
    channels = _read_json_file(channels_path)
    profiles = channels.get("upload_profiles")
    if not isinstance(profiles, list):
        return []

    out: List[Dict[str, Any]] = []
    for profile in profiles:
        if not isinstance(profile, dict):
            continue
        profile_id = profile.get("profile_id")
        token_path = os.path.join(tokens_dir, f"token_{profile_id}.json")
        token_exists = os.path.isfile(token_path)
        expiry = None
        if token_exists:
            expiry = _read_json_file(token_path).get("expiry")

        client_secret_exists = False
        declared = profile.get("client_secret_file")
        if declared:
            client_secret_exists = os.path.isfile(
                os.path.join(tokens_dir, os.path.basename(str(declared))))
        if not client_secret_exists:
            try:
                client_secret_exists = bool(
                    glob.glob(os.path.join(tokens_dir, "client_secret_*.json")))
            except OSError:
                client_secret_exists = False

        out.append({
            "profile_id": profile_id,
            "token_file_exists": token_exists,
            "expiry": expiry,
            "client_secret_exists": client_secret_exists,
        })
    return out


# ============================================================
# upload backend (Tebar) read-only status (spec-vps-tebar-uploader)
# ============================================================

TEBAR_CACHE_TTL = 60  # seconds
TEBAR_PUBLISH_URL = "https://publish.tebar.app"
TEBAR_API_TIMEOUT_S = 10


def _daily_cap(channels_path: str) -> int:
    """Mirror the agent's daily-cap resolution, aggregated over all upload
    profiles: MAX_DAILY_UPLOADS env wins, else channels.json
    policy.max_daily_uploads, else 3 — then multiplied by the number of
    upload_profiles (min 1) because the agent enforces the cap PER PROFILE
    while the dashboard badge sums today's uploads across profiles. Display
    only — the agent enforces its own value.
    """
    channels = _read_json_file(channels_path)
    policy = channels.get("policy")
    policy_cap = policy.get("max_daily_uploads") if isinstance(policy, dict) else None
    try:
        cap = int(policy_cap)
    except (TypeError, ValueError):
        cap = DAILY_UPLOAD_CAP_FALLBACK

    raw = os.getenv("MAX_DAILY_UPLOADS")
    if raw:
        try:
            cap = int(raw)
        except ValueError:
            pass  # keep the policy/config value (agent does the same)

    profiles = channels.get("upload_profiles")
    profile_count = len(profiles) if isinstance(profiles, list) else 0
    return max(0, cap) * max(1, profile_count)


def _tebar_env_snapshot() -> Dict[str, Any]:
    """Resolve the upload backend from env WITHOUT importing agent code (the
    dashboard is a separate server process; see the module docstring).
    Mirrors agent settings.resolve_upload_backend: UPLOAD_BACKEND tebar/youtube
    overrides; otherwise TEBAR_API_KEY non-empty -> tebar. The key VALUE is
    never returned — only whether it is set. The base URL is stripped BEFORE
    the fallback so a whitespace-only override cannot yield an empty host
    (review pass 2; mirrors settings.get_tebar_api_base_url)."""
    override = (os.getenv("UPLOAD_BACKEND") or "").strip().lower() or "auto"
    has_key = bool((os.getenv("TEBAR_API_KEY") or "").strip())
    if override in ("", "auto"):
        backend = "tebar" if has_key else "youtube"
    elif override == "tebar":
        backend = "tebar"
    elif override == "youtube":
        backend = "youtube"
    else:
        backend = None  # invalid override — surface as an error, degrade
    raw_base = (os.getenv("TEBAR_API_BASE_URL") or "").strip()
    base_url = (raw_base or "https://api.tebar.app/v1").rstrip("/")
    return {"override": override, "has_key": has_key, "backend": backend,
            "base_url": base_url}


def _tebar_fetch_json(base_url: str, path: str, api_key: str) -> Any:
    """One GET against the Tebar API; raises on any failure (callers wrap)."""
    resp = requests.get(
        f"{base_url}{path}",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=TEBAR_API_TIMEOUT_S,
    )
    resp.raise_for_status()
    return resp.json()


def _tebar_account_list(payload: Any) -> List[Dict[str, Any]]:
    """Accept a bare list or {"accounts": [...]} / {"data": [...]} envelopes."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("accounts", "data"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    return []


def _tebar_bindings(
    channels_path: str, youtube_accounts: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Per-upload-profile Tebar binding read from channels.json (read-only).

    binding_source: "profile" (tebar_account_id field), "env"
    (TEBAR_YOUTUBE_ACCOUNT_ID fallback) or "none" — the latter gets a
    copy-paste JSON snippet suggesting the first active YouTube account id.

    binding_valid: True/False when the accounts list is known (was the bound
    id fetched from Tebar as an ACTIVE youtube account?) — a False means the
    agent will fail fast on its next run and must surface as a warning chip;
    None when the validity is unknown (backend not tebar / accounts not
    fetched / no binding). Only public account UUIDs are rendered, never the
    API key.
    """
    channels = _read_json_file(channels_path)
    profiles = channels.get("upload_profiles")
    if not isinstance(profiles, list):
        return []

    active_ids = {
        str(account.get("id") or "")
        for account in youtube_accounts
        if account.get("platform") == "youtube" and account.get("status") == "active"
    }
    env_fallback = (os.getenv("TEBAR_YOUTUBE_ACCOUNT_ID") or "").strip()
    suggested_id = sorted(active_ids)[0] if active_ids else ""

    out: List[Dict[str, Any]] = []
    for profile in profiles:
        if not isinstance(profile, dict):
            continue
        profile_id = profile.get("profile_id")
        explicit = str(profile.get("tebar_account_id") or "").strip()
        if explicit:
            source, value = "profile", explicit
        elif env_fallback:
            source, value = "env", env_fallback
        else:
            source, value = "none", ""

        if not value or not active_ids:
            binding_valid: Optional[bool] = None
        else:
            binding_valid = value in active_ids

        entry: Dict[str, Any] = {
            "profile_id": profile_id,
            "label": profile.get("label"),
            "tebar_account_id": value,
            "binding_source": source,
            "binding_valid": binding_valid,
            "snippet": None,
        }
        if source == "none":
            entry["snippet"] = json.dumps(
                {
                    "profile_id": profile_id,
                    "tebar_account_id": suggested_id or "<id-akun-youtube-di-tebar>",
                },
                ensure_ascii=False,
            )
            # review pass 2: the suggested UUID is arbitrary (sorted first of
            # the active list) — label it so operators match it against the
            # account list instead of pasting blindly.
            entry["snippet_note"] = (
                "saran: terurut UUID — cocokkan dengan daftar akun di atas")
        out.append(entry)
    return out


def _tebar_status(channels_path: str, force_refresh: bool = False) -> Dict[str, Any]:
    """Read-only snapshot of the Tebar upload backend for the dashboard.

    Cached TEBAR_CACHE_TTL; every fetch is wrapped — degrades to error text /
    empty lists, never raises. TEBAR_API_KEY is NEVER included (only
    has_api_key). When the backend is not tebar the API is not queried at all.
    """
    now = time.time()
    if (not force_refresh and _tebar_cache["data"] is not None
            and now - _tebar_cache["at"] < TEBAR_CACHE_TTL):
        return _tebar_cache["data"]

    snapshot = _tebar_env_snapshot()
    payload: Dict[str, Any] = {
        "backend": snapshot["backend"],
        "upload_backend_env": snapshot["override"],
        "has_api_key": snapshot["has_key"],
        "publish_url": TEBAR_PUBLISH_URL,
        "accounts": [],
        "quota": None,
        "bindings": [],
        "error": None,
    }
    errors: List[str] = []

    try:
        payload["bindings"] = _tebar_bindings(channels_path, payload["accounts"])
    except Exception as exc:  # never raise from a dashboard GET
        logger.warning(f"dashboard: tebar bindings read failed: {exc}")
        errors.append(f"bindings read failed: {exc}")

    if snapshot["backend"] is None:
        errors.append(
            f"UPLOAD_BACKEND={snapshot['override']!r} is not valid "
            "(expected auto | tebar | youtube)"
        )
    elif snapshot["backend"] == "tebar":
        if not snapshot["has_key"]:
            errors.append(
                "UPLOAD_BACKEND=tebar but TEBAR_API_KEY is empty — the agent "
                "will fail fast on its next run"
            )
        else:
            base_url = snapshot["base_url"]
            api_key = (os.getenv("TEBAR_API_KEY") or "").strip()
            try:
                payload["accounts"] = _tebar_account_list(
                    _tebar_fetch_json(base_url, "/accounts", api_key))
                # recompute with real accounts: binding validity needs the
                # active-youtube ids from the live list
                payload["bindings"] = _tebar_bindings(channels_path, payload["accounts"])
            except Exception as exc:
                logger.warning(f"dashboard: tebar accounts fetch failed: {exc}")
                errors.append(f"accounts fetch failed: {exc}")
            try:
                quota = _tebar_fetch_json(
                    base_url, "/accounts/youtube/upload-quota", api_key)
                payload["quota"] = quota if isinstance(quota, dict) else None
            except Exception as exc:
                logger.warning(f"dashboard: tebar quota fetch failed: {exc}")
                errors.append(f"quota fetch failed: {exc}")

    payload["error"] = "; ".join(errors) if errors else None
    _tebar_cache["at"] = now
    _tebar_cache["data"] = payload
    return payload


# ============================================================
# cookies upload (plan Task 2)
# ============================================================

COOKIES_MAX_BYTES = 1_000_000  # 1MB hard cap on the uploaded export
NETSCAPE_HEADER = "# Netscape HTTP Cookie File"


def _is_netscape_content(content: str) -> bool:
    """Netscape cookies.txt shape: the curl-style header line, or at least one
    non-comment line with 7 tab-separated fields."""
    if content.startswith(NETSCAPE_HEADER):
        return True
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if len(line.split("\t")) >= 7:
            return True
    return False


def save_cookies(file_storage, container_path: str = None) -> Dict[str, Any]:
    """Validate + atomically store an uploaded cookies.txt export.

    Writes to <container_path>.tmp then os.replace() so the agent never sees a
    partial file. Returns {ok: bool, ...} — never raises. container_path
    resolves CONTAINER_COOKIES_PATH at call time (a def-time default would
    freeze the module attr and break test redirection; same None-default
    pattern as history_scanner).
    """
    if container_path is None:
        container_path = CONTAINER_COOKIES_PATH
    try:
        if file_storage is None:
            return {"ok": False, "error": "no file provided"}

        # Hard-capped stream read: a >1MB upload is rejected without buffering.
        chunks = []
        total = 0
        stream = file_storage.stream
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > COOKIES_MAX_BYTES:
                return {"ok": False, "error": "cookies file too large (max 1MB)"}
            chunks.append(chunk)
        raw = b"".join(chunks)

        content = raw.decode("utf-8", errors="replace")
        if not _is_netscape_content(content):
            return {
                "ok": False,
                "error": "file does not look like a Netscape cookies.txt export",
            }

        # THE FOOTGUN: a Docker mount materializes a DIRECTORY at this path
        # when the host file does not exist yet — os.replace would fail (or
        # write inside the dir), so surface the host-side fix instead.
        if os.path.isdir(container_path):
            return {
                "ok": False,
                "error": "target path is a directory (Docker created it because "
                         "the host file was missing). Fix on the VPS host: "
                         "rm -rf cookies/cookies.txt && touch cookies/cookies.txt, "
                         "then restart the container",
                "footgun": True,
            }

        data = content.encode("utf-8")
        parent = os.path.dirname(container_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp_path = container_path + ".tmp"
        with open(tmp_path, "wb") as fh:
            fh.write(data)
        os.replace(tmp_path, container_path)
        return {
            "ok": True,
            "size_bytes": len(data),
            # transcript leg (YTDLP_COOKIEFILE) reads this dir directly; the
            # download leg pins the single-file bind's inode until restart
            "note": "berlaku untuk download dan transcript leg (host file yang "
                    "sama). Setelah upload, jalankan `docker compose restart` "
                    "agar leg download memakai cookies baru (transcript leg otomatis).",
        }
    except OSError as exc:
        logger.warning(f"dashboard: cookies write failed for {container_path}: {exc}")
        # best-effort cleanup so no stray .tmp lingers
        try:
            tmp_path = container_path + ".tmp"
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        return {"ok": False, "error": f"failed to write cookies file: {exc}"}
    except Exception as exc:  # never raise from a dashboard POST
        logger.warning(f"dashboard: cookies upload failed: {exc}")
        return {"ok": False, "error": f"failed to store cookies file: {exc}"}


# ============================================================
# hook text style settings (persistent via agent-data)
# ============================================================

def _settings_path(agent_data_dir: Optional[str] = None) -> str:
    base = DEFAULT_AGENT_DATA_DIR if agent_data_dir is None else agent_data_dir
    return os.path.join(base, SETTINGS_FILENAME)


def load_persisted_settings(agent_data_dir: Optional[str] = None) -> Dict[str, Any]:
    """Load persisted dashboard settings (if present) and apply to config."""
    data = _read_json_file(_settings_path(agent_data_dir))
    saved_style = data.get("hook_text_style")
    if isinstance(saved_style, str) and saved_style in config.HOOK_TEXT_STYLE_PRESETS:
        config.HOOK_TEXT_STYLE = saved_style
        logger.info(f"dashboard: restored persisted HOOK_TEXT_STYLE={saved_style}")
    return data


def list_hook_styles() -> Dict[str, Any]:
    """Return active hook text style and all available presets with font status."""
    from core.hook_cover_generator import HookCoverGenerator

    gen = HookCoverGenerator()
    presets_cfg = getattr(config, "HOOK_TEXT_STYLE_PRESETS", {})
    active = getattr(config, "HOOK_TEXT_STYLE", "viral_pop")
    if active not in presets_cfg and presets_cfg:
        active = "viral_pop" if "viral_pop" in presets_cfg else next(iter(presets_cfg))

    presets = []
    for key, preset in presets_cfg.items():
        font_info = gen.resolve_font_info(key)
        presets.append({
            "key": key,
            "name": preset.get("name", key),
            "description": preset.get("description", ""),
            "font_family": preset.get("font_family", ""),
            "font_size": preset.get("font_size", config.HOOK_COVER_CONFIG.get("font_size", 90)),
            "effect": preset.get("effect", "pop_shadow"),
            "font_found": font_info["font_found"],
            "font_file": font_info["font_file"],
            "preview_url": f"/api/dashboard/hook-style/preview/{key}",
        })

    return {
        "active_style": active,
        "presets": presets,
    }


def save_hook_style(style_key: str, agent_data_dir: Optional[str] = None) -> Dict[str, Any]:
    """Validate, apply in memory, and atomically persist the active hook text style."""
    presets_cfg = getattr(config, "HOOK_TEXT_STYLE_PRESETS", {})
    if not isinstance(style_key, str) or style_key not in presets_cfg:
        return {
            "ok": False,
            "error": f"Unknown hook text style: {style_key!r}",
            "allowed": list(presets_cfg.keys()),
        }

    path = _settings_path(agent_data_dir)
    tmp_path = path + ".tmp"
    try:
        data = _read_json_file(path)
        data["hook_text_style"] = style_key
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
        os.replace(tmp_path, path)

        config.HOOK_TEXT_STYLE = style_key
        preset = presets_cfg[style_key]
        logger.info(f"dashboard: updated HOOK_TEXT_STYLE={style_key}")
        return {
            "ok": True,
            "active_style": style_key,
            "name": preset.get("name", style_key),
            "font_family": preset.get("font_family", ""),
            "note": "Tersimpan — berlaku untuk clip dan job berikutnya.",
        }
    except OSError as exc:
        logger.warning(f"dashboard: failed to persist hook style to {path}: {exc}")
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        return {"ok": False, "error": f"failed to write settings file: {exc}"}
    except Exception as exc:
        logger.warning(f"dashboard: hook style update failed: {exc}")
        return {"ok": False, "error": f"failed to update hook style: {exc}"}


# ============================================================
# public builders
# ============================================================

def build_summary(
    jobs: Dict[str, Dict],
    agent_data_dir: str = DEFAULT_AGENT_DATA_DIR,
    output_dir: str = config.OUTPUT_DIR,
    spool_dir: str = os.path.join(DEFAULT_AGENT_DATA_DIR, "spool", "pending"),
    channels_path: str = DEFAULT_CHANNELS_PATH,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Summary payload: active jobs (memory) + job history (disk) + agent
    upload state + pending spool count. Missing everything → empty/zero."""
    # Active jobs: entries are created by main_pipeline routes with the legacy
    # 'status' key and upgraded by job_flow.update_progress to 'state' — accept
    # both, prefer 'state'. list() snapshot: the shared dict is mutated by
    # threaded POST handlers (RuntimeError on iterate-while-inserting).
    active_jobs = []
    for job_id, entry in list(jobs.items()):
        if not isinstance(entry, dict):
            continue
        active_jobs.append({
            "job_id": job_id,
            "state": entry.get("state") or entry.get("status"),
            "progress": entry.get("progress"),
            "message": entry.get("message"),
        })

    history_all = _history(output_dir, force_refresh=force_refresh)

    # Agent upload log/state — plain file reads, graceful when the compose
    # mount (Task 5) is absent.
    log_data = _read_json_file(
        os.path.join(agent_data_dir, "data", "upload_log.json"))
    uploads = log_data.get("uploads")
    if not isinstance(uploads, list):
        uploads = []
    # Agent appends (newest last) → last N reversed = newest first.
    recent = list(reversed(uploads[-_RECENT_UPLOADS_LIMIT:]))

    daily_data = _read_json_file(
        os.path.join(agent_data_dir, "data", "daily_uploads.json"))
    counts = daily_data.get("counts")
    if not isinstance(counts, dict):
        counts = {}
    today_key = _today_key()
    # The agent writes profile-scoped keys ("<profile_id>:<YYYY-MM-DD>"); the
    # legacy format was a bare "<YYYY-MM-DD>" key. Count both so the badge
    # matches what the agent actually enforced today.
    today = 0
    for key, value in counts.items():
        if key == today_key or (
            isinstance(key, str) and key.endswith(":" + today_key)
        ):
            try:
                today += int(value)
            except (TypeError, ValueError):
                continue

    # Pending spool manifests (agent picks these up for upload-only runs).
    pending_spool = 0
    try:
        if os.path.isdir(spool_dir):
            pending_spool = sum(
                1 for name in os.listdir(spool_dir)
                if name.endswith("_upload_manifest.json"))
    except OSError as exc:
        logger.warning(f"dashboard: spool scan failed for {spool_dir}: {exc}")
        pending_spool = 0

    return {
        "active_jobs": active_jobs,
        "history": {
            "count": len(history_all),
            "jobs": history_all[:HISTORY_JOBS_LIMIT],
        },
        "uploads": {
            "recent": recent,
            "total": len(uploads),
            "today": today,
            "daily_cap": _daily_cap(channels_path),
        },
        "pending_spool": pending_spool,
    }


def build_system(
    agent_data_dir: str = DEFAULT_AGENT_DATA_DIR,
    tokens_dir: str = os.path.join(DEFAULT_AGENT_DATA_DIR, "tokens"),
    channels_path: str = DEFAULT_CHANNELS_PATH,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """System health payload: disk, folder sizes, cookies + OAuth access state,
    config sanity. Every read is wrapped — degrades, never raises."""
    disk: Optional[Dict[str, Any]] = None
    try:
        usage = shutil.disk_usage(config.BASE_DIR)
        disk = {
            "total_gb": round(usage.total / (1024 ** 3), 1),
            "free_gb": round(usage.free / (1024 ** 3), 1),
            "used_pct": round((usage.used / usage.total) * 100, 1)
            if usage.total else None,
        }
    except OSError as exc:
        logger.warning(f"dashboard: disk_usage failed: {exc}")

    return {
        "disk": disk,
        "folder_sizes": _folder_sizes(force_refresh=force_refresh),
        "cookies": [
            _cookie_entry(config.COOKIES_FILE),
            _cookie_entry(CONTAINER_COOKIES_PATH),
        ],
        "oauth": _oauth_profiles(channels_path, tokens_dir),
        "tebar": _tebar_status(channels_path, force_refresh=force_refresh),
        "hook_styles": list_hook_styles(),
        "config": {
            "llm_api_key_set": bool(config.get_llm_api_key()),
            "transcript_mode": config.VPS_TRANSCRIPT_MODE,
            "ai_clip_detection_enabled": config.AI_CLIP_DETECTION_ENABLED,
            "clip_scoring_enabled": config.CLIP_SCORING_ENABLED,
            "hook_text_style": getattr(config, "HOOK_TEXT_STYLE", "viral_pop"),
        },
    }
