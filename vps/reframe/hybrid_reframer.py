"""Hybrid reframe (spec §5): per-shot decision.
1 face  -> crop window follows the face (static x per shot = median of sampled centers).
>=2 faces -> blurred fill (whole frame visible, nobody cut off).
0 faces -> center crop fallback.
Output is a per-shot ffmpeg filter_complex; audio passes through untouched
(shots are contiguous and cover the whole clip). An optional ASS caption file
is burned into the 9:16 output by appending ass= to the final concat/null chain
(same escaping as vendored core/reframer.py — spec §5 caption burn-in).

Cold open (optional ``timeline``): the clip is rendered as an ordered list of
source spans (core/timeline.py). The shot list is still the one detected on the
raw clip and is intersected with each span, so every frame keeps exactly the
crop / fill decision it had in the contiguous render; only the ORDER of the
frames changes. Audio is then cut the same way (atrim + concat) because a
passthrough is only valid for a contiguous clip. Each span reads its OWN ffmpeg
input ([k:v] / [k:a], the same file opened once per span): with one shared input
the decoder has to run past the whole clip body to reach the cold open, and the
body's raw frames pile up in memory in front of concat (2-4 GB, OOM-killed live).

Known limitation: build_filter_complex assumes a 1080p LANDSCAPE source
(src_h=1080) for its crop-width math — the pipeline gate (Task 3) guarantees
short side >= 1080 for the landscape path, which is the only caller today.
Portrait sources would need their own crop geometry and are not handled here."""
import os
from statistics import median

from core.utils import logger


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


def _caption_filter(caption_file, fontsdir=None) -> str:
    """`ass=` fragment appended to the final video chain, or '' without captions.

    Path escaping copied verbatim from vendored core/reframer.py (:93 / :307):
    backslashes become forward slashes and colons are escaped for the filtergraph.
    fontsdir: extra font directory for libass (the topic sticker's font); only
    passed when given, so the caption-only graph is unchanged.
    """
    if caption_file and os.path.exists(caption_file):
        escaped_caption = caption_file.replace("\\", "/").replace(":", "\\:")
        if fontsdir and os.path.isdir(fontsdir):
            escaped_fonts = fontsdir.replace("\\", "/").replace(":", "\\:")
            return f",ass='{escaped_caption}':fontsdir='{escaped_fonts}'"
        return f",ass='{escaped_caption}'"
    return ""


def _timeline_pieces(modes: list, timeline) -> list:
    """Shots x spans -> [(mode, start, end, input index)] in output order: one
    ffmpeg input per span. A piece shorter than 20 ms carries no frame and is
    skipped."""
    pieces = []
    for k, (span_start, span_end) in enumerate(timeline):
        for m in modes:
            start, end = max(float(span_start), m["start"]), min(float(span_end), m["end"])
            if end - start > 0.02:
                pieces.append((m, start, end, k))
    return pieces


def _audio_out_label(timeline, has_audio: bool = True) -> str:
    """What -map takes for audio: the span-cut [aout], or the usual optional
    passthrough when the clip is rendered contiguous."""
    return "[aout]" if (timeline and has_audio) else "0:a?"


