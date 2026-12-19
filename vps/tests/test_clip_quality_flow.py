# vps/tests/test_clip_quality_flow.py
"""Moment selection + opening wired through job_flow (docs/plans/2026-12-17-
clip-quality-and-content-map-design.md, phases 1 / 2 / 4):

  content map -> masked LLM view -> clip gate -> head trim -> rank score
  -> cold open + topic sticker -> hook cover off -> metadata / summary.json

Crop quality and face focus are NOT part of this: the reframe still receives
the same shot modes, only an optional timeline of source spans."""
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import config
import job_flow
from core.job_manager import create_job, get_job_metadata
from core.pipeline_helpers import build_final_clip_metadata
from core.timeline import frame_index
from core.utils import load_json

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
    return {"text": " ".join(s["text"] for s in segments), "language": "id",
            "source": "youtube_subs", "segments": segments}


# A compact Suara Berkelas-shaped episode: anchor 66.3, content 121.0,
# sponsor insert 1506.0-1571.0, outro 4320.0.
EPISODE = _transcript(
    (10.0, "Musibah kalau dijadikan depresi itu ngebuat hidup kita jadi hancur semua."),
    (66.0, "Oke, sebelum kita mulai episode hari ini aku cuma mau bilang ternyata mayoritas penonton belum subscribe."),
    (94.0, "Halo semuanya, kembali lagi di podcast Suara Berkelas."),
    (117.0, "Terima kasih sudah hadir lagi."),
    (121.0, "Sudah banyak podcast membahas uang, ribuan buku menulis tentang uang, tapi kenapa masih banyak orang yang punya problem dengan uang?"),
    (140.0, "Mungkin orang enggak nonton atau enggak baca buku itu ya."),
    (895.0, "Musibah kalau dijadikan depresi itu ngebuat hidup kita jadi hancur semua."),
    (1503.0, "Dan aku sangat butuh ini untuk masa depan."),
    (1506.0, "Terima kasih sudah menonton sampai di menit ini."),
    (1550.0, "Dan khusus warga berkelas yang nonton ini pakai voucher code kreatif untuk dapat potongan harga."),
    (1568.0, "Sampai jumpa di sana."),
    (1571.0, "Bagus banget karena aku ngerasa untuk orang bisa punya mental yang kuat itu pasti ada ketidaknyamanan."),
    (1600.0, "Ee jadi ceritanya gimana pengalamanmu pertama kali kerja?"),
    (4320.0, "Wow, terima kasih banyak Anggi sudah menginspirasi aku dan teman-teman yang menonton ini."),
)


class FakeDetector:
    """Detector stub: records how it was called, returns fixed clips."""

    def __init__(self, clips):
        self.clips = clips
        self.calls = []

    def detect_clips(self, transcript, duration, speaker_data, language=None, **kwargs):
        self.calls.append({'transcript': transcript, 'kwargs': kwargs})
        self.returned = [dict(c) for c in self.clips]      # the dicts the gate marks
        return self.returned


# ============================================================
# detect_clips: gate, head trim, rank
# ============================================================

