"""tebar_scheduler against an in-memory fake of the Tebar API.

The clock is frozen (NOW) and driven explicitly, so every scenario is the
same on every machine: planning, slot takeover by a fresh episode, locking,
replay of a create whose outcome is unknown, manual cancels, and the
decide-once mode (lock_on_plan / last_day_until) with a run a day.
"""
import json
import logging
import os
import shutil
import subprocess
import sys
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))

from src.settings import AppPaths  # noqa: E402
from src.state_store import StateStore  # noqa: E402
from src.tebar_client import TebarError  # noqa: E402
from src.tebar_scheduler import (  # noqa: E402
    ScheduleConfig,
    ScheduleRunSummary,
    ScheduleRunner,
    Slot,
    TargetConfig,
    build_post_body,
    load_schedules,
    plan_slots,
    rank_clips,
    run_scheduler,
    upcoming_slots,
    verify_setup,
    youtube_tags,
)
from src.tebar_state import TebarState  # noqa: E402
from src.upload_output_scanner import OutputClipCandidate, scan_output_candidates  # noqa: E402

WIB = ZoneInfo("Asia/Jakarta")
# 04:00 WIB: today's three slots are all still ahead.
NOW = datetime(2026, 12, 14, 4, 0, tzinfo=WIB)
SLOT_KEYS = ["2026-12-14T07:00", "2026-12-14T12:30", "2026-12-14T20:00"]


# ============================================================
# fixtures
# ============================================================

def make_schedule(name="main", times=("07:00", "12:30", "20:00"), **overrides):
    fields = dict(
        name=name,
        upload_profile_id="main-upload",
        times=[time(int(h), int(m)) for h, m in (t.split(":") for t in times)],
        targets=[
            TargetConfig("youtube", "youtube", "yt-1", "TEBAR_YOUTUBE_ACCOUNT_ID", {"privacy": "public"}),
            TargetConfig("tiktok", "tiktok", "tt-1", "TEBAR_TIKTOK_ACCOUNT_ID", {}),
        ],
    )
    fields.update(overrides)
    return ScheduleConfig(**fields)


def make_job(output_root, job_id, clips, *, source_video_id, age_hours, channel="Suara Berkelas", tiktok=False):
    """clips: [(clip_number, score, duration_s, youtube title)]. Folder mtime = NOW - age_hours."""
    job_dir = output_root / "id" / job_id
    job_dir.mkdir(parents=True)
    stamp = NOW.timestamp() - age_hours * 3600

    lines = ["# Video Captions & Hashtags", "Generated: x", "", "---", ""]
    for clip_number, score, duration, title in clips:
        (job_dir / f"clip_{clip_number:02d}_score{score}_{duration}s.mp4").write_bytes(b"v" * 16)
        lines += [
            f"## Clip {clip_number:02d} (score: {score}, {duration}s)",
            "",
            "### YouTube Shorts",
            f"**Title:** {title}",
            "**Caption:**",
            f"Caption {clip_number}",
            "",
            "**Hashtags:** `#Shorts` `#Karir`",
            "",
        ]
        if tiktok:
            lines += [
                "### TikTok",
                f"**Title:** TikTok {clip_number}",
                "**Caption:**",
                f"Tiktok caption {clip_number}",
                "",
                "**Hashtags:** `#fyp`",
                "",
            ]
        lines += ["---", ""]

    (job_dir / "metadata.json").write_text(
        json.dumps({"job_id": job_id, "source": f"https://www.youtube.com/watch?v={source_video_id}", "source_channel": channel}),
        encoding="utf-8",
    )
    (job_dir / "summary.json").write_text(
        json.dumps(
            {
                "job_id": job_id,
                "clips": [
                    {"file": f"clip_{n:02d}_score{s}_{d}s.mp4", "score": s, "duration": d}
                    for n, s, d, _ in clips
                ],
            }
        ),
        encoding="utf-8",
    )
    (job_dir / "captions.md").write_text("\n".join(lines), encoding="utf-8")
    for path in [job_dir, *job_dir.iterdir()]:
        os.utime(path, (stamp, stamp))
    return job_dir


def make_clip(key, score, age_hours, job_id, tmp_path):
    folder = tmp_path / f"folder-{key.replace(':', '_')}"
    folder.mkdir()
    stamp = NOW.timestamp() - age_hours * 3600
    os.utime(folder, (stamp, stamp))
    return OutputClipCandidate(
        dedupe_key=key,
        source_video_id=f"V-{job_id}",
        source_channel_label="Suara Berkelas",
        job_id=job_id,
        clip_number=1,
        score=score,
        clip_path=folder / "clip.mp4",
        title=f"clip {key}",
        description="caption",
        hashtags=["#Shorts"],
        output_dir=folder,
    )


class FakeTebar:
    """The slice of tebar.app the scheduler talks to: posts keyed by
    Idempotency-Key (a replay returns the same post), media, cancels."""

    def __init__(self):
        self.by_key = {}
        self.by_id = {}
        self.media = {}
        self.cancels = []
        self.uploads = []
        self.creates = 0
        self.status_override = {}
        self.fail_next_create = None  # (TebarError, processed: bool)
        self.fail_list_posts = None  # TebarError raised by list_posts
        self.fail_list_accounts = None  # TebarError raised by list_accounts

    def list_posts(self, extra_params=None, max_pages=5):
        if self.fail_list_posts is not None:
            raise self.fail_list_posts
        return [self.show(post) for post in self.by_id.values()]

    def list_scheduled_posts(self, start, end, account_ids):
        return self.list_posts()  # the scheduler filters by time and account itself

    def seed_post(self, scheduled_at_iso, account_ids=("yt-1", "tt-1")):
        """A post that exists in Tebar but not in the scheduler's books."""
        post = {
            "id": f"foreign{len(self.by_id) + 1}",
            "status": "scheduled",
            "scheduled_at": scheduled_at_iso,
            "targets": [
                {"account_id": account_id, "platform": "youtube" if account_id.startswith("yt") else "tiktok", "username": account_id, "status": "pending"}
                for account_id in account_ids
            ],
        }
        self.by_id[post["id"]] = post
        return post["id"]

    def create_scheduled_post(self, body, idempotency_key):
        self.creates += 1
        error = None
        if self.fail_next_create is not None:
            error, processed = self.fail_next_create
            self.fail_next_create = None
            if not processed:  # the request never reached Tebar
                raise error
        if idempotency_key in self.by_key:
            return self.show(self.by_key[idempotency_key])
        post = {
            "id": f"post{len(self.by_id) + 1}",
            "status": "scheduled",
            "scheduled_at": body["scheduled_at"],
            "targets": [
                {
                    "account_id": target["account_id"],
                    "platform": "youtube" if target["account_id"].startswith("yt") else "tiktok",
                    "username": target["account_id"],
                    "status": "pending",
                }
                for target in body["targets"]
            ],
            "body": body,
            "key": idempotency_key,
        }
        self._store(post)
        if error is not None:  # Tebar processed it, the answer never arrived
            raise error
        return self.show(post)

    def _store(self, post):
        self.by_key[post["key"]] = post
        self.by_id[post["id"]] = post

    def show(self, post):
        view = {k: v for k, v in post.items() if k not in ("body", "key")}
        view["status"] = self.status_override.get(post["id"], post["status"])
        return view

    def get_post(self, post_id):
        if post_id not in self.by_id:
            raise TebarError("gone", status_code=404, code="not_found")
        return self.show(self.by_id[post_id])

    def cancel_post(self, post_id):
        if post_id not in self.by_id:
            raise TebarError("gone", status_code=404, code="not_found")
        self.cancels.append(post_id)
        self.by_id[post_id]["status"] = "canceled"
        return self.show(self.by_id[post_id])

    def upload_media(self, file_path):
        """The QC uploader's signature: media id back."""
        self.uploads.append(Path(file_path).name)
        media_id = f"m{len(self.media) + 1}"
        self.media[media_id] = {"id": media_id, "status": "ready", "missing": False}
        return media_id

    def get_media(self, media_id):
        if media_id not in self.media:
            raise TebarError("gone", status_code=404, code="not_found")
        return dict(self.media[media_id])

    def youtube_upload_quota(self):
        return {"used": 1, "limit": 1750, "user_used": 0, "user_limit": 10, "paused": False}

    def list_accounts(self):
        if self.fail_list_accounts is not None:
            raise self.fail_list_accounts
        return [
            {"id": "yt-1", "platform": "youtube", "display_name": "Obrolan Test", "username": "obrolantest", "status": "active"},
            {"id": "tt-1", "platform": "tiktok", "display_name": "Obrolan Test", "username": "obrolantest", "status": "active"},
        ]

    def live_posts(self):
        return [post for post in self.by_id.values() if self.status_override.get(post["id"], post["status"]) != "canceled"]