def build_filter_complex(modes: list, out_w: int = 1080, out_h: int = 1920,
                         caption_file: str = None, timeline=None, has_audio: bool = True,
                         fontsdir: str = None) -> tuple:
    """Build one filter_complex string + final label.
    Source is assumed 1080p landscape (gate guarantees short side >= 1080).
    Crop segments use the 9:16 crop width at source height.

    caption_file: optional ASS subtitle path — burned into the 9:16 output by
    appending ass= AFTER the final concat/null step (captions render over the
    already-normalized [vout] chain, so they follow the crop/fill geometry).

    timeline: optional [(src_start, src_end), ...] source spans in output
    order. Without it the graph is the contiguous per-shot one and audio stays
    a passthrough; with it the audio is cut to the same spans and leaves as
    [aout] (see _audio_out_label), and span k reads ffmpeg input k — the
    command must open the source len(timeline) times (_build_ffmpeg_cmd)."""
    src_h = 1080
    crop_w = _crop_width(src_h, out_w, out_h)
    spans = [(float(s), float(e)) for s, e in (timeline or [])]
    segments = _timeline_pieces(modes, spans) if spans else [(m, m["start"], m["end"], 0) for m in modes]
    parts = []
    labels = []
    for i, (m, s, e, k) in enumerate(segments):
        if m["mode"] == "crop":
            parts.append(
                f"[{k}:v]trim=start={s}:end={e},setpts=PTS-STARTPTS,"
                f"crop={crop_w}:{src_h}:{m['crop_x']}:0,scale={out_w}:{out_h},setsar=1[c{i}]"
            )
            labels.append(f"[c{i}]")
        else:
            parts.append(
                f"[{k}:v]trim=start={s}:end={e},setpts=PTS-STARTPTS,split[b{i}][f{i}]"
            )
            parts.append(
                f"[b{i}]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
                f"crop={out_w}:{out_h},boxblur=20:2[bb{i}]"
            )
            parts.append(f"[f{i}]scale={out_w}:-2[fs{i}]")
            parts.append(f"[bb{i}][fs{i}]overlay=0:(H-h)/2,setsar=1[fl{i}]")
            labels.append(f"[fl{i}]")
    graph = ";".join(parts)
    n = len(segments)
    if n == 1:
        graph += f";{labels[0]}null"
    else:
        graph += ";" + "".join(labels) + f"concat=n={n}:v=1:a=0"
    # Caption burn-in rides on the final VIDEO chain: concat/null -> ass -> [vout]
    graph += _caption_filter(caption_file, fontsdir) + "[vout]"
    if spans and has_audio:
        # Audio must follow the video's cuts; each span starts at output time 0.
        # Appended after the video chain (it is its own chain, -> [aout]).
        for i, (s, e) in enumerate(spans):
            graph += f";[{i}:a]atrim=start={s:.6f}:end={e:.6f},asetpts=PTS-STARTPTS[a{i}]"
        graph += ";" + "".join(f"[a{i}]" for i in range(len(spans))) + f"concat=n={len(spans)}:v=0:a=1[aout]"
    return graph, "[vout]"


def _build_ffmpeg_cmd(video_path: str, out_path: str, graph: str, vout: str,
                      audio: str = "0:a?", inputs: int = 1) -> list:
    """Pure cmd builder (video out label + audio map) so the encoding/audio
    plan is pinnable in tests without running ffmpeg. inputs: how many times
    the source is opened (one per timeline span)."""
    return [
        "ffmpeg", "-y", *(["-i", video_path] * inputs),
        "-filter_complex", graph,
        "-map", vout, "-map", audio,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", out_path,
    ]


def _has_audio_stream(video_path: str) -> bool:
    """False only when ffprobe positively reports no audio stream; a failed
    probe keeps the old optional-audio behaviour."""
    import subprocess
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
             "-of", "csv=p=0", video_path],
            capture_output=True, text=True, timeout=60)
    except Exception:
        return True
    if out.returncode != 0:
        return True
    return bool(out.stdout.strip())


def reframe_clip(video_path: str, out_path: str, modes: list, out_w: int = 1080,
                 out_h: int = 1920, caption_file: str = None, timeline=None,
                 fontsdir: str = None) -> bool:
    """Run the ffmpeg reframe. Returns True on success.

    caption_file (ASS) is burned into the 9:16 output when provided and present
    on disk; a missing file silently falls back to caption-free output (root's
    caption_file-if-exists behavior).

    timeline: optional [(src_start, src_end), ...] source spans in output order
    (core/timeline.py). A source without an audio stream is rendered video-only."""
    import subprocess
    has_audio = _has_audio_stream(video_path) if timeline else True
    graph, vout = build_filter_complex(modes, out_w, out_h, caption_file=caption_file,
                                       timeline=timeline, has_audio=has_audio, fontsdir=fontsdir)
    cmd = _build_ffmpeg_cmd(video_path, out_path, graph, vout,
                            audio=_audio_out_label(timeline, has_audio),
                            inputs=len(timeline) if timeline else 1)
    result = subprocess.run(cmd, capture_output=True)
    if result.returncode == 0:
        return True
    # rc -9 = killed from outside, on the VPS that is the container's OOM killer.
    tail = (getattr(result, "stderr", None) or b"")[-600:].decode("utf-8", "replace")
    logger.error(f"ffmpeg reframe failed (rc={result.returncode}) for {out_path}: {tail}")
    # A half-written mp4 must not be picked up by the composer as a clip.
    if os.path.exists(out_path):
        os.remove(out_path)
    return False
