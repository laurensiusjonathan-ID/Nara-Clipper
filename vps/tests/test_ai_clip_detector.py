# vps/tests/test_ai_clip_detector.py
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import config
from core.ai_clip_detector import AIClipDetector, AIClipDetectionError


def _detector():
    """Fresh detector with a fake key so detect_clips passes its key gate."""
    det = AIClipDetector()
    det.api_key = 'test-key'
    return det


def _llm_clip(start, end, hook="Kok bisa?", hook_type="question",
              hs=85, ei=70, sh=90, youtube=None):
    return {
        "start": start, "end": end,
        "hook_strength": hs, "emotional_intensity": ei, "shareability": sh,
        "hook": hook, "reason": "Q&A lengkap", "hook_type": hook_type,
        "youtube": youtube if youtube is not None else
        {"title": "Rahasia jadi host TV", "caption": "Ternyata panjang...",
         "hashtags": ["#Shorts", "#karir"]},
    }


def _ok_response(clips):
    return json.dumps({"clips": clips})


# ============================================================
# Response parsing (both provider shapes handled in _call_llm_api;
# _parse_response works on the content string itself)
# ============================================================

def test_parse_maps_hook_to_text_and_scores():
    det = _detector()
    clips = det._parse_response(_ok_response([_llm_clip(180, 285)]))
    assert len(clips) == 1
    c = clips[0]
    assert c["text"] == "Kok bisa?"              # LLM hook lands in `text`
    assert c["hook_type"] == "question"          # consumed by hook_cover_generator
    assert c["viral_score"] == (85 + 70 + 90) / 3
    assert c["quality_score"] == c["viral_score"] / 100.0  # 0-1 rank field downstream
    assert c["youtube"]["title"] == "Rahasia jadi host TV"
    assert c["duration"] == 105.0
    assert "hook_ssml" not in c                  # vendored edit #4: dead field dropped
    assert set(c["platform_scores"]) == set(config.VIRAL_PLATFORMS)

def test_parse_legacy_1_10_score_expands_to_dimensions():
    det = _detector()
    raw = {"clips": [{"start": 0, "end": 60, "score": 8, "hook": "h", "hook_type": "quote"}]}
    clips = det._parse_response(json.dumps(raw))
    assert clips[0]["viral_score"] == 80.0

def test_parse_no_json_returns_empty():
    det = _detector()
    assert det._parse_response("no json here sorry") == []


# ============================================================
# Validation
# ============================================================

def test_validate_clips_clamps_drops_and_reassigns_ids():
    det = _detector()
    clips = [
        {"clip_id": 9, "start": 50, "end": 5000, "viral_score": 80},   # end clamped
        {"clip_id": 8, "start": 30, "end": 10, "viral_score": 90},     # start>=end dropped
        {"clip_id": 7, "start": 0, "end": 10, "viral_score": 85},      # too short dropped
        {"clip_id": 6, "start": 0, "end": 45, "viral_score": 70},
    ]
    out = det._validate_clips(clips, video_duration=200)
    assert [c["clip_id"] for c in out] == [1, 2]     # re-sorted by start, ids 1..n
    assert out[0]["start"] == 0 and out[0]["end"] == 45
    # 5000 -> clamped to 200 by duration, then trimmed to start+90 by
    # AI_CLIP_MAX_DURATION (root applies both, in that order)
    assert out[1]["end"] == 140


# ============================================================
# Campaign guardrails injection (vendored edit #1)
# ============================================================

def test_campaign_rules_block_in_system_prompt():
    det = _detector()
    det.language = 'id'
    prompt = det._build_system_prompt()
    assert "CAMPAIGN RULES" in prompt
    # Default Suara Berkelas rules: no diagnosis / no extreme narratives
    assert "diagnosis" in prompt
    assert "ekstrem" in prompt

def test_campaign_rules_absent_when_cleared(monkeypatch):
    monkeypatch.setattr(config, 'CAMPAIGN_CLIP_RULES', '')
    det = _detector()
    det.language = 'en'
    prompt = det._build_system_prompt()
    assert "CAMPAIGN RULES" not in prompt

