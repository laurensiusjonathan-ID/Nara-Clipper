from __future__ import annotations

import argparse

from src.runner import run_once


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Nara YouTube agent once")
    parser.add_argument("--dry-run", action="store_true", help="Scan and process without uploading/committing state")
    parser.add_argument("--poll-seconds", type=int, default=10, help="Poll interval for Nara job status")
    parser.add_argument(
        "--backfill-on-first-run",
        action="store_true",
        help="If checkpoint is empty, process historical uploads instead of bootstrap skip",
    )
    parser.add_argument(
        "--max-source-videos-per-run",
        type=int,
        default=1,
        help="Limit number of new source videos processed per source in one run",
    )
    parser.add_argument(
        "--upload-profile-id",
        type=str,
        default="",
        help="Force all uploads in this run to specific upload profile_id",
    )
    parser.add_argument(
        "--download-only",
        action="store_true",
        help="Run pipeline orchestration only (no upload step)",
    )
    parser.add_argument(
        "--source-channel-id",
        action="append",
        default=[],
        help="Filter sources by source_channel_id (repeatable)",
    )
    parser.add_argument(
        "--filter-sources-by-upload-profile-id",
        type=str,
        default="",
        help="Filter download sources by routes mapped to this upload profile_id",
    )
    args = parser.parse_args()

    summary = run_once(
        dry_run=args.dry_run,
        poll_seconds=args.poll_seconds,
        backfill_on_first_run=args.backfill_on_first_run,
        max_source_videos_per_run=args.max_source_videos_per_run,
        force_upload_profile_id=args.upload_profile_id or None,
        download_only=args.download_only,
        filter_source_channel_ids=args.source_channel_id or None,
        filter_sources_by_upload_profile_id=args.filter_sources_by_upload_profile_id or None,
    )
    print("Run summary:")
    print(f"- scanned_sources: {summary.scanned_sources}")
    print(f"- new_source_videos: {summary.new_source_videos}")
    print(f"- started_jobs: {summary.started_jobs}")
    print(f"- completed_jobs: {summary.completed_jobs}")
    print(f"- uploaded_clips: {summary.uploaded_clips}")
    print(f"- failed_clips: {summary.failed_clips}")
    print(f"- skipped_by_quota: {summary.skipped_by_quota}")
    print(f"- bootstrap_initialized: {summary.bootstrap_initialized}")


if __name__ == "__main__":
    main()
