"""A clip as an ordered list of source spans (pure functions, no I/O).

A clip used to be one window of the episode. A cold open makes it two: the
strongest self-contained line plays first, then the whole clip — so the payoff
sits at both ends and the short loops into itself.

    timeline = [{"src_start": 941.20, "src_end": 947.90, "role": "cold_open"},
                {"src_start": 876.40, "src_end": 983.00, "role": "body"}]

``clip["start"]`` / ``clip["end"]`` keep describing the body, so metadata,
dedupe and history stay comparable. The timeline is on the EPISODE clock
(same as start/end, word timings and the captions); job_flow converts it to
the extracted clip's own clock right before the render
(``_finalize_opening``), where every cut is snapped to the frame grid.
"""
import math
from typing import Dict, List, Optional, Sequence, Tuple

from content_map import is_sentence_start

DEFAULTS: Dict = {
    "min_sec": 3.0,          # shorter is not a line
    "max_sec": 8.0,          # longer is not a hook (and is never cut mid-sentence)
    "max_tolerance_s": 0.5,  # auto-sub "words" span syllables, so word snapping overshoots
    "lead_in_s": 0.10,       # room before the first word so its attack is not clipped
    "tail_s": 0.12,          # room after the last word
    "fallback_min_words": 4, # the last sentence is only a fallback hook when it says something
    "pause_s": 0.35,
}


