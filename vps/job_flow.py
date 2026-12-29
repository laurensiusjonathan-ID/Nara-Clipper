"""VPS job flow — torch-free orchestration (adapted from root main.py).

Replaces the root GPU pipeline stage by stage:

- TRANSCRIBING: subtitle-first transcript provider (``transcript.provider.get_transcript``)
  replaces ``run_parallel_analysis`` (openai-whisper + YOLO face detection). Speaker
  data uses the LITE path (``core/pipeline_helpers.py:62``): no diarization on VPS.
- ANALYZING: root ``detect_clips`` (main.py:1958) torch-free branch — ``full/clip_generator``
  (vendored verbatim as ``core/clip_generator``) + vendored ``core/clip_scorer``.
  Root's ``full/ai_clip_detector`` is NOT vendored, so the AI branch is not available
  on VPS (documented limitation).
- COMPOSING crop branch: MediaPipe hybrid reframe (``reframe/``) replaces the YOLO
  dynamic-crop + SpeakerFaceMatcher flow. Captions follow root's placement: the ASS
  file is generated from the transcript per clip (root main.py:1774 pattern) and
  burned INTO the 9:16 output by the hybrid reframer; the caption JSON is saved per
  clip via CaptionManager (root main.py:1936-1943 pattern) so the editor routes and
  the /api/reframe flow can reuse it. The scale_to_fit branch is a verbatim root
  copy (``core/reframer`` vendored verbatim from root — torch-free, burns captions).
- Batch mode: the whole VPS job is CPU-bound, so the BatchManager GPU lock — the
  1-concurrent-job knob — is held for the entire job (gpu_lock_callback is invoked
  only after the job settles).

Note: ASS burn-in uses libass fonts available on the host/container; the hormozi
style's "Bebas Neue" falls back to the default font when not installed (same as
root's scale_to_fit path without bundled fonts).
"""
import json
import math
import os
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

import config
import content_map
from core.utils import logger, save_json, load_json
from core import job_manager
from core.clip_generator import ClipGeneratorService
from core.clip_scorer import ClipScorer
from core.clip_extractor import ClipExtractor
from core.clip_composer import ClipComposer
from core.caption_generator import CaptionGenerator
from core.caption_manager import CaptionManager
from core.hook_cover_generator import HookCoverGenerator
from core.ai_clip_detector import AIClipDetector, AIClipDetectionError
from core.downloader import VideoDownloader
from core.reframer import VideoReframer
from core.timeline import (
    build_timeline,
    frame_index,
    next_word_onset,
    output_duration,
    snap_to_frames,
    spans as timeline_spans,
)
from core.pipeline_helpers import (
    get_video_properties,
    ensure_video_in_job_dir,
    build_final_clip_metadata,
)
from transcript.provider import get_transcript
from gate import check_resolution_file
# Aliased import so tests can monkeypatch job_flow.generate_clip_metadata
# (same pattern as get_transcript below).
from metadata_gen import generate_clip_metadata

# In-memory job tracker (root main.py:64). main_pipeline shares this dict so
# update_progress and the routes see the same state.
jobs: Dict[str, Dict] = {}

# Service singletons (root main.py:180-198 pattern)
clip_generator = ClipGeneratorService()
clip_scorer = ClipScorer()
ai_clip_detector = AIClipDetector()
clip_extractor = ClipExtractor()
clip_composer = ClipComposer()
caption_generator = CaptionGenerator()
hook_cover_generator = HookCoverGenerator()
downloader = VideoDownloader()
reframer = VideoReframer()


# ============================================================
# JOB ID + OUTPUT DIR HELPERS (root main.py:209-230)
# ============================================================

def sanitize_for_id(text: str, max_len: int) -> str:
    """Sanitize text for use in job ID (root main.py:209)."""
    clean = ''.join(c for c in text if c.isalnum() or c == ' ')
    clean = ''.join(word.capitalize() for word in clean.split())
    return clean[:max_len] if clean else 'Unknown'


def generate_job_id(channel: str = None, title: str = None) -> str:
    """Generate readable job ID: yyyymmdd-channel-title-shortuuid (root main.py:216).

    ``core/job_manager.create_job`` lazily imports this from ``main_pipeline``
    (vendored-edit #2: the vendored copy's ``from main import generate_job_id``
    is root-only and would ImportError in vps/).
    """
    date_str = datetime.now().strftime('%Y%m%d')
    channel_clean = sanitize_for_id(channel or 'Unknown', max_len=30)
    title_clean = sanitize_for_id(title or 'video', max_len=20)
    short_uuid = uuid.uuid4().hex[:6]
    return f"{date_str}-{channel_clean}-{title_clean}-{short_uuid}"


def get_output_dir_for_job(job_id: str) -> str:
    """Get output directory path for a job based on language (root main.py:225)."""
    job_dir = job_manager.get_job_dir(job_id)
    metadata = load_json(os.path.join(job_dir, 'metadata.json'))
    lang = (metadata.get('whisper_language') or 'id').split('-')[0].lower()
    return os.path.join(config.OUTPUT_DIR, lang, job_id)


# ============================================================
# PROGRESS + FINALIZE HELPERS (root main.py:3059 / 1995 / 282)
# ============================================================

def update_progress(job_id: str, state: str, phase_progress: int, started_at, message: str = None):
    """Update job progress with state machine and ETA calculation (root main.py:3059)."""
    # Calculate overall progress
    overall_progress = job_manager.calculate_overall_progress(state, phase_progress)

    # Calculate ETA
    eta = job_manager.calculate_eta(started_at, overall_progress)

    # Get status message
    if message is None:
        message = config.STATUS_MESSAGES.get(state, '')

    # Update metadata.json
    updates = {
        'state': state,
        'phase_progress': phase_progress,
        'overall_progress': overall_progress,
        'message': message,
        'updated_at': datetime.now().isoformat()
    }

    if eta is not None:
        updates['eta'] = eta

    job_manager.update_job_metadata(job_id, updates)

    # Update in-memory jobs dict
    if job_id in jobs:
        jobs[job_id].update({
            'state': state,
            'phase_progress': phase_progress,
            'overall_progress': overall_progress,
            'progress': overall_progress,  # For backward compatibility
            'message': message,
            'eta': eta
        })

    logger.info(f"Job {job_id}: {state} - {message} (Overall: {overall_progress}%, Phase: {phase_progress}%, ETA: {eta}s)")


def generate_summary_json(output_dir: str, job_id: str, sorted_clips: List[Dict], metadata: Dict):
    """Generate summary.json in output folder (root main.py:282)."""
    created_at = metadata.get('created_at', '')
    completed_at = metadata.get('processing_completed_at', datetime.now().isoformat())

    # Calculate processing duration
    processing_duration = metadata.get('processing_duration_seconds', 0)

    summary = {
        "job_id": job_id,
        "source": metadata.get('source', ''),
        "source_channel": metadata.get('source_channel', ''),
        "language": (metadata.get('whisper_language') or 'id').split('-')[0].lower(),
        "total_clips": len(sorted_clips),
        "processed_at": completed_at,
        "processing_duration_seconds": processing_duration,
        "clips": []
    }

    # Episode zones the clips were chosen in (vps/content_map.py), so the
    # upload log can carry them next to the per-clip fields below.
    if metadata.get('content_map'):
        summary["content_map"] = metadata['content_map']

    for clip in sorted_clips:
        final_id = clip.get('final_clip_id', clip.get('clip_id', 0))
        score = int(clip.get('quality_score', 0) * 100)
        duration = int(clip.get('duration', 0))

        entry = {
            "file": f"clip_{final_id:02d}_score{score}_{duration}s.mp4",
            "score": score,
            "duration": duration,
            "start": clip.get('start', 0),
            "end": clip.get('end', 0)
        }
        # What the opening / ranking decided (present only when it ran).
        for key in ("rank_score", "hook_type", "question_text", "topic_breadth", "keywords",
                    "editor_highlight", "gate", "head_trimmed", "output_duration"):
            if clip.get(key) is not None:
                entry[key] = clip[key]
        if clip.get('cold_open'):
            entry["cold_open"] = {k: clip['cold_open'].get(k) for k in ("start", "end", "text", "source")}
        summary["clips"].append(entry)

    save_json(os.path.join(output_dir, 'summary.json'), summary)
    logger.info(f"Generated summary.json in {output_dir}")


def generate_captions_file(job_id: str, clips: List[Dict], source_info: Dict = None, output_dir: str = None):
    """Generate captions.md with platform metadata (root main.py:1995)."""
    if output_dir is None:
        output_dir = get_output_dir_for_job(job_id)
    os.makedirs(output_dir, exist_ok=True)

    output_path = os.path.join(output_dir, "captions.md")

    # Build markdown content
    lines = []
    lines.append("# Video Captions & Hashtags")
    lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")

    if source_info:
        if source_info.get('title'):
            lines.append(f"Source: {source_info['title']}")
        if source_info.get('url'):
            lines.append(f"URL: {source_info['url']}")
        if source_info.get('language'):
            lines.append(f"Language: {source_info['language']}")

    lines.append("")
    lines.append("---")
    lines.append("")

    # Clips should already be sorted by score, use final_clip_id for display
    for clip in clips:
        final_id = clip.get('final_clip_id', clip.get('clip_id', 0))
        score = int(clip.get('quality_score', 0) * 100)
        duration = int(clip.get('duration', 0))
        lines.append(f"## Clip {final_id:02d} (score: {score}, {duration}s)")
        lines.append("")

        platform_headers = {"youtube": "YouTube Shorts", "tiktok": "TikTok", "instagram": "Instagram Reels"}
        for platform in ("youtube", "tiktok", "instagram"):
            meta = clip.get(platform, {})
            if not meta:
                continue
            lines.append(f"### {platform_headers[platform]}")
            lines.append(f"**Title:** {meta.get('title', 'N/A')}")
            lines.append("**Caption:**")
            lines.append(meta.get('caption', 'N/A'))
            lines.append("")
            hashtags = meta.get('hashtags', [])
            if hashtags:
                lines.append(f"**Hashtags:** {' '.join(f'`{tag}`' for tag in hashtags)}")
            lines.append("")
            lines.append("---")
            lines.append("")

    # Write to file
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))

    logger.info(f"Generated captions file: {output_path}")
    return output_path


