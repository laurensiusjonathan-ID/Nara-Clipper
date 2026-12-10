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
from .uploader_base import UploaderError, build_uploader


@dataclass
class UploadOnlySummary:
    scanned_candidates: int
    uploaded_clips: int
    skipped_existing: int
    skipped_quota: int
    bootstrap_initialized: bool
    failed_clips: int = 0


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
    uploader = build_uploader(paths, channels_config)
    logger.info("Upload backend selected: %s", uploader.backend)

    policy = channels_config.get("policy", {})
    max_daily = get_max_daily_uploads(policy.get("max_daily_uploads", 3))
    privacy_status = policy.get("privacy_status", "private")
    upload_profile = _resolve_upload_profile(channels_config, upload_profile_id=upload_profile_id)

    scanned_candidates = 0
    uploaded_clips = 0
    skipped_existing = 0
    skipped_quota = 0
    failed_clips = 0
    bootstrap_initialized = False

    with state_store.acquire_run_lock():
        # Pre-check once per run, INSIDE the run lock (review pass 2: the
        # quota gate must not race a concurrent run, and the result cannot go
        # stale while the lock is held). CAP-3: a paused / quota-exhausted /
        # unverifiable Tebar stops the run before any media upload — never a
        # silent OAuth fallback. Runs even on --dry-run and on the bootstrap
        # path (the pre-check is part of the run).
        uploader.check_ready()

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

            # Per-clip isolation (CAP-4): an upload failure on one clip must
            # not abort the rest of the batch. Only run-level fatal errors
            # (UploaderError: auth/plan/binding/quota pause) propagate.
            try:
                outcome = uploader.upload_video(
                    upload_profile=upload_profile,
                    file_path=clip.clip_path,
                    title=clip.title,
                    description=clip.description,
                    privacy_status=privacy_status,
                    idempotency_seed=clip.dedupe_key,
                )
            except UploaderError:
                # Run-level fatal (auth, binding, quota pause): stop the run.
                raise
            except Exception as exc:  # noqa: BLE001 - isolate per-clip failure
                failed_clips += 1
                logger.warning(
                    "Upload failed for clip %s (%s): %s", clip.dedupe_key, clip.clip_path.name, exc
                )
                continue

            # Critical bookkeeping: the dedupe log row + daily counter are
            # written BEFORE the spool archive so a crash at any later point
            # still prevents a re-upload. A failure here is NOT an upload
            # failure — the post already exists on Tebar — but it is still
            # accounted as a failed clip with its own (distinct) error logs
            # per case (review pass 2: log-write vs counter).
            uploaded_at = datetime.utcnow().isoformat() + "Z"
            try:
                state_store.append_upload_log(
                    {
                        "dedupe_key": clip.dedupe_key,
                        "source_video_id": clip.source_video_id,
                        "source_channel_label": clip.source_channel_label,
                        "job_id": clip.job_id,
                        "final_clip_id": clip.clip_number,
                        "quality_score": clip.score,
                        "uploaded_youtube_video_id": outcome.video_id or "",
                        "backend": outcome.backend,
                        "tebar_post_id": outcome.post_id,
                        "tebar_media_id": outcome.media_id,
                        "publish_status": outcome.publish_status,
                        "targets": outcome.targets,
                        "upload_profile_id": upload_profile["profile_id"],
                        "privacy_status": privacy_status,
                        "uploaded_at": uploaded_at,
                        "clip_path": str(clip.clip_path),
                        # archive runs AFTER the log write (bookkeeping
                        # isolation) and back-fills this field on success;
                        # it stays null only when archiving fails
                        "archived_clip_path": None,
                        "title": clip.title,
                        "source": "output_scanner",
                    }
                )
            except Exception as exc:  # noqa: BLE001 - bookkeeping isolation
                failed_clips += 1
                logger.error(
                    "[bookkeeping:log-write] Post %s succeeded but the dedupe "
                    "row could not be written for clip %s: %s (dedupe row "
                    "missing — the clip may be re-uploaded on the next run!)",
                    outcome.post_id or outcome.media_id,
                    clip.dedupe_key,
                    exc,
                )
                continue
            try:
                state_store.increment_daily_uploaded_count(today_key, 1)
            except Exception as exc:  # noqa: BLE001 - bookkeeping isolation
                failed_clips += 1
                logger.error(
                    "[bookkeeping:counter] Post %s logged (dedupe row safe) "
                    "but the daily counter could not be incremented for clip "
                    "%s: %s",
                    outcome.post_id or outcome.media_id,
                    clip.dedupe_key,
                    exc,
                )
                continue
            uploaded_clips += 1
            logger.info(
                "Upload success (%s): %s -> %s",
                outcome.backend,
                clip.clip_path.name,
                outcome.post_id or outcome.video_id,
            )

            # Best-effort spool archive in its OWN try/except: an archive
            # failure never fails the clip (the post exists, the dedupe row is
            # written, the counter is incremented) — warning only. On success
            # the archived path is back-filled into the log row.
            try:
                archive_path = _archive_uploaded(paths, clip)
            except Exception as exc:  # noqa: BLE001 - archive is best-effort
                logger.warning(
                    "[archive] Failed to archive uploaded clip %s (upload "
                    "still counted as success; archived_clip_path stays "
                    "null): %s",
                    clip.clip_path.name,
                    exc,
                )
            else:
                try:
                    state_store.update_upload_log_entry(
                        clip.dedupe_key,
                        upload_profile["profile_id"],
                        {"archived_clip_path": str(archive_path)},
                    )
                except Exception as exc:  # noqa: BLE001 - back-fill is cosmetic
                    logger.warning(
                        "[archive] Could not back-fill archived_clip_path for "
                        "clip %s: %s",
                        clip.dedupe_key,
                        exc,
                    )
                logger.info("Archived uploaded clip to %s", archive_path)

        # Checkpoint only advances on a CLEAN run (review pass 2): when clips
        # failed, the scan window is held so transiently-failed clips are
        # re-scanned on the next run — succeeded clips dedupe-skip there.
        if failed_clips > 0:
            logger.warning(
                "Upload-only checkpoint NOT advanced: %d clip upload(s) "
                "failed; holding the scan window so failed clips are "
                "re-scanned on the next run (succeeded clips are "
                "dedupe-skipped).",
                failed_clips,
            )
        elif not dry_run:
            state_store.set_last_upload_scan_completed_at(scan_started_at)
            logger.info("Upload-only checkpoint updated: %s", scan_started_at.isoformat())
        else:
            logger.info("DRY RUN - checkpoint not updated")

    return UploadOnlySummary(
        scanned_candidates=scanned_candidates,
        uploaded_clips=uploaded_clips,
        skipped_existing=skipped_existing,
        skipped_quota=skipped_quota,
        bootstrap_initialized=bootstrap_initialized,
        failed_clips=failed_clips,
    )
