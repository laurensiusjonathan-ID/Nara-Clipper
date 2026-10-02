"""Fetch YouTube subtitle tracks (manual + auto json3) and map them to the
Whisper transcript.json schema used by the pipeline."""
import json
import os
from typing import Optional

import yt_dlp

FIXTURE_LANGUAGE_DEFAULT = "id"


def parse_json3(data: dict, language: str = FIXTURE_LANGUAGE_DEFAULT) -> dict:
    """Map a YouTube json3 auto-caption payload to the Whisper transcript schema.

    json3: events[] each with tStartMs, dDurationMs, segs[] with utf8 + tOffsetMs.
    Word end times default to the next word's start (or event end for the last
    word, clamped to the next event's start: dDurationMs includes rolling-window
    display time, so the raw event end can overshoot the next event).
    Events with aAppend (scrolling append markers) are skipped.
    """
    events = [ev for ev in data.get("events", []) if not ev.get("aAppend")]
    segments = []
    for j, ev in enumerate(events):
        segs = ev.get("segs") or []
        start_s = (ev.get("tStartMs") or 0) / 1000.0
        end_s = start_s + (ev.get("dDurationMs") or 0) / 1000.0
        next_start_s = ((events[j + 1].get("tStartMs") or 0) / 1000.0
                        if j + 1 < len(events) else None)
        # Pre-filter to segs with non-empty text BEFORE the boundary pass so a
        # word's end comes from the next real word's tOffsetMs, skipping
        # whitespace-only segs (e.g. the " " separator between words).
        clean = []
        for sg in segs:
            text = (sg.get("utf8") or "").strip()
            if not text:
                continue
            clean.append((text, (sg.get("tOffsetMs") or 0), "tOffsetMs" in sg))
        words = []
        for i, (text, off_ms, has_off) in enumerate(clean):
            w_start = start_s + off_ms / 1000.0
            nxt = clean[i + 1] if i + 1 < len(clean) else None
            w_end = (start_s + nxt[1] / 1000.0) if nxt and nxt[2] else end_s
            if nxt is None and next_start_s is not None:
                # Last real word of the event: clamp rolling-window overshoot.
                w_end = min(w_end, next_start_s)
            words.append({"word": text, "start": round(w_start, 3), "end": round(w_end, 3), "probability": 1.0})
        if not words:
            continue
        segments.append({
            "id": len(segments),
            "start": round(start_s, 3),
            "end": round(end_s, 3),
            "text": " ".join(w["word"] for w in words),
            "words": words,
        })
    return {
        "text": " ".join(s["text"] for s in segments),
        "language": language,
        "segments": segments,
        "source": "youtube_subs",
    }


def _read_subtitle_file(dest_dir: str, video_id: str) -> Optional[dict]:
    """Look for a downloaded json3 subtitle file and parse it. Returns None if absent."""
    for root, _dirs, files in os.walk(dest_dir):
        for name in files:
            if name.startswith(video_id) and name.endswith(".json3"):
                with open(os.path.join(root, name), encoding="utf-8") as f:
                    return parse_json3(json.load(f))
    return None


def fetch_subtitles(url: str, dest_dir: str, language: str = FIXTURE_LANGUAGE_DEFAULT,
                    cookiefile: Optional[str] = None) -> Optional[dict]:
    """Download manual+auto subtitles (json3) for `url` into dest_dir.

    Returns transcript dict, or None when the video has no usable subtitle track.
    """
    os.makedirs(dest_dir, exist_ok=True)
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": [language, f"{language}-*", "en"],
        "subtitlesformat": "json3/best",
        "outtmpl": os.path.join(dest_dir, "%(id)s.%(ext)s"),
    }
    if cookiefile and os.path.exists(cookiefile):
        opts["cookiefile"] = cookiefile
    # YoutubeDL is a context manager, but it is constructed/closed explicitly
    # (guarded: older yt-dlp versions lack close()).
    ydl = yt_dlp.YoutubeDL(opts)
    try:
        info = ydl.extract_info(url, download=True)
    finally:
        close = getattr(ydl, "close", None)
        if callable(close):
            close()
    video_id = info.get("id")
    return _read_subtitle_file(dest_dir, video_id)