# ============================================================
# BOUNDARY SNAP — sentence-natural clip edges (spec: snap-clip-edges)
# ============================================================
# Pure refinement pass over the detector's validated output. The vendored
# detector clamps mathematically (end = start + AI_CLIP_MAX_DURATION, see
# core/ai_clip_detector._validate_clips — READ-ONLY root parity) and happily
# cuts mid-word/mid-sentence; these helpers pull END backward to the nearest
# sentence edge (END never moves forward) and START to the nearest sentence /
# word edge, holding the AI_CLIP_MIN/MAX_DURATION contract.

_TERMINAL_PUNCT = ('.', '!', '?', '…', '。', '！', '？')
# Trailing closing quotes/brackets stripped before the terminal check so
# `"selesai."` still reads as sentence-ending. Deliberately no abbreviation
# logic (out of scope for this pass).
_CLOSING_WRAPPERS = ('"', '”', "'", ')', ']')


def _to_float(value):
    """Finite float(value) or None — transcript timestamps arrive as str in
    some providers, and NaN/inf must never leak into clip boundaries."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _word_text(word) -> str:
    """Word text under either provider key ('word' in whisper json3, 'text'
    elsewhere). Non-string values are ignored: str() of a number could fake a
    terminal '.' match."""
    if not isinstance(word, dict):
        return ''
    for key in ('word', 'text'):
        value = word.get(key)
        if isinstance(value, str) and value:
            return value
    return ''


def _ends_terminal(text) -> bool:
    """True when the text ends a sentence: terminal punctuation (incl. U+2026
    and CJK variants) after stripping trailing whitespace and closing
    quotes/brackets."""
    stripped = str(text or '').strip().rstrip(''.join(_CLOSING_WRAPPERS))
    return stripped.endswith(_TERMINAL_PUNCT)


def _flat_words(transcript_data: Dict) -> List[Dict]:
    """All word timestamps as [{'text', 'start', 'end'}], time-sorted; [] when
    the transcript carries no usable words (missing/unparseable timestamps or
    empty/non-string text — word text is accepted under either provider key)."""
    words = []
    for seg in (transcript_data or {}).get('segments') or []:
        for w in seg.get('words') or []:
            start = _to_float(w.get('start')) if isinstance(w, dict) else None
            end = _to_float(w.get('end')) if isinstance(w, dict) else None
            text = _word_text(w).strip()
            if start is None or end is None or not text:
                continue
            words.append({'text': text, 'start': start, 'end': end})
    words.sort(key=lambda w: (w['start'], w['end']))
    return words


def _sentence_end_candidates(transcript_data: Dict) -> List[float]:
    """Sorted unique times that legitimately END a sentence: a word whose text
    ends with . ! ?, or — fallback for transcripts with bare words[] — the last
    word's end time of a segment whose text ends terminal (the segment end
    itself when it has no words)."""
    times = set()
    for w in _flat_words(transcript_data):
        if _ends_terminal(w['text']):
            times.add(w['end'])
    for seg in (transcript_data or {}).get('segments') or []:
        if not _ends_terminal(seg.get('text')):
            continue
        seg_word_ends = [e for e in (_to_float(w.get('end'))
                                     for w in seg.get('words') or [] if isinstance(w, dict))
                         if e is not None]
        if seg_word_ends:
            times.add(max(seg_word_ends))  # last word by TIME, not list order
        else:
            seg_end = _to_float(seg.get('end'))
            if seg_end is not None:
                times.add(seg_end)
    return sorted(times)


def _sentence_onset_candidates(transcript_data: Dict) -> List[float]:
    """Sorted unique times that legitimately START a sentence: the start of the
    word right after a terminal-punctuated word, or — segment fallback — the
    first word's start of the segment following a terminal-ending segment."""
    times = set()
    words = _flat_words(transcript_data)
    for prev, cur in zip(words, words[1:]):
        if _ends_terminal(prev['text']):
            times.add(cur['start'])
    segments = (transcript_data or {}).get('segments') or []
    # Sort by start time first: json3 document order is not guaranteed to be
    # chronological, and the predecessor must be the temporally previous one.
    ordered = sorted((seg for seg in segments if _to_float(seg.get('start')) is not None),
                     key=lambda seg: _to_float(seg.get('start')))
    for prev_seg, seg in zip(ordered, ordered[1:]):
        if not _ends_terminal(prev_seg.get('text')):
            continue
        seg_starts = [s for s in (_to_float(w.get('start'))
                                  for w in seg.get('words') or [] if isinstance(w, dict))
                      if s is not None]
        if seg_starts:
            times.add(min(seg_starts))  # first word by TIME, not list order
        else:
            seg_start = _to_float(seg.get('start'))
            if seg_start is not None:
                times.add(seg_start)
    return sorted(times)


def _nearest_candidate_at_or_before(candidates: List[float], boundary: float, lookback: float):
    """Latest candidate within [boundary - lookback, boundary]; None when the
    window holds no sentence edge (candidates are sorted ascending)."""
    best = None
    for t in candidates:
        if t > boundary:
            break
        if t >= boundary - lookback:
            best = t
    return best


def _discard_incomplete_word(boundary: float, words: List[Dict]) -> float:
    """A boundary falling inside a word (word.start < b < word.end) pulls back
    to that word's start — an incomplete word is never included in the clip."""
    for w in reversed(words):  # time-sorted: the nearest containing word wins
        if w['start'] < boundary < w['end']:
            return w['start']
    return boundary


def _snap_clip_boundaries(clips: List[Dict], transcript_data: Dict) -> List[Dict]:
    """Pull clip boundaries back to natural sentence edges (pure function, no I/O).

    Runs in detect_clips AFTER the detector's mathematical clamp and BEFORE
    clips.json is written, so both the AI and non-AI branches benefit;
    clips_ai.json keeps the raw pre-snap LLM output as provenance.

    Boundary invariants (spec Boundaries + I/O matrix):
    - END never moves forward. START snaps backward to the nearest sentence
      onset / word start, and stays inside the duration contract
      ``start >= end - AI_CLIP_MAX_DURATION`` — on clips longer than MAX
      (possible on the non-AI branch) that constraint pulls start FORWARD, so
      clips never come out longer than MAX, but "backward-only" is not a
      start-side invariant.
    - END snaps first, START second: a settled end is the upper reference for
      start; the reverse order could exceed MAX.
    - A boundary falling mid-word first drops the incomplete word (boundary ->
      that word's start); sentence-edge candidates are terminal-punctuated
      words, with terminal-ending segments as fallback.
    - End already at a sentence edge (candidate == end) stays untouched.
    - No candidate within VPS_SNAP_END_LOOKBACK_S keeps the (word-dropped)
      end and logs info; start likewise keeps its word-dropped value when no
      sentence onset lies within VPS_SNAP_START_LOOKBACK_S (debug log).
    - Duration floor: a snap that would leave less than AI_CLIP_MIN_DURATION
      clamps the end (partial snap, "snap sepotong"), capped at the original
      hard end — so a clip that was already malformed may stay below MIN.
    - Post-snap disjointness: a snapped start overlapping the previous clip's
      snapped end is pulled forward to that end (warning logged).
    - Transcript without segments leaves boundaries untouched (no-op + log);
      malformed clips are skipped with a warning; this function never raises
      on malformed input.
    """
    segments = (transcript_data or {}).get('segments') or []
    if not clips:
        return clips
    if not segments:
        logger.info("Boundary snap: transcript has no segments; keeping hard clip boundaries")
        return clips

    words = _flat_words(transcript_data)
    end_candidates = _sentence_end_candidates(transcript_data)
    onset_candidates = _sentence_onset_candidates(transcript_data)
    min_dur = float(config.AI_CLIP_MIN_DURATION)
    max_dur = float(config.AI_CLIP_MAX_DURATION)
    end_lookback = float(config.VPS_SNAP_END_LOOKBACK_S)
    start_lookback = float(config.VPS_SNAP_START_LOOKBACK_S)

    for clip in clips:
        start = _to_float(clip.get('start'))
        end = _to_float(clip.get('end'))
        if start is None or end is None or start >= end:
            logger.warning(f"Boundary snap clip {clip.get('clip_id', '?')}: unusable "
                           f"boundaries (start={start}, end={end}); clip skipped")
            continue
        clip_id = clip.get('clip_id', '?')

        # --- END first: drop an incomplete word, then the nearest sentence
        # end at or before that boundary within the lookback window.
        snapped_end = _discard_incomplete_word(end, words)
        candidate = _nearest_candidate_at_or_before(end_candidates, snapped_end, end_lookback)
        if candidate is None:
            logger.info(f"Boundary snap clip {clip_id}: no sentence end within "
                        f"{end_lookback:g}s of {end:.2f}s; keeping end at {snapped_end:.2f}s")
        else:
            snapped_end = candidate

        # --- START second: drop an incomplete word, then the nearest sentence
        # onset at or before it within the (shorter) start lookback.
        snapped_start = _discard_incomplete_word(start, words)
        onset = _nearest_candidate_at_or_before(onset_candidates, snapped_start, start_lookback)
        if onset is not None:
            # An onset can land strictly inside a word (overlapping json3
            # segments) — align it to that word's start, same as the mid-word
            # rule, so the clip never opens mid-word.
            snapped_start = _discard_incomplete_word(onset, words)
        else:
            logger.debug(f"Boundary snap clip {clip_id}: no sentence onset within "
                         f"{start_lookback:g}s of {snapped_start:.2f}s; keeping word-dropped start")

        # Duration contract: never longer than MAX (start >= end - MAX)...
        snapped_start = max(snapped_start, snapped_end - max_dur)
        # ...and never shorter than MIN: clamp the end (partial snap), but
        # never forward past the original hard end.
        if snapped_end - snapped_start < min_dur:
            short_by = snapped_end - snapped_start
            snapped_end = min(snapped_start + min_dur, end)
            logger.warning(
                f"Boundary snap clip {clip_id}: snapped window {short_by:.2f}s < AI_CLIP_MIN "
                f"{min_dur:g}s; end set to {snapped_end:.2f}s (partial snap — capped by the "
                f"hard end, so MIN may not be reached)")

        if snapped_start != start or snapped_end != end:
            clip['start'] = snapped_start
            clip['end'] = snapped_end
            clip['duration'] = snapped_end - snapped_start
            logger.info(f"Boundary snap clip {clip_id}: "
                        f"{start:.2f}-{end:.2f} -> {snapped_start:.2f}-{snapped_end:.2f}s")

    # Disjoint invariant: snaps are per-clip, so a snapped start may still
    # overlap the previous clip's snapped end — pull it forward to that end.
    valid = [(_to_float(c.get('start')), _to_float(c.get('end')), c) for c in clips]
    valid = [v for v in valid if v[0] is not None and v[1] is not None and v[0] < v[1]]
    valid.sort(key=lambda v: v[0])
    prev_end = None
    for start, end, clip in valid:
        clip_id = clip.get('clip_id', '?')
        if prev_end is not None and start < prev_end:
            if prev_end < end:
                clip['start'] = prev_end
                clip['duration'] = end - prev_end
                logger.warning(f"Boundary snap clip {clip_id}: start {start:.2f}s overlaps the "
                               f"previous clip's end {prev_end:.2f}s; start pulled to {prev_end:.2f}s")
            else:
                logger.warning(f"Boundary snap clip {clip_id}: fully overlapped by the previous "
                               f"clip (ends at {end:.2f}s <= previous end {prev_end:.2f}s); left untouched")
        prev_end = _to_float(clip.get('end'))
    return clips


