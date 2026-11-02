# vps/tests/test_boundary_snap.py
# Pure-function tests for job_flow._snap_clip_boundaries (spec:
# boundary-snap-clip-edges) — no ffmpeg, no LLM, no network.
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import logging

import pytest

import config
import job_flow
from job_flow import _snap_clip_boundaries


def _w(text, start, end):
    """Whisper json3 word shape: text lives under the 'word' key."""
    return {'word': text, 'start': start, 'end': end}


def _seg(idx, words, text=None):
    return {
        'id': str(idx),
        'start': words[0]['start'],
        'end': words[-1]['end'],
        'text': text if text is not None else ' '.join(w['word'] for w in words),
        'words': words,
    }


def _clip(clip_id, start, end, **extra):
    c = {'clip_id': clip_id, 'start': start, 'end': end, 'duration': end - start}
    c.update(extra)
    return c


@pytest.fixture(autouse=True)
def _freeze_snap_knobs(monkeypatch):
    """Hermetic: pin the env-driven knobs so a developer .env (e.g.
    VPS_SNAP_END_LOOKBACK_S=2) cannot silently flip test outcomes."""
    monkeypatch.setattr(config, 'VPS_SNAP_END_LOOKBACK_S', 8.0)
    monkeypatch.setattr(config, 'VPS_SNAP_START_LOOKBACK_S', 3.0)
    monkeypatch.setattr(config, 'AI_CLIP_MIN_DURATION', 30)
    monkeypatch.setattr(config, 'AI_CLIP_MAX_DURATION', 90)


# Real-shape transcript around job a83e3f clip 6 (hard boundaries 1485-1575):
# unpunctuated talk before start, terminal word "itu." at 1567.44, speech
# continues past the hard end.
_CONTINUOUS_WORDS = [
    _w('banget', 1481.84, 1482.2),
    _w('orang', 1484.24, 1484.8),
    _w('cuma', 1484.8, 1485.44),      # spans the hard start 1485.0
    _w('kasih', 1485.44, 1485.88),
    _w('itu.', 1566.56, 1567.44),     # terminal word -> sentence end candidate
    _w('Kalau', 1567.44, 1567.68),    # onset candidate (1567.44)
    _w('harus', 1570.88, 1571.16),
    _w('ya', 1574.68, 1575.0),        # ends exactly at the hard end
    _w('akhirnya', 1575.0, 1575.32),  # speech continues past the hard end
]

def _clip6_transcript():
    return {'language': 'id', 'segments': [_seg(0, _CONTINUOUS_WORDS)]}


# ============================================================
# I/O matrix: END rows
# ============================================================

def test_end_mid_sentence_snaps_back_to_terminal_word():
    """end=1575.0 mid-sentence -> end=1567.44 (terminal word 'itu.'); duration
    updated; start word-dropped from mid-'cuma' (no onset within 3s)."""
    clips = [_clip(6, 1485.0, 1575.0)]
    out = _snap_clip_boundaries(clips, _clip6_transcript())
    c = out[0]
    assert c['end'] == pytest.approx(1567.44)
    assert c['start'] == pytest.approx(1484.8)      # mid-word drop only
    assert c['duration'] == pytest.approx(c['end'] - c['start'])
    assert c['end'] < 1575.0                        # backward-only


def test_end_mid_word_drops_incomplete_word():
    """end=1575.0 inside word [1574.6,1575.4) -> incomplete word discarded,
    end pulled to 1574.6; no terminal candidate in the window keeps it there."""
    words = [
        _w('kita', 1566.0, 1566.5),
        _w('jalan', 1566.5, 1567.2),
        _w('terus', 1574.6, 1575.4),   # spans the hard end
    ]
    transcript = {'segments': [_seg(0, words)]}
    clips = [_clip(1, 1540.0, 1575.0)]  # 35s: word drop stays above MIN
    out = _snap_clip_boundaries(clips, transcript)
    assert out[0]['end'] == pytest.approx(1574.6)   # word start, word dropped
    assert out[0]['duration'] == pytest.approx(34.6)


