"""Hybrid reframe (spec §5): per-shot decision.
1 face  -> crop window follows the face (static x per shot = median of sampled centers).
>=2 faces -> blurred fill (whole frame visible, nobody cut off).
0 faces -> center crop fallback.
Output is a per-shot ffmpeg filter_complex; audio passes through untouched
(shots are contiguous and cover the whole clip). An optional ASS caption file
is burned into the 9:16 output by appending ass= to the final concat/null chain
(same escaping as vendored core/reframer.py — spec §5 caption burn-in).

Known limitation: build_filter_complex assumes a 1080p LANDSCAPE source
(src_h=1080) for its crop-width math — the pipeline gate (Task 3) guarantees
short side >= 1080 for the landscape path, which is the only caller today.
Portrait sources would need their own crop geometry and are not handled here."""
import os
from statistics import median


def _crop_width(src_h: int, out_w: int, out_h: int) -> int:
    """9:16 crop width for the source height, rounded and forced even (yuv420p)."""
    w = int(round(out_w * src_h / out_h))
    return w + 1 if w % 2 else w


def decide_shot_modes(samples: list, shots: list, out_w: int = 1080, out_h: int = 1920,
                      src_w: int = 1920, src_h: int = 1080) -> list:
    """shots: [(start_s, end_s)]. Returns [{mode, crop_x?, start, end}]."""
    crop_w = _crop_width(src_h, out_w, out_h)
    max_x = src_w - crop_w
    modes = []
    for (s, e) in shots:
        in_shot = [x for x in samples if s <= x["t"] < e]
        crop_centers = [cx for x in in_shot if x["n"] == 1 for cx in x["cx"]]
        multi = any(x["n"] >= 2 for x in in_shot)
        if multi:
            modes.append({"mode": "fill", "start": s, "end": e})
            continue
        if crop_centers:
            cx = median(crop_centers)
        else:
            cx = 0.5  # no faces seen: center crop
        x = int(min(max(cx * src_w - crop_w / 2, 0), max_x))
        modes.append({"mode": "crop", "crop_x": x, "start": s, "end": e})
    return modes


def _caption_filter(caption_file) -> str:
    """`ass=` fragment appended to the final video chain, or '' without captions.

    Path escaping copied verbatim from vendored core/reframer.py (:93 / :307):
    backslashes become forward slashes and colons are escaped for the filtergraph.
    """
    if caption_file and os.path.exists(caption_file):
        escaped_caption = caption_file.replace("\\", "/").replace(":", "\\:")
        return f",ass='{escaped_caption}'"
    return ""


def build_filter_complex(modes: list, out_w: int = 1080, out_h: int = 1920,
                         caption_file: str = None) -> tuple:
    """Build one filter_complex string + final label.
    Source is assumed 1080p landscape (gate guarantees short side >= 1080).
    Crop segments use the 9:16 crop width at source height.

    caption_file: optional ASS subtitle path — burned into the 9:16 output by
    appending ass= AFTER the final concat/null step (captions render over the
    already-normalized [vout] chain, so they follow the crop/fill geometry)."""
    src_h = 1080
    crop_w = _crop_width(src_h, out_w, out_h)
    parts = []
    labels = []
    for i, m in enumerate(modes):
        s, e = m["start"], m["end"]
        if m["mode"] == "crop":
            parts.append(
                f"[0:v]trim=start={s}:end={e},setpts=PTS-STARTPTS,"
                f"crop={crop_w}:{src_h}:{m['crop_x']}:0,scale={out_w}:{out_h},setsar=1[c{i}]"
            )
            labels.append(f"[c{i}]")
        else:
            parts.append(
                f"[0:v]trim=start={s}:end={e},setpts=PTS-STARTPTS,split[b{i}][f{i}]"
            )
            parts.append(
                f"[b{i}]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
                f"crop={out_w}:{out_h},boxblur=20:2[bb{i}]"
            )
            parts.append(f"[f{i}]scale={out_w}:-2[fs{i}]")
            parts.append(f"[bb{i}][fs{i}]overlay=0:(H-h)/2,setsar=1[fl{i}]")
            labels.append(f"[fl{i}]")
    graph = ";".join(parts)
    n = len(modes)
    if n == 1:
        graph += f";{labels[0]}null"
    else:
        graph += ";" + "".join(labels) + f"concat=n={n}:v=1:a=0"
    # Caption burn-in rides on the final chain: concat/null output -> ass -> [vout]
    graph += _caption_filter(caption_file) + "[vout]"
    return graph, "[vout]"


def _build_ffmpeg_cmd(video_path: str, out_path: str, graph: str, vout: str) -> list:
    """Pure cmd builder (video out label + optional audio passthrough) so the
    encoding/audio plan is pinnable in tests without running ffmpeg."""
    return [
        "ffmpeg", "-y", "-i", video_path,
        "-filter_complex", graph,
        "-map", vout, "-map", "0:a?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", out_path,
    ]


def reframe_clip(video_path: str, out_path: str, modes: list, out_w: int = 1080,
                 out_h: int = 1920, caption_file: str = None) -> bool:
    """Run the ffmpeg reframe. Returns True on success.

    caption_file (ASS) is burned into the 9:16 output when provided and present
    on disk; a missing file silently falls back to caption-free output (root's
    caption_file-if-exists behavior)."""
    import subprocess
    graph, vout = build_filter_complex(modes, out_w, out_h, caption_file=caption_file)
    cmd = _build_ffmpeg_cmd(video_path, out_path, graph, vout)
    return subprocess.run(cmd, capture_output=True).returncode == 0
