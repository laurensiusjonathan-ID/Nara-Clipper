"""Disk retention cleaner for the VPS pipeline (stdlib-only, host cron).

Job artifacts accumulate fast: one 1-hour source ≈ 1.7 GB in temp/
(source.mp4 + intermediates) and ~160 MB in output/ (final clips + hook
covers). Left alone, a daily cadence fills a 60-80 GB disk in 2-3 weeks.

Cron (VPS host, off-peak):
    0 4 * * * cd ~/nara-vps && python3 retention.py --apply >> logs/retention.log 2>&1

Defaults: temp 7 days, output 30 days. Output retention MUST stay longer
than the agent's upload window — un-uploaded clips wait in output/ for the
daily upload quota (realistic max wait ~5 days at 3/day from one source
video) — or those clips are deleted before they ever upload.

Job dirs live at <base>/<job_id> (temp/) or <base>/<lang>/<job_id>
(output/). Both shapes are discovered automatically: a top-level directory
that contains no files but has subdirectories is treated as a language
bucket and descended one level. Dry-run by default; --apply deletes.
"""
import argparse
import os
import shutil
import sys
import time

DAY_SECONDS = 86400


def _dir_size(path: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def _job_dirs(base: str):
    """Yield job directories under `base` (handles temp/ and output/<lang>/)."""
    for name in sorted(os.listdir(base)):
        path = os.path.join(base, name)
        if not os.path.isdir(path):
            continue  # stray files are never touched
        entries = os.listdir(path)
        child_dirs = [e for e in entries if os.path.isdir(os.path.join(path, e))]
        child_files = [e for e in entries if not os.path.isdir(os.path.join(path, e))]
        if child_files or not child_dirs:
            yield path  # a job dir holding files directly (temp/<job_id>)
        else:
            for child in child_dirs:
                yield os.path.join(path, child)  # language bucket -> job dirs


def clean(base: str, days: int, apply: bool = False,
          now: float = None) -> tuple:
    """Delete job dirs under `base` older than `days` (mtime-based).

    Returns (details, freed_bytes); details = [(path, size), ...] whether or
    not `apply` is set (dry-run reports what WOULD be freed).
    """
    now = time.time() if now is None else now
    details, freed = [], 0
    if not os.path.isdir(base):
        return details, freed
    for path in _job_dirs(base):
        try:
            age = now - os.path.getmtime(path)
        except OSError:
            continue
        if age <= days * DAY_SECONDS:
            continue
        size = _dir_size(path)
        if apply:
            shutil.rmtree(path, ignore_errors=True)
        details.append((path, size))
        freed += size
    return details, freed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    base_default = os.path.dirname(os.path.abspath(__file__))
    parser.add_argument('--base', default=base_default,
                        help='nara-vps root (defaults to this script\'s dir)')
    parser.add_argument('--temp-days', type=int, default=7,
                        help='delete temp job dirs older than this many days')
    parser.add_argument('--output-days', type=int, default=30,
                        help='delete output job dirs older than this many days '
                             '(keep LONGER than the upload window!)')
    parser.add_argument('--apply', action='store_true',
                        help='actually delete (default: dry-run)')
    args = parser.parse_args()

    mode = 'APPLY' if args.apply else 'DRY-RUN'
    for label, subdir, days in (('temp', 'temp', args.temp_days),
                                ('output', 'output', args.output_days)):
        details, freed = clean(os.path.join(args.base, subdir), days,
                               apply=args.apply)
        for path, size in details:
            print(f"[{mode}] rm {path} ({size / 1e6:.0f} MB)")
        print(f"[{mode}] {label}: {len(details)} job dir(s) > {days}d, "
              f"{freed / 1e9:.2f} GB {'freed' if args.apply else 'would be freed'}")
    if not args.apply:
        print("[dry-run] nothing deleted — pass --apply to clean for real")
    return 0


if __name__ == '__main__':
    sys.exit(main())