def test_end_already_at_sentence_edge_unchanged():
    """Word before end ends terminal exactly at end -> end untouched."""
    words = [
        _w('sudah', 1570.0, 1571.0),
        _w('selesai.', 1574.0, 1575.0),
    ]
    transcript = {'segments': [_seg(0, words)]}
    # Pin the candidate builder first: this test is only meaningful when the
    # terminal word actually produced the 1575.0 candidate.
    assert job_flow._sentence_end_candidates(transcript) == [1575.0]
    original = _clip(1, 1540.0, 1575.0)
    out = _snap_clip_boundaries([dict(original)], transcript)
    assert out[0]['start'] == original['start']
    assert out[0]['end'] == original['end']
    assert out[0]['duration'] == original['duration']


def test_no_sentence_candidate_keeps_hard_end_and_logs(caplog):
    """Transcript without punctuation in the lookback window -> hard end kept
    (old behavior) + info log."""
    words = [
        _w('kata', 1569.0, 1570.0),
        _w('tanpa', 1572.0, 1573.0),
        _w('tanda', 1574.0, 1575.0),
    ]
    transcript = {'segments': [_seg(0, words)]}
    original = _clip(1, 1500.0, 1575.0)
    with caplog.at_level(logging.INFO, logger='video_clipper'):
        out = _snap_clip_boundaries([dict(original)], transcript)
    assert out[0]['end'] == original['end']
    assert out[0]['start'] == original['start']
    assert any('no sentence end within' in r.message for r in caplog.records)


def test_end_candidate_after_hard_end_is_ignored():
    """Candidates past the hard boundary never pull the end forward."""
    words = [
        _w('selesai.', 1580.0, 1581.0),   # terminal but AFTER the hard end
        _w('baru', 1581.0, 1582.0),
    ]
    transcript = {'segments': [_seg(0, words)]}
    original = _clip(1, 1500.0, 1575.0)
    out = _snap_clip_boundaries([dict(original)], transcript)
    assert out[0]['end'] == original['end']


# ============================================================
# I/O matrix: START rows
# ============================================================

def test_start_mid_word_snaps_back():
    """start=1485.0 inside 'cuma' [1484.8,1485.44) -> start=1484.8."""
    clips = [_clip(1, 1485.0, 1575.0)]
    # 'itu.' candidate at 1567.44 snaps the end within contract (82.64s).
    out = _snap_clip_boundaries(clips, _clip6_transcript())
    assert out[0]['start'] == pytest.approx(1484.8)


def test_start_snaps_to_sentence_onset_within_3s():
    """Terminal word ends 1500.0, next word starts 1502.4; hard start 1503.0
    (< 3s after the onset) -> start moves to the sentence onset."""
    words = [
        _w('pacar.', 1499.0, 1500.0),
        _w('Tapi', 1502.4, 1502.8),
        _w('kita', 1503.0, 1503.4),   # starts exactly at the hard start
        _w('lanjut', 1560.0, 1562.0),
        _w('bahas.', 1568.0, 1570.0), # end candidate -> end snaps to 1570.0
    ]
    transcript = {'segments': [_seg(0, words)]}
    clips = [_clip(1, 1503.0, 1570.0)]
    out = _snap_clip_boundaries(clips, transcript)
    assert out[0]['start'] == pytest.approx(1502.4)
    assert out[0]['end'] == pytest.approx(1570.0)
    assert out[0]['duration'] == pytest.approx(67.6)


def test_start_onset_beyond_lookback_ignored():
    """Sentence onset more than VPS_SNAP_START_LOOKBACK_S back is not taken."""
    words = [
        _w('pacar.', 1499.0, 1500.0),
        _w('Tapi', 1499.6, 1499.8),   # onset 1499.6 = 3.4s before hard start
        _w('kita', 1503.0, 1503.4),
        _w('lanjut', 1560.0, 1562.0),
        _w('bahas.', 1568.0, 1570.0),
    ]
    transcript = {'segments': [_seg(0, words)]}
    clips = [_clip(1, 1503.0, 1570.0)]
    out = _snap_clip_boundaries(clips, transcript)
    assert out[0]['start'] == pytest.approx(1503.0)  # unchanged


# ============================================================
# I/O matrix: duration contract
# ============================================================

