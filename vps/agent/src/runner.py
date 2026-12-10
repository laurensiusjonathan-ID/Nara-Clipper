from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from .channel_checker import fetch_new_videos_for_source
from .models import ClipCandidate, SourceVideo
from .nara_client import NaraClient
from .result_picker import build_clip_candidates, select_candidates
from .settings import (
    AppPaths,
    build_paths,
    get_enabled_sources,
    get_max_daily_uploads,
    get_nara_base_url,
    get_timezone_name,
    load_channels_config,
    load_env,
)
from .state_store import StateStore
from .uploader_base import UploaderError, build_uploader
from .logger import setup_logger


@dataclass
class RunSummary:
    scanned_sources: int
    new_source_videos: int
    started_jobs: int
    completed_jobs: int
    uploaded_clips: int
    skipped_by_quota: int
    bootstrap_initialized: bool
    failed_clips: int = 0


def _resolve_upload_profile(channels_config: Dict, source_channel_id: str) -> Dict:
    routes = channels_config.get("routes", [])
    profiles = {p.get("profile_id"): p for p in channels_config.get("upload_profiles", [])}

    profile_id = None
    for route in routes:
        if route.get("source_channel_id") == source_channel_id:
            profile_id = route.get("upload_profile_id")
            break

    if not profile_id:
        fallback = channels_config.get("default_upload_profile_id")
        if fallback:
            profile_id = fallback

    if not profile_id or profile_id not in profiles:
        raise KeyError(f"No upload profile configured for source_channel_id={source_channel_id}")

    return profiles[profile_id]


def _resolve_upload_profile_by_id(channels_config: Dict, profile_id: str | None) -> Dict | None:
    if not profile_id:
        return None
    profiles = {p.get("profile_id"): p for p in channels_config.get("upload_profiles", [])}
    if profile_id not in profiles:
        raise KeyError(f"Invalid forced upload profile id: {profile_id}")
    return profiles[profile_id]


def _archive_uploaded_clip(paths: AppPaths, clip: ClipCandidate) -> Path:
    date_folder = datetime.now().strftime("%Y-%m-%d")
    archive_dir = paths.spool_uploaded / date_folder / clip.job_id
    archive_dir.mkdir(parents=True, exist_ok=True)
    dst = archive_dir / clip.clip_path.name
    shutil.copy2(clip.clip_path, dst)
    return dst