def test_campaign_rules_override_threads_into_prompt(monkeypatch):
    monkeypatch.setattr(config, 'CAMPAIGN_CLIP_RULES', '- ALWAYS prefer clips about finance')
    det = _detector()
    det.language = 'id'
    assert "finance" in det._build_system_prompt()


# ============================================================
# Chunking (vendored edit #2)
# ============================================================

def _segments(n, text_len=100):
    return [{"start": i * 10.0, "end": i * 10.0 + 10.0, "text": "x" * text_len}
            for i in range(n)]

def test_split_transcript_respects_limit_at_boundaries(monkeypatch):
    monkeypatch.setattr(config, 'AI_CLIP_CHUNK_CHARS', 1000)
    det = _detector()
    transcript = {"language": "id", "segments": _segments(100)}  # ~116 chars/seg
    chunks = det._split_transcript(transcript)
    assert len(chunks) > 1
    # every chunk within the char budget (estimate), no segment lost/reordered
    joined = [seg for chunk in chunks for seg in chunk["segments"]]
    assert [s["start"] for s in joined] == [s["start"] for s in transcript["segments"]]
    for chunk in chunks:
        est = det._estimate_transcript_chars(chunk)
        assert est <= config.AI_CLIP_CHUNK_CHARS

def test_merge_dedupes_overlap_keeps_higher_viral_score():
    det = _detector()
    clips = [
        {"clip_id": 1, "start": 100, "end": 200, "viral_score": 78},
        {"clip_id": 2, "start": 110, "end": 210, "viral_score": 92},  # ~0.84 IoU with #1
        {"clip_id": 3, "start": 400, "end": 500, "viral_score": 80},
        {"clip_id": 4, "start": 410, "end": 505, "viral_score": 76},  # ~0.84 IoU with #3
    ]
    merged = det._merge_chunk_clips(clips, target_count=10)
    assert [(c["start"], c["viral_score"]) for c in merged] == [(110, 92), (400, 80)]
    assert [c["clip_id"] for c in merged] == [1, 2]  # re-sequential by start

def test_merge_trims_to_target():
    det = _detector()
    clips = [{"clip_id": i, "start": i * 100, "end": i * 100 + 50, "viral_score": 70 + i}
             for i in range(1, 6)]
    merged = det._merge_chunk_clips(clips, target_count=3)
    assert len(merged) == 3
    # highest viral scores survive the trim; result is chronological
    assert [c["viral_score"] for c in merged] == [73, 74, 75]

def test_detect_routes_to_chunked_and_merges(monkeypatch):
    det = _detector()
    calls = []

    def fake_single_stage(transcript, duration, target, duration_limit=None):
        calls.append((duration, target, duration_limit))
        first = transcript["segments"][0]["start"]
        # one clip per chunk window
        return [{"clip_id": 1, "start": first + 100, "end": first + 190,
                 "viral_score": 80}]

    monkeypatch.setattr(det, '_detect_clips_single_stage', fake_single_stage)
    monkeypatch.setattr(config, 'AI_CLIP_CHUNK_CHARS', 1000)
    # This test is about routing + merging, not the shipped supply: pin a
    # generous target so every non-overlapping chunk window survives the trim.
    monkeypatch.setattr(config, 'AI_CLIP_MIN_COUNT', 25)
    monkeypatch.setattr(config, 'AI_CLIP_MAX_COUNT', 25)

    transcript = {"language": "id", "segments": _segments(60)}  # forces ~7 chunks
    clips = det.detect_clips(transcript, video_duration_seconds=600)

    assert len(calls) >= 2, calls                        # actually chunked
    # chunked calls validate against the chunk's ABSOLUTE end, not the span
    for (_, _, limit) in calls:
        assert limit > 0
    assert len(clips) == len(calls)                      # non-overlapping windows kept
    assert [c["clip_id"] for c in clips] == list(range(1, len(clips) + 1))

def test_detect_single_call_for_small_transcript(monkeypatch):
    det = _detector()
    calls = []

    def fake_single_stage(transcript, duration, target, duration_limit=None):
        calls.append((duration, duration_limit))
        return [{"clip_id": 1, "start": 100, "end": 190, "viral_score": 80}]

    monkeypatch.setattr(det, '_detect_clips_single_stage', fake_single_stage)
    transcript = {"language": "id", "segments": _segments(10)}
    det.detect_clips(transcript, video_duration_seconds=100)
    # single-pass call: no chunked duration_limit override
    assert calls == [(100, None)]