def test_duration_below_min_clamps_end_partial_snap(caplog):
    """Sentence end 8s back leaves < AI_CLIP_MIN_DURATION -> end clamped to
    start + MIN (partial snap), never past the hard end."""
    words = [
        _w('prolog', 999.0, 1000.0),   # starts exactly at hard start
        _w('kasus.', 1026.0, 1028.0),  # only candidate: 8s before hard end
        _w('lanjut', 1033.0, 1036.0),  # ends exactly at hard end
    ]
    transcript = {'segments': [_seg(0, words)]}
    clips = [_clip(1, 1000.0, 1036.0)]
    with caplog.at_level(logging.INFO, logger='video_clipper'):
        out = _snap_clip_boundaries(clips, transcript)
    c = out[0]
    assert c['end'] == pytest.approx(config.AI_CLIP_MIN_DURATION + 1000)  # 1030.0
    assert c['start'] == pytest.approx(1000.0)
    assert c['duration'] == pytest.approx(config.AI_CLIP_MIN_DURATION)
    assert c['end'] <= 1036.0  # never past the hard clamp
    assert any('partial snap' in r.message for r in caplog.records)


def test_start_constrained_to_end_minus_max():
    """A >MAX clip (non-AI branch may emit 120s windows): start >= end - MAX
    pulls start forward so the duration contract holds."""
    words = [_w('kata', 100.0, 101.0), _w('saja', 218.0, 219.0)]
    transcript = {'segments': [_seg(0, words)]}
    clips = [_clip(1, 100.0, 220.0)]  # 120s window, no sentence candidates
    out = _snap_clip_boundaries(clips, transcript)
    c = out[0]
    assert c['end'] == pytest.approx(220.0)  # no candidate: hard end kept
    assert c['start'] == pytest.approx(220.0 - config.AI_CLIP_MAX_DURATION)
    assert c['duration'] == pytest.approx(config.AI_CLIP_MAX_DURATION)


def test_snap_never_extends_clip_past_hard_end():
    """Every snapped boundary stays within the original hard window."""
    transcript = _clip6_transcript()
    original = _clip(6, 1485.0, 1575.0)
    out = _snap_clip_boundaries([dict(original)], transcript)
    c = out[0]
    assert c['start'] <= original['start']
    assert c['end'] <= original['end']
    assert c['duration'] <= original['duration']


# ============================================================
# I/O matrix: words[] kosong / transcript rusak
# ============================================================

def test_empty_words_falls_back_to_segment_level_candidates():
    """Segments without words[]: a terminal-ending segment contributes its own
    end as a sentence-end candidate."""
    transcript = {'segments': [
        {'id': '0', 'start': 100.0, 'end': 160.0, 'text': 'begitu cerita selesai.', 'words': []},
        {'id': '1', 'start': 160.0, 'end': 166.0, 'text': 'Lalu kita ngobrol', 'words': []},
    ]}
    clips = [_clip(1, 130.0, 162.0)]
    out = _snap_clip_boundaries(clips, transcript)
    assert out[0]['end'] == pytest.approx(160.0)
    assert out[0]['start'] == pytest.approx(130.0)
    assert out[0]['duration'] == pytest.approx(30.0)


def test_segment_fallback_also_supplies_onset_candidates():
    """Segment-level onsets: start of the segment after a terminal-ending one."""
    transcript = {'segments': [
        {'id': '0', 'start': 100.0, 'end': 160.0, 'text': 'begitu cerita selesai.', 'words': []},
        {'id': '1', 'start': 160.0, 'end': 166.0, 'text': 'Tapi ternyata', 'words': []},
        {'id': '2', 'start': 170.0, 'end': 190.0, 'text': 'sampai akhir.', 'words': []},
    ]}
    clips = [_clip(1, 161.5, 190.0)]
    out = _snap_clip_boundaries(clips, transcript)
    assert out[0]['start'] == pytest.approx(160.0)  # onset of segment 1
    assert out[0]['end'] == pytest.approx(190.0)
    assert out[0]['duration'] == pytest.approx(30.0)


def test_transcript_without_segments_is_noop_and_logs(caplog):
    """Empty/missing segments: boundaries untouched, info logged, no crash."""
    original = _clip(1, 100.0, 190.0)
    for transcript in ({'segments': []}, {}, None):
        with caplog.at_level(logging.INFO, logger='video_clipper'):
            out = _snap_clip_boundaries([dict(original)], transcript)
        assert out[0]['start'] == original['start']
        assert out[0]['end'] == original['end']
    assert any('no segments' in r.message for r in caplog.records)