def test_detect_clips_gates_trims_and_ranks_with_a_content_map(monkeypatch, tmp_path):
    import content_map

    transcript = EPISODE
    cmap = content_map.build_content_map(transcript)
    assert cmap['content_start'] == pytest.approx(121.0) and len(cmap['promos']) == 1

    intro = {'clip_id': 1, 'start': 100.0, 'end': 180.0, 'duration': 80.0, 'viral_score': 95.0,
             'quality_score': 0.95, 'text': 'h', 'reason': 'r', 'youtube': {}}
    promo = {'clip_id': 2, 'start': 1500.0, 'end': 1560.0, 'duration': 60.0, 'viral_score': 92.0,
             'quality_score': 0.92, 'text': 'h', 'reason': 'r', 'youtube': {}}
    clean = {'clip_id': 3, 'start': 1600.0, 'end': 1680.0, 'duration': 80.0, 'viral_score': 88.0,
             'quality_score': 0.88, 'text': 'h', 'reason': 'r', 'youtube': {}, 'topic_breadth': 90}
    fake = FakeDetector([intro, promo, clean])
    monkeypatch.setattr(job_flow, 'ai_clip_detector', fake)
    monkeypatch.setattr(config, 'AI_CLIP_DETECTION_ENABLED', True)

    out = job_flow.detect_clips('job-gate', str(tmp_path), 'video.mp4', transcript,
                                {'skipped': True}, video_duration=4400.0, language='id', cmap=cmap)

    # the LLM's detector got the map (it masks the transcript and writes the header)
    assert fake.calls[0]['kwargs'] == {'content_map': cmap}
    # the intro clip starts at the first real question; the insert clip is gone
    assert [(c['start'], c['end']) for c in out] == [(121.0, 180.0), (1600.3, 1680.0)]
    assert out[0]['gate'] == {'action': 'shifted', 'reason': 'intro', 'original': [100.0, 180.0]}
    assert out[0]['duration'] == 59.0
    # (the old snap step had already pulled its end back to the sentence end)
    assert fake.returned[1]['gate'] == {'action': 'dropped', 'reason': 'promo',
                                         'original': [1500.0, 1554.5]}
    # head trim: the clean clip no longer opens on "Ee"
    assert out[1]['head_trimmed'] == pytest.approx(0.3) and 'gate' not in out[1]
    # rank: viral + topic breadth (+ nothing: 895 s highlight is outside both)
    assert out[0]['rank_score'] == pytest.approx(0.6 * 95 + 0.4 * 95)   # no topic -> viral alone
    assert out[1]['rank_score'] == pytest.approx(0.6 * 88 + 0.4 * 90)
    assert out[1]['editor_highlight'] is False
    saved = load_json(os.path.join(str(tmp_path), 'clips.json'))
    assert [(c['start'], c['end']) for c in saved] == [(121.0, 180.0), (1600.3, 1680.0)]


def test_editor_highlight_gets_its_bonus_and_ouros_are_trimmed(monkeypatch, tmp_path):
    import content_map

    cmap = content_map.build_content_map(EPISODE)
    on_highlight = {'clip_id': 1, 'start': 890.0, 'end': 950.0, 'duration': 60.0, 'viral_score': 80.0,
                    'quality_score': 0.8, 'text': 'h', 'reason': 'r', 'youtube': {}}
    into_outro = {'clip_id': 2, 'start': 4260.0, 'end': 4340.0, 'duration': 80.0, 'viral_score': 80.0,
                  'quality_score': 0.8, 'text': 'h', 'reason': 'r', 'youtube': {}}
    monkeypatch.setattr(job_flow, 'ai_clip_detector', FakeDetector([on_highlight, into_outro]))
    monkeypatch.setattr(config, 'AI_CLIP_DETECTION_ENABLED', True)
    out = job_flow.detect_clips('job-hl', str(tmp_path), 'video.mp4', EPISODE,
                                {'skipped': True}, video_duration=4340.0, language='id', cmap=cmap)
    assert out[0]['editor_highlight'] is True and out[0]['rank_score'] == pytest.approx(80.0 + 8.0)
    assert out[1]['gate']['reason'] == 'outro' and out[1]['end'] == pytest.approx(4320.0)


def test_each_content_map_step_fails_soft(monkeypatch, tmp_path):
    import content_map

    cmap = {'content_start': 121.0, 'promos': [], 'outro_start': None, 'intro_anchor': 66.3,
            'editor_highlights': [], 'duration': 4400.0}
    clips = [{'clip_id': 1, 'start': 200.0, 'end': 260.0, 'duration': 60.0, 'viral_score': 80.0}]
    words = job_flow._flat_words(EPISODE)

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(content_map, 'gate_clips', boom)
    monkeypatch.setattr(content_map, 'trim_clip_heads', boom)
    monkeypatch.setattr(content_map, 'rank_clips', boom)
    assert job_flow._apply_content_map(list(clips), cmap, words) == clips   # untouched, no raise


