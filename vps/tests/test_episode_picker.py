"""skills/hermes-episode-picker/nara_pick_episode.py: which episode gets clipped."""
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "hermes-episode-picker" / "nara_pick_episode.py"
NOW = 1_798_758_000  # 2027-01-01 06:00 WIB
DAY = 86400


@pytest.fixture
def picker(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("nara_pick_episode", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.STATE = str(tmp_path / "state.json")
    Path(mod.STATE).write_text(json.dumps({"submitted": {"done": {"job_id": "j0", "date": "2026-12-01", "title": "t"}},
                                           "skipped": {}}))
    mod.videos = {}   # id -> (age in days, views)
    mod.jobs = {}
    mod.posts = []
    mod.refuse = {}

    def ytdlp(*args):
        if "--flat-playlist" in args:
            return list(mod.videos), ""
        age, views = mod.videos[args[-1].split("v=")[1]]
        return [f"{NOW - age * DAY}|{views}|Judul | {args[-1][-3:]}"], ""

    def call(path, body=None):
        if path == "/api/health":
            return 200, {}
        if path == "/api/download-video":
            video = body["url"].rsplit("/", 1)[1]
            mod.posts.append(video)
            return mod.refuse.get(video) or (200, {"job_id": f"job-{len(mod.posts)}"})
        return 200, mod.jobs[path.rsplit("/", 1)[1]]

    monkeypatch.setattr(mod, "ytdlp", ytdlp)
    monkeypatch.setattr(mod, "call", call)
    monkeypatch.setattr(mod.time, "time", lambda: NOW)
    mod.state = lambda: json.loads(Path(mod.STATE).read_text())
    return mod


def test_picks_one_unprocessed_episode_by_views_per_day(picker):
    # old has more views in total, done is already clipped, stale is past the posting window
    picker.videos = {"done": (1, 900_000), "new": (2, 200_000), "old": (10, 300_000), "stale": (20, 9_000_000)}
    picker.main()
    assert picker.posts == ["new"]
    assert picker.state()["submitted"]["new"]["job_id"] == "job-1"


def test_refused_video_is_skipped_for_good_and_the_next_one_is_used(picker):
    picker.videos = {"a": (1, 500), "b": (1, 100)}
    picker.refuse = {"a": (422, {"error": "members-only video", "job_id": None})}
    picker.main()
    assert picker.posts == ["a", "b"]
    assert "a" in picker.state()["skipped"] and "b" in picker.state()["submitted"]


def test_second_run_reports_instead_of_submitting_another(picker, capsys):
    picker.videos = {"a": (1, 500), "b": (1, 100)}
    picker.main()
    picker.jobs["job-1"] = {"state": "COMPLETED", "clips": [{}, {}]}
    picker.main()
    assert picker.posts == ["a"]
    assert "COMPLETED, 2 clip jadi" in capsys.readouterr().out


def test_failed_job_is_resubmitted_exactly_once(picker):
    picker.videos = {"a": (1, 500)}
    picker.main()
    picker.jobs = {"job-1": {"state": "FAILED", "error": "x"}, "job-2": {"state": "FAILED", "error": "x"}}
    picker.main()
    assert picker.posts == ["a", "a"]
    with pytest.raises(RuntimeError, match="gagal 2x"):
        picker.main()
    assert picker.posts == ["a", "a"]


def test_pipeline_error_leaves_the_episode_for_the_next_run(picker):
    picker.videos = {"a": (1, 500)}
    picker.refuse = {"a": (500, {"error": "boom"})}
    with pytest.raises(RuntimeError, match="HTTP 500"):
        picker.main()
    assert "a" not in picker.state()["submitted"]