class Harness:
    def __init__(self, tmp_path):
        self.root = tmp_path / "agent"
        for sub in ("data", "config", "tokens", "spool/pending", "spool/uploaded", "logs"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)
        self.output = tmp_path / "output"
        self.output.mkdir()
        data = self.root / "data"
        self.state_store = StateStore(
            state_file=data / "state.json",
            upload_state_file=data / "upload_state.json",
            upload_log_file=data / "upload_log.json",
            daily_uploads_file=data / "daily_uploads.json",
            lock_file=data / "tebar.lock",
            timezone_name="Asia/Jakarta",
        )
        self.state = TebarState(data / "tebar_state.json")
        self.client = FakeTebar()
        self.schedule = make_schedule(days_ahead=1)
        self.published = {}
        self.logger = logging.getLogger("test_tebar_scheduler")
        self.logger.addHandler(logging.NullHandler())
        self.logger.propagate = False

    def runner(self, schedule=None):
        return ScheduleRunner(
            schedule or self.schedule,
            WIB,
            state=self.state,
            state_store=self.state_store,
            output_root=self.output,
            client=self.client,
            logger=self.logger,
            published_at_by_source=self.published,
        )

    def job(self, job_id, clips, source_video_id="VA", age_hours=5, **kwargs):
        return make_job(self.output, job_id, clips, source_video_id=source_video_id, age_hours=age_hours, **kwargs)

    def upload_rows(self):
        return json.loads(self.state_store.upload_log_file.read_text(encoding="utf-8"))["uploads"]


def titles_by_slot(view):
    return {item.slot.key: item.clip.clip.title if item.clip else None for item in view}


@pytest.fixture
def harness(tmp_path):
    return Harness(tmp_path)


# ============================================================
# config
# ============================================================

AGENT_CONFIG = Path(__file__).resolve().parents[1] / "agent" / "config"


def test_example_channels_config_loads():
    # The schedule lives in its own file and goes under `tebar` in channels.json.
    schedule_block = json.loads((AGENT_CONFIG / "tebar.example.json").read_text(encoding="utf-8"))
    schedules = load_schedules({"tebar": schedule_block, "upload_profiles": [{"profile_id": "main-upload"}]}, env={})

    (schedule,) = schedules
    assert schedule.name == "main"
    assert [moment.strftime("%H:%M") for moment in schedule.times] == ["07:00", "12:30", "20:00"]
    assert [target.platform for target in schedule.targets] == ["youtube", "tiktok"]
    assert schedule.resolved_targets == []  # nothing bound yet
    assert [target.account_source for target in schedule.targets] == [
        "TEBAR_YOUTUBE_ACCOUNT_ID",  # the binding the QC uploader uses
        "TEBAR_TIKTOK_ACCOUNT_ID",
    ]
    assert schedule.days_ahead == 2 and schedule.min_lead_minutes == 30 and schedule.max_per_episode_per_day == 2


def test_channels_example_never_carries_a_schedule():
    # It is the loader's fallback when channels.json is missing: a `tebar` block
    # here would switch every such deployment to public posts (or to an error
    # loop) the moment TEBAR_API_KEY is set.
    example = json.loads((AGENT_CONFIG / "channels.example.json").read_text(encoding="utf-8"))

    assert "tebar" not in example
    with pytest.raises(ValueError, match="no tebar.schedules"):
        load_schedules(example, env={"TEBAR_YOUTUBE_ACCOUNT_ID": "yt-1"})


def test_youtube_target_reuses_the_profile_binding_of_the_qc_uploader():
    # the production channels.json on the VPS binds the account on the profile, not per target
    config = {
        "default_upload_profile_id": "main-upload",
        "upload_profiles": [{"profile_id": "main-upload", "tebar_account_id": "fake-youtube-id-bound-on-profile"}],
        "tebar": {
            "schedules": [
                {
                    "name": "main",
                    "times": ["20:00"],
                    "targets": [{"platform": "youtube"}, {"platform": "tiktok", "account_id": "tt-literal"}],
                }
            ]
        },
    }

    (schedule,) = load_schedules(config, env={})

    youtube, tiktok = schedule.targets
    assert youtube.account_id == "fake-youtube-id-bound-on-profile"
    assert youtube.account_source == "upload_profiles[main-upload].tebar_account_id"
    assert tiktok.account_id == "tt-literal" and tiktok.account_source == "TEBAR_TIKTOK_ACCOUNT_ID"
    assert schedule.youtube_privacy == "public"  # the platform default when the target sets none


def test_target_env_var_wins_over_the_profile_binding():
    config = {
        "default_upload_profile_id": "main-upload",
        "upload_profiles": [{"profile_id": "main-upload", "tebar_account_id": "on-profile"}],
        "tebar": {"schedules": [{"name": "main", "times": ["20:00"], "targets": [{"platform": "youtube"}]}]},
    }

    (schedule,) = load_schedules(config, env={"TEBAR_YOUTUBE_ACCOUNT_ID": "from-env"})

    assert schedule.targets[0].account_id == "from-env"


def test_load_schedules_resolves_account_ids_and_sorts_times():
    config = {
        "default_upload_profile_id": "main-upload",
        "tebar": {
            "schedules": [
                {
                    "name": "main",
                    "times": ["20:00", "07:00", "12:30"],
                    "days_ahead": 1,
                    "targets": [
                        {"label": "yt", "platform": "YouTube", "account_id_env": "YT_ID", "options": {"privacy": "unlisted"}},
                        {"label": "tt", "platform": "tiktok", "account_id_env": "TT_ID"},
                    ],
                }
            ]
        },
    }

    (schedule,) = load_schedules(config, env={"YT_ID": " yt-1 "})

    assert schedule.times == [time(7, 0), time(12, 30), time(20, 0)]
    assert [target.account_id for target in schedule.targets] == ["yt-1", ""]
    assert [target.label for target in schedule.resolved_targets] == ["yt"]
    assert schedule.resolved_targets[0].platform == "youtube"
    assert schedule.resolved_targets[0].options == {"privacy": "unlisted"}
    assert schedule.upload_profile_id == "main-upload"

@pytest.mark.parametrize(
    "schedules, message",
    [
        ([], "no tebar.schedules"),
        ([{"name": "my schedule", "times": ["07:00"], "targets": [{"platform": "youtube", "account_id": "a"}]}], "invalid"),
        ([{"name": "main", "times": ["7am"], "targets": [{"platform": "youtube", "account_id": "a"}]}], "HH:MM"),
        ([{"name": "main", "times": [], "targets": [{"platform": "youtube", "account_id": "a"}]}], "no times"),
        ([{"name": "main", "times": ["07:00"], "targets": []}], "no targets"),
        (
            [{"name": "main", "times": ["07:00"], "targets": [{"platform": "youtube", "account_id": "a"}, {"platform": "youtube", "account_id": "b"}]}],
            "used twice",
        ),
        ([{"name": "main", "times": ["07:00"], "days_ahead": 0, "targets": [{"platform": "youtube", "account_id": "a"}]}], "days_ahead"),
        ([{"name": "main", "times": ["07:00"], "targets": [{"label": "x", "account_id": "a"}]}], "no platform"),
    ],
)
def test_load_schedules_rejects_invalid_config(schedules, message):
    with pytest.raises(ValueError, match=message):
        load_schedules({"tebar": {"schedules": schedules}}, env={})


@pytest.mark.parametrize(
    "extra, message",
    [
        ({"lock_on_plan": "yes"}, "true or false"),
        ({"last_day_until": "7am"}, "HH:MM"),
        ({"last_day_until": "07:00"}, "days_ahead >= 2"),
        ({"days_ahead": 2, "last_day_until": "06:00"}, "between"),
        ({"days_ahead": 2, "last_day_until": "21:00"}, "between"),
    ],
)
def test_decide_once_fields_are_validated(extra, message):
    schedule = {
        "name": "main",
        "times": ["07:00", "20:00"],
        "days_ahead": 1,
        "targets": [{"platform": "youtube", "account_id": "a"}],
    }
    schedule.update(extra)

    with pytest.raises(ValueError, match=message):
        load_schedules({"tebar": {"schedules": [schedule]}}, env={})


def test_load_schedules_reads_the_decide_once_settings():
    youtube = [{"platform": "youtube"}]
    config = {
        "default_upload_profile_id": "main-upload",
        "tebar": {
            "schedules": [
                {
                    "name": "main",
                    "times": ["07:00", "12:30", "20:00"],
                    "targets": youtube,
                    "lock_on_plan": True,
                    "last_day_until": "07:00",
                },
                {"name": "rolling", "times": ["07:00"], "targets": youtube, "lock_on_plan": False, "last_day_until": ""},
                {"name": "plain", "times": ["07:00"], "targets": youtube},
            ]
        },
    }

    decide_once, rolling, plain = load_schedules(config, env={})

    assert decide_once.lock_on_plan is True and decide_once.last_day_until == time(7, 0)
    assert rolling.lock_on_plan is False and rolling.last_day_until is None
    assert plain.lock_on_plan is False and plain.last_day_until is None  # absent: the rolling window as before