def test_content_start_fallback_rebuilds_the_map_from_the_llm(monkeypatch, tmp_path):
    import content_map

    default_map = content_map.build_content_map(EPISODE, rules={'intro_anchors': ()})
    assert default_map['source'] == 'default' and default_map['content_start'] == 150.0
    fake = FakeDetector([{'clip_id': 1, 'start': 200.0, 'end': 260.0, 'duration': 60.0,
                          'viral_score': 80.0, 'text': 'h', 'reason': 'r', 'youtube': {}}])
    fake.infer_content_start = lambda transcript, language=None: 121.0
    monkeypatch.setattr(job_flow, 'ai_clip_detector', fake)
    monkeypatch.setattr(config, 'AI_CLIP_DETECTION_ENABLED', True)

    job_flow.detect_clips('job-llm', str(tmp_path), 'video.mp4', EPISODE,
                          {'skipped': True}, video_duration=4400.0, language='id', cmap=default_map)

    given = fake.calls[0]['kwargs']['content_map']
    assert given['source'] == 'llm' and given['content_start'] == 121.0
    saved = load_json(os.path.join(str(tmp_path), 'content_map.json'))
    assert saved['source'] == 'llm' and saved['content_start'] == 121.0

    # switch off: the conservative default stays and no LLM call is made
    monkeypatch.setattr(config, 'VPS_CONTENT_MAP_LLM', False)
    fake.calls.clear()
    job_flow.detect_clips('job-llm2', str(tmp_path), 'video.mp4', EPISODE,
                          {'skipped': True}, video_duration=4400.0, language='id', cmap=default_map)
    assert fake.calls[0]['kwargs']['content_map']['source'] == 'default'


def test_build_content_map_for_job_skips_short_sources(monkeypatch):
    assert job_flow.build_content_map_for_job({'segments': []}) is None
    short = _transcript((0.0, "halo semua hari ini kita bahas sesuatu yang singkat"))
    assert job_flow.build_content_map_for_job(short) is None          # nothing to skip
    assert job_flow.build_content_map_for_job(EPISODE)['source'] == 'rules'
    monkeypatch.setattr(config, 'VPS_CONTENT_MAP', False)
    assert job_flow.build_content_map_for_job(EPISODE) is None


def test_final_metadata_carries_the_new_fields_only_when_present():
    base = {'clip_id': 1, 'start': 1.0, 'end': 2.0, 'duration': 1.0, 'text': 't', 'quality_score': 0.9,
            'reason': 'r'}
    plain, = build_final_clip_metadata([dict(base)], {'skipped': True})
    assert 'rank_score' not in plain and 'cold_open' not in plain and 'hook_type' not in plain
    rich = dict(base, hook_type='question', question_text='kok bisa?', keywords=[], rank_score=87.0,
                topic_breadth=90, editor_highlight=False, gate={'action': 'shifted', 'reason': 'intro'},
                head_trimmed=0.3, output_duration=63.2, cold_open={'start': 150.0, 'end': 153.0})
    out, = build_final_clip_metadata([rich], {'skipped': True})
    assert out['hook_type'] == 'question' and out['rank_score'] == 87.0 and out['topic_breadth'] == 90
    assert out['editor_highlight'] is False and out['gate']['reason'] == 'intro'
    assert out['head_trimmed'] == 0.3 and out['output_duration'] == 63.2
    assert out['cold_open'] == {'start': 150.0, 'end': 153.0}
    assert 'keywords' not in out and 'question_text' in out            # empty values are not carried


# ============================================================
# Whole pipeline on the real 8 s fixture (real ffmpeg / MediaPipe)
# ============================================================

