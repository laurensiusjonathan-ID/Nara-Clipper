from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

import config
from core.history_scanner import get_job_details
from core.utils import logger


@dataclass
class HistoryClipCandidate:
    job_id: str
    clip_id: int
    clip_file: Path
    score: int
    source_url: str
    source_channel_label: str
    source_video_id: str
    title: str
    description: str
    hashtags: List[str]
    upload_profile_id: str
    profile_timezone: str
    privacy_status: str


def _automation_root() -> Path:
    return Path(__file__).resolve().parents[1] / "automation" / "nara-youtube-agent"


def _load_automation_modules():
    root = _automation_root()
    root_str = str(root)
    if root_str not in sys.path:
        sys.path.append(root_str)

    from src.settings import build_paths, load_channels_config, get_timezone_name, get_max_daily_uploads  # type: ignore
    from src.state_store import StateStore  # type: ignore
    from src.youtube_uploader import YouTubeUploader  # type: ignore

    return build_paths, load_channels_config, get_timezone_name, get_max_daily_uploads, StateStore, YouTubeUploader


def _extract_source_video_id(source_url: str) -> str:
    if not source_url:
        return "unknown"
    parsed = urlparse(source_url)
    if parsed.netloc.endswith("youtu.be"):
        return parsed.path.strip("/") or "unknown"
    query = parse_qs(parsed.query)
    return (query.get("v") or ["unknown"])[0]


def _parse_youtube_sections(captions_md_path: Path) -> Dict[int, Dict[str, Any]]:
    if not captions_md_path.exists():
        return {}

    text = captions_md_path.read_text(encoding="utf-8")
    sections: Dict[int, Dict[str, Any]] = {}

    clip_blocks = re.finditer(r"## Clip\s+(\d+).*?(?=\n## Clip\s+\d+|\Z)", text, re.DOTALL)
    for block in clip_blocks:
        clip_num = int(block.group(1))
        content = block.group(0)

        yt_match = re.search(r"### YouTube Shorts\n(.*?)(?:\n### |\n## |\Z)", content, re.DOTALL)
        if not yt_match:
            continue
        yt = yt_match.group(1)

        title_match = re.search(r"\*\*Title:\*\*\s*(.+)", yt)
        title = title_match.group(1).strip() if title_match else f"Clip {clip_num:02d}"

        caption_match = re.search(r"\*\*Caption:\*\*\n(.*?)(?:\n\n\*\*Hashtags:\*\*|\n\n---|\Z)", yt, re.DOTALL)
        caption = caption_match.group(1).strip() if caption_match else ""

        tags_match = re.search(r"\*\*Hashtags:\*\*\s*(.+)", yt)
        tags_raw = tags_match.group(1) if tags_match else ""
        tags = re.findall(r"`([^`]+)`", tags_raw)
        tags = [t if t.startswith("#") else f"#{t}" for t in tags]

        description = caption
        if tags:
            description = f"{caption}\n\n{' '.join(tags)}" if caption else " ".join(tags)

        sections[clip_num] = {
            "title": title,
            "description": description,
            "hashtags": tags,
        }

    return sections


def _load_channels_config() -> Dict[str, Any]:
    _, load_channels_config, _, _, _, _ = _load_automation_modules()
    root = _automation_root()
    return load_channels_config(root / "config")


def _resolve_upload_profile(channels_config: Dict[str, Any], source_channel_label: str) -> Dict[str, Any]:
    routes = channels_config.get("routes", [])
    sources = channels_config.get("sources", [])
    profiles = {p.get("profile_id"): p for p in channels_config.get("upload_profiles", [])}

    label_to_source_id = {
        str(s.get("label", "")).strip().lower(): str(s.get("source_channel_id", ""))
        for s in sources
        if s.get("label") and s.get("source_channel_id")
    }
    source_channel_id = label_to_source_id.get(source_channel_label.strip().lower())

    profile_id = None
    if source_channel_id:
        for route in routes:
            if route.get("source_channel_id") == source_channel_id:
                profile_id = route.get("upload_profile_id")
                if profile_id:
                    break

    if not profile_id:
        profile_id = channels_config.get("default_upload_profile_id")

    if not profile_id or profile_id not in profiles:
        raise KeyError(f"No upload profile configured for source channel '{source_channel_label}'")

    return profiles[profile_id]


