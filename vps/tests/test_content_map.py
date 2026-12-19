# vps/tests/test_content_map.py
"""content_map: episode zones (intro / sponsor inserts / outro), the clip gate,
the masked LLM input, editor highlights, rank score and head trim.

Hermetic: a synthetic episode mirrors the Suara Berkelas layout measured on
five real episodes (docs/plans/2026-12-17-clip-quality-and-content-map-design.md
§2.4). The same five transcripts can be re-checked with
NARA_LIVE_SUBS_DIR=<dir with <video_id>.id.json3> (skipped otherwise).
"""
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import content_map as cm

WORD_STEP = 0.3   # seconds per word inside an utterance


def _transcript(utterances):
    """[(start_s, text), ...] -> pipeline transcript with word timings laid
    out like the subtitle path (each word ends where the next one starts)."""
    segments = []
    for start, text in utterances:
        toks = text.split()
        words = [{"word": t, "start": round(start + i * WORD_STEP, 3),
                  "end": round(start + (i + 1) * WORD_STEP, 3)} for i, t in enumerate(toks)]
        segments.append({"id": len(segments), "start": words[0]["start"],
                         "end": words[-1]["end"], "text": text, "words": words})
    return {"text": " ".join(s["text"] for s in segments), "language": "id",
            "segments": segments, "source": "youtube_subs"}


# A synthetic episode in the real layout. Times that matter:
#   anchor 66.3 ("sebelum kita mulai") | content_start 121.0 | promos
#   [1506.0, 1571.0] and [3571.8, 3624.0] | closing Q&A 4200-4320 (content) |
#   outro 4320.0 | editor highlights 895.0 and 2458.0.
EPISODE = [
    (10.0, "Musibah kalau dijadikan depresi itu ngebuat hidup kita jadi hancur semua."),
    (40.0, "Ternyata antara usaha dan hasil itu ada jarak."),
    (66.0, "Oke, sebelum kita mulai episode hari ini aku cuma mau bilang ternyata mayoritas penonton belum subscribe Suara Berkelas."),
    (78.0, "Jadi izinkan aku untuk reminder teman-teman di sini yang baru sadar selama ini belum subscribe."),
    (90.0, "So, selamat menonton episode hari ini."),
    (94.0, "Halo semuanya, kembali lagi di podcast Suara Berkelas."),
    (100.0, "Hari ini aku happy sekali karena kita kedatangan tamu berkelas orang ini pernah ke sini dua tahun lalu."),
    (115.0, "Halo, Mas Val."),
    (117.0, "Terima kasih sudah hadir lagi."),
    (119.0, "Iya, terima kasih."),
    (121.0, "Sudah banyak podcast membahas uang, ribuan buku menulis tentang uang, tapi kenapa masih banyak orang yang punya problem dengan uang?"),
    (140.0, "Mungkin orang enggak nonton atau enggak baca buku itu ya."),
    (200.0, "Yang kedua gua tuh selalu pengin punya sistem yang berjalan otomatis."),
    (895.0, "Musibah kalau dijadikan depresi itu ngebuat hidup kita jadi hancur semua."),
    (1000.0, "Pondasi keuangan kamu beresin dulu sebelum memikirkan investasi."),
    (1503.0, "Dan aku sangat butuh ini untuk masa depan."),
    (1506.0, "Terima kasih sudah menonton sampai di menit ini."),
    (1512.0, "Aku cuma mau bilang bagi teman-teman yang mau unlock potensi besar di kreatif ekonomi."),
    (1530.0, "Kamu bisa belajar langsung bareng aku dan top praktisi lainnya di live podcast di gedung yang sangat berkelas."),
    (1550.0, "Dan khusus warga berkelas yang nonton ini pakai voucher code kreatif untuk dapat potongan harga spesial dari Suara Berkelas."),
    (1568.0, "Sampai jumpa di sana."),
    (1571.0, "Bagus banget karena aku ngerasa untuk orang bisa punya mental yang kuat itu pasti ada ketidaknyamanan."),
    (1600.0, "Jadi ceritanya gimana pengalamanmu pertama kali kerja?"),
    (2458.0, "Ternyata antara usaha dan hasil itu ada jarak."),
    (3000.0, "Pertanyaan sederhana apakah kamu merasa sudah sukses saat itu?"),
    # insert WITHOUT a greeting: only its closing cues reveal it (the BNI case)
    (3600.0, "Di Wonder by BNI ada fitur life goals yang bisa membantu kita mencapai tujuan kita."),
    (3615.0, "Bagi yang penasaran bisa langsung klik link di deskripsi."),
    (3620.0, "Kita lanjut ke obrolan kita hari ini ya."),
    (3624.0, "Ibarat bikin rumah kan kita memperkuat pondasi dulu kan."),
    (4200.0, "Wow. Thank you Anggi."),
    (4203.0, "Sebelum kita tutup obrolan hari ini the worst advice yang pernah kamu terima."),
    (4210.0, "Dua kata mas sisanya ditabung dan itu menempel di kepala saya sejak kecil."),
    (4320.0, "Wow, terima kasih banyak Anggi sudah menginspirasi aku dan teman-teman yang menonton ini."),
    (4330.0, "Thank you semuanya, sehat terus."),
]