@pytest.fixture(scope='module')
def fixture_video(tmp_path_factory):
    if not shutil.which('ffmpeg'):
        pytest.skip('ffmpeg not available for fixture generation')
    path = tmp_path_factory.mktemp('media') / 'fixture.mp4'
    subprocess.run(
        ['ffmpeg', '-y', '-f', 'lavfi', '-i', 'testsrc2=duration=8:size=1920x1080:rate=30',
         '-f', 'lavfi', '-i', 'sine=frequency=440:duration=8',
         '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '30',
         '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(path)],
        capture_output=True, check=True)
    return str(path)


@pytest.fixture(autouse=True)
def _isolated_dirs(monkeypatch, tmp_path):
    temp, output = tmp_path / 'temp', tmp_path / 'output'
    temp.mkdir()
    output.mkdir()
    monkeypatch.setattr(config, 'TEMP_DIR', str(temp))
    monkeypatch.setattr(config, 'OUTPUT_DIR', str(output))
    monkeypatch.setattr(config, 'BASE_DIR', str(tmp_path))
    from core.batch_manager import batch_manager
    job_flow.jobs.clear()
    batch_manager.clear_pending()
    yield
    job_flow.jobs.clear()
    batch_manager.clear_pending()


TWO_CLIPS = [
    {'clip_id': 1, 'start': 0.5, 'end': 3.5, 'duration': 3.0, 'viral_score': 90, 'quality_score': 0.90,
     'text': 'kenapa kita selalu overthinking', 'reason': 'r', 'hook_type': 'question', 'topic_breadth': 30,
     'youtube': {'title': 'Kenapa Kita Overthinking?', 'caption': 'c', 'hashtags': ['#Shorts']},
     'tiktok': {}, 'instagram': {}},
    {'clip_id': 2, 'start': 4.0, 'end': 7.5, 'duration': 3.5, 'viral_score': 80, 'quality_score': 0.80,
     'text': 'berhenti mencari validasi', 'reason': 'r', 'hook_type': 'emotional', 'topic_breadth': 95,
     'question_text': 'Bagaimana berhenti mencari validasi?',
     'youtube': {'title': 'Berhenti Mencari Validasi', 'caption': 'c', 'hashtags': ['#Shorts']},
     'tiktok': {}, 'instagram': {}},
]


def _run_pipeline(monkeypatch, fixture_video, clips, transcript, **flow_config):
    def fake_get_transcript(url, audio_path, job_dir, language=None):
        from core.utils import save_json
        save_json(os.path.join(job_dir, 'transcript.json'), transcript)
        return transcript

    monkeypatch.setattr(job_flow, 'get_transcript', fake_get_transcript)
    fake = FakeDetector(clips)
    monkeypatch.setattr(job_flow, 'ai_clip_detector', fake)
    monkeypatch.setattr(config, 'AI_CLIP_DETECTION_ENABLED', True)
    monkeypatch.setattr(config, 'CLIP_SCORING_ENABLED', False)
    cover_calls = []
    monkeypatch.setattr(job_flow.hook_cover_generator, 'generate_cover',
                        lambda *a, **k: cover_calls.append(a) or None)
    for key, value in flow_config.items():
        monkeypatch.setattr(config, key, value)

    import reframe.hybrid_reframer as hr
    real_reframe = hr.reframe_clip
    reframe_calls = []

    def spy_reframe(video_path, out_path, modes, out_w=1080, out_h=1920, caption_file=None, **extra):
        reframe_calls.append({'modes': modes, 'caption_file': caption_file, **extra})
        return real_reframe(video_path, out_path, modes, out_w=out_w, out_h=out_h,
                            caption_file=caption_file, **extra)

    monkeypatch.setattr(hr, 'reframe_clip', spy_reframe)

    job_id = create_job('url', 'https://example.com/watch?v=quality', channel='T', title='Q')['job_id']
    job_flow.process_video_vps(job_id, fixture_video, 'https://example.com/watch?v=quality')
    job_dir = os.path.join(config.TEMP_DIR, job_id)
    return {
        'job_id': job_id, 'metadata': get_job_metadata(job_id), 'job_dir': job_dir,
        'final': load_json(os.path.join(job_dir, 'final_clips.json')),
        'summary': load_json(os.path.join(config.OUTPUT_DIR, 'id', job_id, 'summary.json')),
        'cover_calls': cover_calls, 'reframe_calls': reframe_calls,
    }


def test_hook_cover_on_by_default_and_sticker_off(monkeypatch, fixture_video):
    """The old hook style stays the default: every clip gets a TTS hook card
    (mocked here); the topic sticker stays off."""
    transcript = _transcript((0.0, "halo semua."), (4.0, "hari ini kita bahas sesuatu."))
    run = _run_pipeline(monkeypatch, fixture_video, TWO_CLIPS, transcript)
    assert run['metadata']['state'] == 'COMPLETED', run['metadata']
    assert len(run['cover_calls']) == 2                       # the TTS hook card runs per clip
    for clip_id in (1, 2):
        ass = open(os.path.join(run['job_dir'], 'clips', f'clip_{clip_id:02d}_caption.ass'),
                   encoding='utf-8').read()
        assert "Sticker" not in ass
    assert [c.get('fontsdir') for c in run['reframe_calls']] == [None, None]
    assert all('timeline' not in c for c in run['reframe_calls'])
    # no content map for an 8 s source: nothing is gated or ranked
    assert 'rank_score' not in run['final'][0] and 'content_map' not in run['summary']
    assert run['final'][0]['quality_score'] == 0.90


def test_hook_cover_switch_off_keeps_the_old_caption_flow(monkeypatch, fixture_video):
    """VPS_HOOK_COVER=0 ships the clip without the TTS card (no cover call)."""
    transcript = _transcript((0.0, "halo semua."), (4.0, "hari ini kita bahas sesuatu."))
    run = _run_pipeline(monkeypatch, fixture_video, TWO_CLIPS, transcript, HOOK_COVER_ENABLED=False)
    assert run['metadata']['state'] == 'COMPLETED'
    assert run['cover_calls'] == []
    assert all(c.get('cover_path') is None for c in run['final'])


def test_sticker_switch_when_enabled_adds_one_box_at_the_fixed_spot(monkeypatch, fixture_video):
    """VPS_TOPIC_STICKER=1: the question sits on frame 0 at the configured
    fixed spot (28%); the sticker font reaches libass via fontsdir."""
    transcript = _transcript((0.0, "halo semua."), (4.0, "hari ini kita bahas sesuatu."))
    run = _run_pipeline(monkeypatch, fixture_video, TWO_CLIPS, transcript, VPS_TOPIC_STICKER=True)
    assert run['metadata']['state'] == 'COMPLETED'
    for clip_id in (1, 2):
        ass = open(os.path.join(run['job_dir'], 'clips', f'clip_{clip_id:02d}_caption.ass'),
                   encoding='utf-8').read()
        assert ("Style: Sticker,Poppins Black,60,&H00202020,&H00202020,&H00FFFFFF,&H00FFFFFF,"
                "1,0,0,0,100,100,0,0,3,14,0,8,40,40,538,1") in ass
        assert ",Sticker,,0,0,0,,{\\fad(0,200)}" in ass
    assert [c.get('fontsdir') for c in run['reframe_calls']] == [config.FONTS_DIR, config.FONTS_DIR]


def test_hook_cover_runs_only_when_switched_on(monkeypatch, fixture_video):
    transcript = _transcript((0.0, "halo semua."))
    run = _run_pipeline(monkeypatch, fixture_video, TWO_CLIPS, transcript, HOOK_COVER_ENABLED=True,
                        VPS_TOPIC_STICKER=False)
    assert len(run['cover_calls']) == 2


def test_rank_score_orders_the_output_when_topic_scoring_is_on(monkeypatch, fixture_video):
    cmap = {'source': 'rules', 'intro_anchor': None, 'content_start': 0.0, 'promos': [], 'outro_start': None,
            'editor_highlights': [{'t': 6.0, 'text': 'x'}], 'allowed': [[0.0, 8.0]], 'duration': 8.0}
    monkeypatch.setattr(job_flow, 'build_content_map_for_job', lambda transcript: dict(cmap))
    transcript = _transcript((0.0, "halo semua."), (4.0, "hari ini kita bahas sesuatu."))

    run = _run_pipeline(monkeypatch, fixture_video, TWO_CLIPS, transcript)
    first, second = run['final']
    # clip 1 has the higher viral score (90), clip 2 the broader topic + the editor highlight
    assert (first['clip_id'], first['rank_score']) == (2, pytest.approx(0.6 * 80 + 0.4 * 95 + 8.0))
    assert (second['clip_id'], second['rank_score']) == (1, pytest.approx(0.6 * 90 + 0.4 * 30))
    assert first['quality_score'] == pytest.approx((48 + 38 + 8) / 100)     # rank drives order + name
    assert first['llm_quality_score'] == 0.80                              # the LLM's own score is kept
    outputs = sorted(f for f in os.listdir(os.path.join(config.OUTPUT_DIR, 'id', run['job_id']))
                     if f.endswith('.mp4'))
    assert outputs[0].startswith('clip_01_score94_') and outputs[1].startswith('clip_02_score66_')
    summary = run['summary']
    assert summary['content_map']['editor_highlights'] == [6.0]
    assert summary['clips'][0]['rank_score'] == pytest.approx(94.0)
    assert summary['clips'][0]['hook_type'] == 'emotional'
    assert summary['clips'][0]['question_text'] == 'Bagaimana berhenti mencari validasi?'
    assert os.path.exists(os.path.join(run['job_dir'], 'content_map.json'))

    # VPS_TOPIC_SCORE=0: the viral score alone decides (clip 1 first), rank still recorded
    run_off = _run_pipeline(monkeypatch, fixture_video, TWO_CLIPS, transcript, VPS_TOPIC_SCORE=False)
    assert [c['clip_id'] for c in run_off['final']] == [1, 2]
    assert run_off['final'][0]['quality_score'] == 0.90 and run_off['final'][0]['rank_score'] == pytest.approx(66.0)


COLD_OPEN_CLIPS = [
    {'clip_id': 1, 'start': 0.5, 'end': 7.5, 'duration': 7.0, 'viral_score': 90, 'quality_score': 0.90,
     'text': 'sisanya ditabung', 'reason': 'r', 'hook_type': 'quote',
     'cold_open': {'start': 4.0, 'end': 7.3, 'text': 'sisanya ditabung bukan dibelanjakan'},
     'youtube': {'title': 'Sisanya Ditabung', 'caption': 'c', 'hashtags': ['#Shorts']},
     'tiktok': {}, 'instagram': {}},
]
COLD_OPEN_TRANSCRIPT = _transcript(
    (0.5, "pertama pisahkan tabungan dan uang belanja."),
    (4.0, "sisanya ditabung bukan dibelanjakan itu prinsip yang aku pegang sekarang."),
)


def _fake_frame(monkeypatch, **info):
    import reframe.frame_check
    monkeypatch.setattr(reframe.frame_check, 'inspect_frame',
                        lambda path, t, **kwargs: dict(info, t=t))


def _extracted_clock(fixture_video):
    """(fps, origin) of the raw clip the pipeline extracts: its frames sit at
    origin + k/fps, and the extracted audio starts at 0 (the AAC priming), so
    origin is typically half a frame — never assume the grid starts at 0."""
    from core.clip_extractor import ClipExtractor
    out = ClipExtractor().extract_clip(job_id='clock-probe', clip_id=9, source_video=fixture_video,
                                       start_time=0.5, end_time=7.5)
    assert out['success'], out
    return job_flow._probe_video_clock(out['output_path'])


def test_cold_open_plays_the_payoff_first_and_keeps_the_shot_modes(monkeypatch, fixture_video):
    _fake_frame(monkeypatch, face=True, luma=128.0)
    run = _run_pipeline(monkeypatch, fixture_video, COLD_OPEN_CLIPS, COLD_OPEN_TRANSCRIPT,
                        VPS_COLD_OPEN=True)
    assert run['metadata']['state'] == 'COMPLETED', run['metadata']
    (call,) = run['reframe_calls']
    # the render gets the spans on the EXTRACTED clip's clock (0 = clip start,
    # 0.5 s) snapped to its REAL frame grid (origin + k/fps): the cold open
    # (raw 3.40-6.62 + lead-in/tail), then the whole clip from its first frame
    s0, e0 = call['timeline'][0]
    s1, e1 = call['timeline'][1]
    fps, origin = _extracted_clock(fixture_video)
    assert fps == pytest.approx(30.0) and 0.0 < origin < 1.0 / 30
    k0, k1 = frame_index(3.4, fps, origin), frame_index(6.62, fps, origin)
    assert (s0, e0) == pytest.approx((origin + k0 / fps - 2e-6, origin + k1 / fps - 2e-6), abs=1e-5)
    assert (e0 - s0) * fps == pytest.approx(k1 - k0, abs=1e-3)                    # whole frames
    assert s1 == pytest.approx(origin, abs=1e-5)                                  # just before frame 0
    assert e1 >= 7.5                                          # the clip's own end stays open
    # metadata keeps the episode clock
    tl, = [c for c in run['final']]
    assert (round(tl['timeline'][0]['src_start'], 3), round(tl['timeline'][0]['src_end'], 3)) == (3.9, 7.12)
    assert 'timeline' in tl
    # shot modes are decided on the raw clip exactly as for a contiguous render
    assert all(m['end'] > m['start'] for m in call['modes'])
    clip, = run['final']
    assert clip['output_duration'] == pytest.approx(e0 - s0 + 7.0)             # cold open + the clip
    assert clip['cold_open'] == {'start': 4.0, 'end': 7.3, 'text': 'sisanya ditabung bukan dibelanjakan'}
    # captions: the clip opens on the payoff, then the body from its first word
    ass = open(call['caption_file'], encoding='utf-8').read()
    first_caption = next(l for l in ass.splitlines() if l.startswith("Dialogue: 0,") or ",Hormozi," in l)
    assert "SISANYA" in first_caption
    # the rendered file really is cold open + body long (7.0 s body + ~3.23 s)
    # frame-exact: the rendered VIDEO is exactly cold-open frames + the clip's frames
    frames = int(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
         "stream=nb_read_frames", "-of", "csv=p=0", clip['final_path']],
        capture_output=True, text=True).stdout.strip() or 0)
    assert abs(frames / fps - clip['output_duration']) <= 1.0 / fps + 1e-6, (frames, clip['output_duration'])
    assert job_flow._probe_duration(clip['final_path']) > 10.0