# ============================================================
# CONTENT MAP (vps/content_map.py) — where clipping is allowed
# ============================================================

def build_content_map_for_job(transcript_data: Dict) -> Optional[Dict]:
    """Episode content map, or None when disabled or when the source has
    nothing to skip (short, anchor-less source: source == 'none'). Never raises."""
    if not getattr(config, 'VPS_CONTENT_MAP', True):
        return None
    try:
        cmap = content_map.build_content_map(transcript_data)
    except Exception:
        logger.warning("content map failed; clipping without zone info", exc_info=True)
        return None
    if cmap.get('source') == 'none':
        return None
    logger.info(f"Content map: source={cmap['source']} content_start={cmap['content_start']:.1f}s, "
                f"{len(cmap['promos'])} sponsor window(s), outro={cmap.get('outro_start')}, "
                f"{len(cmap['editor_highlights'])} editor highlight(s)")
    return cmap


def content_map_summary(cmap: Dict) -> Dict:
    """The part of the map worth keeping in job metadata / summary.json."""
    return {
        "source": cmap.get('source'),
        "content_start": round(cmap.get('content_start') or 0.0, 2),
        "promos": [[round(a, 2), round(b, 2)] for a, b in cmap.get('promos') or []],
        "outro_start": cmap.get('outro_start'),
        "editor_highlights": [round(h['t'], 2) for h in cmap.get('editor_highlights') or []],
    }


def _content_start_fallback(transcript_data: Dict, cmap: Dict, language: str = None) -> Dict:
    """No intro anchor matched (source 'default'): one small LLM call decides
    where the conversation starts. The conservative default stays on failure."""
    if not getattr(config, 'VPS_CONTENT_MAP_LLM', True):
        return cmap
    try:
        start = ai_clip_detector.infer_content_start(transcript_data, language=language)
    except Exception as e:
        logger.warning(f"content_start fallback failed: {e}")
        return cmap
    if start is None:
        return cmap
    try:
        return content_map.build_content_map(transcript_data, forced_content_start=start)
    except Exception:
        logger.warning("content map rebuild failed; keeping the default content start", exc_info=True)
        return cmap


def _apply_content_map(clips: List[Dict], cmap: Dict, words: List[Dict]) -> List[Dict]:
    """Clip gate -> head trim -> rank score. Every step is logged and none of
    them may fail a job: on an error the previous clip list wins."""
    original = list(clips)
    if getattr(config, 'VPS_CLIP_GATE', True):
        try:
            clips = content_map.gate_clips(clips, cmap, words=words,
                                           min_duration=float(config.AI_CLIP_MIN_DURATION))
        except Exception:
            logger.warning("clip gate failed; keeping ungated clips", exc_info=True)
            clips = original
    dropped, shifted = [], []
    for clip in original:
        gate = clip.get('gate') or {}
        if gate.get('action') == 'dropped':
            dropped.append(gate.get('reason'))
        elif gate.get('action') == 'shifted':
            shifted.append(gate.get('reason'))
    if dropped or shifted:
        logger.info(f"Clip gate: {len(original)} in -> {len(clips)} kept "
                    f"(shifted: {shifted or 0}, dropped: {dropped or 0})")
    if len(clips) < int(getattr(config, 'AI_CLIP_MIN_COUNT', 0) or 0):
        logger.warning(f"Only {len(clips)} clip(s) left after the gate "
                       f"(AI_CLIP_MIN_COUNT={config.AI_CLIP_MIN_COUNT}); they are NOT backfilled")
    if getattr(config, 'VPS_HEAD_TRIM', True):
        try:
            clips = content_map.trim_clip_heads(clips, words,
                                                min_duration=float(config.AI_CLIP_MIN_DURATION))
        except Exception:
            logger.warning("head trim failed; keeping clip starts", exc_info=True)
    trimmed = [c for c in clips if c.get('head_trimmed')]
    if trimmed:
        logger.info(f"Head trim: {len(trimmed)} clip(s) now start past filler / hand-over words "
                    f"({sum(c['head_trimmed'] for c in trimmed):.1f}s removed in total)")
    try:
        weights = getattr(config, 'CLIP_RANK_WEIGHTS', {}) or {}
        content_map.rank_clips(clips, cmap, viral_weight=weights.get('viral', 0.6),
                               topic_weight=weights.get('topic', 0.4),
                               highlight_bonus=weights.get('editor_highlight_bonus', 8.0))
    except Exception:
        logger.warning("rank score failed; clips keep their viral order", exc_info=True)
    return clips


def _keep_best_clips(clips: List[Dict], limit: int) -> List[Dict]:
    """The `limit` best clips, best first (rank score, else viral / quality
    score); every clip when limit is 0. Runs before the render, so clips nobody
    is going to post cost no CPU time."""
    if limit <= 0 or len(clips) <= limit:
        return clips

    def score(clip):
        for key, scale in (('rank_score', 1), ('viral_score', 1), ('quality_score', 100)):
            if clip.get(key) is not None:
                return float(clip[key]) * scale
        return 0.0

    best = sorted(clips, key=score, reverse=True)[:limit]
    logger.info(f"Keeping the {limit} best of {len(clips)} clips (VPS_MAX_CLIPS)")
    return best


def _record_clip_gate(job_id: str, before: List[Dict], after: List[Dict]) -> None:
    """Gate outcome onto the job metadata (GET /api/jobs/<id> -> 'clip_gate'),
    so the daily skill can report dropped:* counts without opening the job
    folder. Best effort: a missing metadata.json simply skips it."""
    dropped = []
    for clip in before:
        gate = clip.get('gate') or {}
        if gate.get('action') == 'dropped':
            dropped.append(gate.get('reason'))
    try:
        job_manager.update_job_metadata(job_id, {
            'clip_gate': {'selected': len(before), 'kept': len(after), 'dropped': dropped}})
    except Exception:
        logger.debug("clip_gate could not be recorded on the job metadata", exc_info=True)


# ============================================================
# ANALYZING (root main.py:1958, VPS-adapted)
# ============================================================