def test_detect_chunked_raises_when_all_chunks_fail(monkeypatch):
    det = _detector()

    def boom(transcript, duration, target, duration_limit=None):
        raise AIClipDetectionError("LLM API timeout")

    monkeypatch.setattr(det, '_detect_clips_single_stage', boom)
    monkeypatch.setattr(config, 'AI_CLIP_CHUNK_CHARS', 1000)
    with pytest.raises(AIClipDetectionError):
        det.detect_clips({"language": "id", "segments": _segments(50)},
                         video_duration_seconds=500)

def test_detect_without_api_key_raises():
    det = AIClipDetector()
    det.api_key = ''
    with pytest.raises(AIClipDetectionError):
        det.detect_clips({"segments": _segments(3)}, 100)


# ============================================================
# job_flow wiring (AI branch semantics)
# ============================================================

def test_job_flow_ai_branch_saves_clips_ai_json(monkeypatch, tmp_path):
    import job_flow

    ai_clips = [{"clip_id": 1, "start": 10, "end": 70, "duration": 60,
                 "viral_score": 85, "quality_score": 0.85, "text": "hook kuat",
                 "hook_type": "question", "reason": "r", "youtube": {}}]

    class FakeDetector:
        def detect_clips(self, transcript, duration, speaker_data, language=None):
            self.args = (transcript, duration, speaker_data, language)
            return [dict(c) for c in ai_clips]

    fake = FakeDetector()
    monkeypatch.setattr(job_flow, 'ai_clip_detector', fake)
    monkeypatch.setattr(config, 'AI_CLIP_DETECTION_ENABLED', True)

    job_dir = str(tmp_path)
    out = job_flow.detect_clips('job-x', job_dir, 'video.mp4',
                                {'segments': []}, {'skipped': True},
                                video_duration=600, language='id')

    assert out == ai_clips
    assert os.path.exists(os.path.join(job_dir, 'clips_ai.json'))
    assert os.path.exists(os.path.join(job_dir, 'clips.json'))
    # speaker_data + language thread into the detector (root call shape)
    assert fake.args[2] == {'skipped': True} and fake.args[3] == 'id'


def _detect_with(monkeypatch, tmp_path, answers):
    """job_flow.detect_clips with a detector that returns / raises answers in turn."""
    import job_flow

    class FakeDetector:
        calls = 0

        def detect_clips(self, *a, **k):
            answer = answers[self.calls]
            self.calls += 1
            if isinstance(answer, Exception):
                raise answer
            return [dict(c) for c in answer]

    fake = FakeDetector()
    monkeypatch.setattr(job_flow, 'ai_clip_detector', fake)
    monkeypatch.setattr(config, 'AI_CLIP_DETECTION_ENABLED', True)
    return fake, lambda: job_flow.detect_clips('job-x', str(tmp_path), 'video.mp4', {'segments': []},
                                               None, video_duration=600)


def _scored(*scores):
    return [{"clip_id": i, "start": i * 100, "end": i * 100 + 60, "duration": 60, "viral_score": score}
            for i, score in enumerate(scores, 1)]


def test_only_the_best_clips_are_kept_before_the_render(monkeypatch, tmp_path):
    _, detect = _detect_with(monkeypatch, tmp_path, [_scored(80, 95, 78, 90)] * 2)
    monkeypatch.setattr(config, 'VPS_MAX_CLIPS', 2)
    assert [c['clip_id'] for c in detect()] == [2, 4]
    monkeypatch.setattr(config, 'VPS_MAX_CLIPS', 0)
    assert [c['clip_id'] for c in detect()] == [1, 2, 3, 4]


def test_rank_score_decides_when_present():
    import job_flow
    clips = _scored(95, 80)
    clips[0]['rank_score'], clips[1]['rank_score'] = 70, 88
    assert [c['clip_id'] for c in job_flow._keep_best_clips(clips, 1)] == [2]