# ============================================================
# slots / ranking / plan / body (pure)
# ============================================================

def test_upcoming_slots_respect_lead_time_and_window():
    times = [time(7, 0), time(12, 30), time(20, 0)]

    two_days = upcoming_slots(NOW, WIB, times, days_ahead=2, min_lead_minutes=30)
    assert [slot.key for slot in two_days] == SLOT_KEYS + [key.replace("2026-12-14", "2026-12-15") for key in SLOT_KEYS]

    late = upcoming_slots(datetime(2026, 12, 14, 6, 40, tzinfo=WIB), WIB, times, days_ahead=1, min_lead_minutes=30)
    assert [slot.key for slot in late] == SLOT_KEYS[1:]  # 07:00 is inside the 30-minute lead window

    evening = upcoming_slots(datetime(2026, 12, 14, 21, 0, tzinfo=WIB), WIB, times, days_ahead=1, min_lead_minutes=30)
    assert evening == []


def test_upcoming_slots_can_stop_on_the_last_days_first_slot():
    times = [time(7, 0), time(12, 30), time(20, 0)]
    morning = datetime(2026, 12, 14, 11, 0, tzinfo=WIB)

    window = upcoming_slots(morning, WIB, times, days_ahead=2, min_lead_minutes=30, last_day_until=time(7, 0))

    # the rest of today, and of tomorrow only its first slot
    assert [slot.key for slot in window] == ["2026-12-14T12:30", "2026-12-14T20:00", "2026-12-15T07:00"]
    # without it the whole of tomorrow is in the window, as before
    assert len(upcoming_slots(morning, WIB, times, days_ahead=2, min_lead_minutes=30)) == 5


def test_rank_gives_fresh_episodes_a_decaying_bonus(tmp_path):
    old = [make_clip("old-95", 95, 72, "A", tmp_path), make_clip("old-92", 92, 72, "A", tmp_path)]
    fresh = [make_clip("new-88", 88, 1, "B", tmp_path), make_clip("new-80", 80, 1, "B", tmp_path)]

    ranked = rank_clips(old + fresh, {}, NOW, bonus_points=15, horizon_hours=72)

    # new-88 ≈ 102.8 > old-95 = 95.0 > new-80 ≈ 94.8 > old-92 = 92.0
    assert [item.key for item in ranked] == ["new-88", "old-95", "new-80", "old-92"]
    assert ranked[0].bonus == pytest.approx(15 * (1 - 1 / 72))
    assert ranked[1].bonus == 0


def test_rank_uses_the_episode_publish_date_when_known(tmp_path):
    clipped_today = make_clip("c", 90, 0, "A", tmp_path)  # processed minutes ago...

    ranked = rank_clips([clipped_today], {"V-A": NOW - timedelta(days=20)}, NOW)

    assert ranked[0].bonus == 0  # ...but the episode is three weeks old: no freshness bonus


def test_feed_publish_date_wins_over_folder_mtime(tmp_path):
    clip = make_clip("c", 90, 240, "A", tmp_path)

    ranked = rank_clips([clip], {"V-A": NOW - timedelta(minutes=30)}, NOW)

    assert ranked[0].age_hours == pytest.approx(0.5)


def test_plan_puts_the_best_clip_on_the_days_last_slot(tmp_path):
    slots = upcoming_slots(NOW, WIB, [time(7, 0), time(12, 30), time(20, 0)], 1, 30)
    ranked = rank_clips(
        [make_clip(key, score, 5, job, tmp_path) for key, score, job in [("a", 95, "A"), ("b", 88, "B"), ("c", 86, "B"), ("d", 84, "C")]],
        {},
        NOW,
    )

    plan = plan_slots(slots, ranked, max_per_episode_per_day=2)

    assert {key: item.key for key, item in plan.items()} == {
        SLOT_KEYS[2]: "a",  # 20:00 gets the best clip
        SLOT_KEYS[1]: "b",
        SLOT_KEYS[0]: "d",  # c scores higher but is episode B again, right before b
    }


def test_plan_caps_clips_per_episode_per_day_but_still_fills_every_slot(tmp_path):
    slots = upcoming_slots(NOW, WIB, [time(7, 0), time(12, 30), time(20, 0)], 1, 30)
    ranked = rank_clips([make_clip(key, score, 5, "B", tmp_path) for key, score in [("a", 95), ("b", 90), ("c", 85)]], {}, NOW)

    plan = plan_slots(slots, ranked, max_per_episode_per_day=2)

    # two from the episode under the cap, the third slot only fills once the cap is relaxed
    assert {key: item.key for key, item in plan.items()} == {SLOT_KEYS[2]: "a", SLOT_KEYS[1]: "b", SLOT_KEYS[0]: "c"}


def test_plan_leaves_slots_empty_when_the_pool_is_small(tmp_path):
    slots = upcoming_slots(NOW, WIB, [time(7, 0), time(12, 30), time(20, 0)], 1, 30)
    ranked = rank_clips([make_clip("a", 95, 5, "A", tmp_path)], {}, NOW)

    plan = plan_slots(slots, ranked, max_per_episode_per_day=2)

    assert [key for key in plan] == [SLOT_KEYS[2]]  # the one clip goes to prime time, not to 07:00


FIVE_TIMES = [time(6, 0), time(9, 0), time(12, 0), time(15, 0), time(20, 0)]


def test_cap_applies_when_enough_other_episodes_exist(tmp_path):
    slots = upcoming_slots(NOW, WIB, FIVE_TIMES, 1, 30)
    pool = [("b1", 95, "B"), ("b2", 94, "B"), ("b3", 93, "B"), ("a1", 90, "A"), ("a2", 89, "A"), ("c1", 70, "C")]
    ranked = rank_clips([make_clip(key, score, 5, job, tmp_path) for key, score, job in pool], {}, NOW)

    plan = plan_slots(slots, ranked, max_per_episode_per_day=2)

    # 06:00 sits next to an A clip, so only the daily cap keeps b3 out of it
    assert [plan[slot.key].key for slot in reversed(slots)] == ["b1", "a1", "b2", "a2", "c1"]


def test_cap_counts_posts_that_are_already_booked(tmp_path):
    # the live case (20 Dec): the morning slot was locked the day before, and
    # the cap started from zero again for the rest of the day
    slots = upcoming_slots(NOW, WIB, FIVE_TIMES, 1, 30)
    pool = [("b1", 95, "B"), ("a1", 80, "A")]
    ranked = rank_clips([make_clip(key, score, 5, job, tmp_path) for key, score, job in pool], {}, NOW)
    booked = {slots[0].at: "V-B", slots[2].at: "V-B"}

    plan = plan_slots([slots[4]], ranked, max_per_episode_per_day=2, booked=booked)
    assert plan[slots[4].key].key == "a1"
    assert plan_slots([slots[4]], ranked, max_per_episode_per_day=2)[slots[4].key].key == "b1"


def test_one_episode_never_gets_two_slots_in_a_row_when_others_exist(tmp_path):
    slots = upcoming_slots(NOW, WIB, [time(7, 0), time(12, 30), time(20, 0)], 1, 30)
    ranked = rank_clips(
        [make_clip(key, score, 5, job, tmp_path) for key, score, job in [("b1", 95, "B"), ("b2", 90, "B"), ("a1", 80, "A")]],
        {},
        NOW,
    )

    plan = plan_slots(slots, ranked, max_per_episode_per_day=2)

    assert {key: item.key for key, item in plan.items()} == {SLOT_KEYS[2]: "b1", SLOT_KEYS[1]: "a1", SLOT_KEYS[0]: "b2"}


def clip_fixture(**kwargs):
    fields = dict(
        dedupe_key="output:VA:jobA:1",
        source_video_id="VA",
        source_channel_label="Suara Berkelas",
        job_id="jobA",
        clip_number=1,
        score=95,
        clip_path=Path("/out/clip_01_score95_60s.mp4"),
        title="Judul <b>keras</b>",
        description="Caption singkat",
        hashtags=["#Shorts", "#Karir"],
        output_dir=Path("/out"),
    )
    fields.update(kwargs)
    return OutputClipCandidate(**fields)


def test_build_post_body_shapes_youtube_and_tiktok_targets():
    slot = Slot(SLOT_KEYS[2], datetime(2026, 12, 14, 20, 0, tzinfo=WIB))

    body = build_post_body(make_schedule(), clip_fixture(), "m1", slot)

    assert body["media_ids"] == ["m1"]
    assert body["scheduled_at"] == "2026-12-14T20:00:00+07:00"  # ISO 8601 with the offset, as Tebar asks
    youtube, tiktok = body["targets"]
    assert youtube["account_id"] == "yt-1"
    assert youtube["content"] == "Caption singkat"
    assert youtube["options"] == {
        "title": "Judul keras",
        "made_for_kids": False,
        "privacy": "public",
        "tags": ["Shorts", "Karir"],
    }
    assert tiktok["account_id"] == "tt-1"
    assert tiktok["content"] == "Caption singkat"  # no TikTok section: the YouTube caption is reused
    assert tiktok["options"] == {
        "post_mode": "direct",
        "privacy_level": "PUBLIC_TO_EVERYONE",
        "allow_comment": True,
        "allow_duet": True,
        "allow_stitch": True,
    }
    assert body["content"] == youtube["content"]