def _to_float(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _clamp_cold_open(clip: Dict, cold, words: Sequence[Dict], cfg: Dict):
    """Cold-open [start, end] on word boundaries inside the clip, or None."""
    body_start, body_end = _to_float(clip.get('start')), _to_float(clip.get('end'))
    a, b = _to_float(cold.get('start')), _to_float(cold.get('end'))
    if None in (body_start, body_end, a, b):
        return None
    a, b = max(a, body_start), min(b, body_end)
    if words:
        k = next((i for i, w in enumerate(words) if w['end'] > a), None)
        j = next((i for i in range(len(words) - 1, -1, -1) if words[i]['start'] < b), None)
        if k is None or j is None or j < k:
            return None
        # Never swallow the neighbour's last / first phoneme: take at most
        # half of the gap around the line.
        gap_before = words[k]['start'] - words[k - 1]['end'] if k > 0 else None
        gap_after = words[j + 1]['start'] - words[j]['end'] if j + 1 < len(words) else None
        a = words[k]['start'] - min(cfg['lead_in_s'], gap_before / 2 if gap_before is not None
                                    else cfg['lead_in_s'])
        b = words[j]['end'] + min(cfg['tail_s'], gap_after / 2 if gap_after is not None
                                  else cfg['tail_s'])
    else:
        a, b = a - cfg['lead_in_s'], b + cfg['tail_s']
    a, b = max(a, body_start), min(b, body_end)
    # Auto-sub "word" events span syllables ("mem" measured 1.3 s live), so the
    # word-snapped window can overshoot max_sec by a syllable's length — 8.12 s
    # vs the 8.0 cap once silently cost a clip its hook. A small overshoot is
    # still a line; anything beyond the tolerance is genuinely too long.
    if not cfg['min_sec'] <= b - a <= cfg['max_sec'] + cfg['max_tolerance_s']:
        return None
    if a <= body_start + 0.01:       # the clip already opens with this line
        return None
    return round(a, 3), round(b, 3)


def last_sentence_cold_open(clip: Dict, words: Sequence[Dict], cfg: Dict = None) -> Optional[Dict]:
    """Fallback hook when the LLM gave none: the clip's last sentence, when it
    is a complete sentence of a few words that fits the cold-open length."""
    c = {**DEFAULTS, **(cfg or {})}
    start, end = _to_float(clip.get('start')), _to_float(clip.get('end'))
    if start is None or end is None or not words:
        return None
    inside = [i for i, w in enumerate(words) if start <= w['start'] < end]
    if len(inside) < c['fallback_min_words']:
        return None
    k = inside[-1]
    while k > inside[0] and not is_sentence_start(words, k, c['pause_s']):
        k -= 1
    if inside[-1] - k + 1 < c['fallback_min_words']:
        return None
    a, b = words[k]['start'], min(words[inside[-1]]['end'], end)
    if b - a > c['max_sec']:
        return None
    return {"start": a, "end": b, "text": ' '.join(w['text'] for w in words[k:inside[-1] + 1]),
            "source": "last_sentence"}


def build_timeline(clip: Dict, words: Sequence[Dict] = None, cfg: Dict = None,
                   fallback_last_sentence: bool = True) -> Optional[List[Dict]]:
    """[cold_open span, body span], or None when the clip stays contiguous
    (no usable cold open, or the cold open is the clip's own opening)."""
    c = {**DEFAULTS, **(cfg or {})}
    body_start, body_end = _to_float(clip.get('start')), _to_float(clip.get('end'))
    if body_start is None or body_end is None or body_end <= body_start:
        return None
    cold = clip.get('cold_open')
    if not isinstance(cold, dict) and fallback_last_sentence:
        cold = last_sentence_cold_open(clip, words or [], c)
    if not isinstance(cold, dict):
        return None
    window = _clamp_cold_open(clip, cold, words or [], c)
    if window is None:
        return None
    return [
        {"src_start": window[0], "src_end": window[1], "role": "cold_open", "text": cold.get('text', '')},
        {"src_start": body_start, "src_end": body_end, "role": "body"},
    ]


def spans(timeline: Sequence[Dict]) -> List[Tuple[float, float]]:
    """[(src_start, src_end), ...] in output order."""
    return [(float(s['src_start']), float(s['src_end'])) for s in timeline or []]


def output_duration(timeline: Sequence[Dict]) -> float:
    return round(sum(e - s for s, e in spans(timeline)), 3)


def map_time(timeline: Sequence[Dict], t_src: float) -> Optional[float]:
    """Episode-relative source time -> output time; None outside every span."""
    offset = 0.0
    for s, e in spans(timeline):
        if s <= t_src < e:
            return offset + (t_src - s)
        offset += e - s
    return None


def next_word_onset(words: Sequence[Dict], t: float, max_s: float,
                    sentence_only: bool = False) -> Optional[float]:
    """Start of the first word at or after t within max_s (frame-0 check
    nudge); with sentence_only only a word that starts a sentence counts."""
    for k, w in enumerate(words or []):
        if w['start'] < t:
            continue
        if w['start'] > t + max_s:
            return None
        if not sentence_only or is_sentence_start(words, k, DEFAULTS['pause_s']):
            return w['start']
    return None


def frame_index(t: float, fps: float, origin: float = 0.0) -> Optional[int]:
    """Index of the first frame shown at or after t; None without a usable fps.

    The frames of a clip sit at ``origin + k / fps`` on the timeline the
    trim/atrim filters cut on (ffmpeg numbers time from the earliest stream,
    which is usually — but not always — the video stream)."""
    if not fps or not math.isfinite(fps) or fps <= 0:
        return None
    return max(0, math.ceil((t - origin) * fps - 1e-6))


def snap_to_frames(timeline: Sequence[Dict], fps: float, origin: float = 0.0) -> List[Dict]:
    """Move every cut point onto the video's frame grid (``origin + k/fps``)
    so that each span's video (N frames) and its audio (atrim) last exactly
    the same time — no A/V drift at the cut. The final end is left alone (it
    is the clip's own end)."""
    out = [dict(s) for s in timeline or []]
    if len(out) < 2 or not fps or not math.isfinite(fps) or fps <= 0:
        return out
    frame = 1.0 / fps
    eps = 2e-6   # inside the filter's microsecond resolution, below one frame

    def grid(t: float) -> float:
        """Just before the first frame shown at or after t."""
        k = math.ceil((t - origin) / frame - 1e-6)
        return max(0.0, origin + k * frame - eps)

    for i, span in enumerate(out):
        span['src_start'] = round(grid(span['src_start']), 6)
        if i < len(out) - 1:
            span['src_end'] = round(grid(span['src_end']), 6)
        if span['src_end'] - span['src_start'] <= 0.02:
            return [dict(s) for s in timeline]     # a span collapsed: keep the unsnapped cuts
    return out