def _write_manifest(paths: AppPaths, source_video: SourceVideo, selected: List[ClipCandidate]) -> Path:
    out = {
        "source_video_id": source_video.video_id,
        "source_channel_id": source_video.source_channel_id,
        "source_channel_label": source_video.source_channel_label,
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "clips": [
            {
                "job_id": c.job_id,
                "final_clip_id": c.final_clip_id,
                "quality_score": c.quality_score,
                "clip_path": str(c.clip_path),
                "title": c.title,
                "description": c.description,
                "hashtags": c.hashtags,
            }
            for c in selected
        ],
    }

    manifest_path = paths.spool_pending / f"{source_video.video_id}_upload_manifest.json"
    with manifest_path.open("w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    return manifest_path


def run_once(
    dry_run: bool = False,
    poll_seconds: int = 10,
    backfill_on_first_run: bool = False,
    max_source_videos_per_run: int | None = None,
    force_upload_profile_id: str | None = None,
    download_only: bool = False,
    filter_source_channel_ids: list[str] | None = None,
    filter_sources_by_upload_profile_id: str | None = None,
) -> RunSummary:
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
        lock_file=paths.lock_file,
        timezone_name=timezone_name,
    )

    nara_client = NaraClient(base_url=get_nara_base_url(), repo_root=paths.root.parents[1])
    uploader = build_uploader(paths, channels_config)
    logger.info("Upload backend selected: %s", uploader.backend)
    # Tebar quota pre-check asymmetry (intentional, pinned by tests on both
    # sides): run_upload_only pre-checks EAGERLY inside its run lock (the run
    # IS the upload batch, and --dry-run still pre-checks), while run_once
    # pre-checks LAZILY right before the first clip upload so download_only /
    # dry-run / no-selected-clip runs never touch the Tebar API. A fatal
    # pre-check result (paused, quota exhausted, unverifiable) aborts the
    # whole run via UploaderError on both paths.
    checked_ready = False

    max_daily = get_max_daily_uploads(channels_config.get("policy", {}).get("max_daily_uploads", 3))
    max_per_source = int(channels_config.get("policy", {}).get("max_clips_per_source", 3))
    privacy_status = channels_config.get("policy", {}).get("privacy_status", "private")
    forced_profile = _resolve_upload_profile_by_id(channels_config, force_upload_profile_id)

    scanned_sources = 0
    new_source_videos = 0
    started_jobs = 0
    completed_jobs = 0
    uploaded_clips = 0
    skipped_by_quota = 0
    failed_clips = 0
    bootstrap_initialized = False

    with state_store.acquire_run_lock():
        scan_started_at = datetime.utcnow().astimezone()
        last_scan = state_store.get_last_scan_completed_at()
        logger.info("Run started; dry_run=%s, last_scan=%s", dry_run, last_scan.isoformat() if last_scan else None)

        if last_scan is None and not backfill_on_first_run:
            if not dry_run:
                state_store.set_last_scan_completed_at(scan_started_at)
            bootstrap_initialized = True
            logger.info(
                "First run bootstrap initialized. No backfill executed. "
                "Set backfill_on_first_run=true to process historical uploads."
            )
            return RunSummary(
                scanned_sources=0,
                new_source_videos=0,
                started_jobs=0,
                completed_jobs=0,
                uploaded_clips=0,
                skipped_by_quota=0,
                bootstrap_initialized=True,
                failed_clips=0,
            )

        enabled_sources = get_enabled_sources(channels_config)

        if filter_sources_by_upload_profile_id:
            routed_ids = {
                str(route.get("source_channel_id"))
                for route in channels_config.get("routes", [])
                if route.get("upload_profile_id") == filter_sources_by_upload_profile_id
            }
            enabled_sources = [s for s in enabled_sources if s.get("source_channel_id") in routed_ids]
            logger.info(
                "Filtered sources by upload profile %s: %d source(s)",
                filter_sources_by_upload_profile_id,
                len(enabled_sources),
            )

        if filter_source_channel_ids:
            allowed = {s.strip() for s in filter_source_channel_ids if s.strip()}
            enabled_sources = [s for s in enabled_sources if s.get("source_channel_id") in allowed]

        for source in enabled_sources:
            scanned_sources += 1
            channel_id = source["source_channel_id"]
            channel_label = source.get("label", channel_id)

            new_videos = fetch_new_videos_for_source(
                source_channel_id=channel_id,
                source_channel_label=channel_label,
                since_exclusive=last_scan,
                until_inclusive=scan_started_at,
            )
            logger.info("Source %s: %d new videos in window", channel_label, len(new_videos))

            if max_source_videos_per_run is not None and max_source_videos_per_run > 0:
                new_videos = new_videos[:max_source_videos_per_run]
                logger.info(
                    "Source %s: capped to %d video(s) for this run",
                    channel_label,
                    len(new_videos),
                )

            for source_video in new_videos:
                try:
                    logger.info("Processing source video: %s (%s)", source_video.title, source_video.video_id)
                    if state_store.is_source_video_processed(source_video.video_id):
                        logger.info("Skip processed source video: %s", source_video.video_id)
                        continue

                    new_source_videos += 1
                    upload_profile = forced_profile or _resolve_upload_profile(channels_config, source_video.source_channel_id)
                    today_key: str | None = None
                    if download_only:
                        remaining_quota = max_per_source
                    else:
                        today_key = f"{upload_profile['profile_id']}:{state_store.get_today_key()}"
                        current_uploaded_today = state_store.get_daily_uploaded_count(today_key)
                        remaining_quota = max_daily - current_uploaded_today
                        if remaining_quota <= 0:
                            skipped_by_quota += 1
                            logger.info("Daily upload quota reached (%d), stop processing new videos", max_daily)
                            break

                    existing_pipeline = state_store.get_pipeline_job(source_video.video_id)
                    resume_job_id = existing_pipeline.get("job_id") if existing_pipeline else None
                    resume_state = (existing_pipeline.get("state") or "").upper() if existing_pipeline else ""

                    if resume_job_id and resume_state in {"STARTED", "COMPLETED"}:
                        job_id = resume_job_id
                        logger.info(
                            "Reusing existing pipeline job for source %s: %s (state=%s)",
                            source_video.video_id,
                            job_id,
                            resume_state,
                        )
                    else:
                        job_id = nara_client.start_download_job(url=source_video.video_url)
                        started_jobs += 1
                        state_store.mark_pipeline_job(source_video.video_id, job_id, "STARTED")
                        logger.info("Started Nara job: %s for %s", job_id, source_video.video_id)

                    nara_client.wait_until_done(job_id, poll_seconds=poll_seconds)
                    completed_jobs += 1
                    state_store.mark_pipeline_job(source_video.video_id, job_id, "COMPLETED")
                    logger.info("Nara job completed: %s", job_id)

                    _, final_json, _ = nara_client.locate_job_outputs(job_id)
                    candidates = build_clip_candidates(
                        final_json_path=final_json,
                        source_video_id=source_video.video_id,
                        source_channel_id=source_video.source_channel_id,
                        source_channel_label=source_video.source_channel_label,
                        job_id=job_id,
                        state_store=state_store,
                        upload_profile_id=upload_profile["profile_id"],
                    )
                    selected = select_candidates(candidates, remaining_quota=remaining_quota, max_per_source=max_per_source)
                    manifest_path = _write_manifest(paths, source_video, selected)
                    logger.info("Manifest generated: %s (%d clips)", manifest_path, len(selected))

                    failed_for_source = 0
                    for clip in selected:
                        if download_only:
                            logger.info("DOWNLOAD-ONLY - skip upload clip %s/%s", clip.job_id, clip.final_clip_id)
                            continue

                        if dry_run:
                            logger.info("DRY RUN - skip upload clip %s/%s", clip.job_id, clip.final_clip_id)
                            continue

                        # Lazy pre-check (CAP-3): exactly once per run, only
                        # when a clip is about to be uploaded. A fatal result
                        # propagates as UploaderError and aborts the run.
                        if not checked_ready:
                            uploader.check_ready()
                            checked_ready = True

                        # Two-tier error contract (CAP-4, applies to BOTH
                        # runners): run-level fatal errors propagate; every
                        # other failure fails only this clip and the batch
                        # continues with the next one.
                        try:
                            dedupe_key = f"{clip.source_video_id}:{clip.job_id}:{clip.final_clip_id}"
                            outcome = uploader.upload_video(
                                upload_profile=upload_profile,
                                file_path=clip.clip_path,
                                title=clip.title,
                                description=clip.description,
                                privacy_status=privacy_status,
                                idempotency_seed=dedupe_key,
                            )
                        except UploaderError:
                            # Run-level fatal (auth, binding, quota pause):
                            # stop the whole run.
                            raise
                        except Exception as exc:  # noqa: BLE001 - per-clip isolation
                            failed_clips += 1
                            failed_for_source += 1
                            logger.warning(
                                "Upload failed for clip %s/%s: %s (continuing with the next clip)",
                                clip.job_id,
                                clip.final_clip_id,
                                exc,
                            )
                            continue

                        # Bookkeeping isolation, same contract as
                        # upload_only_runner (review pass 2): log row + daily
                        # counter are critical and written BEFORE the spool
                        # archive (a crash after this point still leaves the
                        # dedupe row behind); a failure here counts the clip
                        # as failed with its own per-case error log.
                        uploaded_at = datetime.utcnow().isoformat() + "Z"
                        try:
                            state_store.append_upload_log(
                                {
                                    "dedupe_key": dedupe_key,
                                    "source_video_id": clip.source_video_id,
                                    "source_channel_id": clip.source_channel_id,
                                    "source_channel_label": clip.source_channel_label,
                                    "job_id": clip.job_id,
                                    "final_clip_id": clip.final_clip_id,
                                    "quality_score": clip.quality_score,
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
                                    # archive runs AFTER the log write and
                                    # back-fills this field on success
                                    "archived_clip_path": None,
                                    "title": clip.title,
                                }
                            )
                        except Exception as exc:  # noqa: BLE001 - bookkeeping isolation
                            failed_clips += 1
                            failed_for_source += 1
                            logger.error(
                                "[bookkeeping:log-write] Post %s succeeded but the dedupe "
                                "row could not be written for clip %s/%s: %s (dedupe row "
                                "missing — the clip may be re-uploaded on the next run!)",
                                outcome.post_id or outcome.media_id,
                                clip.job_id,
                                clip.final_clip_id,
                                exc,
                            )
                            continue
                        if today_key:
                            try:
                                state_store.increment_daily_uploaded_count(today_key, 1)
                            except Exception as exc:  # noqa: BLE001 - bookkeeping isolation
                                failed_clips += 1
                                failed_for_source += 1
                                logger.error(
                                    "[bookkeeping:counter] Post %s logged (dedupe row safe) "
                                    "but the daily counter could not be incremented for clip "
                                    "%s/%s: %s",
                                    outcome.post_id or outcome.media_id,
                                    clip.job_id,
                                    clip.final_clip_id,
                                    exc,
                                )
                                continue
                        uploaded_clips += 1
                        logger.info(
                            "Uploaded clip %s/%s via %s (post=%s video=%s)",
                            clip.job_id,
                            clip.final_clip_id,
                            outcome.backend,
                            outcome.post_id,
                            outcome.video_id,
                        )

                        # Best-effort archive in its OWN try/except: an
                        # archive failure never fails the clip (post exists,
                        # dedupe row written, counter incremented) — warning
                        # only, with back-fill of the archived path on success.
                        try:
                            archive_path = _archive_uploaded_clip(paths, clip)
                        except Exception as exc:  # noqa: BLE001 - archive is best-effort
                            logger.warning(
                                "[archive] Failed to archive uploaded clip %s/%s "
                                "(upload still counted as success; archived_clip_path "
                                "stays null): %s",
                                clip.job_id,
                                clip.final_clip_id,
                                exc,
                            )
                        else:
                            try:
                                state_store.update_upload_log_entry(
                                    dedupe_key,
                                    upload_profile["profile_id"],
                                    {"archived_clip_path": str(archive_path)},
                                )
                            except Exception as exc:  # noqa: BLE001 - cosmetic back-fill
                                logger.warning(
                                    "[archive] Could not back-fill archived_clip_path for clip %s: %s",
                                    dedupe_key,
                                    exc,
                                )
                            logger.info("Archived uploaded clip to %s", archive_path)

                    if not dry_run:
                        # Source is only marked processed on a CLEAN batch: any
                        # clip failure leaves it unprocessed so the whole
                        # source is retried next run (already-uploaded clips
                        # are dedupe-skipped there).
                        if failed_for_source == 0:
                            state_store.mark_source_video_processed(
                                source_video.video_id,
                                source_video.source_channel_id,
                                job_id,
                                source_video.published_at.isoformat(),
                            )
                        else:
                            logger.warning(
                                "Source video %s NOT marked processed: %d clip(s) "
                                "failed this run; it will be retried on the next "
                                "run (succeeded clips are dedupe-skipped).",
                                source_video.video_id,
                                failed_for_source,
                            )
                    else:
                        logger.info("DRY RUN - source video not marked processed: %s", source_video.video_id)
                except UploaderError:
                    # Fatal uploader errors are NOT per-source failures: they
                    # must abort the whole run (the per-source handler below is
                    # for non-upload errors only — Nara jobs, downloads, etc.).
                    raise
                except Exception as exc:
                    logger.exception("Failed processing source video %s: %s", source_video.video_id, exc)

        if not dry_run:
            state_store.set_last_scan_completed_at(scan_started_at)
            logger.info("Run completed and checkpoint updated: %s", scan_started_at.isoformat())
        else:
            logger.info("DRY RUN - checkpoint not updated")

    return RunSummary(
        scanned_sources=scanned_sources,
        new_source_videos=new_source_videos,
        started_jobs=started_jobs,
        completed_jobs=completed_jobs,
        uploaded_clips=uploaded_clips,
        skipped_by_quota=skipped_by_quota,
        bootstrap_initialized=bootstrap_initialized,
        failed_clips=failed_clips,
    )