def test_zero_clips_asks_the_llm_once_more(monkeypatch, tmp_path):
    empty = AIClipDetectionError("AI detected 0 clips")
    fake, detect = _detect_with(monkeypatch, tmp_path, [empty, _scored(80)])
    assert len(detect()) == 1 and fake.calls == 2
    fake, detect = _detect_with(monkeypatch, tmp_path, [empty, empty])
    with pytest.raises(AIClipDetectionError):
        detect()
    assert fake.calls == 2


def test_job_flow_ai_error_fails_job_no_fallback(monkeypatch, tmp_path):
    """Root semantics: AIClipDetectionError propagates; the non-AI branch must
    NOT run as a silent fallback."""
    import job_flow

    class FakeDetector:
        def detect_clips(self, *a, **k):
            raise AIClipDetectionError("LLM API key not configured")

    class WouldRun(Exception):
        pass

    class NoRunGenerator:
        def generate(self, *a, **k):
            raise WouldRun()

    monkeypatch.setattr(job_flow, 'ai_clip_detector', FakeDetector())
    monkeypatch.setattr(job_flow, 'clip_generator', NoRunGenerator())
    monkeypatch.setattr(config, 'AI_CLIP_DETECTION_ENABLED', True)

    with pytest.raises(AIClipDetectionError):
        job_flow.detect_clips('job-x', str(tmp_path), 'video.mp4',
                              {'segments': []}, None, video_duration=600)


def test_call_llm_skips_thinking_blocks(monkeypatch):
    """z.ai GLM-4.7 anthropic-compat prepends {'type':'thinking'} blocks;
    content[0].text was '' and silently ate the whole generation (live
    2026-10-05: 4,825 output tokens -> 0 clips)."""
    import requests as real_requests

    class FakeResp:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {'content': [
                {'type': 'thinking', 'thinking': 'menganalisis transkrip...'},
                {'type': 'text', 'text': '{"clips": []}'},
            ], 'usage': {'output_tokens': 10, 'input_tokens': 20}}

    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured['payload'] = json
        return FakeResp()

    monkeypatch.setattr(real_requests, 'post', fake_post)
    import core.ai_clip_detector as acd
    monkeypatch.setattr(acd.requests, 'post', fake_post)

    det = _detector()
    content, tokens = det._call_llm_api('sys', 'user')
    assert content == '{"clips": []}'
    assert tokens == 30


# ============================================================
# Content map (content-map edit #5): fields, prompt, header, masking
# ============================================================

def test_parse_keeps_the_opening_and_ranking_fields():
    det = _detector()
    raw = _llm_clip(180, 285)
    raw.update(topic_breadth=88.4, question_text="Kok bisa tetap tenang saat bangkrut ya?",
               keywords=["#keuangan", "mental", "keuangan", "keempat"],
               cold_open={"start": 272.0, "end": 277.5, "text": "Ternyata jalannya panjang"})
    c, = det._parse_response(_ok_response([raw]))
    assert c["topic_breadth"] == 88                    # int, clamped 0-100
    assert c["question_text"] == "Kok bisa tetap tenang saat bangkrut"   # max 6 words
    assert c["keywords"] == ["keuangan", "mental", "keempat"]   # '#' stripped, deduped, max 3
    assert c["cold_open"] == {"start": 272.0, "end": 277.5, "text": "Ternyata jalannya panjang"}
    # a clip without the new fields carries harmless defaults, no cold_open key
    plain, = det._parse_response(_ok_response([_llm_clip(180, 285)]))
    assert plain["topic_breadth"] is None and plain["question_text"] == "" and plain["keywords"] == []
    assert "cold_open" not in plain


@pytest.mark.parametrize("cold", [
    {"start": 280.0, "end": 295.0},          # mostly outside the clip (clamped to 5 s)
    {"start": 100.0, "end": 110.0},          # entirely before the clip
    {"start": 270.0, "end": 270.5},          # under one second
    {"start": "x", "end": 275.0},            # garbage
    "the payoff",                            # wrong type
])
def test_cold_open_that_is_not_usable_drops_the_field_not_the_clip(cold):
    det = _detector()
    raw = _llm_clip(180, 285)
    raw["cold_open"] = cold
    clips = det._parse_response(_ok_response([raw]))
    assert len(clips) == 1
    if cold.get("start") == 280.0 if isinstance(cold, dict) else False:
        assert clips[0]["cold_open"] == {"start": 280.0, "end": 285.0, "text": ""}   # clamped inside
    else:
        assert "cold_open" not in clips[0]