@pytest.fixture
def cmap():
    return cm.build_content_map(_transcript(EPISODE))


# ============================================================
# Phrase matching
# ============================================================

def test_within_edits_counts_insertions_and_typos():
    assert cm._within_edits("disana", "disana", 0)
    assert not cm._within_edits("disana", "di sana", 0)        # different strings, not a join
    assert cm._within_edits("kreatifberkelas", "kreatevberkelas", 2)
    assert not cm._within_edits("kreatifberkelas", "kreatevberkelas", 1)
    assert cm._within_edits("sebelumkitamulai", "sebelumkitamula i", 1)


def test_phrase_hits_join_letters_so_disana_matches_di_sana():
    tokens = ["sampai", "jumpa", "disana", "kamu", "juga"]
    assert cm._phrase_hits(tokens, "sampai jumpa di sana") == [0]
    tokens = ["di", "kreatifberkelas", "itu"]
    assert cm._phrase_hits(tokens, "kreatif berkelas") == [1]


def test_phrase_hits_tolerates_one_typo_only_for_long_phrases():
    tokens = ["oke", "sebelum", "kitaa", "mulai", "episode"]
    # 16 letters -> one typo allowed with fuzzy_min_len=10
    assert cm._phrase_hits(tokens, "sebelum kita mulai", 1, fuzzy_min_len=10) == [1]
    # short cues stay exact: a one-letter slip is NOT a hit
    assert cm._phrase_hits(["voucherr", "code"], "voucher code", 1, fuzzy_min_len=14) == []
    assert cm._phrase_hits(["voucher", "code"], "voucher code", 1, fuzzy_min_len=14) == [0]


def test_generic_transition_words_are_not_a_cue():
    """The cue 'sebelum kita tutup obrolan' must never be fuzzy-matched: it
    opens the closing rapid-fire Q&A, which is prime content."""
    tokens = [cm._token(t) for t in "oke sebelum kita tutup obrolan hari ini".split()]
    assert cm._find_all(cm.DEFAULT_RULES['promo_start_cues'], tokens, 1, 14) == []
    assert cm._find_all(cm.DEFAULT_RULES['promo_end_cues'], tokens, 1, 14) == []


# ============================================================
# Content map
# ============================================================

def test_intro_anchor_and_content_start_after_guest_thanks(cmap):
    assert cmap['intro_anchor'] == pytest.approx(66.3)
    assert cmap['content_start'] == pytest.approx(121.0)
    assert cmap['source'] == 'rules'


def test_sponsor_insert_with_greeting_gets_exact_edges(cmap):
    assert cmap['promos'][0] == [pytest.approx(1506.0), pytest.approx(1571.0)]


def test_sponsor_insert_without_greeting_found_by_its_end_cues(cmap):
    start, end = cmap['promos'][1]
    assert end == pytest.approx(3624.0)                 # onset right after "lanjut ke obrolan ... ya."
    assert start == pytest.approx(3616.8 - 45.0)        # 45 s before the "link di deskripsi" cue