def test_cold_open_is_dropped_when_frame0_shows_no_face(monkeypatch, fixture_video):
    _fake_frame(monkeypatch, face=False, luma=4.0)
    run = _run_pipeline(monkeypatch, fixture_video, COLD_OPEN_CLIPS, COLD_OPEN_TRANSCRIPT,
                        VPS_COLD_OPEN=True)
    assert run['metadata']['state'] == 'COMPLETED', run['metadata']
    (call,) = run['reframe_calls']
    assert 'timeline' not in call                                   # contiguous render
    clip, = run['final']
    assert job_flow._probe_duration(clip['final_path']) == pytest.approx(7.0, abs=0.15)


def test_frame0_check_nudges_the_cold_open_to_the_next_sentence(monkeypatch, fixture_video):
    import reframe.frame_check
    seen = []

    def fake_inspect(path, t, **kwargs):
        seen.append(round(t, 3))
        return {'face': t >= 3.5, 'luma': 128.0}                 # usable from the first word on
                                                              # (t is raw-clip time: 3.5 = episode 4.0)

    monkeypatch.setattr(reframe.frame_check, 'inspect_frame', fake_inspect)
    run = _run_pipeline(monkeypatch, fixture_video, COLD_OPEN_CLIPS, COLD_OPEN_TRANSCRIPT,
                        VPS_COLD_OPEN=True)
    (call,) = run['reframe_calls']
    # episode 3.90 (lead-in frame; raw clip time 3.40) -> next sentence onset,
    # the payoff's first word at 4.0 (raw 3.50)
    assert seen == [3.4, 3.5] and 'timeline' in call
    fps, origin = _extracted_clock(fixture_video)
    assert call['timeline'][0][0] == pytest.approx(origin + frame_index(3.5, fps, origin) / fps - 2e-6, abs=1e-5)
    assert job_flow._probe_duration(run['final'][0]['final_path']) > 9.5