def test_tiktok_content_opens_with_the_tiktok_title_when_present():
    clip = clip_fixture(tiktok_title="POV: jadi host TV", tiktok_description="Gue ditolak 50 kali", description="youtube")

    body = build_post_body(make_schedule(), clip, "m1", Slot(SLOT_KEYS[2], datetime(2026, 12, 14, 20, 0, tzinfo=WIB)))

    assert body["targets"][1]["content"] == "POV: jadi host TV\n\nGue ditolak 50 kali"


def test_long_texts_are_cut_to_platform_limits():
    clip = clip_fixture(
        title=f"T{'x' * 150} <i>tag</i>",
        description="d" * 6000,
        hashtags=[f"#{'t' * 300}", "#" + "u" * 200, "#Shorts"],
    )

    body = build_post_body(make_schedule(), clip, "m1", Slot(SLOT_KEYS[2], datetime(2026, 12, 14, 20, 0, tzinfo=WIB)))

    youtube = body["targets"][0]
    assert len(youtube["options"]["title"]) == 100
    assert "<" not in youtube["options"]["title"]
    assert len(youtube["content"]) == 5000
    assert youtube["options"]["tags"] == ["t" * 300, "u" * 200]  # #Shorts would push the total past 500
    assert len(body["targets"][1]["content"]) == 2200


def test_configured_options_override_the_defaults():
    schedule = make_schedule(
        targets=[TargetConfig("youtube", "youtube", "yt-1", "account_id", {"privacy": "unlisted", "notify_subscribers": False})]
    )

    body = build_post_body(schedule, clip_fixture(), "m1", Slot(SLOT_KEYS[2], datetime(2026, 12, 14, 20, 0, tzinfo=WIB)))

    options = body["targets"][0]["options"]
    assert options["privacy"] == "unlisted"
    assert options["notify_subscribers"] is False
    assert options["title"] == "Judul keras"  # the title always comes from the clip


def test_youtube_tags_drop_overflow_instead_of_truncating():
    tags = ["#" + "a" * 5, "#" + "b" * 400, "#" + "c" * 94, "#" + "d" * 94, "#"]
    assert youtube_tags(tags) == ["a" * 5, "b" * 400, "c" * 94]  # the 94-char tag after 499 chars would pass 500
    assert youtube_tags([]) == []


# ============================================================
# runner cycles
# ============================================================

def test_first_cycle_fills_every_slot_with_the_best_clip_last(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)

    summary, view = harness.runner().run(NOW)

    assert [item.action for item in view] == ["create", "create", "create"]
    assert titles_by_slot(view) == {SLOT_KEYS[0]: "A3", SLOT_KEYS[1]: "A2", SLOT_KEYS[2]: "A1"}
    assert summary.created == 3 and summary.failed == 0
    assert len(harness.client.live_posts()) == 3

    prime = harness.client.by_id[harness.runner().slots[SLOT_KEYS[2]]["post_id"]]
    assert prime["scheduled_at"] == "2026-12-14T20:00:00+07:00"
    assert sorted(target["platform"] for target in prime["targets"]) == ["tiktok", "youtube"]
    assert len(harness.client.uploads) == 3