def test_outro_detected_and_closing_qa_stays_allowed(cmap):
    assert cmap['outro_start'] == pytest.approx(4320.0)
    assert cmap['allowed'] == [
        [pytest.approx(121.0), pytest.approx(1506.0)],
        [pytest.approx(1571.0), pytest.approx(3616.8 - 45.0)],
        [pytest.approx(3624.0), pytest.approx(4320.0)],
    ]


def test_editor_highlights_are_located_in_the_body_not_the_montage(cmap):
    times = [h['t'] for h in cmap['editor_highlights']]
    assert times == [pytest.approx(895.0), pytest.approx(2458.0)]
    assert 'Musibah' in cmap['editor_highlights'][0]['text']


def test_no_anchor_long_episode_uses_conservative_default():
    utterances = [(float(i * 20), f"ini kalimat percakapan biasa nomor {i} yang cukup panjang untuk diuji.") for i in range(30)]
    out = cm.build_content_map(_transcript(utterances))
    assert out['source'] == 'default' and out['content_start'] == 150.0
    assert out['allowed'] == [[150.0, pytest.approx(out['duration'])]]


def test_no_anchor_short_source_has_no_restriction():
    out = cm.build_content_map(_transcript([(0.0, "halo semua hari ini kita bahas sesuatu yang singkat")]))
    assert out['source'] == 'none' and out['content_start'] == 0.0 and out['allowed'] == [[0.0, pytest.approx(out['duration'])]]


def test_forced_content_start_is_marked_as_llm():
    out = cm.build_content_map(_transcript([(0.0, "intro tanpa jangkar apapun di sini"), (200.0, "pertanyaan pertama gimana kabar kamu semua hari ini")]),
                               forced_content_start=195.0)
    assert out['source'] == 'llm' and out['content_start'] == 195.0


def test_empty_transcript_gives_empty_map():
    out = cm.build_content_map({"segments": []})
    assert out['source'] == 'none' and out['promos'] == [] and out['editor_highlights'] == []


# ============================================================
# Masked transcript (LLM input)
# ============================================================

def test_mask_transcript_keeps_only_allowed_zones(cmap):
    transcript = _transcript(EPISODE)
    masked = cm.mask_transcript(transcript, cmap)
    starts = [seg['start'] for seg in masked['segments']]
    assert 121.0 in starts and 140.0 in starts and 4203.0 in starts and 4210.0 in starts
    assert not any(s < 121.0 for s in starts)            # montage + intro gone
    assert not any(1506.0 <= s <= 1568.0 for s in starts)  # first insert gone
    assert not any(3600.0 <= s <= 3620.0 for s in starts)  # second insert gone
    assert not any(s >= 4320.0 for s in starts)          # outro gone
    assert masked['segments'][0]['start'] == 121.0       # absolute times preserved


def test_mask_transcript_never_starves_the_llm(cmap):
    only_intro = _transcript([EPISODE[0], EPISODE[2]])
    assert cm.mask_transcript(only_intro, cmap) is only_intro
    assert cm.mask_transcript({"segments": []}, {}) == {"segments": []}


# ============================================================
# Clip gate
# ============================================================

def _clip(cid, start, end, **extra):
    return {"clip_id": cid, "start": start, "end": end, "duration": end - start, **extra}


def test_gate_is_a_noop_without_zones():
    clips = [_clip(1, 10.0, 70.0)]
    out = cm.gate_clips(clips, cm._empty_map())
    assert out == clips and out[0] is clips[0] and 'gate' not in out[0]


def test_gate_shifts_intro_clip_to_content_start(cmap):
    kept = cm.gate_clips([_clip(1, 100.0, 180.0)], cmap)
    assert len(kept) == 1
    assert (kept[0]['start'], kept[0]['end'], kept[0]['duration']) == (121.0, 180.0, 59.0)
    assert kept[0]['gate'] == {'action': 'shifted', 'reason': 'intro', 'original': [100.0, 180.0]}