def test_cold_open_switch_off_renders_contiguously(monkeypatch, fixture_video):
    _fake_frame(monkeypatch, face=True, luma=128.0)
    run = _run_pipeline(monkeypatch, fixture_video, COLD_OPEN_CLIPS, COLD_OPEN_TRANSCRIPT,
                        VPS_COLD_OPEN=False)
    (call,) = run['reframe_calls']
    assert 'timeline' not in call
    assert 'output_duration' not in run['final'][0]
    assert job_flow._probe_duration(run['final'][0]['final_path']) == pytest.approx(7.0, abs=0.15)


def test_video_clock_probe_reads_the_real_frame_grid(fixture_video):
    fps, origin = job_flow._probe_video_clock(fixture_video)
    assert fps == pytest.approx(30.0) and origin == pytest.approx(0.0)
    assert job_flow._probe_video_clock("/nonexistent/file.mp4") == (0.0, 0.0)


def test_inspect_frame_addresses_a_frame_by_index(fixture_video, tmp_path):
    import reframe.frame_check as fc
    # no face in a test pattern; luma is the whole frame's mean grey level
    info = fc.inspect_frame(fixture_video, 0.0, frame_index=0)
    assert info['face'] is False and info['luma'] > 20
    # a black clip is black
    black = str(tmp_path / "black.mp4")
    subprocess.run(['ffmpeg', '-y', '-f', 'lavfi', '-i', 'color=black:size=1920x1080:rate=30:duration=2',
                    '-pix_fmt', 'yuv420p', black], capture_output=True, check=True)
    assert fc.inspect_frame(black, 0.0, frame_index=0) == {'face': False, 'luma': 0.0, 'boxes': []}
    assert fc.inspect_frame("/nonexistent/file.mp4", 0.0) == {'face': False, 'luma': 0.0, 'boxes': []}
    assert fc.MIN_LUMA < 20          # a dark stage with a visible face is not "black"


def test_cold_open_snaps_to_the_real_frame_grid(monkeypatch, fixture_video):
    """An extract whose audio starts before its video puts the first frame at
    origin, not 0 (seen live). The cuts must land on origin + k/fps, otherwise
    a span's video is a frame longer/shorter than its audio."""
    _fake_frame(monkeypatch, face=True, luma=128.0)
    monkeypatch.setattr(job_flow, '_probe_video_clock', lambda path: (30.0, 0.023023))
    run = _run_pipeline(monkeypatch, fixture_video, COLD_OPEN_CLIPS, COLD_OPEN_TRANSCRIPT,
                        VPS_COLD_OPEN=True)
    (call,) = run['reframe_calls']
    s0, e0 = call['timeline'][0]
    assert s0 == pytest.approx(0.023023 + 102 / 30, abs=1e-5)        # first frame at/after 3.4
    assert (e0 - s0) * 30 == pytest.approx(round((e0 - s0) * 30), abs=1e-3)
    assert job_flow._probe_duration(run['final'][0]['final_path']) == pytest.approx(
        run['final'][0]['output_duration'], abs=0.15)