def test_cycle_without_new_clips_changes_nothing(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    runner = harness.runner()
    runner.run(NOW)

    summary, view = runner.run(NOW + timedelta(hours=1))

    assert [item.action for item in view] == ["keep", "keep", "keep"]
    assert summary.kept == 3 and summary.created == 0 and summary.replaced == 0
    assert harness.client.creates == 3 and harness.client.cancels == []


def test_fresh_episode_takes_over_open_slots_and_reuses_media(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=96)
    runner = harness.runner()
    runner.run(NOW)
    harness.job("jobB", [(1, 88, 60, "B1"), (2, 86, 45, "B2")], source_video_id="VB", age_hours=1)

    summary, view = runner.run(NOW + timedelta(hours=1))

    # B1 ≈ 102.8 and B2 ≈ 100.8 outrank every A clip (no bonus after 72 h);
    # A1 goes between them so one episode never fills two slots in a row
    assert titles_by_slot(view) == {SLOT_KEYS[0]: "B2", SLOT_KEYS[1]: "A1", SLOT_KEYS[2]: "B1"}
    assert (summary.replaced, summary.created, summary.failed) == (3, 0, 0)
    assert len(harness.client.cancels) == 3
    assert len(harness.client.live_posts()) == 3
    # A1 moved from 20:00 to 12:30: its video was uploaded once, not again
    assert harness.client.uploads.count("clip_01_score95_60s.mp4") == 1


def test_locked_slot_keeps_its_post_and_is_logged_once(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    runner = harness.runner()
    runner.run(NOW)
    lock_time = datetime(2026, 12, 14, 6, 40, tzinfo=WIB)  # 20 minutes before the 07:00 slot
    # a hot episode lands after the lock deadline: it must not touch 07:00
    harness.job("jobB", [(1, 99, 60, "B1")], source_video_id="VB", age_hours=0)

    summary, view = runner.run(lock_time)
    runner.run(lock_time + timedelta(minutes=10))

    assert [item.slot.key for item in view] == SLOT_KEYS[1:]  # 07:00 is no longer open
    morning = runner.slots[SLOT_KEYS[0]]
    assert morning["locked"] is True and morning["clip"] == "output:VA:jobA:3"
    assert summary.locked == 1 and summary.missed == 0
    rows = harness.upload_rows()
    assert len(rows) == 1
    (row,) = rows
    # same fields as the QC uploader's rows, so the dashboard renders it and the upload-only loop dedupes on it
    assert row["backend"] == "tebar"
    assert row["publish_status"] == "scheduled"
    assert row["upload_profile_id"] == "main-upload"
    assert row["dedupe_key"] == "output:VA:jobA:3"
    assert row["tebar_post_id"] == morning["post_id"]
    assert row["tebar_media_id"] == morning["media_id"] == "m1"
    assert row["scheduled_at"] == "2026-12-14T07:00:00+07:00"
    assert row["privacy_status"] == "public"
    assert row["uploaded_youtube_video_id"] == ""
    assert row["title"] == "A3" and row["quality_score"] == 85
    assert row["source"] == "tebar_scheduler"
    assert [target["platform"] for target in row["targets"]] == ["youtube", "tiktok"]
    # and it counts on the dashboard's daily counter for the publish day
    assert harness.state_store.get_daily_uploaded_count("main-upload:2026-12-14") == 1


def test_published_and_failed_posts_close_their_slot(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    runner = harness.runner()
    runner.run(NOW)
    published_id = runner.slots[SLOT_KEYS[0]]["post_id"]
    failed_id = runner.slots[SLOT_KEYS[1]]["post_id"]
    harness.client.status_override[published_id] = "published"
    harness.client.status_override[failed_id] = "failed"

    summary, _ = runner.run(NOW + timedelta(hours=1))

    assert runner.slots[SLOT_KEYS[0]]["final"] == "published"
    assert runner.slots[SLOT_KEYS[1]]["final"] == "failed"
    assert (summary.published, summary.post_failed) == (1, 1)  # the cycle that saw the transition tells
    assert {"output:VA:jobA:3", "output:VA:jobA:2"} <= runner._taken_clip_keys()
    assert harness.client.cancels == []  # Tebar cannot undo a sent post; nothing is retried behind your back
    assert harness.client.creates == 3

    summary, _ = runner.run(NOW + timedelta(hours=2))

    assert (summary.published, summary.post_failed) == (0, 0)  # told once, not on every cycle
    assert harness.client.creates == 3


def test_post_that_published_while_no_cycle_ran_is_still_logged(harness):
    harness.job("jobA", [(1, 95, 60, "A1")], age_hours=5)
    runner = harness.runner()
    runner.run(NOW)
    post_id = runner.slots[SLOT_KEYS[-1]]["post_id"]  # the only clip goes to the day's last slot
    harness.client.status_override[post_id] = "published"

    summary, _ = runner.run(datetime(2026, 12, 14, 20, 1, tzinfo=WIB))  # first cycle after the slot: none locked it

    assert summary.published == 1
    rows = [row for row in harness.upload_rows() if row["tebar_post_id"] == post_id]
    assert [row["publish_status"] for row in rows] == ["published"]  # in a book, so a lost state file cannot re-plan it


def test_manual_cancel_in_tebar_skips_the_slot_and_drops_the_clip(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    runner = harness.runner()
    runner.run(NOW)
    harness.client.status_override[runner.slots[SLOT_KEYS[1]]["post_id"]] = "canceled"
    harness.job("jobB", [(1, 99, 60, "B1")], source_video_id="VB", age_hours=1)

    _, view = runner.run(NOW + timedelta(hours=1))

    assert [item.slot.key for item in view] == [SLOT_KEYS[0], SLOT_KEYS[2]]  # 12:30 stays empty
    assert runner.slots[SLOT_KEYS[1]]["final"] == "canceled"
    assert "output:VA:jobA:2" in runner.rejected
    # B1 takes 20:00, A1 slides to 07:00, A3 drops back into the pool
    assert titles_by_slot(view) == {SLOT_KEYS[0]: "A1", SLOT_KEYS[2]: "B1"}
    assert len(harness.client.live_posts()) == 2
    assert len(harness.client.cancels) == 2


@pytest.mark.parametrize("tebar_processed_it", [True, False])
def test_create_with_unknown_outcome_is_replayed_never_duplicated(harness, tebar_processed_it):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    runner = harness.runner()
    harness.client.fail_next_create = (TebarError("POST /posts: read timed out", ambiguous=True), tebar_processed_it)

    summary, _ = runner.run(NOW)

    assert summary.created == 2 and summary.failed == 1
    held_by_tebar = 3 if tebar_processed_it else 2
    assert len(harness.client.live_posts()) == held_by_tebar
    morning = runner.slots[SLOT_KEYS[0]]
    assert morning["post_id"] is None and morning["attempt"]["state"] == "unknown"

    summary, view = runner.run(NOW + timedelta(hours=1))

    assert summary.failed == 0
    assert [item.action for item in view] == ["keep", "keep", "keep"]
    assert harness.client.creates == 4  # exactly one replay, with the stored key + body
    assert len(harness.client.live_posts()) == 3  # never a second post in the slot
    assert runner.slots[SLOT_KEYS[0]]["post_id"] is not None


def test_unknown_create_for_a_clip_that_is_no_longer_wanted_is_canceled_before_the_new_one(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    runner = harness.runner()
    runner.run(NOW)
    evening_post = runner.slots[SLOT_KEYS[2]]["post_id"]
    # Tebar holds A1 for 20:00, but the scheduler's books lost the answer
    evening = runner.slots[SLOT_KEYS[2]]
    evening["attempt"]["state"] = "unknown"
    evening["post_id"] = None
    harness.job("jobB", [(1, 99, 60, "B1")], source_video_id="VB", age_hours=1)

    summary, view = runner.run(NOW + timedelta(hours=1))

    assert titles_by_slot(view)[SLOT_KEYS[2]] == "B1"
    assert summary.replaced == 3 and summary.failed == 0
    assert evening_post in harness.client.cancels  # identified by the replay, emptied before B1 was created
    assert harness.client.by_id[evening_post]["status"] == "canceled"
    assert len(harness.client.live_posts()) == 3  # never two live posts in one slot
    assert harness.client.creates == 3 + 1 + 3  # three new posts and exactly one replay


def test_clip_returning_to_a_slot_gets_a_fresh_key(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=96)
    runner = harness.runner()
    runner.run(NOW)
    morning_key = runner.slots[SLOT_KEYS[0]]["attempt"]["idempotency_key"]
    job_b = harness.job("jobB", [(1, 88, 60, "B1")], source_video_id="VB", age_hours=1)
    runner.run(NOW + timedelta(hours=1))
    assert runner.slots[SLOT_KEYS[0]]["clip"] != "output:VA:jobA:3"  # A3 was pushed out of 07:00

    shutil.rmtree(job_b)  # episode gone (expired / deleted): A3 is the best clip for 07:00 again
    runner.run(NOW + timedelta(hours=2))

    morning = runner.slots[SLOT_KEYS[0]]
    assert morning["clip"] == "output:VA:jobA:3"
    assert morning["attempt"]["idempotency_key"] != morning_key
    assert morning["attempt"]["n"] == 3
    assert harness.client.by_key[morning_key]["status"] == "canceled"  # the old post stays dead
    assert len(harness.client.live_posts()) == 3


def test_rejected_creates_are_given_up_after_three_attempts(harness):
    harness.job("jobA", [(1, 95, 60, "A1")], age_hours=5)  # one clip: it goes for 20:00
    runner = harness.runner()
    rejected = TebarError("POST /posts -> 400 invalid_options: bad", status_code=400, code="invalid_options")

    for hour in range(3):
        harness.client.fail_next_create = (rejected, False)
        runner.run(NOW + timedelta(hours=hour))

    evening = runner.slots[SLOT_KEYS[2]]
    assert evening["final"] == "failed" and evening["post_id"] is None
    assert harness.client.creates == 3 and harness.client.by_key == {}  # one attempt per cycle, none accepted

    harness.client.fail_next_create = (rejected, False)
    runner.run(NOW + timedelta(hours=3))

    assert harness.client.creates == 3  # given up: no fourth attempt


def test_empty_slot_at_lock_time_is_missed(harness):
    harness.job("jobA", [(1, 95, 60, "A1")], age_hours=5)  # one clip: it goes for 20:00
    runner = harness.runner()
    rejected = TebarError("POST /posts -> 400 invalid_options: bad", status_code=400, code="invalid_options")
    for hour in range(2):  # two rejected attempts: below the give-up threshold
        harness.client.fail_next_create = (rejected, False)
        runner.run(NOW + timedelta(hours=hour))

    summary, _ = runner.run(datetime(2026, 12, 14, 19, 40, tzinfo=WIB))  # 20 minutes before the slot

    assert runner.slots[SLOT_KEYS[2]]["final"] == "missed"
    assert summary.missed == 1
    assert harness.upload_rows() == []  # nothing was sent, so nothing is logged as an upload


def test_dry_run_touches_nothing(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)

    summary, view = harness.runner().run(NOW, dry_run=True)

    assert [item.action for item in view] == ["create", "create", "create"]
    assert titles_by_slot(view)[SLOT_KEYS[2]] == "A1"
    assert harness.client.creates == 0 and harness.client.uploads == []
    assert harness.runner().slots == {}
    assert not (harness.root / "data" / "tebar_state.json").exists()


# ============================================================
# decide once a day: lock_on_plan / last_day_until
# ============================================================

def test_lock_on_plan_freezes_a_slot_as_soon_as_it_is_filled(harness):
    harness.schedule = make_schedule(days_ahead=1, lock_on_plan=True)
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    runner = harness.runner()

    summary, view = runner.run(NOW)

    assert [item.action for item in view] == ["create", "create", "create"]
    assert summary.created == 3 and summary.locked == 3  # created and frozen in the same cycle
    assert [runner.slots[key]["locked"] for key in SLOT_KEYS] == [True, True, True]
    post_ids = {key: runner.slots[key]["post_id"] for key in SLOT_KEYS}
    # the upload row is written at the freeze, same as for a slot locked inside the lead window
    rows = harness.upload_rows()
    assert sorted(row["tebar_post_id"] for row in rows) == sorted(post_ids.values())
    assert {row["publish_status"] for row in rows} == {"scheduled"}

    # a hot episode lands an hour later: every slot is closed to it
    harness.job("jobB", [(1, 99, 60, "B1"), (2, 98, 45, "B2"), (3, 97, 30, "B3")], source_video_id="VB", age_hours=0)
    summary, view = runner.run(NOW + timedelta(hours=1))

    assert view == []  # nothing is open any more
    assert (summary.created, summary.replaced, summary.failed, summary.locked) == (0, 0, 0, 0)
    assert harness.client.cancels == [] and harness.client.creates == 3
    assert {key: runner.slots[key]["post_id"] for key in SLOT_KEYS} == post_ids
    assert {"output:VA:jobA:1", "output:VA:jobA:2", "output:VA:jobA:3"} <= runner._taken_clip_keys()
    assert len(harness.upload_rows()) == 3  # written once


def test_lock_on_plan_retries_only_the_slot_that_is_still_empty(harness):
    harness.schedule = make_schedule(days_ahead=1, lock_on_plan=True)
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    runner = harness.runner()
    rejected = TebarError("POST /posts -> 400 invalid_options: bad", status_code=400, code="invalid_options")
    harness.client.fail_next_create = (rejected, False)

    summary, view = runner.run(NOW)

    assert (summary.created, summary.failed, summary.locked) == (2, 1, 2)
    assert runner.slots[SLOT_KEYS[0]]["post_id"] is None and runner.slots[SLOT_KEYS[0]]["locked"] is False
    assert [runner.slots[key]["locked"] for key in SLOT_KEYS[1:]] == [True, True]

    # half an hour later a hot episode exists too: only the empty slot is there to take
    harness.job("jobB", [(1, 99, 60, "B1")], source_video_id="VB", age_hours=0)
    summary, view = runner.run(NOW + timedelta(minutes=30))

    assert [item.slot.key for item in view] == [SLOT_KEYS[0]]
    assert titles_by_slot(view) == {SLOT_KEYS[0]: "B1"}
    assert (summary.created, summary.failed, summary.locked) == (1, 0, 1)
    assert harness.client.cancels == [] and harness.client.creates == 4  # three posts and the one rejected attempt
    assert [runner.slots[key]["locked"] for key in SLOT_KEYS] == [True, True, True]
    assert len(harness.upload_rows()) == 3


def test_lock_on_plan_keeps_the_human_veto(harness):
    harness.schedule = make_schedule(days_ahead=1, lock_on_plan=True)
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    runner = harness.runner()
    runner.run(NOW)
    harness.client.status_override[runner.slots[SLOT_KEYS[1]]["post_id"]] = "canceled"  # by hand in Tebar
    harness.job("jobB", [(1, 99, 60, "B1")], source_video_id="VB", age_hours=0)

    summary, view = runner.run(NOW + timedelta(hours=1))

    assert runner.slots[SLOT_KEYS[1]]["final"] == "canceled"  # the slot stays empty
    assert "output:VA:jobA:2" in runner.rejected
    assert view == [] and (summary.created, summary.replaced) == (0, 0)
    assert harness.client.cancels == []


def test_lock_on_plan_waits_for_an_unconfirmed_create(harness):
    harness.schedule = make_schedule(days_ahead=1, lock_on_plan=True)
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    runner = harness.runner()
    harness.client.fail_next_create = (TebarError("POST /posts: read timed out", ambiguous=True), False)

    summary, _ = runner.run(NOW)

    assert (summary.created, summary.failed, summary.locked) == (2, 1, 2)
    morning = runner.slots[SLOT_KEYS[0]]
    assert morning["attempt"]["state"] == "unknown" and morning["locked"] is False  # nothing confirmed to freeze

    summary, view = runner.run(NOW + timedelta(minutes=30))

    assert morning["post_id"] is not None and morning["locked"] is True  # the replay confirmed it, then it froze
    assert view == [] and summary.failed == 0
    assert harness.client.creates == 4 and harness.client.cancels == []  # one replay, nothing swapped
    assert len(harness.upload_rows()) == 3


def test_decide_once_a_day_fills_the_rest_of_today_and_tomorrows_first_slot(harness):
    harness.schedule = make_schedule(days_ahead=2, lock_on_plan=True, last_day_until=time(7, 0))
    decision = datetime(2026, 12, 14, 11, 0, tzinfo=WIB)  # the morning clipper is long done
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    runner = harness.runner()

    summary, view = runner.run(decision)

    # the best clip closes the day, the third goes to tomorrow morning; tomorrow's other slots wait for tomorrow
    assert titles_by_slot(view) == {"2026-12-14T12:30": "A2", "2026-12-14T20:00": "A1", "2026-12-15T07:00": "A3"}
    assert (summary.created, summary.locked) == (3, 3)
    assert sorted(post["scheduled_at"] for post in harness.client.live_posts()) == [
        "2026-12-14T12:30:00+07:00",
        "2026-12-14T20:00:00+07:00",
        "2026-12-15T07:00:00+07:00",
    ]

    # clips that appear after the decision are not squeezed in: the retry run and the evening run change nothing
    harness.job("jobB", [(1, 99, 60, "B1"), (2, 98, 45, "B2"), (3, 97, 30, "B3")], source_video_id="VB", age_hours=0)
    for moment in (decision + timedelta(minutes=30), datetime(2026, 12, 14, 21, 30, tzinfo=WIB)):
        summary, view = runner.run(moment)
        assert view == [] and (summary.created, summary.replaced, summary.locked) == (0, 0, 0)
    assert harness.client.cancels == [] and harness.client.creates == 3

    # next day's decision: the fresh episode gets the rest of that day and the following morning
    for key in ("2026-12-14T12:30", "2026-12-14T20:00"):
        harness.client.status_override[runner.slots[key]["post_id"]] = "published"
    summary, view = runner.run(decision + timedelta(days=1))

    assert titles_by_slot(view) == {"2026-12-15T12:30": "B2", "2026-12-15T20:00": "B1", "2026-12-16T07:00": "B3"}
    assert (summary.created, summary.replaced, summary.locked, summary.published) == (3, 0, 3, 2)
    assert harness.client.cancels == [] and harness.client.creates == 6
    assert len(harness.upload_rows()) == 6


def test_dry_run_shows_frozen_slots_as_closed_in_decide_once_mode(harness):
    harness.schedule = make_schedule(days_ahead=1, lock_on_plan=True)
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    runner = harness.runner()
    runner.run(NOW)
    for key in SLOT_KEYS:  # books as if a cycle had died right after creating the posts
        runner.slots[key]["locked"] = False
    harness.job("jobB", [(1, 99, 60, "B1")], source_video_id="VB", age_hours=0)

    summary, view = runner.run(NOW + timedelta(hours=1), dry_run=True)

    assert view == []  # the real run would freeze the slots first: the plan shows no swap
    assert [runner.slots[key]["locked"] for key in SLOT_KEYS] == [False, False, False]  # and the dry run froze nothing
    assert harness.client.cancels == [] and harness.client.creates == 3


def test_settle_leaves_a_passed_slot_alone(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    runner = harness.runner()
    harness.client.fail_next_create = (TebarError("POST /posts: read timed out", ambiguous=True), False)
    runner.run(NOW)
    morning = runner.slots[SLOT_KEYS[0]]
    assert morning["attempt"]["state"] == "unknown"

    # no cycle ran before the slot: a replay now could still create the post, and Tebar may send it at once
    runner.run(datetime(2026, 12, 14, 7, 5, tzinfo=WIB))

    assert harness.client.creates == 3  # no replay
    assert morning["post_id"] is None and morning["final"] is None and morning["locked"] is True
    assert "output:VA:jobA:3" in runner._taken_clip_keys()  # the record still holds its clip out of the pool


def test_foreign_post_in_an_open_slot_is_left_alone(harness):
    # Lost state (redeploy without agent-data, restored backup): Tebar still
    # holds a scheduled post the scheduler has no record of.
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    evening_post = harness.client.seed_post("2026-12-14T13:00:00Z")  # 20:00 WIB, in the UTC Tebar returns

    summary, view = harness.runner().run(NOW)
    harness.runner().run(NOW + timedelta(hours=1))

    assert [item.slot.key for item in view] == SLOT_KEYS[:2]  # 20:00 is taken: not planned
    assert summary.created == 2 and summary.failed == 0
    evening = harness.runner().slots[SLOT_KEYS[2]]
    assert evening["final"] == "foreign" and evening["post_id"] == evening_post
    assert harness.client.creates == 2
    assert evening_post not in harness.client.cancels  # never touched, in either cycle


def test_foreign_slot_keeps_the_clip_of_an_unconfirmed_create_out_of_the_pool(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2")], age_hours=5)
    runner = harness.runner()
    runner.run(NOW)  # A1 for 20:00, A2 for 12:30
    evening = runner.slots[SLOT_KEYS[2]]
    evening["attempt"]["state"] = "unknown"  # the books lost the answer; Tebar still has the post
    evening["post_id"] = None
    harness.client.fail_next_create = (TebarError("timed out", ambiguous=True), False)  # and the replay fails too

    runner.run(NOW + timedelta(hours=1))

    evening = runner.slots[SLOT_KEYS[2]]
    assert evening["final"] == "foreign" and evening["clip"] == "output:VA:jobA:1"
    assert "output:VA:jobA:1" in runner._taken_clip_keys()  # it may well be live in that post: never plan it again
    assert len(harness.client.live_posts()) == 2  # nothing created next to it, nothing canceled
    assert harness.client.cancels == []


def test_occupancy_check_failure_creates_nothing(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    harness.client.fail_list_posts = TebarError("GET /posts: read timed out", ambiguous=True)

    with pytest.raises(RuntimeError, match="nothing created"):
        harness.runner().run(NOW)

    assert harness.client.creates == 0 and harness.client.uploads == []


def test_dry_run_reports_a_foreign_slot_without_writing_state(harness):
    harness.job("jobA", [(1, 95, 60, "A1")], age_hours=5)
    harness.client.seed_post("2026-12-14T13:00:00Z")

    _, view = harness.runner().run(NOW, dry_run=True)

    # the one clip would go to 20:00, but that slot is taken: it slides down to 12:30
    assert [(item.slot.key, item.action) for item in view] == [(SLOT_KEYS[0], "empty"), (SLOT_KEYS[1], "create")]
    assert harness.runner().slots == {}


def test_another_post_next_to_ours_is_only_reported(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    runner = harness.runner()
    runner.run(NOW)
    harness.client.seed_post("2026-12-14T13:00:00Z")  # someone scheduled a second post at 20:00 by hand

    _, view = runner.run(NOW + timedelta(hours=1))

    assert [item.action for item in view] == ["keep", "keep", "keep"]  # ours stays, replannable
    assert harness.client.creates == 3


def test_upload_log_blocks_clips_that_already_went_public_but_not_private_drafts(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    # what the QC uploader writes: an immediate Tebar post that is private
    harness.state_store.append_upload_log(
        {"dedupe_key": "output:VA:jobA:1", "backend": "tebar", "publish_status": "submitted", "privacy_status": "private"}
    )
    # a private draft from the OAuth uploader, and a slot this scheduler already filled
    harness.state_store.append_upload_log({"dedupe_key": "output:VA:jobA:3", "publish_status": "published", "privacy_status": "private"})
    harness.state_store.append_upload_log({"dedupe_key": "output:VA:jobA:2", "backend": "tebar", "publish_status": "scheduled"})

    _, view = harness.runner().run(NOW)

    # A2 is out (already holds a slot); A1 and A3 were only ever private and stay eligible
    assert titles_by_slot(view) == {SLOT_KEYS[0]: None, SLOT_KEYS[1]: "A3", SLOT_KEYS[2]: "A1"}
    # the upload-only loop sees the scheduler's rows too: it will never re-upload a scheduled clip
    harness.state_store.append_upload_log({"dedupe_key": "output:VA:jobA:2", "upload_profile_id": "main-upload"})
    assert harness.state_store.has_upload_dedupe_key("output:VA:jobA:2", upload_profile_id="main-upload")


def test_public_upload_rows_block_the_clip(harness):
    harness.job("jobA", [(1, 95, 60, "A1")], age_hours=5)
    harness.state_store.append_upload_log({"dedupe_key": "output:VA:jobA:1", "publish_status": "published", "privacy_status": "public"})

    summary, view = harness.runner().run(NOW)

    assert summary.eligible_clips == 0
    assert titles_by_slot(view)[SLOT_KEYS[2]] is None


def test_cached_media_is_reused_while_tebar_still_holds_it(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=96)
    runner = harness.runner()
    runner.run(NOW)  # uploaded in slot order: m1 = A3 (07:00), m2 = A2 (12:30), m3 = A1 (20:00)
    harness.job("jobB", [(1, 88, 60, "B1")], source_video_id="VB", age_hours=1)
    for media in harness.client.media.values():  # still processing, like a fresh upload can be
        media["status"] = "pending"
    harness.client.media["m2"]["missing"] = True  # and Tebar lost A2's video

    runner.run(NOW + timedelta(hours=1))  # B1 takes 20:00; A1 slides to 12:30, A2 to 07:00

    assert harness.client.uploads.count("clip_02_score90_45s.mp4") == 2  # gone from Tebar: uploaded again
    assert harness.client.uploads.count("clip_01_score95_60s.mp4") == 1  # pending is Tebar's business: reused
    assert harness.runner().slots[SLOT_KEYS[0]]["media_id"] == "m4"  # the fresh upload
    assert harness.runner().slots[SLOT_KEYS[1]]["media_id"] == "m3"  # the cached one


def test_fatal_tebar_error_stops_the_cycle_after_the_first_call(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    runner = harness.runner()
    runner.run(NOW)
    evening = runner.slots[SLOT_KEYS[2]]
    evening["attempt"]["state"] = "unknown"  # makes the next cycle send a create first
    evening["post_id"] = None
    harness.client.fail_next_create = (
        TebarError("Tebar API error (HTTP 403, code=plan_required): Free plan", status_code=403, code="plan_required", fatal=True),
        False,
    )

    with pytest.raises(TebarError) as excinfo:
        runner.run(NOW + timedelta(hours=1))

    assert excinfo.value.fatal is True
    assert harness.client.creates == 3 + 1  # no further call was attempted on the other slots


def test_clip_holding_another_schedules_open_slot_is_left_alone(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], age_hours=5)
    other = harness.state.schedule("other")
    other["slots"][SLOT_KEYS[2]] = {"slot_at": "2026-12-14T20:00:00+07:00", "clip": "output:VA:jobA:1", "post_id": "p-other", "attempt": {"clip": "output:VA:jobA:1", "state": "alive"}}

    _, view = harness.runner().run(NOW)

    # A1 belongs to the other schedule: A2 and A3 fill 20:00 and 12:30, 07:00 stays open
    assert titles_by_slot(view) == {SLOT_KEYS[0]: None, SLOT_KEYS[1]: "A3", SLOT_KEYS[2]: "A2"}
    assert len(harness.client.live_posts()) == 2
    assert harness.client.cancels == []  # the other schedule's post is never touched


def test_min_score_and_max_age_filter_the_pool(harness):
    harness.job("jobA", [(1, 95, 60, "A1"), (2, 60, 45, "A2")], age_hours=1)
    harness.job("jobOld", [(1, 99, 60, "OLD")], source_video_id="VOLD", age_hours=24 * 20)
    schedule = make_schedule(days_ahead=1, min_score=70, max_age_days=14)

    summary, view = harness.runner(schedule).run(NOW)

    assert summary.scanned_clips == 3 and summary.eligible_clips == 1
    assert titles_by_slot(view)[SLOT_KEYS[2]] == "A1"


def test_source_labels_restrict_the_pool(harness):
    harness.job("jobA", [(1, 95, 60, "A1")], age_hours=1, channel="Suara Berkelas")
    harness.job("jobX", [(1, 99, 60, "X1")], source_video_id="VX", age_hours=1, channel="Other Podcast")
    schedule = make_schedule(days_ahead=1, source_labels=["Suara Berkelas"])

    _, view = harness.runner(schedule).run(NOW)

    assert titles_by_slot(view)[SLOT_KEYS[2]] == "A1"


def test_scanner_reads_the_tiktok_section(harness):
    harness.job("jobA", [(1, 95, 60, "A1")], age_hours=1, tiktok=True)

    (clip,) = scan_output_candidates(harness.output, since_exclusive=None, until_inclusive=NOW)

    assert clip.tiktok_title == "TikTok 1"
    assert clip.tiktok_description == "Tiktok caption 1\n\n#fyp"  # caption + hashtags, like the YouTube description
    assert clip.title == "A1" and clip.hashtags == ["#Shorts", "#Karir"]


# ============================================================
# run_scheduler (lock + every schedule + error isolation)
# ============================================================

def make_paths(tmp_path):
    # Same depth as the container (/app/automation/nara-youtube-agent): the
    # agent resolves output/ as ROOT_DIR.parents[1] / "output".
    root = tmp_path / "automation" / "nara-youtube-agent"
    data = root / "data"
    for sub in ("data", "config", "tokens", "spool/pending", "spool/uploaded", "logs"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "config" / "channels.json").write_text(
        json.dumps(
            {
                "default_upload_profile_id": "main-upload",
                "tebar": {
                    "schedules": [
                        {
                            "name": "main",
                            "times": ["07:00", "12:30", "20:00"],
                            "days_ahead": 1,
                            "targets": [
                                {"platform": "youtube", "account_id": "yt-1"},
                                {"platform": "tiktok", "account_id": "tt-1"},
                            ],
                        },
                        {"name": "broken", "times": ["07:00"], "targets": [{"platform": "youtube", "account_id_env": "NOPE"}]},
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    return AppPaths(
        root=root,
        data_dir=data,
        config_dir=root / "config",
        tokens_dir=root / "tokens",
        spool_pending=root / "spool" / "pending",
        spool_uploaded=root / "spool" / "uploaded",
        logs_dir=root / "logs",
        lock_file=data / "agent.lock",
        state_file=data / "state.json",
        upload_state_file=data / "upload_state.json",
        upload_log_file=data / "upload_log.json",
        daily_uploads_file=data / "daily_uploads.json",
    )


def test_run_scheduler_runs_every_schedule_and_isolates_failures(tmp_path):
    paths = make_paths(tmp_path)
    output = tmp_path / "output"
    output.mkdir()
    make_job(output, "jobA", [(1, 95, 60, "A1"), (2, 90, 45, "A2"), (3, 85, 30, "A3")], source_video_id="VA", age_hours=5)
    client = FakeTebar()

    results = run_scheduler(now=NOW, client=client, paths=paths)

    assert [result.schedule.name for result in results] == ["main", "broken"]
    assert results[0].summary.created == 3
    assert results[1].summary.error and "account id" in results[1].summary.error
    assert client.creates == 3
    assert (paths.data_dir / "tebar_state.json").exists()
    assert not (paths.data_dir / "tebar.lock").exists()  # lock released


def test_run_scheduler_refuses_without_api_key(tmp_path, monkeypatch):
    paths = make_paths(tmp_path)
    (tmp_path / "output").mkdir()
    monkeypatch.delenv("TEBAR_API_KEY", raising=False)

    with pytest.raises(ValueError, match="TEBAR_API_KEY"):
        run_scheduler(now=NOW, paths=paths)

    (main, broken) = run_scheduler(now=NOW, paths=paths, dry_run=True)
    assert [item.action for item in main.view] == ["empty", "empty", "empty"]
    assert broken.summary.error  # a schedule without any resolved account is reported, not raised


def test_state_file_that_cannot_be_read_fails_closed(tmp_path):
    broken = tmp_path / "tebar_state.json"
    broken.write_text("{not json", encoding="utf-8")

    with pytest.raises(RuntimeError, match="tebar_state"):
        TebarState(broken)


# ============================================================
# --verify (the first command anyone runs against the live API)
# ============================================================

def _only_main_schedule(paths):
    """Drop the deliberately broken second schedule make_paths() adds."""
    config_path = paths.config_dir / "channels.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["tebar"]["schedules"] = config["tebar"]["schedules"][:1]
    config_path.write_text(json.dumps(config), encoding="utf-8")
    return config


def test_verify_setup_is_green_when_everything_resolves(harness, tmp_path):
    paths = make_paths(tmp_path / "paths")
    _only_main_schedule(paths)
    lines = []

    assert verify_setup(client=harness.client, paths=paths, out=lines.append) is True

    assert "Tebar API: OK (2 connected account(s))" in lines
    assert sum("[OK]" in line for line in lines) == 2
    assert not any("[MISSING]" in line or "FAILED" in line or "WARNING" in line for line in lines)
    assert any(line.startswith("Posts list: OK (") for line in lines)
    assert any(line.startswith("YouTube upload quota:") for line in lines)


def test_verify_setup_without_a_key_says_so(tmp_path, monkeypatch):
    monkeypatch.delenv("TEBAR_API_KEY", raising=False)
    lines = []

    assert verify_setup(paths=make_paths(tmp_path), out=lines.append) is False

    assert "TEBAR_API_KEY" in lines[0]


def test_verify_setup_explains_a_free_plan(harness, tmp_path):
    harness.client.fail_list_accounts = TebarError(
        "Tebar API error (HTTP 403, code=plan_required): Free plan", status_code=403, code="plan_required", fatal=True
    )
    paths = make_paths(tmp_path / "paths")
    _only_main_schedule(paths)
    lines = []

    assert verify_setup(client=harness.client, paths=paths, out=lines.append) is False

    assert any("FAILED" in line and "plan_required" in line for line in lines)
    assert any("Starter" in line for line in lines)


def test_verify_setup_names_the_variable_of_an_unresolved_target(harness, tmp_path, monkeypatch):
    paths = make_paths(tmp_path / "paths")
    config = _only_main_schedule(paths)
    config["tebar"]["schedules"][0]["targets"][1] = {"platform": "tiktok", "account_id_env": "TEBAR_TIKTOK_ACCOUNT_ID"}
    (paths.config_dir / "channels.json").write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.delenv("TEBAR_TIKTOK_ACCOUNT_ID", raising=False)
    lines = []

    assert verify_setup(client=harness.client, paths=paths, out=lines.append) is False

    assert any("[MISSING]" in line and "TEBAR_TIKTOK_ACCOUNT_ID" in line for line in lines)


def test_verify_setup_fails_when_the_posts_list_does_not_work(harness, tmp_path):
    harness.client.fail_list_posts = TebarError("GET /posts: read timed out", ambiguous=True)
    paths = make_paths(tmp_path / "paths")
    _only_main_schedule(paths)
    lines = []

    assert verify_setup(client=harness.client, paths=paths, out=lines.append) is False

    assert any("Posts list: FAILED" in line for line in lines)


# ============================================================
# how the agent loop picks the scheduler (run_tebar_schedule.py + entrypoint.sh)
# ============================================================

def test_cli_exit_codes(monkeypatch, capsys):
    import run_tebar_schedule as cli

    def raises(message):
        return lambda **kwargs: (_ for _ in ()).throw(ValueError(message))

    monkeypatch.setattr(sys, "argv", ["run_tebar_schedule.py"])
    monkeypatch.setattr(cli, "run_scheduler", raises("channels config has no tebar.schedules entries (see agent/config/tebar.example.json)"))
    assert cli.main() == 3  # "nothing configured": the agent loop falls back to the QC upload loop
    monkeypatch.setattr(cli, "run_scheduler", raises("invalid tebar schedule time '7am': expected HH:MM (24h)"))
    assert cli.main() == 2
    assert "HH:MM" in capsys.readouterr().err


def test_cli_tells_what_tebar_sent_and_flags_a_post_that_failed(monkeypatch, capsys):
    import run_tebar_schedule as cli
    from types import SimpleNamespace

    def cycle(**summary_fields):
        record = {
            "post_id": "post1",
            "post_status": "published",
            "final": "published",
            "clip_meta": {"title": "A1"},
            "targets": {"youtube": {"platform": "youtube", "status": "published", "permalink": "https://youtu.be/x"}},
        }
        runner = SimpleNamespace(recent_slots=lambda now, days: [(NOW, record)], rejected=[])
        return cli.RunResult(schedule=make_schedule(), now=NOW, summary=ScheduleRunSummary(schedule="main", **summary_fields), view=[], runner=runner)

    monkeypatch.setattr(sys, "argv", ["run_tebar_schedule.py"])
    monkeypatch.setattr(cli, "run_scheduler", lambda **kwargs: [cycle(published=1)])
    assert cli.main() == 0  # a post that went out is news, not a problem
    out = capsys.readouterr().out
    assert "published=1 post_failed=0" in out
    assert "https://youtu.be/x" in out

    monkeypatch.setattr(cli, "run_scheduler", lambda **kwargs: [cycle(post_failed=1)])
    assert cli.main() == 1  # a slot that never went out needs a human: retry it from the Tebar dashboard
    assert "post_failed=1" in capsys.readouterr().out

    monkeypatch.setattr(cli, "run_scheduler", lambda **kwargs: [cycle(kept=3)])
    assert cli.main() == 0
    assert "recent slots" not in capsys.readouterr().out  # a quiet cycle prints no slot list


@pytest.mark.parametrize(
    "api_key, scheduler_exit, expected_publish_calls",
    [
        ("", [], ["run_upload_only.py --max-candidates-per-run 3"]),  # no key: OAuth private drafts as before
        ("tb_live_x", [0], ["run_tebar_schedule.py"]),  # scheduled public posts replace the QC loop
        ("tb_live_x", [1], ["run_tebar_schedule.py"]),  # a failing cycle never falls back (no double upload)
        ("tb_live_x", [3], ["run_tebar_schedule.py", "run_upload_only.py --max-candidates-per-run 3"]),  # no schedule configured
    ],
)
def test_agent_loop_publish_phase(tmp_path, api_key, scheduler_exit, expected_publish_calls):
    log = tmp_path / "python-calls.log"
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "python").write_text(
        "#!/bin/sh\n"
        'echo "python $*" >> "$STUB_LOG"\n'
        # the scheduler's exit code is the scenario; every other call succeeds
        'case " $* " in *run_tebar_schedule.py*) exit "${SCHED_EXIT:-0}";; esac\n'
        "exit 0\n"
    )
    (stubs / "sleep").write_text('#!/bin/sh\nkill -TERM "$PPID" 2>/dev/null\nexit 0\n')  # ends the loop after one cycle
    for stub in stubs.iterdir():
        stub.chmod(0o755)
    entrypoint = Path(__file__).resolve().parents[1] / "docker" / "entrypoint.sh"
    env = {k: v for k, v in os.environ.items() if k != "TEBAR_API_KEY"}
    env.update(PATH=f"{stubs}:{env['PATH']}", STUB_LOG=str(log), TEBAR_API_KEY=api_key, SCHED_EXIT=str(scheduler_exit[0]) if scheduler_exit else "0")

    subprocess.run(["sh", str(entrypoint), "agent"], env=env, check=False, capture_output=True, timeout=20)

    calls = [line.removeprefix("python /app/automation/nara-youtube-agent/") for line in log.read_text().splitlines()]
    assert calls[0] == "run_once.py --download-only --max-source-videos-per-run 1"  # the download phase always runs
    assert calls[1:] == expected_publish_calls


def test_state_prunes_old_slots_and_keeps_recent_ones(tmp_path):
    state = TebarState(tmp_path / "tebar_state.json")
    slots = state.schedule("main")["slots"]
    slots["2026-11-01T07:00"] = {"slot_at": "2026-11-01T07:00:00+07:00", "clip": "old"}
    slots["2026-12-13T20:00"] = {"slot_at": "2026-12-13T20:00:00+07:00", "clip": "recent"}
    state.schedule("main")["media"]["old"] = {"media_id": "m1", "uploaded_at": "2026-11-01T00:00:00Z"}

    removed = state.prune(NOW)

    assert removed == 1
    assert list(slots) == ["2026-12-13T20:00"]
    assert "old" not in state.schedule("main")["media"]
    assert TebarState(tmp_path / "tebar_state.json").schedule("main")["slots"] == slots  # persisted