def test_malformed_clip_entries_are_skipped_safely():
    """Clips without usable start/end never raise; valid ones still snap."""
    clips = [
        {'clip_id': 1},                        # no boundaries
        {'clip_id': 2, 'start': 200.0, 'end': 150.0},  # start >= end
        _clip(3, 1485.0, 1575.0),
    ]
    out = _snap_clip_boundaries(clips, _clip6_transcript())
    assert out[0] == clips[0]
    assert out[1] == clips[1]
    assert out[2]['end'] == pytest.approx(1567.44)


def test_word_text_key_fallback_accepts_text_key():
    """Providers that key word text as 'text' still produce candidates."""
    transcript = {'segments': [{
        'id': '0', 'start': 100.0, 'end': 1575.0, 'text': 'konteks',
        'words': [
            {'text': 'selesai.', 'start': 1574.0, 'end': 1575.0},
            {'text': 'lama', 'start': 1575.0, 'end': 1576.0},
        ],
    }]}
    # Pin the builder: the 'text'-keyed terminal word must yield the candidate
    # (this fails outright if the key fallback is removed). Segment text is
    # deliberately non-terminal so the ONLY candidate source is the word.
    assert job_flow._sentence_end_candidates(transcript) == [1575.0]
    assert job_flow._flat_words(transcript)[0]['text'] == 'selesai.'
    clips = [_clip(1, 1540.0, 1575.0)]
    out = _snap_clip_boundaries(clips, transcript)
    # candidate at exactly the hard end -> unchanged (sentence-complete edge)
    assert out[0]['end'] == pytest.approx(1575.0)


# ============================================================
# Input hardening: non-finite / non-string / terminal variants / disjointness
# ============================================================

def test_non_finite_word_timestamps_are_dropped():
    """NaN/inf word times must not become candidates or boundaries."""
    words = [
        _w('nan', float('nan'), 1570.0),
        _w('inf', 1570.0, float('inf')),
        _w('selesai.', 1574.0, 1575.0),
    ]
    transcript = {'segments': [_seg(0, words)]}
    flat = job_flow._flat_words(transcript)
    assert flat == [{'text': 'selesai.', 'start': 1574.0, 'end': 1575.0}]
    assert job_flow._sentence_end_candidates(transcript) == [1575.0]
    original = _clip(1, 1540.0, 1575.0)
    out = _snap_clip_boundaries([dict(original)], transcript)
    assert out[0]['end'] == pytest.approx(1575.0)  # candidate == hard end: unchanged


def test_non_string_word_text_ignored():
    """A numeric word 'text' must not be str()-ed into a fake '.' match."""
    words = [
        {'word': 123, 'start': 1574.0, 'end': 1575.0},  # not a word at all
        _w('baru', 1575.0, 1576.0),
    ]
    transcript = {'segments': [_seg(0, words, text='konteks')]}
    # numeric entry dropped entirely; only the real string word survives
    assert job_flow._flat_words(transcript) == [
        {'text': 'baru', 'start': 1575.0, 'end': 1576.0}]
    # '123' must not have faked a terminal '.' candidate; 'baru' is non-terminal
    # and the segment text is non-terminal too -> no candidates at all
    assert job_flow._sentence_end_candidates(transcript) == []
    original = _clip(1, 1540.0, 1575.0)
    out = _snap_clip_boundaries([dict(original)], transcript)
    assert out[0]['end'] == pytest.approx(1575.0)  # no candidates: hard end kept


def test_terminal_variants_ellipsis_cjk_and_quotes():
    """…, CJK 。！？ and closing-quote-wrapped terminals count as sentence ends."""
    transcript = {'segments': [
        _seg(0, [_w('lanjut…', 100.0, 101.0), _w('oke', 101.0, 101.5)]),
        _seg(1, [_w('selesai.”', 200.0, 201.0), _w('ya', 201.0, 201.5)]),
        _seg(2, [_w('だめ。', 300.0, 301.0), _w('hayo', 301.0, 301.5)]),
    ]}
    assert job_flow._sentence_end_candidates(transcript) == [101.0, 201.0, 301.0]
    onsets = job_flow._sentence_onset_candidates(transcript)
    assert 101.0 in onsets and 201.0 in onsets