def test_cold_open_inside_a_sponsor_window_is_dropped():
    det = _detector()
    det._content_map = {"promos": [[275.0, 290.0]]}
    raw = _llm_clip(180, 285)
    raw["cold_open"] = {"start": 278.0, "end": 283.0, "text": "pakai kode promo"}
    clips = det._parse_response(_ok_response([raw]))
    assert "cold_open" not in clips[0]


def test_validate_drops_a_cold_open_left_outside_a_trimmed_clip():
    det = _detector()
    clips = [{"start": 100.0, "end": 195.0, "viral_score": 80, "duration": 95.0,
              "cold_open": {"start": 187.0, "end": 194.0, "text": "x"}}]
    out = det._validate_clips(clips, video_duration=600)      # trimmed to 100 + 90 = 190
    assert out[0]["end"] == 190.0 and "cold_open" not in out[0]
    clips = [{"start": 100.0, "end": 195.0, "viral_score": 80, "duration": 95.0,
              "cold_open": {"start": 180.0, "end": 186.0, "text": "x"}}]
    assert det._validate_clips(clips, video_duration=600)[0]["cold_open"]["start"] == 180.0


@pytest.mark.parametrize("language,anchor", [("id", "Konteks minimum"), ("en", "Minimum context")])
def test_system_prompt_swaps_complete_qa_for_minimum_context_and_the_loop(language, anchor):
    det = _detector()
    det.language = language
    prompt = det._build_system_prompt()
    assert anchor in prompt
    assert "Q&A lengkap" not in prompt and "Complete Q&A" not in prompt
    assert "berdiri sendiri" in prompt or "must stand alone" in prompt
    assert "username" in prompt.lower() and "rapid-fire" in prompt or "rapid-fire answers" in prompt
    for field in ("topic_breadth", "cold_open", "question_text", "keywords"):
        assert f'"{field}"' in prompt
    # campaign guardrails are untouched (vendored edit #1)
    assert "CAMPAIGN RULES" in prompt


def test_user_prompt_prepends_the_episode_structure():
    det = _detector()
    det.language = 'id'
    det._content_map = {
        "source": "rules", "content_start": 117.4, "promos": [[1504.33, 1557.59], [3317.53, 3372.43]],
        "outro_start": 4216.0, "editor_highlights": [{"t": 895.06, "text": "Musibah kalau dijadikan depresi"}],
    }
    prompt = det._build_indonesian_user_prompt("[00:10] montage", 70, 5)
    assert prompt.startswith("STRUKTUR EPISODE (WAJIB DIIKUTI):\n- Obrolan asli dimulai di 01:57.")
    assert "JENDELA SPONSOR / IKLAN (bukan konten, JANGAN dipilih): 25:04-25:57, 55:17-56:12" in prompt
    assert "Penutup episode (terima kasih penutup) dimulai di 70:16" in prompt
    assert '"Musibah kalau dijadikan depresi" @ 14:55' in prompt
    assert prompt.endswith("TRANSKRIP:\n[00:10] montage")       # transcript still last
    det.language = 'en'
    assert det._build_english_user_prompt("x", 70, 5).startswith("EPISODE STRUCTURE (MUST FOLLOW):")
    det._content_map = None
    assert det._build_indonesian_user_prompt("[00:10] montage", 70, 5).startswith("Transkrip 70 menit.")


def _episode():
    """A 12-segment transcript: intro block 0-200 s, conversation 200-1200 s,
    one sponsor insert 600-660 s (overlaps half of seg 6 + seg 7 + half of seg 8)."""
    segs = []
    for i in range(12):
        start = i * 100.0
        segs.append({"start": start, "end": start + 100.0, "text": f"bagian nomor {i} " + "kata " * 20})
    return {"language": "id", "segments": segs}