def detect_clips(job_id: str, job_dir: str, video_path: str, transcript_data: Dict,
                 speaker_data: Dict, video_duration: float, language: str = None,
                 cmap: Dict = None) -> list:
    """Detect clips from the transcript (root main.py:1958, VPS-adapted).

    Branches on ``config.AI_CLIP_DETECTION_ENABLED`` exactly like root
    main.py:1974-1992: the AI branch (vendored core/ai_clip_detector, an LLM
    that picks boundaries, hooks, hook_type and platform metadata in one
    pass — chunked for transcripts over config.AI_CLIP_CHUNK_CHARS) FAILS
    the job on AIClipDetectionError, never silently falling back to the
    rule-based branch. The non-AI branch (transcript-window candidates via
    ``clip_generator`` + optional ``clip_scorer``) stays as the disabled
    fallback.

    After either branch, the boundary-snap refinement pass
    (_snap_clip_boundaries, spec: snap-clip-edges) pulls clip edges back to
    sentence boundaries before clips.json is written — clips_ai.json keeps
    the raw pre-snap values as provenance. Disabled by setting
    config.VPS_BOUNDARY_SNAP falsy (= old behavior).

    cmap (episode content map, vps/content_map.py) then runs on both
    branches: masked transcript + structure header for the LLM, and after
    the snap the clip gate (drop/shift clips out of the montage, intro,
    sponsor inserts and outro), the head trim and the rank score.
    """
    words = _flat_words(transcript_data)
    if cmap is not None and cmap.get('source') == 'default':
        cmap = _content_start_fallback(transcript_data, cmap, language)
        save_json(os.path.join(job_dir, 'content_map.json'), content_map_summary(cmap))

    if config.AI_CLIP_DETECTION_ENABLED:
        try:
            detect_args = {'content_map': cmap} if cmap is not None else {}
            try:
                clips = ai_clip_detector.detect_clips(
                    transcript_data, video_duration, speaker_data, language=language, **detect_args)
            except AIClipDetectionError as e:
                # Usually one malformed JSON answer; the next one is a new draw.
                if 'detected 0 clips' not in str(e):
                    raise
                logger.warning(f"Job {job_id}: {e}; asking the LLM once more")
                clips = ai_clip_detector.detect_clips(
                    transcript_data, video_duration, speaker_data, language=language, **detect_args)
            save_json(os.path.join(job_dir, 'clips_ai.json'), clips)
        except AIClipDetectionError as e:
            logger.error(f"AI clip detection failed for job {job_id}: {e}")
            raise
        logger.info(f"AI clip detection: {len(clips)} clips selected")
    else:
        clips = clip_generator.generate(video_path, transcript_data)
        save_json(os.path.join(job_dir, 'clips_raw.json'), clips)
        logger.info(f"Generated {len(clips)} raw clips")

        if config.CLIP_SCORING_ENABLED:
            clips = clip_scorer.score_and_filter(clips)
            logger.info(f"After scoring: {len(clips)} clips selected")

    if config.VPS_BOUNDARY_SNAP:
        try:
            clips = _snap_clip_boundaries(clips, transcript_data)
        except Exception:
            # The refinement pass must never fail a job on the hot path:
            # raw (clamped) detector output wins, clips.json still gets written.
            logger.warning("boundary snap failed; keeping raw clips", exc_info=True)

    if cmap is not None:
        selected = list(clips)
        clips = _apply_content_map(clips, cmap, words)
        _record_clip_gate(job_id, selected, clips)

    clips = _keep_best_clips(clips, int(getattr(config, 'VPS_MAX_CLIPS', 0) or 0))
    save_json(os.path.join(job_dir, 'clips.json'), clips)
    return clips


# ============================================================
# COMPOSING — HYBRID REFRAME BRIDGE (spec §5)
# ============================================================

