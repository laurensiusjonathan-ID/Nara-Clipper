# vps/tests/test_timeline.py
"""core/timeline: a clip as ordered source spans (cold open first, then the
whole clip), word-boundary snapping, the last-sentence fallback, time mapping
and the frame-grid snap that keeps video and audio cuts the same length."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from core.timeline import (
    build_timeline,
    frame_index,
    last_sentence_cold_open,
    map_time,
    next_word_onset,
    output_duration,
    snap_to_frames,
    spans,
)

WORD = 0.3


def _words(*lines):
    """[(start, text), ...] -> word timings, 0.3 s per word, time-sorted."""
    words = []
    for start, text in lines:
        for i, token in enumerate(text.split()):
            words.append({'text': token, 'start': round(start + i * WORD, 3),
                          'end': round(start + (i + 1) * WORD, 3)})
    return sorted(words, key=lambda w: w['start'])


BODY = (100.0, "pertama pisahkan tabungan dan uang belanja.")
PAYOFF = (150.0, "sisanya ditabung bukan dibelanjakan itu prinsip yang aku pegang sekarang.")
AFTER = (160.0, "lanjut ke topik berikutnya")


def test_timeline_plays_the_cold_open_first_then_the_whole_clip():
    clip = {'start': 100.0, 'end': 160.0,
            'cold_open': {'start': 150.0, 'end': 153.3, 'text': 'sisanya ditabung'}}
    out = build_timeline(clip, _words(BODY, PAYOFF, AFTER))
    assert [s['role'] for s in out] == ['cold_open', 'body']
    # lead-in before the first word, tail after the last one
    assert (out[0]['src_start'], out[0]['src_end']) == (149.9, 153.12)
    assert (out[0]['text'], out[0]['role']) == ('sisanya ditabung', 'cold_open')
    # start/end of the clip stay on the body: the payoff stays at the end too
    assert (out[1]['src_start'], out[1]['src_end']) == (100.0, 160.0)
    assert output_duration(out) == pytest.approx(63.22)


def test_contiguous_without_a_cold_open_or_a_usable_last_sentence():
    clip = {'start': 100.0, 'end': 101.8}        # only the 6-word body sentence
    assert build_timeline(clip, _words(BODY, (103.0, 'iya.'))) is None
    assert build_timeline({'start': 100.0, 'end': 160.0}, _words(BODY, PAYOFF),
                          fallback_last_sentence=False) is None
    assert build_timeline({'start': 100.0, 'end': 160.0, 'cold_open': 'oops'},
                          _words(BODY, PAYOFF), fallback_last_sentence=False) is None


def test_cold_open_outside_or_at_the_opening_of_the_clip():
    words = _words(BODY, PAYOFF, AFTER)
    clip = {'start': 100.0, 'end': 160.0, 'cold_open': {'start': 200.0, 'end': 205.0}}
    assert build_timeline(clip, words, fallback_last_sentence=False) is None
    # the clip already opens with this line: nothing to reorder
    clip = {'start': 100.0, 'end': 160.0, 'cold_open': {'start': 100.0, 'end': 101.8}}
    assert build_timeline(clip, words, fallback_last_sentence=False) is None


@pytest.mark.parametrize("start,end", [(150.0, 151.2), (140.0, 150.0)])
def test_cold_open_shorter_than_3s_or_longer_than_8s_is_not_used(start, end):
    clip = {'start': 100.0, 'end': 160.0, 'cold_open': {'start': start, 'end': end}}
    assert build_timeline(clip, _words(BODY, PAYOFF, AFTER), fallback_last_sentence=False) is None


def test_cold_open_snaps_to_word_boundaries_and_never_clips_a_neighbour():
    # LLM times land mid-word; "nah" ends 0.1 s before the line starts, the
    # next word follows the line immediately: take half of each gap only.
    words = _words(BODY, (149.6, "nah"), PAYOFF, (153.0, "lanjut ke topik berikutnya"))
    clip = {'start': 100.0, 'end': 160.0, 'cold_open': {'start': 150.15, 'end': 152.95}}
    out = build_timeline(clip, words, fallback_last_sentence=False)
    assert out[0]['src_start'] == pytest.approx(150.0 - 0.05)   # word start 150.0, gap 0.1
    assert out[0]['src_end'] == pytest.approx(153.0)            # end of the last word, no tail


def test_cold_open_is_clamped_to_the_clip():
    clip = {'start': 149.95, 'end': 153.3, 'cold_open': {'start': 148.0, 'end': 170.0}}
    out = build_timeline(clip, _words(PAYOFF), fallback_last_sentence=False)
    # cold open == the whole clip -> contiguous
    assert out is None


def test_fallback_hook_is_the_last_sentence_of_the_clip():
    clip = {'start': 100.0, 'end': 153.3}
    words = _words(BODY, PAYOFF)
    cold = last_sentence_cold_open(clip, words)
    assert (cold['start'], cold['end'], cold['source']) == (150.0, 153.0, 'last_sentence')
    out = build_timeline(clip, words)
    assert out[0]['src_start'] == pytest.approx(149.9) and out[0]['role'] == 'cold_open'


def test_fallback_skips_a_throwaway_or_overlong_last_sentence():
    words = _words(BODY, (150.0, "iya benar"), (150.6, "Iya."))
    assert last_sentence_cold_open({'start': 100.0, 'end': 150.9}, words) is None
    long = (150.0, " ".join(f"kata{i}" for i in range(30)))     # 9 s: too long to repeat
    assert last_sentence_cold_open({'start': 100.0, 'end': 160.0}, _words(BODY, long)) is None


def test_spans_duration_and_time_mapping():
    timeline = build_timeline({'start': 100.0, 'end': 160.0,
                               'cold_open': {'start': 150.0, 'end': 153.3}},
                              _words(BODY, PAYOFF, AFTER), fallback_last_sentence=False)
    assert spans(timeline) == [(149.9, 153.12), (100.0, 160.0)]
    assert map_time(timeline, 151.0) == pytest.approx(1.1)           # inside the cold open
    assert map_time(timeline, 100.0) == pytest.approx(3.22)          # body starts after it
    assert map_time(timeline, 101.0) == pytest.approx(3.22 + 1.0)
    assert map_time(timeline, 99.0) is None and map_time(timeline, 160.0) is None
    assert output_duration([]) == 0 and spans(None) == []


def test_next_word_onset_for_the_frame0_nudge():
    words = _words((10.0, "kalau kamu mau tahu semuanya bermula dari sini."),
                   (13.0, "ia jawabannya tidak sederhana"), )
    assert next_word_onset(words, 10.31, 1.5) == pytest.approx(10.6)   # any word
    # sentence starts are "kalau" and "ia" (it follows "sini."); "jawabannya" is not
    assert next_word_onset(words, 10.31, 5.0, sentence_only=True) == pytest.approx(13.0)
    assert next_word_onset(words, 13.1, 2.0) == pytest.approx(13.3)
    assert next_word_onset(words, 13.1, 2.0, sentence_only=True) is None
    assert next_word_onset(words, 99.0, 5.0) is None


def test_snap_to_frames_makes_every_span_video_and_audio_the_same_length():
    timeline = [
        {'src_start': 149.9, 'src_end': 153.42, 'role': 'cold_open'},
        {'src_start': 100.0, 'src_end': 160.0, 'role': 'body'},
    ]
    out = snap_to_frames(timeline, fps=30)
    s, e = out[0]['src_start'], out[0]['src_end']
    # the cold open is exactly N frames long ...
    assert (e - s) * 30 == pytest.approx(106, abs=1e-3)
    # ... and each cut sits just BEFORE a frame, so trim keeps that frame
    assert round(s * 30) == 4497 and s < 4497 / 30
    assert round(e * 30) == 4603 and e < 4603 / 30
    # the body starts on the grid, the clip's own final end is left alone
    assert out[1]['src_start'] == pytest.approx(100.0) and out[1]['src_start'] < 100.0
    assert out[1]['src_end'] == 160.0
    # input is not mutated
    assert timeline[0]['src_start'] == 149.9


def test_snap_to_frames_uses_the_real_origin_of_the_frame_grid():
    """An extract whose audio starts first puts its video frames at
    origin + k/fps; cuts must land on THAT grid, not on k/fps."""
    origin = 0.023023
    timeline = [{'src_start': 22.32, 'src_end': 27.88}, {'src_start': 0.0, 'src_end': 31.92}]
    out = snap_to_frames(timeline, fps=30, origin=origin)
    s, e = out[0]['src_start'], out[0]['src_end']
    assert s == pytest.approx(origin + 669 / 30, abs=1e-5)            # first frame at/after 22.32
    assert e == pytest.approx(origin + 836 / 30, abs=1e-5)
    assert (e - s) * 30 == pytest.approx(167, abs=1e-3)                # 167 frames = 167/30 s of audio
    assert frame_index(22.32, 30, origin) == 669 and frame_index(s, 30, origin) == 669
    assert frame_index(origin + 669 / 30 - 1e-9, 30, origin) == 669
    assert frame_index(0.0, 30, origin) == 0
    assert frame_index(5.0, 0, origin) is None
    # a start below the first frame never goes negative
    assert snap_to_frames([{'src_start': -3.0, 'src_end': 1.0}, {'src_start': 0.0, 'src_end': 9.0}], 30, origin)[0]['src_start'] >= 0.0


def test_snap_to_frames_without_a_usable_fps_is_a_noop():
    timeline = [{'src_start': 1.0, 'src_end': 4.0}, {'src_start': 0.0, 'src_end': 9.0}]
    for fps in (0, -5, float('nan'), None):
        assert snap_to_frames(timeline, fps) == timeline
    assert snap_to_frames(timeline[:1], 30) == timeline[:1]


def test_coarse_subtitle_word_timings_still_get_the_cold_open():
    """Auto-sub 'word' events span syllables ('mem' measured 1.3 s live), so
    word-snapping can overshoot max_sec — 8.12 s vs the 8.0 cap silently cost
    a real clip its hook (SUARA BERKELAS 2026-12-18). A small overshoot builds;
    a genuinely long line still doesn't."""
    clip = {'start': 516.897, 'end': 571.617,
            'cold_open': {'start': 520.0, 'end': 526.0, 'text': 'Every master is once a disaster.'}}
    words = [
        {'text': 'besar.', 'start': 518.4, 'end': 519.0},
        {'text': 'mem', 'start': 519.017, 'end': 520.337},   # the syllable that overshoots
        {'text': 'berikan', 'start': 520.4, 'end': 520.9},
        {'text': 'setiap', 'start': 521.0, 'end': 521.3},
        {'text': 'master', 'start': 521.4, 'end': 522.0},
        {'text': 'pernah', 'start': 522.1, 'end': 522.8},
        {'text': 'mengalami', 'start': 522.9, 'end': 523.6},
        {'text': 'kegagalan', 'start': 523.7, 'end': 524.5},
        {'text': 'every', 'start': 524.7, 'end': 525.0},
        {'text': 'master', 'start': 525.1, 'end': 525.4},
        {'text': 'is', 'start': 525.45, 'end': 525.7},
        {'text': 'disaster.', 'start': 525.8, 'end': 527.137},
        {'text': 'kita', 'start': 527.5, 'end': 528.0},
    ]
    timeline = build_timeline(clip, words)
    assert timeline is not None
    assert timeline[0]['src_start'] == pytest.approx(519.008, abs=1e-3)
    assert timeline[0]['src_end'] == pytest.approx(527.257, abs=1e-3)
    assert timeline[1]['role'] == 'body'
    # a line that overshoots beyond the tolerance is still rejected
    late = [dict(w, start=w['start'] + 1.0, end=w['end'] + 1.0) for w in words]
    late[11]['end'] = 529.4                                   # span 9.44 s: genuinely too long
    clip_long = dict(clip, cold_open={'start': 521.0, 'end': 527.0, 'text': 'x'})
    assert build_timeline(clip_long, late) is None
