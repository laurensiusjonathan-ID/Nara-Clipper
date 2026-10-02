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
from .youtube_uploader import YouTubeUploader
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
    uploader = YouTubeUploader(tokens_dir=paths.tokens_dir, root_dir=paths.root)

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

                    for clip in selected:
                        if download_only:
                            logger.info("DOWNLOAD-ONLY - skip upload clip %s/%s", clip.job_id, clip.final_clip_id)
                            continue

                        if dry_run:
                            logger.info("DRY RUN - skip upload clip %s/%s", clip.job_id, clip.final_clip_id)
                            continue

                        youtube_video_id = uploader.upload_video(
                            upload_profile=upload_profile,
                            file_path=clip.clip_path,
                            title=clip.title,
                            description=clip.description,
                            privacy_status=privacy_status,
                        )

                        archive_path = _archive_uploaded_clip(paths, clip)
                        uploaded_at = datetime.utcnow().isoformat() + "Z"

                        state_store.append_upload_log(
                            {
                                "dedupe_key": f"{clip.source_video_id}:{clip.job_id}:{clip.final_clip_id}",
                                "source_video_id": clip.source_video_id,
                                "source_channel_id": clip.source_channel_id,
                                "source_channel_label": clip.source_channel_label,
                                "job_id": clip.job_id,
                                "final_clip_id": clip.final_clip_id,
                                "quality_score": clip.quality_score,
                                "uploaded_youtube_video_id": youtube_video_id,
                                "upload_profile_id": upload_profile["profile_id"],
                                "privacy_status": privacy_status,
                                "uploaded_at": uploaded_at,
                                "clip_path": str(clip.clip_path),
                                "archived_clip_path": str(archive_path),
                                "title": clip.title,
                            }
                        )
                        if today_key:
                            state_store.increment_daily_uploaded_count(today_key, 1)
                        uploaded_clips += 1
                        logger.info("Uploaded clip %s/%s as YouTube video %s", clip.job_id, clip.final_clip_id, youtube_video_id)

                    if not dry_run:
                        state_store.mark_source_video_processed(
                            source_video.video_id,
                            source_video.source_channel_id,
                            job_id,
                            source_video.published_at.isoformat(),
                        )
                    else:
                        logger.info("DRY RUN - source video not marked processed: %s", source_video.video_id)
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
    )