def test_ellipsis_terminal_word_snaps_end():
    words = [_w('bersambung…', 1568.0, 1570.0), _w('terus', 1570.0, 1575.0)]
    transcript = {'segments': [_seg(0, words)]}
    out = _snap_clip_boundaries([_clip(1, 1540.0, 1575.0)], transcript)
    assert out[0]['end'] == pytest.approx(1570.0)


def test_onset_inside_word_aligns_to_word_start():
    """Overlapping json3 segments: an onset candidate falling strictly inside
    another segment's word is aligned to that word's start (mid-word rule)."""
    transcript = {'segments': [
        _seg(0, [_w('pacar.', 1499.0, 1500.0)], text='pacar.'),
        # segment starting at 1502.0 but its first word only at 1502.4
        {'id': '1', 'start': 1502.0, 'end': 1504.0, 'text': 'gemetar lanjut capek',
         'words': [_w('gemetar', 1502.4, 1503.4), _w('lanjut', 1503.4, 1504.0),
                   _w('capek', 1578.0, 1580.0)]},
        # overlapping duplicate segment whose word spans the 1502.4 onset
        {'id': '2', 'start': 1502.0, 'end': 1502.9, 'text': 'dua',
         'words': [_w('dua', 1502.0, 1502.9)]},
    ]}
    assert 1502.4 in job_flow._sentence_onset_candidates(transcript)
    clips = [_clip(1, 1503.0, 1580.0)]  # hard start mid-'gemetar'
    out = _snap_clip_boundaries(clips, transcript)
    # onset 1502.4 found (word-drop already at 1502.4), aligned into 'dua' -> 1502.0
    assert out[0]['start'] == pytest.approx(1502.0)
    assert out[0]['end'] == pytest.approx(1580.0)   # no sentence end in window: kept
    assert out[0]['duration'] == pytest.approx(78.0)


def test_overlapping_snapped_clips_are_pulled_apart(caplog):
    """Post-snap disjointness: clip[i].start < clip[i-1].end pulls start forward."""
    words = [
        _w('satu.', 100.0, 101.0),
        _w('dua.', 130.0, 131.0),
        _w('bareng', 140.0, 141.0),
        _w('tuntas.', 168.0, 170.0),
    ]
    transcript = {'segments': [_seg(0, words)]}
    clips = [_clip(1, 60.0, 131.0), _clip(2, 125.0, 170.0)]
    with caplog.at_level(logging.INFO, logger='video_clipper'):
        out = _snap_clip_boundaries(clips, transcript)
    # both ends snap onto their terminal words; clip 2's start then overlaps
    # clip 1's snapped end (131.0) and is pulled forward
    assert out[0]['end'] == pytest.approx(131.0)
    assert out[1]['end'] == pytest.approx(170.0)
    assert out[1]['start'] == pytest.approx(131.0)
    assert out[1]['duration'] == pytest.approx(39.0)
    # caller's list order is preserved (guard sorts a copy, mutates in place)
    assert [c['clip_id'] for c in out] == [1, 2]
    assert any('overlaps the previous clip' in r.message for r in caplog.records)


def test_fully_overlapped_clip_left_untouched(caplog):
    """prev_end beyond this clip's end: pulling start would make it invalid —
    warn and leave the clip alone instead."""
    words = [
        _w('satu.', 100.0, 101.0),
        _w('dua.', 130.0, 131.0),
    ]
    transcript = {'segments': [_seg(0, words)]}
    clips = [_clip(1, 60.0, 131.0), _clip(2, 120.0, 125.0)]  # clip 2 inside clip 1
    with caplog.at_level(logging.INFO, logger='video_clipper'):
        out = _snap_clip_boundaries(clips, transcript)
    assert out[1]['start'] == 120.0 and out[1]['end'] == 125.0
    assert any('fully overlapped' in r.message for r in caplog.records)


# ============================================================
# detect_clips wiring: knob ON/OFF, provenance, both branches
# ============================================================

