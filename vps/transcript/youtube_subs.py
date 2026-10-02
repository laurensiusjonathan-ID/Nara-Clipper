"""Fetch YouTube subtitle tracks (manual + auto json3) and map them to the
Whisper transcript.json schema used by the pipeline."""
import json
import os
from typing import Optional

FIXTURE_LANGUAGE_DEFAULT = "id"


def parse_json3(data: dict, language: str = FIXTURE_LANGUAGE_DEFAULT) -> dict:
    """Map a YouTube json3 auto-caption payload to the Whisper transcript schema.

    json3: events[] each with tStartMs, dDurationMs, segs[] with utf8 + tOffsetMs.
    Word end times default to the next word's start (or event end for the last word).
    Events with aAppend (scrolling append markers) are skipped.
    """
    segments = []
    for ev in data.get("events", []):
        if ev.get("aAppend"):
            continue
        segs = ev.get("segs") or []
        start_s = ev.get("tStartMs", 0) / 1000.0
        end_s = start_s + ev.get("dDurationMs", 0) / 1000.0
        # Pre-filter to segs with non-empty text BEFORE the boundary pass so a
        # word's end comes from the next real word's tOffsetMs, skipping
        # whitespace-only segs (e.g. the " " separator between words).
        clean = []
        for sg in segs:
            text = (sg.get("utf8") or "").strip()
            if not text:
                continue
            clean.append((text, sg.get("tOffsetMs", 0), "tOffsetMs" in sg))
        words = []
        for i, (text, off_ms, has_off) in enumerate(clean):
            w_start = start_s + off_ms / 1000.0
            nxt = clean[i + 1] if i + 1 < len(clean) else None
            w_end = (start_s + nxt[1] / 1000.0) if nxt and nxt[2] else end_s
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
