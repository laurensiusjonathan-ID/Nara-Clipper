"""Mandatory 1080p source quality gate (spec §6).
Pre-download: judge yt-dlp info dict. Post-download: judge the actual file via ffprobe."""
import json
import subprocess
from dataclasses import dataclass
from typing import Optional

import config


@dataclass
class GateResult:
    ok: bool
    short_side: int
    reason: str


def _short_side(width: int, height: int) -> int:
    return min(width, height)


def check_resolution_meta(info: dict, min_short_side: Optional[int] = None) -> GateResult:
    """Judge a yt-dlp info dict (from get_raw_info / dump_single_json)."""
    limit = config.VPS_MIN_SOURCE_SHORT_SIDE if min_short_side is None else min_short_side
    best = 0
    for f in info.get("formats", []):
        if f.get("vcodec") in (None, "none"):
            continue
        w, h = f.get("width") or 0, f.get("height") or 0
        if w and h:
            best = max(best, _short_side(w, h))
        elif h:
            best = max(best, h)
    if best < limit:
        return GateResult(False, best, f"Source max resolution {best}p is below mandatory {limit}p")
    return GateResult(True, best, f"OK: {best}p available (>= {limit}p)")


def check_resolution_file(path: str, min_short_side: Optional[int] = None) -> GateResult:
    """Judge the downloaded file via ffprobe (authoritative post-download check)."""
    limit = config.VPS_MIN_SOURCE_SHORT_SIDE if min_short_side is None else min_short_side
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "json", path,
    ]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError:
        return GateResult(False, 0, "ffprobe binary not found on PATH")
    out, err = proc.communicate()
    if proc.returncode != 0:
        return GateResult(False, 0, f"ffprobe failed: {err.decode('utf-8', 'replace')[:200]}")
    streams = json.loads(out.decode("utf-8") or "{}").get("streams", [])
    if not streams:
        return GateResult(False, 0, "ffprobe found no video stream")
    w, h = streams[0].get("width", 0), streams[0].get("height", 0)
    side = _short_side(w, h)
    if side < limit:
        return GateResult(False, side, f"Downloaded file is {w}x{h} (short side {side} < {limit})")
    return GateResult(True, side, f"OK: {w}x{h}")


def check_source_meta(
    info: dict,
    min_short_side: Optional[int] = None,
    min_duration: Optional[int] = None,
) -> GateResult:
    """Judge a yt-dlp info dict as a SOURCE for this pipeline: resolution gate
    first, then duration (a 1080x1920 Short passes the resolution gate and
    would clip into garbage) and availability (members-only)."""
    result = check_resolution_meta(info, min_short_side)
    if not result.ok:
        return result
    limit = config.VPS_MIN_SOURCE_DURATION if min_duration is None else min_duration
    duration = info.get("duration")
    if limit and duration and float(duration) < limit:
        return GateResult(
            False, result.short_side,
            f"Source is {float(duration):.0f}s long (below mandatory {limit}s) — likely a Short, not an episode",
        )
    if str(info.get("availability") or "") == "subscriber_only":
        return GateResult(
            False, result.short_side,
            "members-only video: requires a paid channel membership — never retryable, skip it",
        )
    return result


def pre_gate_url(url: str) -> GateResult:
    """Convenience: fetch raw info via vendored downloader and run the source gate."""
    # Lazy import defers the yt-dlp import until this helper is actually used.
    from core.downloader import VideoDownloader
    try:
        info = VideoDownloader().get_raw_info(url)
    except Exception as exc:
        # Members-only videos die at info extraction ("Failed to get raw video
        # info"). Surfacing them as 500 would make every scheduler treat them
        # as a transient pipeline problem and resubmit forever (this loop ran
        # daily on AkF13ihTTIY). A permanent rejection must look like the
        # other permanent rejections: a 422 the caller records as skipped.
        if "members-only content" in str(exc):
            return GateResult(
                False, 0,
                "members-only video: requires a paid channel membership — never retryable, skip it",
            )
        raise
    return check_source_meta(info)
