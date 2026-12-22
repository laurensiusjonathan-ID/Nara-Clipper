# vps/tests/test_metadata_gen.py
"""Unit tests for vps/metadata_gen.py — per-clip YouTube metadata via LLM.

All network is mocked (requests.post); nothing here requires LLM_API_KEY.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import requests

import config
import metadata_gen
from metadata_gen import (
    generate_clip_metadata,
    _build_user_prompt,
    _build_system_prompt,
    _parse_response,
)

TRANSCRIPT = {
    'text': 'halo semua.',
    'language': 'id',
    'segments': [
        {'id': 0, 'start': 0.0, 'end': 4.0, 'text': 'halo semua selamat datang', 'words': []},
        {'id': 1, 'start': 4.0, 'end': 8.0, 'text': 'hari ini kita bahas rahasia sukses', 'words': []},
    ],
}
CLIPS = [
    {'clip_id': 1, 'start': 0.5, 'end': 3.5, 'duration': 3.0, 'text': 'halo semua selamat datang'},
    {'clip_id': 2, 'start': 4.0, 'end': 7.0, 'duration': 3.0, 'text': 'hari ini kita bahas rahasia'},
]

VALID_RESPONSE = json.dumps({'clips': [
    {'clip_id': 1, 'title': 'Rahasia Sukses yang Jarang Dibahas', 'caption': 'Pembahasan menarik.',
     'hashtags': ['#Shorts', 'sukses', '']},
    {'clip_id': 2, 'title': 'Kesimpulan Pembahasan', 'caption': 'Ringkasan singkat.',
     'hashtags': ['#Shorts', '#karir']},
]})


@pytest.fixture
def no_llm_key(monkeypatch):
    monkeypatch.setattr(config, 'LLM_API_KEY', '', raising=False)

    def fake_get_key():
        return ''

    monkeypatch.setattr(config, 'get_llm_api_key', fake_get_key)


@pytest.fixture
def dummy_llm_key(monkeypatch):
    """Hermetic key slot: LLM-path tests behave the same on a fresh clone (no
    .env) and on a dev box with a real key loaded. Network stays mocked, so
    the value is never sent anywhere."""
    monkeypatch.delenv('ZAI_API_KEY', raising=False)
    monkeypatch.delenv('VIBEDE_API_KEY', raising=False)
    monkeypatch.setenv('LLM_API_KEY', 'test-key-llm')


def test_missing_key_returns_empty_without_network(monkeypatch, no_llm_key):
    """Graceful path: no key -> {} and requests.post must never be called."""
    def boom(*a, **k):
        raise AssertionError('network call attempted without LLM_API_KEY')

    monkeypatch.setattr(metadata_gen.requests, 'post', boom)
    assert generate_clip_metadata(TRANSCRIPT, CLIPS) == {}


def test_no_clips_returns_empty_without_network(monkeypatch, no_llm_key):
    def boom(*a, **k):
        raise AssertionError('network call attempted with no clips')

    monkeypatch.setattr(metadata_gen.requests, 'post', boom)
    assert generate_clip_metadata(TRANSCRIPT, []) == {}


def test_prompt_batches_all_clips_with_excerpts():
    """One prompt carries every clip id + transcript excerpt from its window."""
    system = _build_system_prompt('id')
    user = _build_user_prompt(TRANSCRIPT, CLIPS)
    assert 'clip_id: 1' in user and 'clip_id: 2' in user
    assert 'halo semua selamat datang' in user       # from segment 0 (overlaps clip 1)
    assert 'rahasia' in user                          # from segment 1 (overlaps clip 2)
    assert 'clip_id' in user and 'hashtags' in user   # JSON contract present
    assert 'JSON' in system


def test_generate_makes_exactly_one_llm_call(monkeypatch, dummy_llm_key):
    """All clips share one batched call; both clips come back parsed."""
    calls = []

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {'choices': [{'message': {'content': VALID_RESPONSE}}]}

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append({'url': url, 'headers': headers, 'payload': json})
        return FakeResp()

    monkeypatch.setattr(metadata_gen.requests, 'post', fake_post)

    result = generate_clip_metadata(TRANSCRIPT, CLIPS, language='id')

    assert len(calls) == 1
    sent_user = calls[0]['payload']['messages'][-1]['content']
    assert 'clip_id: 1' in sent_user and 'clip_id: 2' in sent_user
    assert result[1]['title'] == 'Rahasia Sukses yang Jarang Dibahas'
    assert result[1]['caption'] == 'Pembahasan menarik.'
    # hashtag normalization: '#' added, empties dropped
    assert result[1]['hashtags'] == ['#Shorts', '#sukses']
    assert result[2]['hashtags'] == ['#Shorts', '#karir']


def test_openai_request_format(monkeypatch, dummy_llm_key):
    """OpenAI-format provider (vibede) -> Bearer auth + system role in messages.
    (Shipped default is zai/anthropic — covered by the test below.)"""
    monkeypatch.setattr(config, 'LLM_API_PROVIDER', 'vibede')
    captured = {}

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {'choices': [{'message': {'content': VALID_RESPONSE}}]}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured['headers'] = headers
        captured['payload'] = json
        return FakeResp()

    monkeypatch.setattr(metadata_gen.requests, 'post', fake_post)
    generate_clip_metadata(TRANSCRIPT, CLIPS, language='id')

    assert 'Authorization' in captured['headers']
    assert captured['headers']['Authorization'].startswith('Bearer ')
    roles = [m['role'] for m in captured['payload']['messages']]
    assert roles == ['system', 'user']


def test_anthropic_request_format(monkeypatch):
    """Provider with format=anthropic (e.g. zai) -> x-api-key + top-level system."""
    captured = {}

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {'content': [{'text': VALID_RESPONSE}]}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured['headers'] = headers
        captured['payload'] = json
        return FakeResp()

    monkeypatch.setattr(metadata_gen.requests, 'post', fake_post)
    monkeypatch.setattr(config, 'LLM_API_PROVIDER', 'zai')
    # ZAI_API_KEY wins over the generic slot — set the provider var directly
    monkeypatch.setenv('ZAI_API_KEY', 'test-key-zai')
    monkeypatch.delenv('LLM_API_KEY', raising=False)

    result = generate_clip_metadata(TRANSCRIPT, CLIPS, language='id')

    assert captured['headers']['x-api-key'] == 'test-key-zai'
    assert 'anthropic-version' in captured['headers']
    assert 'system' in captured['payload'] and captured['payload']['messages'] == [
        {'role': 'user', 'content': captured['payload']['messages'][0]['content']}]
    assert result[1]['title'] == 'Rahasia Sukses yang Jarang Dibahas'


def test_malformed_response_returns_empty(monkeypatch, dummy_llm_key):
    """Non-JSON LLM output -> {} (no exception, no partial data)."""

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {'choices': [{'message': {'content': 'Maaf, saya tidak bisa membuat JSON.'}}]}

    monkeypatch.setattr(metadata_gen.requests, 'post', lambda *a, **k: FakeResp())
    assert generate_clip_metadata(TRANSCRIPT, CLIPS, language='id') == {}


def test_json_with_bad_entries_skipped(monkeypatch, dummy_llm_key):
    """Wrong clip_id types / non-dict entries are skipped, good ones kept."""
    response = json.dumps({'clips': [
        {'clip_id': 'not-an-int', 'title': 'x'},
        'garbage',
        {'clip_id': 2, 'title': 'Judul Oke', 'caption': 'c', 'hashtags': ['#a']},
    ]})

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {'choices': [{'message': {'content': response}}]}

    monkeypatch.setattr(metadata_gen.requests, 'post', lambda *a, **k: FakeResp())
    result = generate_clip_metadata(TRANSCRIPT, CLIPS, language='id')
    assert set(result.keys()) == {2}
    assert result[2]['title'] == 'Judul Oke'


def test_parse_response_malformed_is_empty():
    assert _parse_response('') == {}
    assert _parse_response(None) == {}
    assert _parse_response('{"clips": "not-a-list"}') == {}


def test_llm_http_error_returns_empty(monkeypatch, dummy_llm_key):
    """HTTP/timeout errors are swallowed -> {} (never fails the job)."""

    def boom(*a, **k):
        raise requests.exceptions.Timeout('LLM API timeout')

    monkeypatch.setattr(metadata_gen.requests, 'post', boom)
    assert generate_clip_metadata(TRANSCRIPT, CLIPS, language='id') == {}


def test_excerpt_falls_back_to_clip_text():
    """Transcript without overlapping segments -> clip['text'] as excerpt."""
    transcript = {'language': 'id', 'segments': [
        {'id': 0, 'start': 100.0, 'end': 110.0, 'text': 'jauh dari clip', 'words': []}]}
    excerpt = metadata_gen._clip_excerpt(transcript, {'clip_id': 1, 'start': 0, 'end': 5, 'text': 'fallback teks'})
    assert excerpt == 'fallback teks'


def test_excerpt_truncated_to_limit():
    long_transcript = {'segments': [{'id': 0, 'start': 0.0, 'end': 10.0, 'text': 'kata ' * 500, 'words': []}]}
    excerpt = metadata_gen._clip_excerpt(long_transcript, {'clip_id': 1, 'start': 0, 'end': 10, 'text': ''})
    assert len(excerpt) <= metadata_gen._EXCERPT_CHARS


def test_anthropic_thinking_block_skipped(monkeypatch):
    """GLM-4.7 z.ai prepends thinking blocks; content[0].text was ''."""
    from metadata_gen import _call_llm

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {'content': [
                {'type': 'thinking', 'thinking': '...reasoning...'},
                {'type': 'text', 'text': VALID_RESPONSE},
            ]}

    monkeypatch.setattr(metadata_gen.requests, 'post',
                        lambda *a, **k: FakeResp())
    monkeypatch.setattr(config, 'LLM_API_PROVIDER', 'zai')
    monkeypatch.setenv('ZAI_API_KEY', 'k')
    assert _call_llm('sys', 'user') == VALID_RESPONSE


# ============================================================
# Title rule (docs/plans/2026-12-17-clip-quality-and-content-map-design.md §5.9)
# ============================================================

def test_titles_are_short_everyday_language_and_credit_the_episode():
    for lang in ('id', 'en'):
        system = _build_system_prompt(lang)
        assert "45" in system and "100" not in system
        assert "#podcast" in system and "#Shorts" in system
        assert "pertanyaan" in system or "a question is fine" in system
    user = _build_user_prompt(TRANSCRIPT, CLIPS)
    assert "<=45 chars" in user and "<=100" not in user
    assert "timestamp: " in user                      # minute mark for the episode credit


def test_fit_title_cuts_on_a_word_boundary():
    from metadata_gen import TITLE_MAX_CHARS, _fit_title
    assert TITLE_MAX_CHARS == 45
    assert _fit_title('Rahasia Sukses yang Jarang Dibahas') == 'Rahasia Sukses yang Jarang Dibahas'
    fitted = _fit_title('Rahasia sukses yang jarang dibahas orang-orang di dunia ini')
    assert fitted == 'Rahasia sukses yang jarang dibahas…' and len(fitted) <= TITLE_MAX_CHARS
    # a single long word: the first 45 characters, no dangling mark
    long_word = 'supercalifragilisticexpialidocious' * 2
    assert _fit_title(long_word) == long_word[:TITLE_MAX_CHARS]
    assert _fit_title(None) == '' and _fit_title('   ') == ''
    assert _fit_title('kata ' * 30, 10) == 'kata kata'   # words too short to leave a sensible cut


def test_parse_response_applies_the_title_limit():
    raw = json.dumps({'clips': [
        {'clip_id': 1, 'title': 'x' * 120, 'caption': 'c', 'hashtags': []},
        {'clip_id': 2, 'title': 'Judul Oke', 'caption': 'c', 'hashtags': ['#a']},
    ]})
    result = _parse_response(raw)
    assert result[1]['title'] == 'x' * 45 and result[2]['title'] == 'Judul Oke'


def test_parse_response_carries_tiktok_block():
    """Flat tiktok_* keys -> parsed['tiktok'] with fitted title + normalized tags."""
    raw = json.dumps({'clips': [
        {'clip_id': 1, 'title': 'Judul', 'caption': 'c', 'hashtags': [],
         'tiktok_title': 'Hook panjang yang melebihi batas karakter TikTok sekali',
         'tiktok_caption': 'Teeser pendek.', 'tiktok_hashtags': ['fyp', '#podcast', '']},
        {'clip_id': 2, 'title': 'Judul 2', 'caption': 'c', 'hashtags': []},
    ]})
    result = _parse_response(raw)
    assert 'tiktok' not in result[2]                      # no tiktok fields -> no key
    tt = result[1]['tiktok']
    assert tt['title'].startswith('Hook panjang yang melebihi') and len(tt['title']) <= metadata_gen.TIKTOK_TITLE_MAX_CHARS
    assert tt['caption'] == 'Teeser pendek.'
    assert tt['hashtags'] == ['#fyp', '#podcast']         # '#' added, empties dropped


def test_parse_response_tiktok_only_fields_still_parsed():
    """tiktok fields present without youtube title -> tiktok dict, empty youtube title."""
    raw = json.dumps({'clips': [{'clip_id': 3, 'tiktok_title': 'Hook', 'tiktok_caption': 'c'}]})
    result = _parse_response(raw)
    assert result[3]['title'] == ''
    assert result[3]['tiktok'] == {'title': 'Hook', 'caption': 'c', 'hashtags': []}


def test_prompt_contract_mentions_tiktok_fields():
    for lang in ('id', 'en'):
        system = _build_system_prompt(lang)
        assert 'tiktok_title' in system and 'tiktok_caption' in system
        assert '40' in system and '80' in system          # hook + caption limits
        assert '#fyp' in system
    user = _build_user_prompt(TRANSCRIPT, CLIPS)
    assert '"tiktok_title"' in user and '"tiktok_hashtags"' in user
