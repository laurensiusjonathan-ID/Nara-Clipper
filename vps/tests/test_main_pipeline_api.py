# vps/tests/test_main_pipeline_api.py
"""Task 10 integration tests: full API surface + torch-free VPS job flow.

Runs from both vps/ and the repo root (conftest.py pins config/core/main_pipeline
to the vps/ copies). The happy-path test is the integration gate: it drives
job_flow.process_video_vps end to end against a REAL ffmpeg-generated 1080p
fixture (real gate, real clip extraction, real MediaPipe hybrid reframe, real
composition) with only the network legs stubbed (transcript provider, LLM scorer,
hook-cover TTS).
"""
import json
import os
import shutil
import subprocess
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import config
import job_flow
from core.job_manager import create_job, get_job_metadata
from core.utils import load_json
from gate import GateResult

ROOT_STATUS_KEYS = {
    'job_id', 'state', 'phase_progress', 'overall_progress',
    'message', 'eta', 'created_at', 'updated_at', 'error',
}


@pytest.fixture(autouse=True)
def _clean_job_tracker():
    """Reset shared in-memory state around every test.

    job_flow.jobs is the module-level tracker shared with main_pipeline; clearing
    it before/after each test keeps assertions like `job_flow.jobs == {}`
    independent of test execution order. The BatchManager singleton's pending
    queue is cleared too so batch state cannot leak between tests.
    """
    from core.batch_manager import batch_manager

    job_flow.jobs.clear()
    batch_manager.clear_pending()
    yield
    job_flow.jobs.clear()
    batch_manager.clear_pending()