def _get_job_candidates(job_id: str) -> List[HistoryClipCandidate]:
    details = get_job_details(job_id)
    if not details:
        return []
    if (details.get("state") or "").upper() != "COMPLETED":
        return []

    output_folder = details.get("output_folder")
    if not output_folder:
        return []

    job_dir = Path(output_folder)
    summary_path = job_dir / "summary.json"
    metadata_path = job_dir / "metadata.json"
    captions_path = job_dir / "captions.md"
    if not summary_path.exists() or not metadata_path.exists():
        return []

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    yt_meta = _parse_youtube_sections(captions_path)

    channels_config = _load_channels_config()
    timezone_name = channels_config.get("policy", {}).get("timezone") or "Asia/Jakarta"
    privacy_status = channels_config.get("policy", {}).get("privacy_status", "private")
    profile = _resolve_upload_profile(channels_config, str(metadata.get("source_channel", "Unknown")))

    source_url = str(metadata.get("source") or metadata.get("source_url") or "")
    source_video_id = _extract_source_video_id(source_url)
    source_channel_label = str(metadata.get("source_channel", "Unknown"))

    candidates: List[HistoryClipCandidate] = []
    for row in summary.get("clips", []):
        file_name = str(row.get("file", ""))
        clip_match = re.search(r"clip_(\d+)_", file_name)
        if not clip_match:
            continue
        clip_id = int(clip_match.group(1))
        clip_file = job_dir / file_name
        if not clip_file.exists():
            continue

        yt_row = yt_meta.get(clip_id, {})
        title = str(yt_row.get("title") or f"Clip {clip_id:02d}")[:100]
        description = str(yt_row.get("description") or "")[:5000]
        hashtags = list(yt_row.get("hashtags") or [])
        score = int(row.get("score") or 0)

        candidates.append(
            HistoryClipCandidate(
                job_id=job_id,
                clip_id=clip_id,
                clip_file=clip_file,
                score=score,
                source_url=source_url,
                source_channel_label=source_channel_label,
                source_video_id=source_video_id,
                title=title,
                description=description,
                hashtags=hashtags,
                upload_profile_id=str(profile.get("profile_id")),
                profile_timezone=timezone_name,
                privacy_status=str(privacy_status),
            )
        )

    candidates.sort(key=lambda c: c.score, reverse=True)
    return candidates


