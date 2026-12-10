from __future__ import annotations

import argparse

from src.upload_only_runner import run_upload_only


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload clips from existing output folders only")
    parser.add_argument("--dry-run", action="store_true", help="Scan output and select candidates without uploading")
    parser.add_argument(
        "--backfill-on-first-run",
        action="store_true",
        help="If upload checkpoint empty, include historical output folders",
    )
    parser.add_argument(
        "--max-candidates-per-run",
        type=int,
        default=20,
        help="Limit how many output clip candidates are processed in one run",
    )
    parser.add_argument(
        "--source-label",
        action="append",
        default=[],
        help="Filter output scan by source_channel label from metadata.json (repeatable)",
    )
    parser.add_argument(
        "--today-only-on-first-backfill",
        action="store_true",
        help="When upload checkpoint is empty and backfill is enabled, scan output modified today only",
    )
    parser.add_argument(
        "--since-hours",
        type=int,
        default=0,
        help="Override scan window to last N hours (applies even if checkpoint exists)",
    )
    parser.add_argument(
        "--upload-profile-id",
        type=str,
        default="",
        help="Use specific upload profile_id for this upload-only run",
    )
    args = parser.parse_args()

    summary = run_upload_only(
        dry_run=args.dry_run,
        backfill_on_first_run=args.backfill_on_first_run,
        max_candidates_per_run=args.max_candidates_per_run,
        filter_source_labels=args.source_label or None,
        today_only_on_first_backfill=args.today_only_on_first_backfill,
        since_hours=args.since_hours if args.since_hours > 0 else None,
        upload_profile_id=args.upload_profile_id or None,
    )

    print("Upload-only summary:")
    print(f"- scanned_candidates: {summary.scanned_candidates}")
    print(f"- uploaded_clips: {summary.uploaded_clips}")
    print(f"- failed_clips: {summary.failed_clips}")
    print(f"- skipped_existing: {summary.skipped_existing}")
    print(f"- skipped_quota: {summary.skipped_quota}")
    print(f"- bootstrap_initialized: {summary.bootstrap_initialized}")


if __name__ == "__main__":
    main()
