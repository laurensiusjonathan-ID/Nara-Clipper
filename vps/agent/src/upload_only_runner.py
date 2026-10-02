from __future__ import annotations

import shutil
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List
from zoneinfo import ZoneInfo

from .logger import setup_logger
from .settings import (
    build_paths,
    get_max_daily_uploads,
    get_timezone_name,
    load_channels_config,
    load_env,
)
from .state_store import StateStore
from .upload_output_scanner import OutputClipCandidate, scan_output_candidates
from .youtube_uploader import YouTubeUploader


@dataclass
class UploadOnlySummary:
    scanned_candidates: int
    uploaded_clips: int
    skipped_existing: int
    skipped_quota: int
    bootstrap_initialized: bool


def _resolve_upload_profile(channels_config: Dict, upload_profile_id: str | None = None) -> Dict:
    profile_id = upload_profile_id or channels_config.get("default_upload_profile_id")
    profiles = {p.get("profile_id"): p for p in channels_config.get("upload_profiles", [])}
    if not profile_id or profile_id not in profiles:
        raise KeyError(f"upload profile invalid: {profile_id}")
    return profiles[profile_id]


def _archive_uploaded(paths, clip: OutputClipCandidate) -> Path:
    date_folder = datetime.now().strftime("%Y-%m-%d")
    archive_dir = paths.spool_uploaded / date_folder / clip.job_id
    archive_dir.mkdir(parents=True, exist_ok=True)
    dst = archive_dir / clip.clip_path.name
    shutil.copy2(clip.clip_path, dst)
    return dst


def run_upload_only(
    dry_run: bool = False,
    backfill_on_first_run: bool = False,
    max_candidates_per_run: int = 20,
    filter_source_labels: List[str] | None = None,
    today_only_on_first_backfill: bool = False,
    since_hours: int | None = None,
    upload_profile_id: str | None = None,
) -> UploadOnlySummary:
    paths = build_paths()
    load_env(paths.root)
    logger = setup_logger(paths.logs_dir)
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
    privacy_status = policy.get("privacy_status", "private")
    upload_profile = _resolve_upload_profile(channels_config, upload_profile_id=upload_profile_id)

    scanned_candidates = 0
    uploaded_clips = 0
    skipped_existing = 0
    skipped_quota = 0
    bootstrap_initialized = False

    with state_store.acquire_run_lock():
        scan_started_at = datetime.now(ZoneInfo(timezone_name))
        last_upload_scan = state_store.get_last_upload_scan_completed_at()
        logger.info("Upload-only run started; dry_run=%s, last_upload_scan=%s", dry_run, last_upload_scan)

        if last_upload_scan is None and since_hours is None and not backfill_on_first_run:
            if not dry_run:
                state_store.set_last_upload_scan_completed_at(scan_started_at)
            bootstrap_initialized = True
            logger.info("Upload-only bootstrap initialized (no backfill)")
            return UploadOnlySummary(0, 0, 0, 0, True)

        if last_upload_scan is None and backfill_on_first_run and today_only_on_first_backfill:
            local_now = datetime.now(ZoneInfo(timezone_name))
            last_upload_scan = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
            logger.info("Upload-only first backfill limited to today from %s", last_upload_scan.isoformat())

        if since_hours is not None and since_hours > 0:
            local_now = datetime.now(ZoneInfo(timezone_name))
            last_upload_scan = local_now - timedelta(hours=since_hours)
            logger.info("Upload-only using relative window: last %d hours from %s", since_hours, last_upload_scan.isoformat())

        candidates = scan_output_candidates(
            output_root=paths.root.parents[1] / "output",
            since_exclusive=last_upload_scan,
            until_inclusive=scan_started_at,
            allowed_source_channel_labels=filter_source_labels,
        )
        if max_candidates_per_run > 0:
            candidates = candidates[:max_candidates_per_run]
        scanned_candidates = len(candidates)
        logger.info("Upload-only candidates found: %d", scanned_candidates)

        for clip in candidates:
            if state_store.has_upload_dedupe_key(clip.dedupe_key, upload_profile_id=upload_profile["profile_id"]):
                skipped_existing += 1
                continue

            today_key = f"{upload_profile['profile_id']}:{state_store.get_today_key()}"
            current_uploaded_today = state_store.get_daily_uploaded_count(today_key)
            if current_uploaded_today >= max_daily:
                skipped_quota += 1
                break

            if dry_run:
                logger.info("DRY RUN upload-only candidate: %s", clip.clip_path)
                continue

            youtube_video_id = uploader.upload_video(
                upload_profile=upload_profile,
                file_path=clip.clip_path,
                title=clip.title,
                description=clip.description,
                privacy_status=privacy_status,
            )
            archive_path = _archive_uploaded(paths, clip)
            uploaded_at = datetime.utcnow().isoformat() + "Z"
            state_store.append_upload_log(
                {
                    "dedupe_key": clip.dedupe_key,
                    "source_video_id": clip.source_video_id,
                    "source_channel_label": clip.source_channel_label,
                    "job_id": clip.job_id,
                    "final_clip_id": clip.clip_number,
                    "quality_score": clip.score,
                    "uploaded_youtube_video_id": youtube_video_id,
                    "upload_profile_id": upload_profile["profile_id"],
                    "privacy_status": privacy_status,
                    "uploaded_at": uploaded_at,
                    "clip_path": str(clip.clip_path),
                    "archived_clip_path": str(archive_path),
                    "title": clip.title,
                    "source": "output_scanner",
                }
            )
            state_store.increment_daily_uploaded_count(today_key, 1)
            uploaded_clips += 1
            logger.info("Upload-only success: %s -> %s", clip.clip_path.name, youtube_video_id)

        if not dry_run:
            state_store.set_last_upload_scan_completed_at(scan_started_at)
            logger.info("Upload-only checkpoint updated: %s", scan_started_at.isoformat())

    return UploadOnlySummary(
        scanned_candidates=scanned_candidates,
        uploaded_clips=uploaded_clips,
        skipped_existing=skipped_existing,
        skipped_quota=skipped_quota,
        bootstrap_initialized=bootstrap_initialized,
    )