def test_detect_passes_the_map_and_masks_the_transcript(monkeypatch):
    det = _detector()
    seen = {}

    def fake_single_stage(transcript, duration, target, duration_limit=None):
        seen['segments'] = [s['start'] for s in transcript['segments']]
        seen['map'] = det._content_map
        return [{"clip_id": 1, "start": 300.0, "end": 370.0, "viral_score": 80}]

    monkeypatch.setattr(det, '_detect_clips_single_stage', fake_single_stage)
    transcript = _episode()
    cmap = {"source": "rules", "content_start": 200.0, "promos": [[600.0, 660.0]],
            "allowed": [[200.0, 600.0], [660.0, 1200.0]], "editor_highlights": []}
    det.detect_clips(transcript, video_duration_seconds=1200, content_map=cmap)
    # segments overlapping an allowed zone by >= 50%: 2-5 and 7-11 (0, 1 sit in
    # the intro; 6 overlaps the insert by 60%)
    assert seen['segments'] == [200.0, 300.0, 400.0, 500.0, 700.0, 800.0, 900.0, 1000.0, 1100.0]
    assert seen['map'] is cmap
    assert transcript['segments'][0]['start'] == 0.0                 # caller's dict untouched

    # VPS_MASK_TRANSCRIPT=0: the whole transcript reaches the LLM, map still passed
    seen.clear()
    monkeypatch.setattr(config, 'VPS_MASK_TRANSCRIPT', False)
    det.detect_clips(_episode(), video_duration_seconds=1200, content_map=cmap)
    assert len(seen['segments']) == 12 and seen['map'] is cmap


def test_target_count_defaults_are_the_new_supply():
    det = _detector()
    assert det.calculate_target_clips(70 * 60) == 7      # 70 min / 10
    assert det.calculate_target_clips(20 * 60) == 3      # floor AI_CLIP_MIN_COUNT
    assert det.calculate_target_clips(300 * 60) == 8     # ceiling AI_CLIP_MAX_COUNT


# ============================================================
# infer_content_start (LLM fallback for the content map)
# ============================================================

def _opening_transcript():
    segs = []
    for i in range(30):
        start = i * 8.0
        text = "oke sebelum kita mulai episode hari ini" if i < 14 else "pertama kalau kamu mau mulai investasi"
        segs.append({"start": start, "end": start + 8.0, "text": text,
                     "words": [{"word": w, "start": start + k * 0.5, "end": start + (k + 1) * 0.5}
                               for k, w in enumerate(text.split())]})
    return {"language": "id", "segments": segs}


def test_infer_content_start_snaps_the_llm_answer_to_a_word(monkeypatch):
    det = _detector()
    prompts = []

    def fake_call(system, user):
        prompts.append((system, user))
        return 'Sure! {"content_start": 113.9}', 10

    monkeypatch.setattr(det, '_call_llm_api', fake_call)
    value = det.infer_content_start(_opening_transcript(), language='id')
    assert value == 114.0                       # nearest word onset to 113.9 ("mulai")
    system, user = prompts[0]
    assert "content_start" in system and user.count("[") == 30
    assert "TRANSKRIP PEMBUKA" in user and "[02:14]" not in user      # only the first 4 minutes
    assert "[01:52] pertama kalau" in user                           # first 4 minutes only


@pytest.mark.parametrize("reply", ['no json', '{"content_start": "x"}', '{"content_start": 9999}',
                                   '{"content_start": 0}', ''])
def test_infer_content_start_rejects_unusable_answers(monkeypatch, reply):
    det = _detector()
    monkeypatch.setattr(det, '_call_llm_api', lambda s, u: (reply, 0))
    assert det.infer_content_start(_opening_transcript(), language='id') is None


def test_infer_content_start_never_raises(monkeypatch):
    det = _detector()

    def boom(system, user):
        raise RuntimeError("api down")

    monkeypatch.setattr(det, '_call_llm_api', boom)
    assert det.infer_content_start(_opening_transcript(), language='id') is None
    assert det.infer_content_start({"segments": []}, language='id') is None
    short = {"segments": [{"start": 0.0, "end": 20.0, "text": "halo semua hari ini kita bahas sesuatu"}]}
    assert det.infer_content_start(short, language='id') is None       # too short to have an opening block
