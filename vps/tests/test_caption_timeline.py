# vps/tests/test_caption_timeline.py
"""Captions on a timeline (cold open) and the frame-0 topic sticker
(core/caption_generator.py). The default contiguous path must stay exactly
what it was: only timeline= / sticker= change the output."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import config
from core.caption_generator import CaptionGenerator

WORD = 0.3


def _transcript(*lines):
    """[(start, text), ...] -> transcript with word timings (0.3 s per word)."""
    segments = []
    for start, text in lines:
        toks = text.split()
        words = [{"word": t, "start": round(start + i * WORD, 3),
                  "end": round(start + (i + 1) * WORD, 3)} for i, t in enumerate(toks)]
        segments.append({"id": len(segments), "start": start,
                         "end": round(start + len(toks) * WORD, 3), "text": text, "words": words})
    return {"text": " ".join(s["text"] for s in segments), "language": "id", "segments": segments}


TRANSCRIPT = _transcript(
    (100.0, "pertama pisahkan tabungan dan uang belanja."),
    (150.0, "sisanya ditabung bukan dibelanjakan itu prinsip yang aku pegang sekarang."),
)
TIMELINE = [(149.9, 153.12), (100.0, 160.0)]      # cold open, then the body


def _dialogues(path):
    rows = []
    for line in open(path, encoding="utf-8").read().splitlines():
        if line.startswith("Dialogue:"):
            head, text = line.rsplit(",,", 1)
            layer, start, end, style = [x.strip() for x in head[len("Dialogue:"):].split(",")[:4]]
            rows.append({"layer": int(layer), "start": start, "end": end, "style": style, "text": text})
    return rows


def _generate(tmp_path, name="c.ass", **kwargs):
    path = str(tmp_path / name)
    CaptionGenerator().generate_captions(transcript=TRANSCRIPT, output_path=path,
                                         video_width=1080, video_height=1920, style="hormozi",
                                         clip_start=100.0, clip_end=160.0,
                                         reframe_mode="crop", language="id", **kwargs)
    return path


# ============================================================
# Words on the timeline
# ============================================================

def test_words_follow_the_timeline_not_the_episode_order():
    words = CaptionGenerator()._extract_words(TRANSCRIPT, 100.0, 160.0, TIMELINE)
    assert words[0]['word'] == 'sisanya' and words[0]['start'] == pytest.approx(0.1)   # lead-in
    assert words[9]['word'] == 'sekarang.' and words[9]['brk'] is True
    assert words[9]['end'] == pytest.approx(3.1)            # last word ends before the tail
    # the body starts right after the cold-open span (3.22 s long)
    assert words[10]['word'] == 'pertama' and words[10]['start'] == pytest.approx(3.22)
    # ... and ends on the payoff again (it stays at the end of the body: the loop)
    assert words[-1]['word'] == 'sekarang.' and words[-1]['brk'] is True
    assert words[-1]['end'] == pytest.approx(3.22 + 53.0)
    assert sum(1 for w in words if w.get('brk')) == 2


def test_a_word_cut_by_a_span_edge_is_clipped_to_the_span():
    gen = CaptionGenerator()
    words = gen._extract_words(TRANSCRIPT, 100.0, 160.0, [(100.15, 100.75), (150.3, 150.9)])
    assert [(w['word'], round(w['start'], 3), round(w['end'], 3)) for w in words] == [
        ('pertama', 0.0, 0.15), ('pisahkan', 0.15, 0.45), ('tabungan', 0.45, 0.6),
        ('ditabung', 0.6, 0.9), ('bukan', 0.9, 1.2)]


def test_without_a_timeline_the_word_extraction_is_unchanged():
    gen = CaptionGenerator()
    words = gen._extract_words(TRANSCRIPT, 100.0, 160.0)
    assert [w['word'] for w in words] == [t for t in TRANSCRIPT['text'].split()]
    assert set(words[0]) == {'word', 'start', 'end'}                     # no extra keys
    assert words[0]['start'] == 0 and words[0]['end'] == pytest.approx(0.3)
    assert words[-1]['start'] == pytest.approx(53.0 - 0.3)


def test_segments_without_word_timings_still_map_through_the_timeline():
    bare = {"segments": [{"start": 100.0, "end": 102.0, "text": "satu dua tiga empat"}]}
    words = CaptionGenerator()._extract_words(bare, 100.0, 102.0, [(100.5, 101.5), (100.0, 102.0)])
    assert [(w['word'], w['start']) for w in words] == [
        ('dua', 0.0), ('tiga', 0.5), ('satu', 1.0), ('dua', 1.5), ('tiga', 2.0), ('empat', 2.5)]


# ============================================================
# Caption events never straddle a cut
# ============================================================

def test_hormozi_chunks_never_straddle_the_cut(tmp_path):
    rows = _dialogues(_generate(tmp_path, timeline=TIMELINE))
    texts = [r['text'] for r in rows if r['style'] == 'Hormozi']
    assert "SISANYA" in texts[0] and "PERTAMA" not in texts[0]   # the clip opens on the payoff
    body = [t for t in texts if "PERTAMA" in t or "BELANJA." in t]
    assert body[1].endswith("BELANJA.")                          # body runs first..last sentence
    assert texts[-1].endswith("SEKARANG.")                       # the clip ends on the payoff again
    for text in texts:
        assert not ("SISANYA" in text and "PERTAMA" in text)     # never both sides of the cut
    assert all(r['start'] < r['end'] for r in rows)


def test_caption_times_end_at_the_cut_and_resume_after_it(tmp_path):
    rows = [r for r in _dialogues(_generate(tmp_path, timeline=TIMELINE)) if r['style'] == 'Hormozi']
    assert rows[0]['start'] == '0:00:00.10'                      # lead-in: first word at 0.10 s
    # every cold-open caption is gone by the cut (3.22 s); the body resumes there
    secs = lambda t: sum(float(x) * m for x, m in zip(t.split(":"), (3600, 60, 1)))
    cold = [r for r in rows if secs(r['start']) < 3.22]
    body = [r for r in rows if secs(r['start']) >= 3.22]
    assert cold and body
    assert max(secs(r['end']) for r in cold) <= 3.22
    assert secs(body[0]['start']) == pytest.approx(3.22)


# ============================================================
# Topic sticker
# ============================================================

def test_sticker_adds_one_opaque_box_event_on_frame_0(tmp_path):
    path = _generate(tmp_path, timeline=TIMELINE, sticker="Worst advice yang pernah kamu terima?")
    lines = open(path, encoding="utf-8").read().splitlines()
    assert ("Style: Sticker,Poppins Black,60,&H00202020,&H00202020,&H00FFFFFF,&H00FFFFFF,"
            "1,0,0,0,100,100,0,0,3,14,0,8,40,40,538,1") in lines        # 538 = fallback spot
    sticker = [r for r in _dialogues(path) if r['style'] == 'Sticker']
    assert len(sticker) == 1
    assert sticker[0]['layer'] == 2 and sticker[0]['start'] == '0:00:00.00'
    assert sticker[0]['end'] == '0:00:01.00'
    assert sticker[0]['text'] == "{\\fad(0,200)}Worst advice yang\\Npernah kamu terima?"
    # captions are still there, under the sticker
    assert any(r['style'] == 'Hormozi' for r in _dialogues(path))


def test_sticker_text_cannot_inject_ass_tags_and_wraps_long_lines(tmp_path):
    path = _generate(tmp_path, name="s.ass", sticker="{\\an8}Bagaimana cara menabung\nuntuk masa depan?")
    (sticker,) = [r for r in _dialogues(path) if r['style'] == 'Sticker']
    assert sticker['text'] == "{\\fad(0,200)}an8Bagaimana cara\\Nmenabung untuk masa\\Ndepan?"
    for line in sticker['text'][len("{\\fad(0,200)}"):].split("\\N"):
        assert "{" not in line and len(line) <= config.TOPIC_STICKER_CONFIG['max_chars_per_line']


def test_an_overlong_single_word_is_shrunk_not_overflowing(tmp_path):
    gen = CaptionGenerator()
    line = gen._sticker_dialogue_line("supercalifragilisticexpialidocious lagi", 1920)
    assert line.startswith("Dialogue: 2,0:00:00.00,0:00:01.00,Sticker,,0,0,0,,{\\fad(0,200)}{\\fscx")
    assert "\\Nlagi" in line


def test_without_a_sticker_the_file_has_no_sticker_artifacts(tmp_path):
    path = _generate(tmp_path, timeline=TIMELINE)
    content = open(path, encoding="utf-8").read()
    assert "Sticker" not in content and "fad(" not in content
    plain = _generate(tmp_path, name="plain.ass")
    assert open(path, encoding="utf-8").read() != open(plain, encoding="utf-8").read()  # timeline moved things


def test_wrap_sticker_edge_cases():
    wrap = CaptionGenerator._wrap_sticker
    assert wrap("", 20) == []
    assert wrap("satu dua tiga", 20) == ["satu dua tiga"]
    assert wrap("satu dua tiga empat", 10) == ["satu dua", "tiga empat"]
    assert wrap("sangatpanjangsekali dua", 5) == ["sangatpanjangsekali", "dua"]   # lone word stays