def test_gate_drops_clip_that_mostly_sat_in_the_montage(cmap):
    kept = cm.gate_clips([_clip(1, 60.0, 160.0)], cmap)
    assert kept == []                                  # 39 s left of a 100 s clip -> a stub
    clip = _clip(1, 60.0, 160.0)
    cm.gate_clips([clip], cmap)
    assert clip['gate']['reason'] == 'montage'


def test_gate_starts_clip_after_a_sponsor_insert(cmap):
    """The real 'Worst advice' case: the LLM opened just before an insert; the
    answer after it is long enough to stand on its own."""
    kept = cm.gate_clips([_clip(1, 1520.0, 1640.0)], cmap)
    assert len(kept) == 1 and (kept[0]['start'], kept[0]['end']) == (1571.0, 1640.0)
    assert kept[0]['gate']['reason'] == 'promo'


def test_gate_keeps_the_head_when_the_insert_sits_at_the_end(cmap):
    kept = cm.gate_clips([_clip(1, 1440.0, 1520.0)], cmap)
    assert len(kept) == 1 and (kept[0]['start'], kept[0]['end']) == (1440.0, 1506.0)


def test_gate_drops_clip_that_is_mostly_insert(cmap):
    clip = _clip(1, 1500.0, 1590.0)                    # 65 s insert + 19 s tail
    assert cm.gate_clips([clip], cmap) == []
    assert clip['gate'] == {'action': 'dropped', 'reason': 'promo', 'original': [1500.0, 1590.0]}


def test_gate_trims_clip_that_runs_into_the_outro(cmap):
    kept = cm.gate_clips([_clip(1, 4250.0, 4335.0)], cmap)
    assert (kept[0]['start'], kept[0]['end']) == (4250.0, 4320.0) and kept[0]['gate']['reason'] == 'outro'
    assert cm.gate_clips([_clip(1, 4322.0, 4336.0)], cmap) == []


def test_gate_brush_past_a_window_edge_is_tolerated(cmap):
    clips = [_clip(1, 1476.0, 1507.0)]                  # 1 s inside the insert: a boundary brush
    assert cm.gate_clips(clips, cmap) == clips and 'gate' not in clips[0]


def test_gate_drops_a_cold_open_that_fell_outside_the_new_window(cmap):
    inside = _clip(1, 1520.0, 1640.0, cold_open={"start": 1600.0, "end": 1606.0, "text": "x"})
    assert cm.gate_clips([inside], cmap)[0]['cold_open'] == {"start": 1600.0, "end": 1606.0, "text": "x"}
    outside = _clip(1, 1520.0, 1640.0, cold_open={"start": 1521.0, "end": 1527.0, "text": "x"})
    assert 'cold_open' not in cm.gate_clips([outside], cmap)[0]


def test_gate_renumbers_survivors_in_time_order(cmap):
    kept = cm.gate_clips([_clip(1, 60.0, 160.0), _clip(2, 1400.0, 1490.0), _clip(3, 1700.0, 1780.0)], cmap)
    assert [c['clip_id'] for c in kept] == [1, 2]
    assert [(c['start'], c['end']) for c in kept] == [(1400.0, 1490.0), (1700.0, 1780.0)]


def test_gate_snaps_shifted_start_to_a_real_onset():
    """Content start between sentences (LLM fallback value): the clip starts
    at the next sentence onset, not mid-sentence."""
    tr = _transcript([(0.0, "halo semuanya."), (40.0, "pertama kalau kamu mau mulai investasi tentukan dulu tujuannya."),
                      (120.0, "kedua pisahkan tabungan dan uang belanja biar tidak tercampur."),
                      (200.0, "ketiga otomatiskan transfer tabungan kamu di awal bulan.")])
    cmap = cm.build_content_map(tr, forced_content_start=119.0)
    kept = cm.gate_clips([_clip(1, 100.0, 210.0)], cmap, words=cm.flat_words(tr))
    assert kept[0]['start'] == 120.0 and kept[0]['gate']['reason'] == 'intro'


# ============================================================
# Rank score
# ============================================================

