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