@pytest.fixture(scope='module')
def fixture_video(tmp_path_factory):
    """Real 8s 1920x1080 testsrc2 clip with a sine audio track (ffmpeg lavfi)."""
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('ffmpeg not available for fixture generation')
    path = tmp_path_factory.mktemp('media') / 'fixture.mp4'
    subprocess.run(
        [ffmpeg, '-y',
         '-f', 'lavfi', '-i', 'testsrc2=duration=8:size=1920x1080:rate=30',
         '-f', 'lavfi', '-i', 'sine=frequency=440:duration=8',
         '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '30',
         '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(path)],
        capture_output=True, check=True)
    assert path.exists() and path.stat().st_size > 0
    return str(path)


@pytest.fixture
def client():
    from main_pipeline import app
    app.config['TESTING'] = True
    return app.test_client()


@pytest.fixture
def vps_dirs(monkeypatch, tmp_path):
    """Isolate job dirs under tmp_path.

    job_manager/job_flow read config.TEMP_DIR / config.OUTPUT_DIR at call time, so
    patching the config attributes is enough for them. ClipExtractor captured
    config.BASE_DIR at import time (root main.py instantiation pattern), so the
    flow gets a fresh instance whose clips dir lives under the isolated root.
    config.BASE_DIR is patched for call-time readers (CaptionManager saves the
    per-clip caption JSON under <BASE_DIR>/temp/<job>/captions/).
    """
    temp = tmp_path / 'temp'
    output = tmp_path / 'output'
    temp.mkdir()
    output.mkdir()
    monkeypatch.setattr(config, 'TEMP_DIR', str(temp))
    monkeypatch.setattr(config, 'OUTPUT_DIR', str(output))
    monkeypatch.setattr(config, 'BASE_DIR', str(tmp_path))

    from core.clip_extractor import ClipExtractor
    monkeypatch.setattr(job_flow, 'clip_extractor', ClipExtractor(base_dir=str(tmp_path)))
    return tmp_path


def test_health_still_works(client):
    """Regression guard: the Task 2 health contract survives the full API surface."""
    resp = client.get('/api/health')
    assert resp.status_code == 200
    body = resp.get_json()
    assert body['app_mode'] == 'vps'
    assert body['torch_free'] is True


def test_download_video_rejects_low_res(monkeypatch, client, vps_dirs):
    """Pre-gate failure: 422 {'error', 'job_id': None} and NO job/download starts."""
    from main_pipeline import pre_gate_url  # patch where it is used

    reason = 'Source max resolution 720p is below mandatory 1080p'

    def fake_pre_gate(url):
        return GateResult(False, 720, reason)

    monkeypatch.setattr('main_pipeline.pre_gate_url', fake_pre_gate)

    class CountingDownloader:
        def __init__(self):
            self.info_calls = []
            self.download_calls = []

        def get_video_info(self, url):
            self.info_calls.append(url)
            return {}

        def download(self, url, output_dir=None, filename=None):
            self.download_calls.append(url)
            raise AssertionError('download must not run when the pre-gate rejects')

        def download_thumbnail(self, thumbnail_url, output_path):
            return None

    fake_downloader = CountingDownloader()
    monkeypatch.setattr('main_pipeline.downloader', fake_downloader)

    resp = client.post('/api/download-video', json={'url': 'https://youtu.be/lowres123'})

    assert resp.status_code == 422
    body = resp.get_json()
    assert body['error'] == reason
    assert body['job_id'] is None

    # Neither the metadata fetch nor the download/job creation path may run
    assert fake_downloader.info_calls == []
    assert fake_downloader.download_calls == []
    assert os.listdir(str(vps_dirs / 'temp')) == []
    assert job_flow.jobs == {}


def test_download_video_creates_job(monkeypatch, client, vps_dirs):
    """Pre-gate pass: job created, agent-shaped response, thread wired correctly."""
    captured = {}

    class FakeThread:
        def __init__(self, target=None, args=(), kwargs=None):
            self.target = target
            self.args = args
            captured['target'] = target
            captured['args'] = args

        def start(self):
            captured['started'] = True  # do NOT run the background job here

    monkeypatch.setattr(threading, 'Thread', FakeThread)
    monkeypatch.setattr('main_pipeline.pre_gate_url',
                        lambda url: GateResult(True, 1080, 'OK: 1080p available (>= 1080p)'))

    class FakeDownloader:
        def get_video_info(self, url):
            return {'title': 'A Great Video', 'uploader': 'Test Channel', 'thumbnail': ''}

        def download(self, url, output_dir=None, filename=None):
            raise AssertionError('download runs in the background thread, not in the route')

        def download_thumbnail(self, thumbnail_url, output_path):
            return None

    monkeypatch.setattr('main_pipeline.downloader', FakeDownloader())

    resp = client.post('/api/download-video', json={'url': 'https://youtu.be/abc123def'})

    assert resp.status_code == 200
    body = resp.get_json()
    job_id = body.get('job_id')
    assert job_id, body
    assert body['message'] == 'Download started'

    # Root contract: the background thread targets the download+process flow
    assert captured['target'] is job_flow.download_and_process_vps
    assert captured['args'] == (job_id, 'https://youtu.be/abc123def')
    assert captured.get('started') is True

    # Job is registered in the in-memory tracker and on disk (metadata.json)
    assert job_id in job_flow.jobs
    assert job_flow.jobs[job_id]['status'] == 'downloading'
    metadata = get_job_metadata(job_id)
    assert metadata['source_channel'] == 'Test Channel'
    assert metadata['video_title'] == 'A Great Video'

    # Job appears in /api/jobs (TEMP_DIR metadata scan)
    resp = client.get('/api/jobs')
    assert resp.status_code == 200
    listed = {j['job_id']: j for j in resp.get_json()['jobs']}
    assert job_id in listed
    assert listed[job_id]['state'] == 'QUEUED'


def test_status_endpoint_shape(monkeypatch, client, vps_dirs):
    """GET /api/status/<job_id> returns root main.py:763's exact key set."""
    metadata = create_job('url', 'https://youtu.be/statustest', channel='Test', title='Status')
    job_id = metadata['job_id']

    # Root's status route only serves jobs known to the in-memory tracker
    job_flow.jobs[job_id] = {'status': 'processing', 'progress': 0, 'message': ''}

    resp = client.get(f'/api/status/{job_id}')
    assert resp.status_code == 200
    body = resp.get_json()

    # Same key set as root (metadata.json present -> merged shape)
    assert ROOT_STATUS_KEYS <= set(body.keys())
    assert body['job_id'] == job_id
    assert body['state'] == 'QUEUED'
    assert body['overall_progress'] == 0
    assert body['error'] is None
    assert 'recovery_suggestion' not in body  # only for FAILED with error

    # Same handler serves /api/batch/progress/<job_id> (root main.py:764)
    resp = client.get(f'/api/batch/progress/{job_id}')
    assert resp.status_code == 200
    assert ROOT_STATUS_KEYS <= set(resp.get_json().keys())

    # Unknown job -> root's 404 shape
    assert client.get('/api/status/does-not-exist').status_code == 404


def test_process_video_vps_happy_path(monkeypatch, tmp_path, vps_dirs, fixture_video):
    """The money test: full torch-free pipeline on a real 1080p fixture.

    Stubbed: transcript provider (network), LLM scorer, hook-cover TTS.
    Real: post-download gate, audio extraction, clip extraction, MediaPipe face
    sampling, PySceneDetect shot detection, hybrid ffmpeg reframe, composition,
    metadata/output assembly.
    """
    # (b) transcript fetch leg -> fake provider that persists transcript.json
    def fake_get_transcript(url, audio_path, job_dir, language=None):
        transcript = {
            'text': 'halo semua. hari ini kita bahas sesuatu yang penting.',
            'language': 'id',
            'source': 'youtube_subs',
            'segments': [
                {'id': 0, 'start': 0.0, 'end': 4.0, 'text': 'halo semua.', 'words': []},
                {'id': 1, 'start': 4.0, 'end': 8.0, 'text': 'hari ini kita bahas sesuatu.', 'words': []},
            ],
        }
        from core.utils import save_json
        save_json(os.path.join(job_dir, 'transcript.json'), transcript)
        return transcript

    monkeypatch.setattr(job_flow, 'get_transcript', fake_get_transcript)

    # (c) scorer leg -> fixed 2 clips inside the 8s fixture duration
    fixed_clips = [
        {'clip_id': 1, 'start': 0.5, 'end': 3.5, 'duration': 3.0,
         'text': 'halo semua hari ini kita bahas', 'quality_score': 0.9,
         'reason': 'opening segment'},
        {'clip_id': 2, 'start': 4.0, 'end': 7.0, 'duration': 3.0,
         'text': 'kesimpulan dari pembahasan', 'quality_score': 0.8,
         'reason': 'closing segment'},
    ]

    class FakeScorer:
        def score_and_filter(self, clips):
            self.called = True
            return [dict(c) for c in fixed_clips]

    fake_scorer = FakeScorer()
    # Force the NON-AI branch: this test pins the clip_generator+scorer path.
    # (config default AI_CLIP_DETECTION_ENABLED=True routes to the vendored
    # ai_clip_detector - covered by test_process_video_vps_ai_clip_detection.)
    monkeypatch.setattr(config, 'AI_CLIP_DETECTION_ENABLED', False)
    monkeypatch.setattr(config, 'CLIP_SCORING_ENABLED', True)
    monkeypatch.setattr(job_flow, 'clip_scorer', fake_scorer)

    # hook-cover TTS hits the network; stub only the cover leg (composition stays real)
    monkeypatch.setattr(job_flow.hook_cover_generator, 'generate_cover', lambda *a, **k: None)

    # Per-clip YouTube metadata: spy the real generator (network leg is stubbed
    # with a fixed response so the REAL parse path feeds the merge)
    fake_llm_response = json.dumps({'clips': [
        {'clip_id': 1, 'title': 'Rahasia Sukses Hari Ini', 'caption': 'Pembahasan pembuka.',
         'hashtags': ['#Shorts', '#sukses']},
        {'clip_id': 2, 'title': 'Kesimpulan yang Wajib Tahu', 'caption': 'Ringkasan penutup.',
         'hashtags': ['#Shorts', '#karir']},
    ]})

    class FakeMetaResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {'choices': [{'message': {'content': fake_llm_response}}]}

    meta_calls = []
    monkeypatch.setattr('metadata_gen.requests.post',
                        lambda *a, **k: (meta_calls.append(1), FakeMetaResp())[1])
    # Force a key so the real generator proceeds past its missing-key gate
    # regardless of the ambient environment
    monkeypatch.setattr(config, 'get_llm_api_key', lambda: 'test-key', raising=False)

    # Capture what the flow merged (job_flow imports the function by name)
    real_generate = job_flow.generate_clip_metadata
    meta_results = []

    def spy_generate(transcript_data, clips, language=None):
        result = real_generate(transcript_data, clips, language=language)
        meta_results.append(dict(result))
        return result

    monkeypatch.setattr(job_flow, 'generate_clip_metadata', spy_generate)

    # Caption burn-in spy: wrap the REAL hybrid reframer so the assertion checks
    # the reframe actually received the clip's ASS file (and still burns it for real)
    import reframe.hybrid_reframer as hr
    real_reframe_clip = hr.reframe_clip
    caption_files_seen = []

    def spy_reframe_clip(video_path, out_path, modes, out_w=1080, out_h=1920, caption_file=None,
                         **extra):
        # extra: timeline / fontsdir — only sent when a cold open / sticker is on
        caption_files_seen.append(caption_file)
        return real_reframe_clip(video_path, out_path, modes, out_w=out_w, out_h=out_h,
                                 caption_file=caption_file, **extra)

    monkeypatch.setattr(hr, 'reframe_clip', spy_reframe_clip)

    job_id = create_job('url', 'https://example.com/watch?v=fixture',
                        channel='Test', title='Fixture')['job_id']

    job_flow.process_video_vps(job_id, fixture_video, 'https://example.com/watch?v=fixture')

    assert fake_scorer.called

    # Job reached COMPLETED via the real state machine
    metadata = get_job_metadata(job_id)
    assert metadata['state'] == 'COMPLETED', metadata
    assert metadata['processing_duration_seconds'] >= 0

    job_dir = os.path.join(config.TEMP_DIR, job_id)

    # transcript + speaker artifacts written during TRANSCRIBING
    assert os.path.exists(os.path.join(job_dir, 'transcript.json'))
    assert os.path.exists(os.path.join(job_dir, 'speaker_data.json'))

    # hybrid reframer produced 9:16 clips in job_dir/clips/ (1080x1920)
    clips_dir = os.path.join(job_dir, 'clips')
    nine_by_six = sorted(f for f in os.listdir(clips_dir) if f.endswith('_9x16.mp4'))
    assert len(nine_by_six) == 2, nine_by_six
    for name in nine_by_six:
        w, h = job_flow._probe_dims(os.path.join(clips_dir, name))
        assert (w, h) == (1080, 1920), (name, w, h)

    # caption burn-in (spec §5): ASS generated per clip BEFORE the burn and
    # handed to the hybrid reframer; real Dialogue events from the transcript
    for clip_id in (1, 2):
        ass_path = os.path.join(clips_dir, f'clip_{clip_id:02d}_caption.ass')
        assert os.path.exists(ass_path), ass_path
        with open(ass_path, encoding='utf-8') as f:
            ass_content = f.read()
        assert '[Script Info]' in ass_content
        assert 'Dialogue:' in ass_content
    assert len(caption_files_seen) == 2, caption_files_seen
    for caption_file in caption_files_seen:
        assert caption_file and os.path.exists(caption_file)
        assert caption_file.endswith('_caption.ass')

    # caption JSON saved per clip via CaptionManager (editor routes + /api/reframe)
    captions_json_dir = os.path.join(str(tmp_path), 'temp', job_id, 'captions')
    for clip_id in (1, 2):
        assert os.path.exists(os.path.join(captions_json_dir, f'clip_{clip_id:02d}_caption.json'))

    # final_clips.json: agent contract artifact with files['9:16'] set to real files
    final_clips = load_json(os.path.join(job_dir, 'final_clips.json'))
    assert len(final_clips) == 2
    assert final_clips[0]['quality_score'] >= final_clips[1]['quality_score']
    for clip in final_clips:
        reframed = clip['files']['9:16']
        assert reframed and os.path.exists(reframed)
        assert clip['final_path'] and os.path.exists(clip['final_path'])

    # Per-clip YouTube metadata merged before save (exactly ONE batched LLM call):
    # what result_picker reads (youtube.title / caption / hashtags) now carries
    # real LLM titles instead of degrading to "Clip NN".
    assert meta_calls == [1], meta_calls
    assert len(meta_results) == 1 and set(meta_results[0].keys()) == {1, 2}
    by_id = {clip['clip_id']: clip for clip in final_clips}
    assert by_id[1]['youtube']['title'] == 'Rahasia Sukses Hari Ini'
    assert by_id[1]['youtube']['caption'] == 'Pembahasan pembuka.'
    assert by_id[1]['youtube']['hashtags'] == ['#Shorts', '#sukses']
    assert by_id[2]['youtube']['title'] == 'Kesimpulan yang Wajib Tahu'

    # captions.md (read by the agent for upload descriptions) carries the titles too
    with open(os.path.join(config.OUTPUT_DIR, 'id', job_id, 'captions.md'), encoding='utf-8') as f:
        captions_md = f.read()
    assert 'Rahasia Sukses Hari Ini' in captions_md

    # output folder: renamed videos + captions.md + summary.json (agent reads captions.md)
    output_dir = os.path.join(config.OUTPUT_DIR, 'id', job_id)
    outputs = sorted(f for f in os.listdir(output_dir) if f.endswith('.mp4'))
    assert len(outputs) == 2, outputs
    assert outputs[0].startswith('clip_01_')  # sorted by quality_score DESC
    assert os.path.exists(os.path.join(output_dir, 'captions.md'))
    assert os.path.exists(os.path.join(output_dir, 'summary.json'))


def test_process_video_vps_fails_on_low_res_file(monkeypatch, tmp_path, vps_dirs):
    """Post-download gate failure: job FAILED with the gate reason in message."""
    reason = 'Downloaded file is 1280x720 (short side 720 < 1080)'
    monkeypatch.setattr(
        job_flow, 'check_resolution_file',
        lambda path, min_short_side=None: GateResult(False, 720, reason))

    # Spy: the pipeline must stop before any stage transition / processing
    transcribe_called = []
    monkeypatch.setattr(job_flow, 'get_transcript', lambda *a, **k: transcribe_called.append(1))

    job_id = create_job('url', 'https://example.com/watch?v=lowres',
                        channel='Test', title='LowRes')['job_id']

    job_flow.process_video_vps(job_id, str(tmp_path / 'source.mp4'), 'https://example.com/watch?v=lowres')

    metadata = get_job_metadata(job_id)
    assert metadata['state'] == 'FAILED'
    assert metadata['error'] == reason
    assert reason in metadata['message']
    assert metadata['overall_progress'] == 0
    assert transcribe_called == []  # transcription never started


def _run_with_render_results(monkeypatch, tmp_path, fixture_video, rendered_ids):
    """process_video_vps with two selected clips of which only rendered_ids
    come out of the render."""
    selected = [
        {'clip_id': i, 'start': float(i), 'end': i + 2.0, 'duration': 2.0, 'text': f'clip {i}',
         'quality_score': 0.8, 'reason': 'r', 'youtube': {'title': f'T{i}'}, 'tiktok': {'caption': f'C{i}'}}
        for i in (1, 2)
    ]

    def fake_render(clips, **kwargs):
        for clip in clips:
            if clip['clip_id'] in rendered_ids:
                path = tmp_path / f"r{clip['clip_id']}.mp4"
                path.write_bytes(b'x')
                clip['files'] = {'9:16': str(path)}
        return clips

    def fake_compose(job_id, clip_id, main_clip_path, hook_cover_path, output_dir):
        out = os.path.join(output_dir, f'final_{clip_id:02d}.mp4')
        with open(out, 'wb') as f:
            f.write(b'x')
        return {'success': True, 'output_path': out}

    monkeypatch.setattr(job_flow, 'get_transcript', lambda *a, **k: {'text': '', 'language': 'id', 'segments': []})
    monkeypatch.setattr(job_flow, 'detect_clips', lambda *a, **k: [dict(c) for c in selected])
    monkeypatch.setattr(job_flow, 'process_all_clips', fake_render)
    monkeypatch.setattr(job_flow.clip_composer, 'compose_clip', fake_compose)
    job_id = create_job('url', 'https://example.com/watch?v=render', channel='Test', title='Render')['job_id']
    job_flow.process_video_vps(job_id, fixture_video, 'https://example.com/watch?v=render')
    return job_id, get_job_metadata(job_id)


def test_job_with_no_rendered_clip_is_failed(monkeypatch, tmp_path, vps_dirs, fixture_video):
    _, metadata = _run_with_render_results(monkeypatch, tmp_path, fixture_video, rendered_ids=())
    assert metadata['state'] == 'FAILED'
    assert 'none of the 2 selected clip(s) could be rendered' in metadata['error']
    assert (metadata['clips_selected'], metadata['clips_rendered']) == (2, 0)


def test_job_reports_only_the_clips_that_exist(monkeypatch, tmp_path, vps_dirs, fixture_video):
    job_id, metadata = _run_with_render_results(monkeypatch, tmp_path, fixture_video, rendered_ids=(2,))
    assert metadata['state'] == 'COMPLETED'
    assert 'Generated 1 of 2 clips' in metadata['message']
    assert metadata['failed_clip_ids'] == [1]
    summary = load_json(os.path.join(config.OUTPUT_DIR, 'id', job_id, 'summary.json'))
    assert summary['total_clips'] == 1


def test_only_one_job_is_processed_at_a_time(monkeypatch, vps_dirs):
    import threading
    import time

    running, peak, done = [], [], []

    def fake_process(job_id, video_path, video_url, gpu_lock_callback=None):
        running.append(job_id)
        peak.append(len(running))
        time.sleep(0.05)
        running.remove(job_id)
        done.append(job_id)
        if len(done) == 1:
            raise RuntimeError('a crash must free the slot too')

    monkeypatch.setattr(job_flow, '_process_video', fake_process)
    ids = [create_job('url', f'https://example.com/watch?v=q{i}', channel='Test', title=f'Q{i}')['job_id']
           for i in range(3)]

    def run(job_id):
        try:
            job_flow.process_video_vps(job_id, 'x.mp4', 'u')
        except RuntimeError:
            pass

    threads = [threading.Thread(target=run, args=(job_id,)) for job_id in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert sorted(done) == sorted(ids)
    assert max(peak) == 1


def test_status_endpoint_failed_shape(monkeypatch, client, vps_dirs):
    """FAILED jobs expose root's recovery_suggestion on top of the base shape."""
    job_id = create_job('url', 'https://youtu.be/failedtest', channel='Test', title='Failed')['job_id']
    job_flow.jobs[job_id] = {'status': 'failed', 'progress': 0}
    from core import job_manager as jm
    jm.transition_job_state(job_id, 'FAILED', error='boom')

    body = client.get(f'/api/status/{job_id}').get_json()
    assert ROOT_STATUS_KEYS <= set(body.keys())
    assert body['state'] == 'FAILED'
    assert body['error'] == 'boom'
    assert body['recovery_suggestion'] == config.ERROR_RECOVERY_SUGGESTIONS['generic_error']

def test_process_video_vps_ai_clip_detection(monkeypatch, tmp_path, vps_dirs, fixture_video):
    """AI clip-selection branch (vendored core/ai_clip_detector): the detector's
    clips drive the whole pipeline — hook_type must reach the hook-cover leg,
    detector youtube metadata must survive (metadata_gen only fills gaps), and
    ordering/naming must rank by the detector's quality_score."""
    def fake_get_transcript(url, audio_path, job_dir, language=None):
        transcript = {
            'text': 'halo semua. hari ini kita bahas sesuatu yang penting.',
            'language': 'id', 'source': 'youtube_subs',
            'segments': [
                {'id': 0, 'start': 0.0, 'end': 4.0, 'text': 'halo semua.', 'words': []},
                {'id': 1, 'start': 4.0, 'end': 8.0, 'text': 'hari ini kita bahas sesuatu.', 'words': []},
            ],
        }
        from core.utils import save_json
        save_json(os.path.join(job_dir, 'transcript.json'), transcript)
        return transcript

    monkeypatch.setattr(job_flow, 'get_transcript', fake_get_transcript)

    # Detector clips (schema of core/ai_clip_detector._parse_response), fitted
    # to the 8s fixture: clip 2 has the higher viral_score -> must rank first.
    ai_clips = [
        {'clip_id': 1, 'start': 0.5, 'end': 3.5, 'duration': 3.0,
         'viral_score': 70, 'quality_score': 0.70, 'hook_strength': 70,
         'emotional_intensity': 70, 'shareability': 70,
         'platform_scores': {'tiktok': 70, 'shorts': 70, 'reels': 70},
         'best_platform': 'tiktok',
         'text': 'kenapa kita selalu overthinking', 'reason': 'Q&A lengkap',
         'hook_type': 'question',
         'youtube': {'title': 'Kenapa Kita Overthinking?',
                     'caption': 'Jawaban yang jujur.',
                     'hashtags': ['#Shorts', '#overthinking']},
         'tiktok': {}, 'instagram': {}},
        {'clip_id': 2, 'start': 4.0, 'end': 7.0, 'duration': 3.0,
         'viral_score': 90, 'quality_score': 0.90, 'hook_strength': 90,
         'emotional_intensity': 90, 'shareability': 90,
         'platform_scores': {'tiktok': 90, 'shorts': 90, 'reels': 90},
         'best_platform': 'shorts',
         'text': 'berhenti mencari validasi dari orang lain', 'reason': 'payoff kuat',
         'hook_type': 'emotional',
         'youtube': {'title': 'Berhenti Mencari Validasi',
                     'caption': 'Rasa cukup dimulai dari dalam.',
                     'hashtags': ['#Shorts', '#validasi']},
         'tiktok': {}, 'instagram': {}},
    ]

    detector_args = {}

    class FakeDetector:
        def detect_clips(self, transcript, duration, speaker_data, language=None):
            detector_args.update(transcript=transcript, duration=duration,
                                 speaker_data=speaker_data, language=language)
            return [dict(c) for c in ai_clips]

    monkeypatch.setattr(job_flow, 'ai_clip_detector', FakeDetector())
    monkeypatch.setattr(config, 'AI_CLIP_DETECTION_ENABLED', True)
    monkeypatch.setattr(config, 'CLIP_SCORING_ENABLED', False)
    # The TTS hook cover is OFF by default (VPS_HOOK_COVER=0); this test pins
    # the contract of the cover leg, so switch it on explicitly.
    monkeypatch.setattr(config, 'HOOK_COVER_ENABLED', True)

    # Stub the cover leg but RECORD clip_metadata (hook_type contract check)
    cover_seen = []

    def fake_cover(video_path, clip_metadata, output_dir, job_id, **kwargs):
        cover_seen.append(dict(clip_metadata))
        return None

    monkeypatch.setattr(job_flow.hook_cover_generator, 'generate_cover', fake_cover)

    # All clips carry youtube.title (detector) but empty tiktok: metadata_gen
    # runs ONCE to fill the TikTok gaps only — and must not overwrite the
    # detector's youtube metadata.
    def fake_meta(transcript_data, clips, language=None):
        meta_calls.append([c['clip_id'] for c in clips])
        return {c['clip_id']: {
            'title': 'SHOULD-NOT-OVERWRITE', 'caption': 'nope', 'hashtags': [],
            'tiktok': {'title': f'Hook {c["clip_id"]}', 'caption': 'caption pendek',
                       'hashtags': ['#fyp']},
        } for c in clips}

    meta_calls = []
    monkeypatch.setattr(job_flow, 'generate_clip_metadata', fake_meta)

    job_id = create_job('url', 'https://example.com/watch?v=fixture2',
                        channel='Test', title='Fixture2')['job_id']
    job_flow.process_video_vps(job_id, fixture_video, 'https://example.com/watch?v=fixture2')

    # URL jobs carry no whisper_language yet: None threads through (the
    # detector itself defaults it to config.WHISPER_LANGUAGE — unit-covered)
    assert detector_args['language'] is None
    metadata = get_job_metadata(job_id)
    assert metadata['state'] == 'COMPLETED', metadata

    job_dir = os.path.join(config.TEMP_DIR, job_id)
    assert os.path.exists(os.path.join(job_dir, 'clips_ai.json'))  # AI-branch artifact

    # hook-cover leg received detector clips with their hook_type (no 'quote' fallback)
    assert len(cover_seen) == 2
    types = {c['text']: c['hook_type'] for c in cover_seen}
    assert types['kenapa kita selalu overthinking'] == 'question'
    assert types['berhenti mencari validasi dari orang lain'] == 'emotional'

    # one batched metadata call covering both clips (tiktok was missing on both)
    assert len(meta_calls) == 1 and sorted(meta_calls[0]) == [1, 2]

    final_clips = load_json(os.path.join(job_dir, 'final_clips.json'))
    assert len(final_clips) == 2
    # ranked by detector quality_score: clip 2 (0.90) first
    assert final_clips[0]['final_clip_id'] == 1
    assert final_clips[0]['quality_score'] == 0.90
    # detector youtube metadata survives untouched (fill-gaps contract)
    assert final_clips[0]['youtube']['title'] == 'Berhenti Mencari Validasi'
    # tiktok gap filled by metadata_gen
    assert final_clips[0]['tiktok']['title'] == 'Hook 2'
    captions_text = open(os.path.join(config.OUTPUT_DIR, 'id', job_id, 'captions.md'),
                         encoding='utf-8').read()
    assert '### TikTok' in captions_text and 'Hook 2' in captions_text

    output_dir = os.path.join(config.OUTPUT_DIR, 'id', job_id)
    outputs = sorted(f for f in os.listdir(output_dir) if f.endswith('.mp4'))
    assert len(outputs) == 2, outputs
    assert outputs[0].startswith('clip_01_score90_')   # detector score drives naming