def _install_fake_detector(monkeypatch, clips):
    class FakeDetector:
        def detect_clips(self, transcript, duration, speaker_data, language=None):
            return [dict(c) for c in clips]

    monkeypatch.setattr(job_flow, 'ai_clip_detector', FakeDetector())
    monkeypatch.setattr(config, 'AI_CLIP_DETECTION_ENABLED', True)


def test_detect_clips_snap_on_writes_snapped_clips_json_keeps_raw_ai_json(monkeypatch, tmp_path):
    _install_fake_detector(monkeypatch, [_clip(1, 1485.0, 1575.0)])
    monkeypatch.setattr(config, 'VPS_BOUNDARY_SNAP', True)

    job_dir = str(tmp_path)
    out = job_flow.detect_clips('job-x', job_dir, 'video.mp4',
                                _clip6_transcript(), {'skipped': True},
                                video_duration=2000, language='id')

    assert out[0]['end'] == pytest.approx(1567.44)
    # clips.json carries the snapped result (incl. duration)
    snapped = json.load(open(os.path.join(job_dir, 'clips.json'), encoding='utf-8'))
    assert snapped[0]['end'] == pytest.approx(1567.44)
    assert snapped[0]['duration'] == pytest.approx(snapped[0]['end'] - snapped[0]['start'])
    # clips_ai.json keeps the raw LLM output as provenance
    raw = json.load(open(os.path.join(job_dir, 'clips_ai.json'), encoding='utf-8'))
    assert raw[0]['end'] == 1575.0
    assert raw[0]['start'] == 1485.0


def test_detect_clips_knob_off_is_exact_noop(monkeypatch, tmp_path):
    """VPS_BOUNDARY_SNAP falsy -> boundaries identical to the old behavior."""
    raw_clips = [_clip(1, 1485.0, 1575.0), _clip(2, 1700.0, 1790.0)]
    _install_fake_detector(monkeypatch, raw_clips)
    monkeypatch.setattr(config, 'VPS_BOUNDARY_SNAP', False)

    job_dir = str(tmp_path)
    out = job_flow.detect_clips('job-x', job_dir, 'video.mp4',
                                _clip6_transcript(), {'skipped': True},
                                video_duration=2000, language='id')
    assert out == raw_clips
    saved = json.load(open(os.path.join(job_dir, 'clips.json'), encoding='utf-8'))
    assert saved == raw_clips


def test_detect_clips_snap_applies_to_non_ai_branch(monkeypatch, tmp_path):
    """The refinement pass runs on the non-AI branch too."""
    class FakeGenerator:
        def generate(self, video_path, transcript):
            return [_clip(1, 1485.0, 1575.0)]

    monkeypatch.setattr(job_flow, 'clip_generator', FakeGenerator())
    monkeypatch.setattr(config, 'AI_CLIP_DETECTION_ENABLED', False)
    monkeypatch.setattr(config, 'CLIP_SCORING_ENABLED', False)
    monkeypatch.setattr(config, 'VPS_BOUNDARY_SNAP', True)

    job_dir = str(tmp_path)
    out = job_flow.detect_clips('job-x', job_dir, 'video.mp4',
                                _clip6_transcript(), None,
                                video_duration=2000, language='id')
    assert out[0]['end'] == pytest.approx(1567.44)
    snapped = json.load(open(os.path.join(job_dir, 'clips.json'), encoding='utf-8'))
    assert snapped[0]['end'] == pytest.approx(1567.44)


def test_detect_clips_end_to_end_real_shape_clip6(monkeypatch, tmp_path):
    """Full clip-6 shape: end snaps to 'itu.', start word-drops to 1484.8,
    duration lands in the MIN-MAX contract."""
    _install_fake_detector(monkeypatch, [_clip(6, 1485.0, 1575.0)])
    monkeypatch.setattr(config, 'VPS_BOUNDARY_SNAP', True)

    out = job_flow.detect_clips('job-x', str(tmp_path), 'video.mp4',
                                _clip6_transcript(), {'skipped': True},
                                video_duration=2000, language='id')
    c = out[0]
    assert c['start'] == pytest.approx(1484.8)
    assert c['end'] == pytest.approx(1567.44)
    assert config.AI_CLIP_MIN_DURATION <= c['duration'] <= config.AI_CLIP_MAX_DURATION