def test_rank_score_blends_topic_breadth_and_rewards_editor_highlight(cmap):
    clips = [
        {"start": 890.0, "end": 960.0, "viral_score": 80.0, "topic_breadth": 90},   # covers 895
        {"start": 1000.0, "end": 1070.0, "viral_score": 92.0, "topic_breadth": 50},
        {"start": 1200.0, "end": 1270.0, "viral_score": 85.0},                       # no topic given
    ]
    cm.rank_clips(clips, cmap)
    assert clips[0]['editor_highlight'] is True
    assert clips[0]['rank_score'] == pytest.approx(0.6 * 80 + 0.4 * 90 + 8.0)
    assert clips[1]['editor_highlight'] is False
    assert clips[1]['rank_score'] == pytest.approx(0.6 * 92 + 0.4 * 50)
    assert clips[2]['rank_score'] == 85.0                 # falls back to the viral score


def test_rank_score_caps_at_100():
    clips = [{"start": 0.0, "end": 10.0, "viral_score": 98.0, "topic_breadth": 99}]
    cm.rank_clips(clips, {"editor_highlights": [{"t": 5.0, "text": "x"}]})
    assert clips[0]['rank_score'] == 100.0


# ============================================================
# Head trim
# ============================================================

def _words(*texts):
    return cm.flat_words(_transcript([(float(i * 100), t) for i, t in enumerate(texts)]))


def test_head_trim_strips_leading_filler_and_handover():
    words = _words(
        "Ee kalau kamu mau tahu semuanya bermula dari sini saja.",
        "Oke. Iya, terima kasih. Pertanyaan pertama gimana caranya kamu mulai?",
        "Nah itu poin yang bagus dan jarang dibahas orang.",
    )
    clips = [_clip(1, 0.0, 30.0), _clip(2, 100.0, 150.0), _clip(3, 200.0, 240.0)]
    out = cm.trim_clip_heads(clips, words)
    assert out[0]['start'] == pytest.approx(0.3)              # 'kalau'
    assert out[1]['start'] == pytest.approx(100.0 + 4 * 0.3)   # 'Pertanyaan'
    assert out[1]['head_trimmed'] == pytest.approx(1.2)
    assert out[2]['start'] == 200.0 and 'head_trimmed' not in out[2]
    assert [c['end'] for c in out] == [30.0, 150.0, 240.0]      # END never moves


def test_head_trim_never_cuts_a_sentence_in_half():
    words = _words("Ya, benar itu penting banget untuk dipahami bersama.")
    clips = [_clip(1, 0.0, 20.0)]
    cm.trim_clip_heads(clips, words)
    assert clips[0]['start'] == 0.0 and 'head_trimmed' not in clips[0]


def test_head_trim_without_words_is_a_noop():
    clips = [_clip(1, 5.0, 60.0)]
    assert cm.trim_clip_heads(clips, []) == clips


# ============================================================
# Live check against the five real episodes (optional)
# ============================================================

LIVE_EXPECT = {
    # video_id: (content_start_s, number of sponsor inserts)
    "37If9bMcyoU": (117.4, 2), "E0LtgfrbgPQ": (96.8, 2), "M9Oa8ewYz8U": (113.4, 2),
    "OkgfDjJJGUg": (123.4, 2), "yPjrKhuwK2U": (109.1, 2),
}


@pytest.mark.skipif(not os.getenv("NARA_LIVE_SUBS_DIR"),
                    reason="set NARA_LIVE_SUBS_DIR to a dir holding the five <id>.id.json3 tracks")
def test_content_map_on_real_episodes():
    pytest.importorskip("yt_dlp")
    from transcript.youtube_subs import parse_json3

    root = os.environ["NARA_LIVE_SUBS_DIR"]
    for video_id, (start, n_promos) in LIVE_EXPECT.items():
        path = os.path.join(root, f"{video_id}.id.json3")
        assert os.path.exists(path), path
        with open(path, encoding="utf-8") as fh:
            cmap = cm.build_content_map(parse_json3(json.load(fh), "id"))
        assert abs(cmap["content_start"] - start) <= 3.0, (video_id, cmap["content_start"])
        assert len(cmap["promos"]) == n_promos, (video_id, cmap["promos"])
        assert cmap["outro_start"] is not None, video_id
        assert cmap["editor_highlights"], video_id
    assert glob.glob(os.path.join(root, "*.id.json3"))