def _probe_dims(path: str) -> tuple:
    """ffprobe (width, height) of a video; (0, 0) when probing fails."""
    out = subprocess.Popen(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-of", "json", path],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE).communicate()[0]
    try:
        streams = json.loads(out.decode("utf-8")).get("streams", [])
        return int(streams[0].get("width", 0)), int(streams[0].get("height", 0))
    except (ValueError, IndexError, KeyError, TypeError):
        return 0, 0


def _probe_duration(path: str) -> float:
    """ffprobe container duration in seconds; 0.0 when probing fails."""
    out = subprocess.Popen(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", path],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE).communicate()[0]
    try:
        return float(json.loads(out.decode("utf-8")).get("format", {}).get("duration", 0) or 0)
    except (ValueError, AttributeError, TypeError):
        return 0.0


def _detect_shots(video_path: str) -> list:
    """PySceneDetect shot boundaries within a clip; fallback to one shot.

    Detector chain: AdaptiveDetector first — it catches crossfade-style camera
    changes whose per-frame delta stays under a fixed ContentDetector threshold
    (real case: a Suaraberkelas multi-cam clip returned ZERO scenes at threshold
    27, collapsing 90s of cuts into one "shot" and forcing whole-clip blur
    fill). ContentDetector(27) stays as the second attempt, tried on BOTH an
    empty adaptive result and an adaptive exception; the single-shot fallback
    below is the last resort. The detector that produced the shots is logged
    at INFO.

    The returned shots always cover the WHOLE clip contiguously:
    - scenedetect returns consecutive (start, end) pairs starting at 0; any other
      shape (first start > 0, zero-length scenes, detection failure) falls back to
      a single (0, duration) shot.
    - interior shot ends are forced to the next shot's start (no gaps/overlaps) and
      the final shot end is clamped to the ffprobe duration.

    Raises ValueError when neither scenedetect nor ffprobe yields usable
    boundaries (no shots AND unknown duration) — the reframe graph would have
    nothing to trim, so the job fails with a legible reason instead of running
    an empty/degenerate reframe.
    """
    scene_list = []
    detector_used = None
    try:
        from scenedetect import detect, ContentDetector, AdaptiveDetector
    except Exception as e:
        logger.warning(f"scenedetect import failed on {video_path}: {e}; using single-shot fallback")
    else:
        # Attempt chain per docstring: AdaptiveDetector first — it catches
        # crossfade-style camera changes whose per-frame delta stays under a
        # fixed ContentDetector threshold. An EMPTY result OR an exception
        # retries with ContentDetector(27); the single-shot fallback below is
        # the last resort.
        try:
            scene_list = detect(video_path, AdaptiveDetector()) or []
            detector_used = "adaptive"
        except Exception as e:
            logger.warning(f"AdaptiveDetector failed on {video_path}: {e}; "
                           f"retrying with ContentDetector(27)")
        if not scene_list:
            try:
                scene_list = detect(video_path, ContentDetector(threshold=27.0)) or []
                detector_used = "content"
            except Exception as e:
                logger.warning(f"ContentDetector failed on {video_path}: {e}; "
                               f"using single-shot fallback")
        try:
            shots = [(s[0].get_seconds(), s[1].get_seconds()) for s in scene_list]
        except Exception as e:
            logger.warning(f"scenedetect output malformed on {video_path}: {e}; "
                           f"using single-shot fallback")
            shots = []

    if shots and detector_used:
        logger.info(f"scenedetect {detector_used} detector: {len(shots)} shot(s) in {video_path}")

    duration = _probe_duration(video_path)
    shots = [(float(s), float(e)) for (s, e) in shots if float(e) > float(s)]

    if shots and shots[0][0] <= 0.05:
        # Force contiguity: each shot ends exactly where the next one begins.
        fixed = [[s, e] for (s, e) in shots]
        for i in range(len(fixed) - 1):
            fixed[i][1] = fixed[i + 1][0]
        if duration > 0:
            fixed[-1][1] = duration  # clamp (or extend) the final end to the real duration
        shots = [(s, e) for (s, e) in fixed if e > s]
    elif duration > 0:
        # No usable scenedetect output (failed, empty, or first scene not at 0):
        # single shot covering the whole clip.
        shots = [(0.0, duration)]
    else:
        # Misshapen scenedetect output and no duration: unusable either way.
        shots = []

    if not shots:
        logger.error(f"Could not determine shot boundaries or duration for {video_path}")
        raise ValueError(f"could not determine shot boundaries or duration for {video_path}")
    return shots


def _generate_clip_caption(job_id: str, clip: Dict, transcript_data: Dict, job_dir: str,
                           reframe_mode: str = "crop", language: str = None,
                           timeline: List = None, sticker: str = None) -> str:
    """Generate the clip's ASS caption + per-clip caption JSON (spec §5 burn-in).

    Mirrors root's placement — the ASS is generated BEFORE COMPOSING burns it:
    - ASS: job_dir/clips/clip_{id:02d}_caption.ass, built from the FULL transcript
      with clip_start/clip_end (generate_captions filters and rebases timings to
      the extracted clip's 0-based timeline) — root main.py:1774 pattern.
    - JSON: captions/clip_{id:02d}_caption.json via CaptionManager (root
      main.py:1936-1943 pattern) for the editor routes and the /api/reframe flow.

    timeline (cold open, core/timeline.py) rebases the words through the
    spans; sticker is the frame-0 topic box. Both are passed only when set, so
    a contiguous clip goes through the exact call it always did.

    Returns the ASS path, or '' when generation fails — the reframe then proceeds
    caption-free (root passes caption_file only when the file exists).
    """
    clip_id = clip.get('clip_id', 1)
    clips_dir = os.path.join(job_dir, "clips")
    os.makedirs(clips_dir, exist_ok=True)
    caption_path = os.path.join(clips_dir, f"clip_{clip_id:02d}_caption.ass")

    try:
        target_width, target_height = config.VIDEO_FORMATS["9:16"]
        opening = {}
        if timeline:
            opening['timeline'] = timeline
        if sticker:
            opening['sticker'] = sticker
        caption_generator.generate_captions(
            transcript=transcript_data,
            output_path=caption_path,
            video_width=target_width,
            video_height=target_height,
            style=config.CAPTION_STYLE,
            clip_start=clip['start'],
            clip_end=clip['end'],
            reframe_mode=reframe_mode,
            language=language,
            **opening
        )
    except Exception as e:
        logger.error(f"Clip {clip_id}: caption generation failed: {e}")
        return ''

    # Caption JSON for the editor routes + /api/reframe flow (root main.py:1936 pattern)
    try:
        caption_manager = CaptionManager()
        caption_data = caption_manager.extract_caption_for_clip(transcript_data, clip['start'], clip['end'])
        caption_manager.save_caption(job_id, clip_id, caption_data['segments'], edited=False)
    except Exception as e:
        logger.warning(f"Clip {clip_id}: caption JSON save failed: {e}")

    return caption_path


def reframe_clip_hybrid(job_id: str, clip: dict, video_path: str, job_dir: str,
                        caption_file: str = None, timeline: List = None,
                        fontsdir: str = None) -> dict:
    """MediaPipe hybrid reframe for one clip (spec §5). Replaces YOLO/speaker flow.

    caption_file (ASS, clip-relative timings) is burned into the 9:16 output when
    provided and present — root burns captions during reframe (main.py:1786-1795).

    timeline ([(src_start, src_end), ...], core/timeline.py) renders the clip
    as an ordered list of spans (cold open). Faces and shots are sampled and
    decided ONCE on the raw clip exactly as before, so every frame keeps its
    crop / fill decision; only the frame order and the audio cuts follow the
    spans. fontsdir is only needed for the topic sticker's font."""
    from reframe.face_sampler import sample_faces
    from reframe.hybrid_reframer import decide_shot_modes
    from reframe.hybrid_reframer import reframe_clip as ffmpeg_reframe

    raw_path = clip.get("file_16x9")
    if not raw_path or not os.path.exists(raw_path):
        logger.error(f"Job {job_id} clip {clip.get('clip_id', 1)}: no extracted 16x9 file, skipping reframe")
        clip["file_9x16"] = None
        return clip

    out_dir = os.path.join(job_dir, "clips")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"clip_{clip.get('clip_id', 1)}_9x16.mp4")

    src_w, src_h = _probe_dims(raw_path)
    if not src_w or not src_h:
        logger.warning(f"Job {job_id}: ffprobe could not read dimensions; assuming 1920x1080")
        src_w, src_h = 1920, 1080

    samples = sample_faces(raw_path, sample_fps=config.VPS_FACE_SAMPLE_FPS)
    shots = _detect_shots(raw_path)
    modes = decide_shot_modes(samples, shots, src_w=src_w, src_h=src_h)
    logger.info(f"Job {job_id} clip {clip.get('clip_id', 1)}: {len(shots)} shot(s), "
                f"modes={[m['mode'] for m in modes]}, captions={'yes' if caption_file else 'no'}"
                + (f", {len(timeline)} span(s) (cold open)" if timeline else ""))
    opening = {}
    if timeline:
        opening['timeline'] = timeline
    if fontsdir:
        opening['fontsdir'] = fontsdir
    ok = ffmpeg_reframe(raw_path, out_path, modes, caption_file=caption_file, **opening)
    clip["file_9x16"] = out_path if ok else None
    clip["reframe_modes"] = modes
    if not ok:
        logger.error(f"Job {job_id} clip {clip.get('clip_id', 1)}: hybrid reframe failed")
    return clip


# ============================================================
# OPENING — cold open + topic sticker (core/timeline.py)
# ============================================================

def _sticker_text(clip: Dict) -> Optional[str]:
    """Frame-0 topic sticker: the viewer's question the LLM wrote
    (question_text), else the clip's hook when it is short enough.
    None when the sticker is off or there is no short text."""
    if not getattr(config, 'VPS_TOPIC_STICKER', True):
        return None
    for key in ('question_text', 'text'):
        value = ' '.join(str((clip or {}).get(key) or '').split())
        if value and len(value.split()) <= 8:
            return value
    return None


def _probe_video_clock(path: str) -> tuple:
    """(fps, origin) of the first video stream; (0.0, 0.0) when probing fails.

    The trim/atrim filters cut on ffmpeg's own timeline, where 0 is the
    EARLIEST stream of the file — usually the video stream, but an extract
    whose audio starts first (seen live: audio 0.043 s, video 0.066 s) puts
    the first video frame at `origin = video_start - format_start`. The
    frames then sit at origin + k/fps, which is the grid the cuts must land
    on (core/timeline.snap_to_frames)."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=avg_frame_rate,r_frame_rate,start_time",
             "-show_entries", "format=start_time", "-of", "json", path],
            capture_output=True, text=True, timeout=60)
        data = json.loads(out.stdout or "{}")
        stream = data["streams"][0]
        fps = 0.0
        for key in ("avg_frame_rate", "r_frame_rate"):
            num, _, den = str(stream.get(key) or "").partition("/")
            if float(den or 0):
                rate = float(num) / float(den)
                if rate > 0:
                    fps = rate
                    break
        if not fps:
            return 0.0, 0.0
        origin = max(0.0, float(stream.get("start_time") or 0.0) - float(data.get("format", {}).get("start_time") or 0.0))
        return fps, origin
    except Exception:
        return 0.0, 0.0


def _finalize_opening(raw_path: str, timeline: List[Dict], words: List[Dict], clip_start: float,
                      max_nudge_s: float = 1.5, min_luma: float = None) -> Optional[tuple]:
    """Cold-open spans ready for the render -> (timeline, raw_spans, frame0) or None.

    Frame-0 check (config.VPS_FRAME0_CHECK): the frame the clip opens on must
    show a face and must not be black. Otherwise the cold-open start moves
    forward to the next sentence onset (then any word onset) within
    max_nudge_s; when no usable frame is that close, the cold open is dropped
    and the clip stays contiguous (None).

    Two clocks meet here. The timeline (and clip start/end, word timings,
    captions) is on the EPISODE clock; the extracted raw clip starts at 0 =
    clip_start. The returned timeline stays on the episode clock; the
    returned spans are on the raw clip's clock with every cut snapped to its
    frame grid, so each span's video and audio last exactly the same time
    (core/timeline.snap_to_frames). The clip's own final end is left open so
    the render keeps every frame the contiguous render keeps."""
    from reframe.frame_check import MIN_LUMA, inspect_frame

    if min_luma is None:
        min_luma = MIN_LUMA
    timeline = [dict(span) for span in timeline]
    first = timeline[0]
    original = first['src_start']
    fps, origin = _probe_video_clock(raw_path)
    if getattr(config, 'VPS_FRAME0_CHECK', True):
        for _ in range(8):
            t = first['src_start']
            try:
                info = inspect_frame(raw_path, max(0.0, t - clip_start),
                                     frame_index=frame_index(t - clip_start, fps, origin))
            except Exception as e:
                logger.warning(f"frame-0 check failed ({e}); keeping the cold open")
                break
            if info['face'] and info['luma'] >= min_luma:
                break
            moved = (next_word_onset(words, t + 0.05, max_nudge_s, sentence_only=True)
                     or next_word_onset(words, t + 0.05, max_nudge_s))
            if moved is None or moved - original > max_nudge_s:
                logger.info(f"Cold open dropped: the frame at {t:.2f}s has "
                            f"face={info['face']}, luma={info['luma']:.0f}")
                return None
            logger.info(f"Frame-0 check: frame at {t:.2f}s has face={info['face']}, "
                        f"luma={info['luma']:.0f}; cold open moved to {moved:.2f}s")
            first['src_start'] = moved
            if first['src_end'] - first['src_start'] < 1.0:
                return None
    raw_duration = _probe_duration(raw_path)
    raw = []
    for i, span in enumerate(timeline):
        start, end = span['src_start'] - clip_start, span['src_end'] - clip_start
        if i == len(timeline) - 1:
            # The clip's own end: keep every frame and sample the contiguous
            # render keeps (its last shot runs to the container's end).
            end = max(end, raw_duration) + 0.5
        raw.append({'src_start': max(0.0, start), 'src_end': end})
    return timeline, (snap_to_frames(raw, fps, origin=origin) if fps > 0 else raw)


# ============================================================
# COMPOSING — PER-CLIP PROCESSORS
# ============================================================

def process_clip_with_dynamic_crop(
    job_id: str,
    clip: Dict,
    video_path: str,
    transcript_data: Dict,
    job_dir: str,
    video_width: int,
    speaker_data: Dict = None,
    source_channel: str = "",
    language: str = None
) -> Dict:
    """VPS replacement of root main.py:2134 ``process_clip_with_dynamic_crop``.

    Root steps 2-4 (YOLO scene cuts, per-scene face analysis, SpeakerFaceMatcher
    crop timeline) are replaced by the MediaPipe hybrid reframe. Caption
    generation (root step 5, main.py:1774) is kept and the ASS file is burned
    into the 9:16 output by the hybrid reframer. Extraction (root step 1) and
    hook cover generation (root step 7) are kept. crop_x is unknown in the
    hybrid flow, so the cover generator falls back to its scale mode (root
    behavior when crop_x is None).
    """
    clip_id = clip.get('clip_id', 1)
    clips_dir = os.path.join(job_dir, "clips")
    covers_dir = os.path.join(job_dir, "covers")
    os.makedirs(clips_dir, exist_ok=True)
    os.makedirs(covers_dir, exist_ok=True)

    logger.info(f"Processing clip {clip_id} with hybrid dynamic crop")

    # Step 1: Extract raw clip (16:9) — root verbatim
    extract_result = clip_extractor.extract_clip(
        job_id=job_id,
        clip_id=clip_id,
        source_video=video_path,
        start_time=clip['start'],
        end_time=clip['end']
    )

    if not extract_result['success']:
        logger.error(f"Clip {clip_id}: Extraction failed - {extract_result.get('error')}")
        return clip

    raw_clip_path = extract_result['output_path']
    clip['file_16x9'] = raw_clip_path

    # Opening (config.VPS_COLD_OPEN): the strongest line plays first, then
    # the whole clip — core/timeline.py. start/end above still describe the
    # body and the extracted raw clip; the spans only reorder frames.
    # `timeline` is on the episode clock (captions, metadata); `raw_spans` is
    # the same thing on the extracted clip's clock and frame grid (render).
    words = _flat_words(transcript_data)
    timeline = raw_spans = None
    if getattr(config, 'VPS_COLD_OPEN', False):
        try:
            timeline = build_timeline(clip, words, cfg=getattr(config, 'COLD_OPEN_CONFIG', None))
            if timeline:
                # None = the frame-0 check found no usable opening frame: the
                # clip simply stays contiguous.
                finalized = _finalize_opening(raw_clip_path, timeline, words, clip['start'])
                timeline, raw_spans = finalized if finalized else (None, None)
        except Exception:
            logger.warning(f"Clip {clip_id}: cold open failed; rendering the clip contiguous",
                           exc_info=True)
            timeline = raw_spans = None
    if timeline:
        clip['timeline'] = timeline
        # cold open + the clip itself (the last raw span is left open past the
        # clip's end so the render keeps every frame, hence this estimate)
        clip['output_duration'] = round(output_duration(raw_spans[:-1]) + (clip['end'] - clip['start']), 3)
        logger.info(f"Clip {clip_id}: cold open {timeline[0]['src_start']:.2f}-"
                    f"{timeline[0]['src_end']:.2f}s, output {clip['output_duration']:.1f}s")

    # Step 2 (root step 5): generate ASS caption for this clip window — burned
    # into the 9:16 output by the hybrid reframer below.
    sticker = _sticker_text(clip)
    if sticker:
        logger.info(f"Clip {clip_id}: topic sticker '{sticker}' on frame 0")
    caption_path = _generate_clip_caption(
        job_id, clip, transcript_data, job_dir,
        reframe_mode="crop", language=language,
        timeline=timeline_spans(timeline) if timeline else None,
        sticker=sticker
    )
    clip['caption_file'] = caption_path if caption_path else None

    # Steps 3-6: hybrid reframe (per-shot face-aware crop / blurred fill + caption burn)
    clip = reframe_clip_hybrid(
        job_id, clip, video_path, job_dir,
        caption_file=caption_path if caption_path and os.path.exists(caption_path) else None,
        timeline=timeline_spans(raw_spans) if raw_spans else None,
        fontsdir=config.FONTS_DIR if sticker else None
    )
    reframed_path = clip.get('file_9x16')
    if reframed_path:
        clip['files'] = {'9:16': reframed_path}

    # Step 7: Hook cover — OFF by default (VPS_HOOK_COVER=0): the first
    # second of the clip itself is the hook (cold open + topic sticker).
    if getattr(config, 'HOOK_COVER_ENABLED', False):
        cover_path = hook_cover_generator.generate_cover(
            video_path=video_path,
            clip_metadata=clip,
            output_dir=covers_dir,
            job_id=job_id,
            crop_x=None,
            video_width=video_width,
            reframed_clip_path=reframed_path,
            source_channel=source_channel,
            language=language
        )
    else:
        cover_path = None
    clip['cover_path'] = cover_path

    return clip


def process_clip_with_scale_to_fit(
    job_id: str,
    clip: Dict,
    video_path: str,
    transcript_data: Dict,
    job_dir: str,
    source_channel: str = "",
    language: str = None
) -> Dict:
    """Process a single clip with scale-to-fit mode (root main.py:2354, verbatim)."""
    clip_id = clip.get('clip_id', 1)
    clips_dir = os.path.join(job_dir, "clips")
    covers_dir = os.path.join(job_dir, "covers")
    os.makedirs(clips_dir, exist_ok=True)
    os.makedirs(covers_dir, exist_ok=True)

    logger.info(f"Processing clip {clip_id} with scale-to-fit")

    # Extract raw clip
    extract_result = clip_extractor.extract_clip(
        job_id=job_id,
        clip_id=clip_id,
        source_video=video_path,
        start_time=clip['start'],
        end_time=clip['end']
    )

    if not extract_result['success']:
        logger.error(f"Clip {clip_id}: Extraction failed")
        return clip

    raw_clip_path = extract_result['output_path']
    clip['file_16x9'] = raw_clip_path

    # Generate caption
    target_width, target_height = config.VIDEO_FORMATS["9:16"]
    caption_path = os.path.join(clips_dir, f"clip_{clip_id:02d}_caption.ass")

    caption_generator.generate_captions(
        transcript=transcript_data,
        output_path=caption_path,
        video_width=target_width,
        video_height=target_height,
        style=config.CAPTION_STYLE,
        clip_start=clip['start'],
        clip_end=clip['end'],
        reframe_mode="scale_to_fit",
        language=language
    )
    clip['caption_file'] = caption_path

    # Reframe with scale-to-fit
    reframed_path = os.path.join(clips_dir, f"clip_{clip_id:02d}_9x16_scale.mp4")
    reframer.reframe_scale_to_fit(
        input_path=raw_clip_path,
        output_path=reframed_path,
        target_ratio="9:16",
        caption_file=caption_path,
        source_channel=source_channel
    )

    clip['files'] = {'9:16': reframed_path}

    # Hook cover — OFF by default (VPS_HOOK_COVER=0), same as the crop branch.
    if getattr(config, 'HOOK_COVER_ENABLED', False):
        cover_path = hook_cover_generator.generate_cover(
            video_path=video_path,
            clip_metadata=clip,
            output_dir=covers_dir,
            job_id=job_id,
            reframed_clip_path=reframed_path,
            source_channel=source_channel,
            language=language
        )
    else:
        cover_path = None
    clip['cover_path'] = cover_path

    return clip


def process_all_clips(
    job_id: str,
    clips: List[Dict],
    video_path: str,
    transcript_data: Dict,
    job_dir: str,
    video_width: int,
    speaker_data: Dict = None,
    source_channel: str = "",
    language: str = None
) -> List[Dict]:
    """Process all clips with the configured reframe mode (root main.py:2446).

    The crop branch calls the VPS hybrid reframe instead of the YOLO dynamic-crop
    flow; the scale_to_fit branch is verbatim root.
    """
    processed_clips = []

    for i, clip in enumerate(clips):
        logger.info(f"Processing clip {i+1}/{len(clips)}")

        if config.REFRAME_MODE == "crop":
            processed_clip = process_clip_with_dynamic_crop(
                job_id=job_id,
                clip=clip,
                video_path=video_path,
                transcript_data=transcript_data,
                job_dir=job_dir,
                video_width=video_width,
                speaker_data=speaker_data,
                source_channel=source_channel,
                language=language
            )
        else:
            processed_clip = process_clip_with_scale_to_fit(
                job_id=job_id,
                clip=clip,
                video_path=video_path,
                transcript_data=transcript_data,
                job_dir=job_dir,
                source_channel=source_channel,
                language=language
            )

        processed_clips.append(processed_clip)

    return processed_clips


# ============================================================
# AUDIO EXTRACTION (for the faster-whisper fallback leg)
# ============================================================

def _extract_audio(video_path: str, job_dir: str) -> str:
    """Extract mp3 audio for the ASR fallback leg.

    Root passes the video file straight to Whisper; on VPS the faster-whisper CPU
    leg gets a small audio file instead to keep decode cheap. When extraction
    fails (e.g. no audio stream) the video path itself is returned — faster-whisper
    decodes containers directly via PyAV, and the subtitle-first leg never needs
    audio at all.
    """
    audio_path = os.path.join(job_dir, "audio.mp3")
    try:
        proc = subprocess.run(
            ["ffmpeg", "-y", "-i", video_path, "-vn",
             "-acodec", "libmp3lame", "-q:a", "4", audio_path],
            capture_output=True)
        if proc.returncode == 0 and os.path.exists(audio_path):
            return audio_path
        logger.warning(f"Audio extraction failed (rc={proc.returncode}); passing video to ASR directly")
    except Exception as e:
        logger.warning(f"Audio extraction error: {e}; passing video to ASR directly")
    return video_path


# ============================================================
# MAIN PIPELINE (root main.py:2868, VPS-adapted)
# ============================================================

# One job processes at a time, whichever route started it. The batch manager has
# its own lock, but /api/download-video starts one thread per job: three episodes
# submitted together starved each other into extraction timeouts and OOM kills.
_JOB_SLOT = threading.Lock()


def process_video_vps(job_id: str, video_path: str, video_url: str, gpu_lock_callback=None):
    """Process one downloaded video, waiting for the running job to finish first."""
    if not _JOB_SLOT.acquire(blocking=False):
        logger.info(f"Job {job_id}: waiting for the running job to finish")
        message = 'Waiting for the running job to finish...'
        job_manager.update_job_metadata(job_id, {'message': message})
        if job_id in jobs:
            jobs[job_id]['message'] = message
        _JOB_SLOT.acquire()
    try:
        _process_video(job_id, video_path, video_url, gpu_lock_callback=gpu_lock_callback)
    finally:
        _JOB_SLOT.release()


def _process_video(job_id: str, video_path: str, video_url: str, gpu_lock_callback=None):
    """Main VPS video processing pipeline (adapted from root main.py:2868).

    Stages: post-download gate -> TRANSCRIBING (subtitle-first provider) ->
    ANALYZING (transcript windowing + scorer) -> CLIPPING -> COMPOSING (hybrid
    reframe + composition). Any stage exception fails the job (root main.py:3049).

    gpu_lock_callback (BatchManager's 1-concurrent-job GPU lock) is invoked only
    after the job settles: on VPS the whole job is CPU-bound, so the lock must be
    held for the entire job to keep batch concurrency at 1.
    """
    output_dir = None
    try:
        logger.info(f"Starting processing for job: {job_id}")
        job_dir = os.path.join(config.TEMP_DIR, job_id)
        os.makedirs(job_dir, exist_ok=True)

        # Store start time for ETA calculation and processing duration
        started_at = datetime.now(timezone.utc)
        processing_start_timestamp = time.time()
        job_manager.update_job_metadata(job_id, {
            'started_at': started_at.isoformat(),
            'processing_started_at': started_at.isoformat()
        })

        # Post-download quality gate (spec §6): the actual file is authoritative.
        # Runs before any processing — a failing file never reaches transcription.
        gate_result = check_resolution_file(video_path)
        if not gate_result.ok:
            logger.error(f"Job {job_id}: post-download gate failed: {gate_result.reason}")
            try:
                job_manager.transition_job_state(job_id, 'FAILED', error=gate_result.reason)
            except ValueError:
                job_manager.update_job_metadata(job_id, {'state': 'FAILED', 'error': gate_result.reason})
            update_progress(job_id, 'FAILED', 0, started_at, gate_result.reason)
            return

        # Get per-job settings from metadata (source of truth)
        job_metadata = job_manager.get_job_metadata(job_id)
        source_channel = job_metadata.get('source_channel', '')
        whisper_language = job_metadata.get('whisper_language')

        # Phase 1: TRANSCRIBING — subtitle-first provider (replaces run_parallel_analysis)
        job_manager.transition_job_state(job_id, 'TRANSCRIBING')
        update_progress(job_id, 'TRANSCRIBING', 0, started_at)

        if config.VPS_TRANSCRIPT_MODE == "force_subs":
            # Subtitles-only mode never runs ASR — skip the audio extraction pass
            audio_path = video_path
        else:
            audio_path = _extract_audio(video_path, job_dir)
        # Provider errors (yt_dlp DownloadError, RuntimeError in force_subs mode,
        # model errors) propagate and fail the job in the handler below.
        transcript_data = get_transcript(video_url, audio_path, job_dir, language=whisper_language)

        # LITE speaker path (core/pipeline_helpers.py:62): no diarization on VPS.
        speaker_data = {'skipped': True, 'segments': [], 'use_lip_sync': True}
        save_json(os.path.join(job_dir, 'speaker_data.json'), speaker_data)

        update_progress(job_id, 'TRANSCRIBING', 100, started_at)

        # Get video properties
        video_duration, video_width, video_fps = get_video_properties(video_path)

        # Episode content map (vps/content_map.py): where the real conversation
        # is. Written next to transcript.json; detect_clips uses it as the
        # clip gate and as the LLM's view of the episode.
        cmap = build_content_map_for_job(transcript_data)
        if cmap is not None:
            save_json(os.path.join(job_dir, 'content_map.json'), content_map_summary(cmap))
            job_manager.update_job_metadata(job_id, {'content_map': content_map_summary(cmap)})

        # Phase 2: ANALYZING (Clip Detection)
        job_manager.transition_job_state(job_id, 'ANALYZING')
        update_progress(job_id, 'ANALYZING', 0, started_at)

        clips = detect_clips(job_id, job_dir, video_path, transcript_data, speaker_data,
                             video_duration, language=whisper_language, cmap=cmap)
        update_progress(job_id, 'ANALYZING', 100, started_at)

        # Phase 3: CLIPPING (now handled in process_all_clips)
        job_manager.transition_job_state(job_id, 'CLIPPING')
        update_progress(job_id, 'CLIPPING', 0, started_at)

        ensure_video_in_job_dir(video_path, job_dir)
        update_progress(job_id, 'CLIPPING', 50, started_at, 'Preparing clips...')
        update_progress(job_id, 'CLIPPING', 100, started_at)

        # Phase 4: COMPOSING (hybrid reframe + cover + composition)
        job_manager.transition_job_state(job_id, 'COMPOSING')
        update_progress(job_id, 'COMPOSING', 0, started_at)

        # Process all clips with appropriate mode (crop or scale_to_fit)
        update_progress(job_id, 'COMPOSING', 10, started_at, f'Processing {len(clips)} clips with {config.REFRAME_MODE} mode...')

        clips = process_all_clips(
            job_id=job_id,
            clips=clips,
            video_path=video_path,
            transcript_data=transcript_data,
            job_dir=job_dir,
            video_width=video_width,
            speaker_data=speaker_data,
            source_channel=source_channel,
            language=whisper_language
        )

        update_progress(job_id, 'COMPOSING', 60, started_at, 'Composing final clips...')

        # Compose final clips (hook cover + main clip with captions)
        final_dir = os.path.join(job_dir, "final")
        os.makedirs(final_dir, exist_ok=True)

        for clip in clips:
            clip_id = clip.get('clip_id', 1)
            # Get the reframed clip path (9:16 format)
            reframed_path = clip.get('files', {}).get('9:16')
            if not reframed_path:
                # Try to find the clip file (root legacy name first, then hybrid name)
                for candidate in (
                    os.path.join(job_dir, "clips", f"clip_{clip_id:02d}_9x16_crop.mp4"),
                    os.path.join(job_dir, "clips", f"clip_{clip_id}_9x16.mp4"),
                ):
                    if os.path.exists(candidate):
                        reframed_path = candidate
                        break

            if reframed_path and os.path.exists(reframed_path):
                # Get hook cover path (already generated in process_all_clips)
                hook_cover_path = clip.get('cover_path')

                # Compose final clip (caption already burned during hybrid reframe — spec §5)
                result = clip_composer.compose_clip(
                    job_id=job_id,
                    clip_id=clip_id,
                    main_clip_path=reframed_path,
                    hook_cover_path=hook_cover_path if (hook_cover_path and os.path.exists(hook_cover_path)) else None,
                    output_dir=final_dir
                )

                if result['success']:
                    clip['final_path'] = result['output_path']
                    logger.info(f"Composed final clip {clip_id}: {result['output_path']}")
                else:
                    logger.warning(f"Composition failed for clip {clip_id}: {result.get('issues')}")

        # Only clips with a finished video go on: summary, captions and the clip
        # count describe files that exist. Nothing rendered = the job failed.
        selected_count = len(clips)
        failed_ids = [c.get('clip_id') for c in clips if not c.get('final_path')]
        clips = [c for c in clips if c.get('final_path')]
        if failed_ids:
            logger.error(f"Job {job_id}: {len(failed_ids)} of {selected_count} clip(s) "
                         f"failed to render: {failed_ids}")
        job_manager.update_job_metadata(job_id, {
            'clips_selected': selected_count,
            'clips_rendered': len(clips),
            'failed_clip_ids': failed_ids
        })
        if selected_count and not clips:
            raise RuntimeError(f"none of the {selected_count} selected clip(s) could be rendered")

        update_progress(job_id, 'COMPOSING', 90, started_at, 'Finalizing clips...')

        # Phase 5: Metadata Assembly
        final_clips = build_final_clip_metadata(clips, speaker_data)

        # Ranking (config.VPS_TOPIC_SCORE): order and schedule by rank_score =
        # viral + topic breadth (+ editor highlight) instead of viral alone.
        # The LLM's own score is kept in llm_quality_score for comparability.
        if getattr(config, 'VPS_TOPIC_SCORE', True):
            for clip in final_clips:
                if clip.get('rank_score') is not None:
                    clip['llm_quality_score'] = clip['quality_score']
                    clip['quality_score'] = round(clip['rank_score'] / 100.0, 4)

        # Per-clip YouTube + TikTok metadata. With AI clip detection enabled the
        # detector already returns youtube metadata per clip (and never tiktok);
        # this leg fills the gaps: clips with no youtube.title (non-AI branch or
        # a detector clip the LLM skipped) and every clip with no tiktok caption.
        # Detector youtube fields are never overwritten; {} on missing
        # key/failure keeps the clips' existing fields and the agent's "Clip NN"
        # fallback applies. Never fails the job: generate_clip_metadata swallows
        # its own errors.
        clips_needing_meta = [c for c in final_clips
                              if not (c.get('youtube') or {}).get('title')
                              or not c.get('tiktok')]
        if clips_needing_meta:
            youtube_meta = generate_clip_metadata(
                transcript_data, clips_needing_meta, language=whisper_language)
            if youtube_meta:
                for clip in clips_needing_meta:
                    meta = dict(youtube_meta.get(clip.get('clip_id')) or {})
                    tiktok_meta = meta.pop('tiktok', None)
                    if meta.get('title') and not (clip.get('youtube') or {}).get('title'):
                        clip['youtube'] = meta
                    if tiktok_meta and not clip.get('tiktok'):
                        clip['tiktok'] = tiktok_meta
        else:
            logger.info("All clips carry youtube + tiktok metadata; "
                        "skipping metadata generation call")

        # Sort clips by quality_score DESC and assign final_clip_id
        sorted_clips = sorted(final_clips, key=lambda x: x.get('quality_score', 0), reverse=True)
        for idx, clip in enumerate(sorted_clips, 1):
            clip['final_clip_id'] = idx

        save_json(os.path.join(job_dir, 'final_clips.json'), sorted_clips)

        # Get output directory
        output_dir = get_output_dir_for_job(job_id)
        os.makedirs(output_dir, exist_ok=True)

        # Move final videos to output folder with new naming
        for clip in sorted_clips:
            original_clip_id = clip.get('clip_id', 0)
            final_id = clip.get('final_clip_id', original_clip_id)
            score = int(clip.get('quality_score', 0) * 100)
            duration = int(clip.get('duration', 0))

            src = os.path.join(final_dir, f"final_{original_clip_id:02d}.mp4")
            dst = os.path.join(output_dir, f"clip_{final_id:02d}_score{score}_{duration}s.mp4")

            if os.path.exists(src):
                shutil.move(src, dst)
                clip['final_path'] = dst
                logger.info(f"Moved clip {original_clip_id} -> clip_{final_id:02d} (score {score})")

        # Re-save final_clips.json now that the move loop assigned final_path:
        # the vendored agent's result_picker requires clip['final_path'] to point
        # at the moved output file. (Root main.py:2992 saves BEFORE the move, so
        # its file lacks final_path — deliberate VPS deviation for agent contract.)
        save_json(os.path.join(job_dir, 'final_clips.json'), sorted_clips)

        # Generate captions and summary in output folder
        generate_captions_file(job_id, sorted_clips, output_dir=output_dir)
        generate_summary_json(output_dir, job_id, sorted_clips, load_json(os.path.join(job_dir, 'metadata.json')))

        # Copy metadata.json and thumbnail to output folder for history scanner
        metadata_src = os.path.join(job_dir, 'metadata.json')
        if os.path.exists(metadata_src):
            shutil.copy2(metadata_src, os.path.join(output_dir, 'metadata.json'))
        for thumb_name in ['thumbnail.jpg', 'thumbnail.png']:
            thumb_src = os.path.join(job_dir, thumb_name)
            if os.path.exists(thumb_src):
                shutil.copy2(thumb_src, os.path.join(output_dir, thumb_name))
                break

        # Save output folder to metadata
        job_manager.update_job_metadata(job_id, {'output_folder': output_dir})
        update_progress(job_id, 'COMPOSING', 100, started_at, 'Finalizing clips...')

        # Calculate processing duration before COMPLETED transition
        processing_end = datetime.now(timezone.utc)
        processing_duration_seconds = int(processing_end.timestamp() - processing_start_timestamp)

        # Transition to COMPLETED
        job_manager.transition_job_state(job_id, 'COMPLETED')
        job_manager.update_job_metadata(job_id, {
            'processing_completed_at': processing_end.isoformat(),
            'processing_duration_seconds': processing_duration_seconds
        })
        update_progress(job_id, 'COMPLETED', 100, started_at, f'Selesai! Generated {len(final_clips)} of {selected_count} clips')
        logger.info(f"Processing complete for job: {job_id} (duration: {processing_duration_seconds}s)")

        # Re-copy metadata.json to output folder with COMPLETED state
        metadata_src = os.path.join(job_dir, 'metadata.json')
        if os.path.exists(metadata_src) and os.path.exists(output_dir):
            shutil.copy2(metadata_src, os.path.join(output_dir, 'metadata.json'))

    except Exception as e:
        logger.error(f"Processing error for job {job_id}: {str(e)}")
        import traceback
        traceback.print_exc()

        # Transition to FAILED state with error (root main.py:3055 + batch fallback)
        try:
            job_manager.transition_job_state(job_id, 'FAILED', error=str(e))
        except ValueError:
            job_manager.update_job_metadata(job_id, {'state': 'FAILED', 'error': str(e)})
        update_progress(job_id, 'FAILED', 0, datetime.now(timezone.utc), f'Error: {str(e)}')

    finally:
        # VPS: the whole job is CPU-bound — release the batch 1-concurrent-job lock
        # only after the job settles (root releases it after TRANSCRIBING, which on
        # VPS would let two CPU-heavy jobs overlap on a 2c/4GB box).
        if gpu_lock_callback:
            try:
                gpu_lock_callback(job_id)
            except Exception as cb_error:
                logger.warning(f"Job {job_id}: gpu_lock_callback failed: {cb_error}")


# ============================================================
# BACKGROUND ENTRY POINTS (root main.py:2507 / 2611 wiring)
# ============================================================

def download_and_process_vps(job_id: str, url: str):
    """Download video from URL and process it (root main.py:2507 download_and_process)."""
    try:
        # Update message while staying in QUEUED state
        job_manager.update_job_metadata(job_id, {
            'message': 'Downloading video...',
            'progress': 5
        })

        if job_id in jobs:
            jobs[job_id].update({
                'message': 'Downloading video...',
                'progress': 5
            })

        # Download video directly to temp/{job_id}/source.mp4
        job_dir = os.path.join(config.TEMP_DIR, job_id)
        video_path = downloader.download(url, output_dir=job_dir, filename='source')

        # Update job with video path
        if job_id in jobs:
            jobs[job_id]['video_path'] = video_path

        # Start processing (will transition to TRANSCRIBING; post-gate runs first)
        process_video_vps(job_id, video_path, video_url=url)

    except Exception as e:
        logger.error(f"Download and process error: {str(e)}")

        # Transition to FAILED state
        try:
            job_manager.transition_job_state(job_id, 'FAILED', error=str(e))
        except ValueError:
            job_manager.update_job_metadata(job_id, {'state': 'FAILED', 'error': str(e)})

        if job_id in jobs:
            jobs[job_id].update({
                'state': 'FAILED',
                'message': f'Error: {str(e)}',
                'error': str(e)
            })


def batch_process_video_vps(job_id: str, video_path: str, gpu_lock_callback=None):
    """batch_manager entry point (root process_video_batch wiring, main.py:2611).

    BatchManager downloads in its own phase and hands over video_path; the source
    URL for the transcript provider is recovered from the job metadata
    (``source_url``, set by BatchManager._update_job_for_batch). The GPU lock
    callback is released by process_video_vps only after the job settles.
    """
    metadata = job_manager.get_job_metadata(job_id)
    video_url = metadata.get('source_url') or metadata.get('source', '')
    process_video_vps(job_id, video_path, video_url, gpu_lock_callback=gpu_lock_callback)


def _ass_from_caption_data(job_dir: str, clip: Dict, caption_data: Dict,
                           language: str = None) -> str:
    """Build a clip-relative ASS from saved caption JSON (root main.py:3208-3224
    process_reframe_job pattern: load_caption -> generate_captions -> burn)."""
    clip_id = clip.get('clip_id', 1)
    caption_file = os.path.join(job_dir, f"clip_{clip_id:02d}_temp.ass")
    caption_generator.generate_captions(
        transcript={"segments": caption_data.get("segments", [])},
        output_path=caption_file,
        video_width=1080,
        video_height=1920,
        style=config.CAPTION_STYLE,
        clip_start=clip['start'],
        clip_end=clip['end'],
        reframe_mode=config.REFRAME_MODE,
        language=language
    )
    return caption_file


def process_reframe_job_vps(
    reframe_job_id: str,
    job_id: str,
    selected_clips: list,
    resolutions: list,
    reframe_mode: str,
    caption_enabled: bool
):
    """VPS replacement of root main.py:3108 process_reframe_job.

    Per-clip hybrid reframe (reframe_clip_hybrid) instead of VideoReframer speaker
    tracking. Captions follow root: when caption_enabled, the saved caption JSON
    (prefer_edited) is converted to ASS and burned into the 9:16 output. The VPS
    hybrid geometry is 9:16 only; other resolutions are skipped and reported with
    path=None. Progress/results use root's /api/reframe status shape:
    {status, progress, completed_clips, total_clips, results[]}.
    """
    job_dir = os.path.join(config.TEMP_DIR, job_id)
    source_video = os.path.join(job_dir, "source.mp4")
    if not os.path.exists(source_video):
        source_video = os.path.join(job_dir, "video.mp4")

    total_tasks = len(selected_clips) * len(resolutions)
    completed = 0
    results = []

    clip_ai_path = os.path.join(job_dir, "clip_ai.json")
    if not os.path.exists(clip_ai_path):
        clip_ai_path = os.path.join(job_dir, "clips.json")

    if not os.path.exists(clip_ai_path) or not os.path.exists(source_video):
        logger.error(f"Reframe job {reframe_job_id}: clips data or source video not found for job {job_id}")
        if reframe_job_id in jobs:
            jobs[reframe_job_id].update({
                'status': 'error',
                'progress': 0,
                'results': []
            })
        return

    all_clips = load_json(clip_ai_path)

    # Language resolution from job metadata (root main.py:3160-3169 pattern)
    metadata = load_json(os.path.join(job_dir, "metadata.json")) if os.path.exists(
        os.path.join(job_dir, "metadata.json")) else {}
    language_setting = metadata.get('whisper_language', config.WHISPER_LANGUAGE)
    if language_setting == 'auto':
        transcript_path = os.path.join(job_dir, "transcript.json")
        language = load_json(transcript_path).get('language', 'id') if os.path.exists(transcript_path) else 'id'
    else:
        language = language_setting

    caption_manager = CaptionManager()

    logger.info(f"Starting reframe job: {reframe_job_id}")
    logger.info(f"Processing {len(selected_clips)} clips x {len(resolutions)} resolutions")

    for clip_id in selected_clips:
        for resolution in resolutions:
            output_path = None
            success = False
            try:
                if resolution != "9:16":
                    logger.warning(f"Resolution {resolution} not supported by VPS hybrid reframe; skipping")
                    continue

                clip_info = next((c for c in all_clips if (c.get("clip_id") or c.get("id")) == clip_id), None)
                if not clip_info:
                    logger.error(f"Clip {clip_id} not found in clips data")
                    continue

                # Reuse the extracted raw clip when present, else extract from source
                raw_path = os.path.join(job_dir, "clips", f"clip_{clip_id:02d}_raw.mp4")
                if not os.path.exists(raw_path):
                    extract_result = clip_extractor.extract_clip(
                        job_id=job_id,
                        clip_id=clip_id,
                        source_video=source_video,
                        start_time=clip_info['start'],
                        end_time=clip_info['end']
                    )
                    if not extract_result['success']:
                        logger.error(f"Clip {clip_id}: extraction failed - {extract_result.get('error')}")
                        continue
                    raw_path = extract_result['output_path']

                # Captions: load edited-or-original caption JSON -> ASS -> burn (root pattern)
                caption_file = None
                if caption_enabled and config.CAPTION_ENABLED:
                    try:
                        caption_data = caption_manager.load_caption(job_id, clip_id, prefer_edited=True)
                        caption_file = _ass_from_caption_data(job_dir, clip_info, caption_data, language)
                    except FileNotFoundError:
                        logger.warning(f"No caption found for clip {clip_id}, skipping captions")

                clip_info['file_16x9'] = raw_path
                clip_info = reframe_clip_hybrid(job_id, clip_info, source_video, job_dir,
                                                caption_file=caption_file)
                output_path = clip_info.get('file_9x16')
                success = bool(output_path and os.path.exists(output_path))

            except Exception as e:
                logger.error(f"Failed to reframe clip {clip_id} ({resolution}): {e}")
            finally:
                completed += 1  # Still increment to avoid infinite loop
                results.append({
                    'clip_id': clip_id,
                    'resolution': resolution,
                    'path': output_path if success else None,
                    'success': success,
                })
                if reframe_job_id in jobs:
                    jobs[reframe_job_id].update({
                        'progress': int((completed / max(total_tasks, 1)) * 100),
                        'completed_clips': completed,
                        'results': results,
                    })

    # Mark job as completed (root always completes the reframe tracker)
    if reframe_job_id in jobs:
        jobs[reframe_job_id].update({
            'status': 'completed',
            'progress': 100,
            'completed_clips': completed,
            'results': results
        })

    logger.info(f"Reframe job {reframe_job_id} completed. Generated {sum(1 for r in results if r['success'])} videos.")