def prepare_history_upload_items(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    prepared: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []

    for item in items:
        job_id = str(item.get("job_id", "")).strip()
        requested_clip_id = item.get("clip_id")
        if not job_id:
            errors.append({"job_id": "", "error": "job_id is required"})
            continue

        candidates = _get_job_candidates(job_id)
        if not candidates:
            errors.append({"job_id": job_id, "error": "No completed clips available"})
            continue

        selected = candidates
        if requested_clip_id is not None:
            try:
                clip_id_int = int(requested_clip_id)
            except (TypeError, ValueError):
                errors.append({"job_id": job_id, "error": "clip_id must be an integer"})
                continue
            selected = [c for c in candidates if c.clip_id == clip_id_int]
            if not selected:
                errors.append({"job_id": job_id, "clip_id": requested_clip_id, "error": "Clip not found"})
                continue

        for candidate in selected:
            prepared.append(
                {
                    "job_id": candidate.job_id,
                    "clip_id": candidate.clip_id,
                    "clip_file": str(candidate.clip_file),
                    "score": candidate.score,
                    "source_channel": candidate.source_channel_label,
                    "source_video_id": candidate.source_video_id,
                    "title": candidate.title,
                    "description": candidate.description,
                    "hashtags": candidate.hashtags,
                    "upload_profile_id": candidate.upload_profile_id,
                    "profile_timezone": candidate.profile_timezone,
                    "privacy_status": candidate.privacy_status,
                    "eligible": True,
                }
            )

    deduped = {(it["job_id"], it["clip_id"]): it for it in prepared}
    return {"items": list(deduped.values()), "errors": errors}


def _parse_publish_at_to_utc(publish_at_raw: str, timezone_name: str) -> datetime:
    if not publish_at_raw:
        raise ValueError("publish_at is required")
    try:
        local_dt = datetime.strptime(publish_at_raw, "%Y-%m-%dT%H:%M")
    except ValueError as exc:
        raise ValueError("publish_at must be in YYYY-MM-DDTHH:MM format") from exc

    from zoneinfo import ZoneInfo

    tz = ZoneInfo(timezone_name)
    localized = local_dt.replace(tzinfo=tz)
    utc_dt = localized.astimezone(timezone.utc)
    if utc_dt <= datetime.now(timezone.utc):
        raise ValueError("publish_at must be in the future")
    return utc_dt


def _rfc3339_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def submit_history_upload_items(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    build_paths, load_channels_config, get_timezone_name, get_max_daily_uploads, StateStore, YouTubeUploader = _load_automation_modules()

    paths = build_paths()
    channels_config = load_channels_config(paths.config_dir)
    timezone_name = get_timezone_name(channels_config.get("policy", {}).get("timezone"))
    state_store = StateStore(
        state_file=paths.state_file,
        upload_state_file=paths.upload_state_file,
        upload_log_file=paths.upload_log_file,
        daily_uploads_file=paths.daily_uploads_file,
        lock_file=paths.data_dir / "upload_only.lock",
        timezone_name=timezone_name,
    )
    uploader = YouTubeUploader(tokens_dir=paths.tokens_dir, root_dir=paths.root)

    policy = channels_config.get("policy", {})
    max_daily = get_max_daily_uploads(policy.get("max_daily_uploads", 3))
    default_privacy_status = policy.get("privacy_status", "private")

    profiles = {p.get("profile_id"): p for p in channels_config.get("upload_profiles", [])}

    results: List[Dict[str, Any]] = []

    with state_store.acquire_run_lock():
        for item in items:
            job_id = str(item.get("job_id", "")).strip()
            clip_id = item.get("clip_id")
            try:
                clip_id = int(clip_id)
            except (TypeError, ValueError):
                results.append({"job_id": job_id, "clip_id": clip_id, "status": "failed", "message": "Invalid clip_id"})
                continue

            try:
                prepared = prepare_history_upload_items([{"job_id": job_id, "clip_id": clip_id}])
                if not prepared["items"]:
                    error_msg = prepared["errors"][0]["error"] if prepared["errors"] else "Clip not eligible"
                    results.append({"job_id": job_id, "clip_id": clip_id, "status": "failed", "message": error_msg})
                    continue
                base_item = prepared["items"][0]

                upload_profile_id = str(base_item.get("upload_profile_id", ""))
                upload_profile = profiles.get(upload_profile_id)
                if not upload_profile:
                    results.append({"job_id": job_id, "clip_id": clip_id, "status": "failed", "message": "Upload profile not found"})
                    continue

                dedupe_key = f"output:{base_item.get('source_video_id', 'unknown')}:{job_id}:{clip_id}"
                if state_store.has_upload_dedupe_key(dedupe_key, upload_profile_id=upload_profile_id):
                    results.append({"job_id": job_id, "clip_id": clip_id, "status": "skipped", "message": "Already uploaded (dedupe)"})
                    continue

                today_key = f"{upload_profile_id}:{state_store.get_today_key()}"
                if state_store.get_daily_uploaded_count(today_key) >= max_daily:
                    results.append({"job_id": job_id, "clip_id": clip_id, "status": "failed", "message": "Daily upload quota reached"})
                    continue

                title = str(item.get("title") or base_item.get("title") or "")[:100]
                description = str(item.get("description") or base_item.get("description") or "")[:5000]
                hashtags_raw = item.get("hashtags")
                if isinstance(hashtags_raw, list):
                    hashtags = [str(tag).strip() for tag in hashtags_raw if str(tag).strip()]
                elif isinstance(hashtags_raw, str):
                    hashtags = [part for part in re.split(r"[\s,]+", hashtags_raw) if part]
                else:
                    hashtags = list(base_item.get("hashtags") or [])
                hashtags = [h if h.startswith("#") else f"#{h}" for h in hashtags]

                if hashtags:
                    hash_blob = " ".join(hashtags)
                    if hash_blob not in description:
                        description = f"{description}\n\n{hash_blob}".strip()

                publish_at_raw = str(item.get("publish_at") or "")
                profile_timezone = str(base_item.get("profile_timezone") or timezone_name)
                publish_at_utc = _parse_publish_at_to_utc(publish_at_raw, profile_timezone)

                clip_path = Path(str(base_item.get("clip_file")))
                if not clip_path.exists():
                    results.append({"job_id": job_id, "clip_id": clip_id, "status": "failed", "message": "Clip file not found"})
                    continue

                privacy_status = str(base_item.get("privacy_status") or default_privacy_status)
                youtube_video_id = uploader.upload_video(
                    upload_profile=upload_profile,
                    file_path=clip_path,
                    title=title,
                    description=description,
                    privacy_status=privacy_status,
                    publish_at=_rfc3339_z(publish_at_utc),
                )

                uploaded_at = datetime.utcnow().isoformat() + "Z"
                state_store.append_upload_log(
                    {
                        "dedupe_key": dedupe_key,
                        "source_video_id": base_item.get("source_video_id"),
                        "source_channel_label": base_item.get("source_channel"),
                        "job_id": job_id,
                        "final_clip_id": clip_id,
                        "quality_score": int(base_item.get("score") or 0),
                        "uploaded_youtube_video_id": youtube_video_id,
                        "upload_profile_id": upload_profile_id,
                        "privacy_status": privacy_status,
                        "publish_at": _rfc3339_z(publish_at_utc),
                        "uploaded_at": uploaded_at,
                        "clip_path": str(clip_path),
                        "title": title,
                        "source": "history_manual",
                    }
                )
                state_store.increment_daily_uploaded_count(today_key, 1)

                results.append(
                    {
                        "job_id": job_id,
                        "clip_id": clip_id,
                        "status": "scheduled",
                        "message": "Upload scheduled",
                        "upload_profile_id": upload_profile_id,
                        "youtube_video_id": youtube_video_id,
                    }
                )
            except Exception as exc:
                logger.exception("History upload failed for %s/%s: %s", job_id, clip_id, exc)
                results.append({"job_id": job_id, "clip_id": clip_id, "status": "failed", "message": str(exc)})

    success = sum(1 for r in results if r.get("status") == "scheduled")
    failed = sum(1 for r in results if r.get("status") == "failed")
    skipped = sum(1 for r in results if r.get("status") == "skipped")

    return {
        "results": results,
        "summary": {
            "total": len(results),
            "scheduled": success,
            "failed": failed,
            "skipped": skipped,
        },
    }
