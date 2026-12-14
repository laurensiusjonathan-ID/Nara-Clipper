from __future__ import annotations

import argparse
import sys

from src.tebar_scheduler import RunResult, run_scheduler, verify_setup


def _print_plan(result: RunResult, dry_run: bool) -> None:
    schedule = result.schedule
    summary = result.summary
    times = ", ".join(moment.strftime("%H:%M") for moment in schedule.times)
    targets = ", ".join(f"{t.platform}:{t.label}" for t in schedule.resolved_targets) or "none resolved"
    print(f"Schedule {schedule.name!r}: {times} ({result.now.tzname()}), days_ahead={schedule.days_ahead}, targets: {targets}")
    if summary.error:
        print(f"  ERROR: {summary.error}")
        return

    print(f"  pool: {summary.eligible_clips} eligible of {summary.scanned_clips} scanned; open slots: {len(result.view)}")
    for item in result.view:
        moment = item.slot.at.strftime("%Y-%m-%d %H:%M")
        if item.clip is None:
            suffix = f" (keeping the post already there)" if item.current else ""
            print(f"  {moment}  [empty  ] no eligible clip{suffix}")
            continue
        clip = item.clip.clip
        line = (
            f"  {moment}  [{item.action:<7}] score {clip.score} priority {item.clip.priority:.1f} "
            f"{clip.title!r} - {clip.clip_path.name}"
        )
        if item.action == "replace":
            line += "  (replaces the post already there)"
        print(line)

    if dry_run:
        print("  dry run: nothing uploaded, created, cancelled or locked")


def _print_status(result: RunResult, days: int = 3) -> None:
    runner = result.runner
    if runner is None:
        return
    print("  recent slots:")
    rows = runner.recent_slots(result.now, days=days)
    if not rows:
        print("    (none)")
    for slot_at, record in rows:
        marks = [mark for mark in ("locked" if record.get("locked") else "", record.get("final") or "") if mark]
        meta = record.get("clip_meta") or {}
        print(
            f"    {slot_at:%Y-%m-%d %H:%M}  post={record.get('post_id') or '-'} "
            f"status={record.get('post_status') or '-'} [{', '.join(marks) or 'open'}] "
            f"{meta.get('title') or record.get('clip') or '-'}"
        )
        for target in (record.get("targets") or {}).values():
            detail = target.get("permalink") or target.get("error_code") or target.get("status") or "-"
            print(f"        {target.get('platform')}: {detail}")
    if runner.rejected:
        print(f"  clips excluded (post canceled in Tebar): {len(runner.rejected)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Schedule clips as public posts through tebar.app")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show the plan and what would change; nothing is uploaded, created, cancelled or locked",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Like --dry-run, plus recent slots and their Tebar post status",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Check the API key, configured accounts and YouTube upload quota; creates nothing",
    )
    parser.add_argument("--schedule", default="", help="Only the tebar schedule with this name")
    args = parser.parse_args()

    if args.verify:
        return 0 if verify_setup() else 1

    try:
        results = run_scheduler(dry_run=args.dry_run or args.status, only_schedule=args.schedule or None)
    except ValueError as exc:
        print(f"Tebar scheduler: {exc}", file=sys.stderr)
        if "no tebar.schedules" in str(exc):
            return 3  # nothing scheduled in channels.json: the agent loop keeps the QC upload loop
        return 2
    except (FileNotFoundError, RuntimeError) as exc:
        print(f"Tebar scheduler: {exc}", file=sys.stderr)
        return 2

    dry_run = args.dry_run or args.status
    now = results[0].now if results else None
    header = f"Tebar scheduler - {now:%Y-%m-%d %H:%M %Z}" if now else "Tebar scheduler"
    print(f"{header}{'  (DRY RUN)' if dry_run else ''}")
    for result in results:
        _print_plan(result, dry_run)
        summary = result.summary
        if not dry_run and not summary.error:
            print(
                f"  cycle: kept={summary.kept} created={summary.created} replaced={summary.replaced} "
                f"failed={summary.failed} locked={summary.locked} missed={summary.missed} "
                f"published={summary.published} post_failed={summary.post_failed}"
            )
        if args.status:
            _print_status(result)
        elif not dry_run and (summary.published or summary.post_failed):
            _print_status(result, days=1)  # what Tebar sent (permalink) or could not send (error), since yesterday

    problems = any(
        result.summary.error or result.summary.failed or result.summary.missed or result.summary.post_failed
        for result in results
    )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
