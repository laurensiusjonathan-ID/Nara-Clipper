from __future__ import annotations

import argparse

from src.runner import run_once
from src.upload_only_runner import run_upload_only


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run orchestrator: download agent then upload-only agent"
    )
    parser.add_argument(
        "--upload-profile-id",
        type=str,
        default="",
        help="Target upload profile_id for upload phase",
    )
    parser.add_argument(
        "--source-label",
        action="append",
        default=[],
        help="Filter upload phase by output source label (repeatable)",
    )
    parser.add_argument(
        "--max-source-videos-per-run",
        type=int,
        default=1,
        help="Download phase: max new source videos per source",
    )
    parser.add_argument(
        "--max-candidates-per-run",
        type=int,
        default=3,
        help="Upload phase: max clips processed in this run",
    )
    parser.add_argument(
        "--since-hours",
        type=int,
        default=24,
        help="Upload phase scan window in hours",
    )
    parser.add_argument(
        "--download-poll-seconds",
        type=int,
        default=10,
        help="Download phase poll interval for Nara job status",
    )
    parser.add_argument("--dry-run", action="store_true", help="No state write and no upload")
    args = parser.parse_args()

    print("=== Orchestrator Phase 1: Download Agent ===")
    download_summary = run_once(
        dry_run=args.dry_run,
        poll_seconds=args.download_poll_seconds,
        backfill_on_first_run=True,
        max_source_videos_per_run=args.max_source_videos_per_run,
        force_upload_profile_id=args.upload_profile_id or None,
        download_only=True,
        filter_sources_by_upload_profile_id=args.upload_profile_id or None,
    )
    print(download_summary)

    print("=== Orchestrator Phase 2: Upload Agent ===")
    upload_summary = run_upload_only(
        dry_run=args.dry_run,
        backfill_on_first_run=True,
        max_candidates_per_run=args.max_candidates_per_run,
        filter_source_labels=args.source_label or None,
        since_hours=args.since_hours if args.since_hours > 0 else None,
        upload_profile_id=args.upload_profile_id or None,
    )
    print(upload_summary)


if __name__ == "__main__":
    main()
