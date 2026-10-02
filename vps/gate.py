"""Mandatory 1080p source quality gate (spec §6).
Pre-download: judge yt-dlp info dict. Post-download: judge the actual file via ffprobe."""
import json
import subprocess
from dataclasses import dataclass

import config


@dataclass
class GateResult:
    ok: bool
    short_side: int
    reason: str


def _short_side(width: int, height: int) -> int:
    return min(width, height)


def check_resolution_meta(info: dict, min_short_side: int = None) -> GateResult:
    """Judge a yt-dlp info dict (from get_video_info / dump_single_json)."""
    limit = min_short_side or config.VPS_MIN_SOURCE_SHORT_SIDE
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


def check_resolution_file(path: str, min_short_side: int = None) -> GateResult:
    """Judge the downloaded file via ffprobe (authoritative post-download check)."""
    limit = min_short_side or config.VPS_MIN_SOURCE_SHORT_SIDE
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "json", path,
    ]
    out = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE).communicate()[0]
    streams = json.loads(out.decode("utf-8") or "{}").get("streams", [])
    if not streams:
        return GateResult(False, 0, "ffprobe found no video stream")
    w, h = streams[0].get("width", 0), streams[0].get("height", 0)
    side = _short_side(w, h)
    if side < limit:
        return GateResult(False, side, f"Downloaded file is {w}x{h} (short side {side} < {limit})")
    return GateResult(True, side, f"OK: {w}x{h}")


def pre_gate_url(url: str) -> GateResult:
    """Convenience: fetch info via vendored downloader and run the pre-gate."""
    from core.downloader import VideoDownloader
    info = VideoDownloader().get_video_info(url)
    return check_resolution_meta(info)
