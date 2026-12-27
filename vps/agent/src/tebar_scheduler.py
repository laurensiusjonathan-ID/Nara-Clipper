"""Rolling-window publisher for tebar.app — the phase after the QC loop.

With TEBAR_API_KEY set, the upload-only loop posts the day's top clips through
Tebar as private posts right away (tebar_uploader.py, reviewed by hand). A
`tebar.schedules` block in channels.json makes the agent loop run THIS instead:
public posts at fixed slots, YouTube + TikTok from one post. One cycle per loop:

  reconcile   mirror Tebar post statuses; a post canceled by a human in the
              Tebar dashboard skips its slot and excludes that clip for good
  settle      finish what a crashed cycle left half-done (replay a create
              whose outcome is unknown, re-send a cancel)
  lock        slots inside the lead window are frozen and written to
              upload_log.json — never re-planned
  guard       Tebar is asked which open slots already hold a post our books
              do not know about (lost state, a post made by hand); those are
              tracked read-only and never touched. If Tebar cannot answer,
              nothing is created this cycle.
  plan        every open slot (>= now + min_lead, < today + days_ahead) gets
              the best clip still available. priority = score + freshness
              bonus (new episodes outrank old ones), best clip of the day to
              the day's last slot, at most N clips per episode per day
  apply       cancel + create only where the plan differs from what Tebar
              holds, so a fresh episode takes over slots an older clip was
              holding

The window rolls: nothing is scheduled further than `days_ahead`, so new
episodes never queue behind old content.

Two optional settings turn that rolling window into a decision taken once a
day (for a scheduler that runs from cron once, after the clipper is done):

  lock_on_plan    a slot is frozen the moment its post exists — the same freeze
                  as inside the lead window, upload row included — and never
                  re-planned. A run therefore only fills slots that are still
                  empty: a second run the same day is a retry, nothing else.
  last_day_until  on the last day of the window only the slots up to this time
                  are planned, so "the rest of today + tomorrow's first slot"
                  works as a window too.

Nothing is trusted to remember a half-finished API call. State is saved
BEFORE every side effect, a create whose outcome is unknown is replayed with
the same Idempotency-Key and the same stored body, and a new key is used only
once the previous post is known dead. A slot is always emptied (cancel)
before it is refilled (create). The failure mode is a missed slot, never a
double post.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from .logger import setup_logger
from .settings import (
    AppPaths,
    build_paths,
    get_tebar_api_key,
    get_timezone_name,
    load_channels_config,
    load_env,
)
from .state_store import StateStore
from .tebar_client import TebarSchedulerClient, TebarError
from .tebar_state import TebarState, parse_iso, utc_iso
from .upload_output_scanner import OutputClipCandidate, scan_output_candidates

_SCHEDULE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

# Post statuses after which Tebar never touches a post again.
TERMINAL_POST_STATUSES = frozenset({"published", "partial", "failed", "canceled"})
# A slot is given up after this many rejected create attempts (bad options,
# expired account, plan limit ...). Tebar never processes a rejected request.
MAX_DEFINITIVE_FAILURES = 3

YOUTUBE_TITLE_MAX_CHARS = 100
YOUTUBE_DESCRIPTION_MAX_CHARS = 5000
YOUTUBE_TAGS_MAX_CHARS = 500
TIKTOK_MAX_CHARS = 2200


# ============================================================
# config
# ============================================================

@dataclass(frozen=True)
class TargetConfig:
    label: str
    platform: str
    account_id: str  # "" when it cannot be resolved yet: the target is skipped with a warning
    account_source: str  # where the id is expected: an env var name, or "account_id"
    options: Dict[str, Any]


@dataclass(frozen=True)
class ScheduleConfig:
    name: str
    upload_profile_id: str
    times: List[time]
    targets: List[TargetConfig]
    days_ahead: int = 2
    min_lead_minutes: int = 30
    min_score: int = 0
    max_age_days: int = 14
    freshness_bonus_points: float = 15.0
    freshness_horizon_hours: float = 72.0
    max_per_episode_per_day: int = 2
    source_labels: Optional[List[str]] = None
    lock_on_plan: bool = False
    last_day_until: Optional[time] = None

    @property
    def resolved_targets(self) -> List[TargetConfig]:
        return [target for target in self.targets if target.account_id]

    @property
    def youtube_privacy(self) -> str:
        """What the YouTube target will publish as (for the upload-log row)."""
        for target in self.resolved_targets:
            if target.platform == "youtube":
                return str(target.options.get("privacy") or "public")
        return "public"


def _number_field(raw: Dict[str, Any], key: str, default, minimum, cast):
    value = raw.get(key, default)
    try:
        value = cast(value)
    except (TypeError, ValueError):
        raise ValueError(f"tebar schedule field {key!r} must be a number, got {value!r}")
    if value < minimum:
        raise ValueError(f"tebar schedule field {key!r} must be >= {minimum}, got {value!r}")
    return value


def _parse_times(raw: Any) -> List[time]:
    times: List[time] = []
    for value in raw or []:
        match = _TIME_RE.match(str(value).strip())
        if not match:
            raise ValueError(f"invalid tebar schedule time {value!r}: expected HH:MM (24h)")
        times.append(time(int(match.group(1)), int(match.group(2))))
    if not times:
        raise ValueError("tebar schedule has no times")
    return sorted(set(times))


def _bool_field(raw: Dict[str, Any], key: str, default: bool) -> bool:
    value = raw.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"tebar schedule field {key!r} must be true or false, got {value!r}")
    return value


def _parse_last_day_until(raw_value: Any, times: List[time], days_ahead: int) -> Optional[time]:
    """`last_day_until`: HH:MM or empty. It has to sit inside the schedule's
    own range of times, and it needs a second day to cut short."""
    if raw_value is None or not str(raw_value).strip():
        return None
    match = _TIME_RE.match(str(raw_value).strip())
    if not match:
        raise ValueError(f"tebar schedule field 'last_day_until' must be HH:MM (24h), got {raw_value!r}")
    until = time(int(match.group(1)), int(match.group(2)))
    if days_ahead < 2:
        raise ValueError(
            "tebar schedule field 'last_day_until' needs days_ahead >= 2: with days_ahead 1 the last day is today"
        )
    if not times[0] <= until <= times[-1]:
        raise ValueError(
            f"tebar schedule field 'last_day_until' must lie between the schedule's first and last time "
            f"({times[0]:%H:%M}-{times[-1]:%H:%M}), got {until:%H:%M}"
        )
    return until


def load_schedules(channels_config: Dict[str, Any], env: Optional[Dict[str, str]] = None) -> List[ScheduleConfig]:
    """Read the `tebar.schedules` block of channels.json. Account ids come
    from `account_id` or from the env var named by `account_id_env`; an
    unresolvable target is kept with account_id="" so the run can warn."""
    env = os.environ if env is None else env
    raw_schedules = (channels_config.get("tebar") or {}).get("schedules") or []
    if not raw_schedules:
        raise ValueError("channels config has no tebar.schedules entries (see agent/config/tebar.example.json)")

    schedules: List[ScheduleConfig] = []
    names = set()
    # The QC uploader binds its YouTube account here; a schedule on the same
    # profile reuses that binding unless the target names one itself.
    profiles = {p.get("profile_id"): p for p in channels_config.get("upload_profiles", []) if isinstance(p, dict)}
    for raw in raw_schedules:
        name = str(raw.get("name") or "").strip()
        if not _SCHEDULE_NAME_RE.match(name):
            raise ValueError(
                f"tebar schedule name {name!r} is invalid: use 1-32 of A-Z a-z 0-9 _ - "
                "(it is part of the Idempotency-Key)"
            )
        if name in names:
            raise ValueError(f"tebar schedule name {name!r} is used twice")
        names.add(name)
        upload_profile_id = str(
            raw.get("upload_profile_id") or channels_config.get("default_upload_profile_id") or ""
        ).strip()

        targets: List[TargetConfig] = []
        labels = set()
        for raw_target in raw.get("targets") or []:
            platform = str(raw_target.get("platform") or "").strip().lower()
            label = str(raw_target.get("label") or platform or "target").strip()
            if not platform:
                raise ValueError(f"tebar schedule {name!r}: target {label!r} has no platform")
            if label in labels:
                raise ValueError(f"tebar schedule {name!r}: target label {label!r} is used twice")
            labels.add(label)

            # Order: the target's own account_id, then the env var named by
            # account_id_env (TEBAR_YOUTUBE_ACCOUNT_ID / TEBAR_TIKTOK_ACCOUNT_ID
            # by platform), then — YouTube only — the profile binding above.
            source = str(raw_target.get("account_id_env") or "").strip() or f"TEBAR_{platform.upper()}_ACCOUNT_ID"
            account_id = str(raw_target.get("account_id") or "").strip() or (env.get(source, "") or "").strip()
            if not account_id and platform == "youtube":
                bound = str((profiles.get(upload_profile_id) or {}).get("tebar_account_id") or "").strip()
                if bound:
                    account_id, source = bound, f"upload_profiles[{upload_profile_id}].tebar_account_id"
            options = raw_target.get("options") or {}
            targets.append(
                TargetConfig(
                    label=label,
                    platform=platform,
                    account_id=account_id,
                    account_source=source,
                    options={k: v for k, v in options.items() if v is not None},
                )
            )
        if not targets:
            raise ValueError(f"tebar schedule {name!r} has no targets")

        source_labels = [str(s).strip() for s in (raw.get("source_labels") or []) if str(s).strip()]
        times = _parse_times(raw.get("times"))
        days_ahead = _number_field(raw, "days_ahead", 2, 1, int)
        schedules.append(
            ScheduleConfig(
                name=name,
                upload_profile_id=upload_profile_id,
                times=times,
                targets=targets,
                days_ahead=days_ahead,
                min_lead_minutes=_number_field(raw, "min_lead_minutes", 30, 0, int),
                min_score=_number_field(raw, "min_score", 0, 0, int),
                max_age_days=_number_field(raw, "max_age_days", 14, 1, int),
                freshness_bonus_points=_number_field(raw, "freshness_bonus_points", 15.0, 0, float),
                freshness_horizon_hours=_number_field(raw, "freshness_horizon_hours", 72.0, 0, float),
                max_per_episode_per_day=_number_field(raw, "max_per_episode_per_day", 2, 1, int),
                source_labels=source_labels or None,
                lock_on_plan=_bool_field(raw, "lock_on_plan", False),
                last_day_until=_parse_last_day_until(raw.get("last_day_until"), times, days_ahead),
            )
        )

    if any(not schedule.upload_profile_id for schedule in schedules):
        raise ValueError(
            "tebar schedules need upload_profile_id (or default_upload_profile_id in the channels config)"
        )
    return schedules


# ============================================================
# slots / ranking / plan (pure)
# ============================================================

@dataclass(frozen=True)
class Slot:
    key: str  # "2026-12-15T07:00" in the schedule timezone
    at: datetime


def upcoming_slots(
    now: datetime,
    tz: ZoneInfo,
    times: List[time],
    days_ahead: int,
    min_lead_minutes: int,
    last_day_until: Optional[time] = None,
) -> List[Slot]:
    """Slots from now+lead up to the end of today + (days_ahead - 1), chronological.
    The last day stops at `last_day_until` when it is given."""
    local = now.astimezone(tz)
    earliest = now + timedelta(minutes=min_lead_minutes)
    slots: List[Slot] = []
    for day_offset in range(days_ahead):
        day = local.date() + timedelta(days=day_offset)
        for moment in times:
            if day_offset == days_ahead - 1 and last_day_until is not None and moment > last_day_until:
                continue
            at = datetime.combine(day, moment, tzinfo=tz)
            if at >= earliest:
                slots.append(Slot(key=at.strftime("%Y-%m-%dT%H:%M"), at=at))
    return slots


def freshness_time(clip: OutputClipCandidate, published_at_by_source: Dict[str, datetime]) -> datetime:
    """When the clip's episode became public. Falls back to the job folder's
    mtime (≈ pipeline completion) when the feed date is unknown."""
    published = published_at_by_source.get(clip.source_video_id)
    if published is not None:
        return published
    return datetime.fromtimestamp(clip.output_dir.stat().st_mtime).astimezone()


@dataclass(frozen=True)
class RankedClip:
    clip: OutputClipCandidate
    age_hours: float
    bonus: float

    @property
    def key(self) -> str:
        return self.clip.dedupe_key

    @property
    def priority(self) -> float:
        return self.clip.score + self.bonus


def rank_clips(
    clips: List[OutputClipCandidate],
    published_at_by_source: Dict[str, datetime],
    now: datetime,
    bonus_points: float = 15.0,
    horizon_hours: float = 72.0,
) -> List[RankedClip]:
    """score + freshness bonus, best first. The bonus decays linearly to zero
    over horizon_hours, so a brand-new episode outranks an older one without
    overriding raw quality. The order is total and deterministic: an identical
    pool always yields the identical plan (no slot churn between cycles)."""
    ranked: List[RankedClip] = []
    for clip in clips:
        age_hours = max(0.0, (now - freshness_time(clip, published_at_by_source)).total_seconds() / 3600)
        ratio = max(0.0, 1.0 - age_hours / horizon_hours) if horizon_hours > 0 else 0.0
        ranked.append(RankedClip(clip=clip, age_hours=age_hours, bonus=bonus_points * ratio))
    ranked.sort(key=lambda item: (-item.priority, -item.clip.score, item.age_hours, item.key))
    return ranked


def _episode_of(source_video_id: Any, job_id: Any) -> str:
    """The episode a clip comes from; a re-processed episode has a new job id
    but the same source video."""
    return str(source_video_id or job_id or "")


def plan_slots(
    slots: List[Slot],
    ranked: List[RankedClip],
    max_per_episode_per_day: int,
    booked: Optional[Dict[datetime, str]] = None,
) -> Dict[str, RankedClip]:
    """slot key -> the clip that should hold it.

    Slots are filled best-first, where best = today before tomorrow and the
    day's last slot before its first (evening is prime time).

    booked: slot time -> episode of posts that are already fixed (locked or
    published). They count towards the per-episode cap and as neighbours.

    Each slot takes the best clip whose episode is not in the slot right before
    or after it, or simply the best clip when there is no such clip. A second
    pass ignores the per-episode cap so a small pool still fills every slot.
    """
    by_weight = sorted(slots, key=lambda slot: (slot.at.date(), -(slot.at.hour * 60 + slot.at.minute)))
    assignment: Dict[str, RankedClip] = {}
    used = set()
    occupied: Dict[datetime, str] = dict(booked or {})
    per_episode: Counter = Counter((episode, at.date()) for at, episode in occupied.items())
    order = sorted({slot.at for slot in slots} | set(occupied))
    neighbours = {at: order[max(0, i - 1):i] + order[i + 1:i + 2] for i, at in enumerate(order)}
    for apply_cap in (True, False):
        for slot in by_weight:
            if slot.key in assignment:
                continue
            nearby = {occupied.get(at) for at in neighbours[slot.at]}
            fallback: Optional[RankedClip] = None
            chosen: Optional[RankedClip] = None
            for item in ranked:
                if item.key in used:
                    continue
                episode = _episode_of(item.clip.source_video_id, item.clip.job_id)
                if apply_cap and per_episode[(episode, slot.at.date())] >= max_per_episode_per_day:
                    continue
                if episode not in nearby:
                    chosen = item
                    break
                fallback = fallback or item
            chosen = chosen or fallback
            if chosen is None:
                continue
            episode = _episode_of(chosen.clip.source_video_id, chosen.clip.job_id)
            assignment[slot.key] = chosen
            used.add(chosen.key)
            occupied[slot.at] = episode
            per_episode[(episode, slot.at.date())] += 1
    return assignment


def idempotency_key(schedule_name: str, slot_key: str, clip_key: str, attempt: int) -> str:
    """Stable per (schedule, slot, clip, attempt) — Tebar only accepts [A-Za-z0-9_-]."""
    digest = hashlib.sha256(clip_key.encode("utf-8")).hexdigest()[:12]
    stamp = slot_key.replace("-", "").replace(":", "")
    return f"nara-{schedule_name}-{stamp}-{digest}-{attempt}"


# ============================================================
# post body (pure)
# ============================================================

def _strip_forbidden(text: str) -> str:
    """YouTube rejects < and > in titles and descriptions. A whole tag goes
    ("a <b>bold</b> hook" -> "a bold hook"), a stray bracket just disappears."""
    return re.sub(r"<[^<>]*>", "", text).replace("<", "").replace(">", "").strip()


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip()


def youtube_title(clip: OutputClipCandidate) -> str:
    return _cut(_strip_forbidden(clip.title) or f"Clip {clip.clip_number:02d}", YOUTUBE_TITLE_MAX_CHARS)


def youtube_tags(hashtags: List[str], limit: int = YOUTUBE_TAGS_MAX_CHARS) -> List[str]:
    """Hashtags without the #, dropped one by one once the total would exceed Tebar's cap."""
    tags: List[str] = []
    used = 0
    for hashtag in hashtags:
        tag = str(hashtag or "").lstrip("#").strip()
        if not tag or used + len(tag) > limit:
            continue
        tags.append(tag)
        used += len(tag)
    return tags


def tiktok_content(clip: OutputClipCandidate) -> str:
    """TikTok has no title: the hook line opens the caption. Falls back to
    the YouTube caption when captions.md has no TikTok section."""
    parts = [clip.tiktok_title, clip.tiktok_description or clip.description]
    return _cut("\n\n".join(part.strip() for part in parts if part.strip()), TIKTOK_MAX_CHARS)


def platform_content(clip: OutputClipCandidate, platform: str) -> str:
    if platform == "tiktok":
        return tiktok_content(clip)
    return _cut(_strip_forbidden(clip.description), YOUTUBE_DESCRIPTION_MAX_CHARS)


def platform_options(clip: OutputClipCandidate, platform: str, overrides: Dict[str, Any]) -> Dict[str, Any]:
    if platform == "youtube":
        options: Dict[str, Any] = {
            "title": youtube_title(clip),
            "made_for_kids": False,
            "privacy": "public",
            "tags": youtube_tags(clip.hashtags),
        }
    elif platform == "tiktok":
        # Tebar never fills these in itself: privacy_level is required for
        # non-business accounts and post_mode must be an explicit choice.
        options = {
            "post_mode": "direct",
            "privacy_level": "PUBLIC_TO_EVERYONE",
            "allow_comment": True,
            "allow_duet": True,
            "allow_stitch": True,
        }
    else:
        options = {}
    options.update(overrides)
    if platform == "youtube":
        options["title"] = youtube_title(clip)
    return options


def build_post_body(
    schedule: ScheduleConfig, clip: OutputClipCandidate, media_id: str, slot: Slot
) -> Dict[str, Any]:
    """One Tebar post = one video -> every resolved target of the schedule.

    The body is stored verbatim with the attempt that sent it: a replay of an
    unknown outcome must send the very same bytes or Tebar answers 409."""
    targets = [
        {
            "account_id": target.account_id,
            "content": platform_content(clip, target.platform),
            "options": platform_options(clip, target.platform, target.options),
        }
        for target in schedule.resolved_targets
    ]
    return {
        "content": targets[0]["content"],
        "media_ids": [media_id],
        "scheduled_at": slot.at.isoformat(),
        "targets": targets,
    }


def _target_statuses(post: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for target in post.get("targets") or []:
        if not isinstance(target, dict):
            continue
        out[str(target.get("account_id"))] = {
            "platform": target.get("platform"),
            "username": target.get("username"),
            "display_name": target.get("display_name"),
            "status": target.get("status"),
            "permalink": target.get("permalink"),
            "error_code": target.get("error_code"),
            "error_message": target.get("error_message"),
        }
    return out


def _new_slot_record(slot: Slot, now: datetime) -> Dict[str, Any]:
    return {
        "slot_at": slot.at.isoformat(),
        "clip": None,
        "clip_meta": None,
        "post_id": None,
        # attempt = the last create sent for this slot: which clip, which key
        # and body (for replays), and whether its post is alive / unknown /
        # being canceled by us / dead.
        "attempt": None,
        "post_status": None,
        "targets": {},
        "final": None,
        "locked": False,
        "logged": False,
        "definitive_failures": 0,
        "created_at": utc_iso(now),
        "updated_at": utc_iso(now),
    }


def _clip_meta(clip: OutputClipCandidate) -> Dict[str, Any]:
    return {
        "title": clip.title,
        "score": clip.score,
        "job_id": clip.job_id,
        "final_clip_id": clip.clip_number,
        "source_video_id": clip.source_video_id,
        "source_channel_label": clip.source_channel_label,
        "clip_path": str(clip.clip_path),
    }


# ============================================================
# runner
# ============================================================

@dataclass
class PlannedSlot:
    slot: Slot
    clip: Optional[RankedClip]  # what the plan wants there
    current: Optional[str]  # dedupe key of the clip whose live post holds the slot now
    action: str  # create | keep | replace | empty


@dataclass
class ScheduleRunSummary:
    schedule: str
    dry_run: bool = False
    error: Optional[str] = None
    scanned_clips: int = 0
    eligible_clips: int = 0
    kept: int = 0
    created: int = 0
    replaced: int = 0
    failed: int = 0
    locked: int = 0
    missed: int = 0
    published: int = 0  # posts Tebar sent since the last cycle
    post_failed: int = 0  # posts that ended failed/partial: a human retries them from the Tebar dashboard


@dataclass
class RunResult:
    schedule: ScheduleConfig
    now: datetime
    summary: ScheduleRunSummary
    view: List[PlannedSlot]
    runner: Optional["ScheduleRunner"] = None


class ScheduleRunner:
    def __init__(
        self,
        schedule: ScheduleConfig,
        tz: ZoneInfo,
        *,
        state: TebarState,
        state_store: StateStore,
        output_root: Path,
        client: Optional[TebarSchedulerClient] = None,
        logger: Optional[logging.Logger] = None,
        published_at_by_source: Optional[Dict[str, datetime]] = None,
    ) -> None:
        self.schedule = schedule
        self.tz = tz
        self.state = state
        self.state_store = state_store
        self.output_root = Path(output_root)
        self.client = client
        self.logger = logger or logging.getLogger(__name__)
        self.published_at_by_source = published_at_by_source or {}
        record = state.schedule(schedule.name)
        self.slots: Dict[str, Dict[str, Any]] = record["slots"]
        self.media: Dict[str, Dict[str, Any]] = record["media"]
        self.rejected: List[str] = record["rejected"]

    # ------------------------------------------------------------ cycle

    def run(self, now: datetime, dry_run: bool = False) -> Tuple[ScheduleRunSummary, List[PlannedSlot]]:
        summary = ScheduleRunSummary(schedule=self.schedule.name, dry_run=dry_run)
        for target in self.schedule.targets:
            if not target.account_id:
                self.logger.warning(
                    "Schedule %s: target %r (%s) has no account id — set %s; target skipped until then",
                    self.schedule.name, target.label, target.platform, target.account_source,
                )
        if not self.schedule.resolved_targets:
            raise RuntimeError(f"schedule {self.schedule.name!r} has no target with an account id")

        if self.client is not None:
            self.reconcile(now, summary)
            if not dry_run:
                self.settle(now)
        elif not dry_run:
            raise RuntimeError("tebar client is not configured (TEBAR_API_KEY)")
        self.lock_due_slots(now, dry_run=dry_run, summary=summary)
        if self.schedule.lock_on_plan:
            # Posts made by an earlier cycle (or just confirmed by settle()):
            # frozen before anything is planned, so they are never swapped.
            self.lock_planned_slots(now, dry_run=dry_run, summary=summary)

        # Before anything is created: ask Tebar which open slots already hold
        # a post our books do not know about (lost state, a post made by hand).
        open_slots = self.without_foreign_slots(self.open_slots(now), now, dry_run=dry_run)
        candidates = self.eligible_clips(now, summary)
        ranked = rank_clips(
            candidates,
            self.published_at_by_source,
            now,
            bonus_points=self.schedule.freshness_bonus_points,
            horizon_hours=self.schedule.freshness_horizon_hours,
        )
        plan = plan_slots(open_slots, ranked, self.schedule.max_per_episode_per_day,
                          booked=self.booked_episodes(open_slots))
        view = self.plan_view(open_slots, plan)
        if not dry_run:
            self.apply_plan(view, now, summary)
            if self.schedule.lock_on_plan:
                self.lock_planned_slots(now, dry_run=False, summary=summary)  # what this cycle just created

        self.logger.info(
            "Schedule %s: %d clip(s) eligible, %d open slot(s); kept=%d created=%d replaced=%d failed=%d locked=%d missed=%d%s",
            self.schedule.name, len(candidates), len(open_slots), summary.kept, summary.created,
            summary.replaced, summary.failed, summary.locked, summary.missed, " (dry run)" if dry_run else "",
        )
        return summary, view

    # ------------------------------------------------------------ bookkeeping

    @staticmethod
    def _attempt_state(record: Optional[Dict[str, Any]]) -> str:
        return str(((record or {}).get("attempt") or {}).get("state") or "")

    def open_slots(self, now: datetime) -> List[Slot]:
        """Upcoming slots that are not closed (published, missed, skipped, given up)
        and not frozen: a locked slot is never re-planned."""
        upcoming = upcoming_slots(
            now, self.tz, self.schedule.times, self.schedule.days_ahead, self.schedule.min_lead_minutes,
            self.schedule.last_day_until,
        )
        open_slots: List[Slot] = []
        for slot in upcoming:
            record = self.slots.get(slot.key) or {}
            if record.get("final") or record.get("locked"):
                continue
            if self.schedule.lock_on_plan and record.get("post_id") and self._attempt_state(record) == "alive":
                continue  # lock_planned_slots() freezes it this cycle (a dry run shows the same plan)
            open_slots.append(slot)
        return open_slots

    def booked_episodes(self, open_slots: List[Slot]) -> Dict[datetime, str]:
        """Slot time -> episode for every slot whose post is out or fixed, i.e.
        all slots with a live post except the ones being planned right now."""
        planning = {slot.key for slot in open_slots}
        booked: Dict[datetime, str] = {}
        for key, record in self.slots.items():
            if key in planning or not record.get("post_id"):
                continue
            if record.get("final") in ("canceled", "missed", "conflict", "failed"):
                continue
            meta = record.get("clip_meta") or {}
            episode = _episode_of(meta.get("source_video_id"), meta.get("job_id"))
            slot_at = parse_iso(record.get("slot_at"))
            if episode and slot_at is not None:
                booked[slot_at.astimezone(self.tz)] = episode
        return booked

    def recent_slots(self, now: datetime, days: int = 2) -> List[Tuple[datetime, Dict[str, Any]]]:
        """Locked/closed slots of the last `days` days, newest first."""
        rows = []
        for record in self.slots.values():
            slot_at = parse_iso(record.get("slot_at"))
            if slot_at is None or slot_at > now or slot_at < now - timedelta(days=days):
                continue
            rows.append((slot_at, record))
        return sorted(rows, key=lambda row: row[0], reverse=True)

    def without_foreign_slots(self, open_slots: List[Slot], now: datetime, *, dry_run: bool) -> List[Slot]:
        """Drop every open slot that already holds a Tebar post unknown to our
        books, and track that post read-only ("foreign": never re-planned,
        never canceled).

        This is what keeps a lost or restored tebar_state.json from creating a
        second post next to one that is still scheduled. If Tebar cannot be
        asked, nothing is created this cycle: an empty slot can be filled
        later, a double post cannot be undone.
        """
        unchecked = [slot for slot in open_slots if not (self.slots.get(slot.key) or {}).get("post_id")]
        if not unchecked or self.client is None:
            return open_slots

        account_ids = {target.account_id for target in self.schedule.resolved_targets}
        start = min(slot.at for slot in unchecked) - timedelta(minutes=1)
        end = max(slot.at for slot in unchecked) + timedelta(minutes=1)
        try:
            posts = self.client.list_scheduled_posts(start.isoformat(), end.isoformat(), sorted(account_ids))
        except TebarError as exc:
            raise RuntimeError(
                f"could not check which slots Tebar already holds ({exc}) — nothing created this cycle"
            ) from exc

        by_slot: Dict[str, List[Dict[str, Any]]] = {}
        for post in posts:
            scheduled_at = parse_iso(post.get("scheduled_at"))
            if scheduled_at is None or post.get("status") not in ("scheduled", "publishing"):
                continue
            if not any(str(target.get("account_id")) in account_ids for target in post.get("targets") or []):
                continue
            local = scheduled_at.astimezone(self.tz)
            by_slot.setdefault(local.strftime("%Y-%m-%dT%H:%M"), []).append(post)

        remaining: List[Slot] = []
        adopted = False
        for slot in open_slots:
            record = self.slots.get(slot.key) or {}
            posts_here = by_slot.get(slot.key, [])
            if record.get("post_id"):
                if any(post.get("id") != record["post_id"] for post in posts_here):
                    self.logger.warning(
                        "Schedule %s: another post is scheduled in Tebar at %s, next to this scheduler's post %s",
                        self.schedule.name, slot.key, record["post_id"],
                    )
                remaining.append(slot)  # ours and known: stays replannable
                continue
            if not posts_here:
                remaining.append(slot)
                continue

            post = posts_here[0]
            self.logger.warning(
                "Schedule %s: slot %s already holds Tebar post %s (%s) that this scheduler did not create — left untouched",
                self.schedule.name, slot.key, post.get("id"), post.get("status"),
            )
            if dry_run:
                continue
            # Keep whatever clip the old record named: a create whose outcome
            # was never confirmed may be this very post, and its clip must not
            # be planned a second time elsewhere.
            record = self.slots.setdefault(slot.key, _new_slot_record(slot, now))
            record["post_id"] = post.get("id")
            record["post_status"] = post.get("status")
            record["targets"] = _target_statuses(post)
            record["attempt"] = {
                "clip": record.get("clip"),
                "n": int(((record.get("attempt") or {}).get("n")) or 0),
                "state": "alive",
                "foreign": True,
            }
            record["final"] = "foreign"
            record["updated_at"] = utc_iso(now)
            adopted = True
        if adopted:
            self.state.save()
        return remaining

    def _taken_clip_keys(self) -> set:
        """Clips no plan may pick up again: closed or locked slots of every
        schedule, clips a human rejected, and clips holding an open slot of
        ANOTHER schedule. This schedule's open slots are re-planned from
        scratch each cycle, so their clips stay in the pool."""
        taken = set(self.rejected)
        for name, schedule in self.state.schedules().items():
            for record in schedule.get("slots", {}).values():
                clip_key = record.get("clip")
                if not clip_key:
                    continue
                if name != self.schedule.name or record.get("locked") or record.get("final"):
                    taken.add(clip_key)
        return taken

    def _published_elsewhere(self, clip_key: str) -> bool:
        """upload_log.json already holds a public row for this clip: sent by
        this scheduler, or by the old upload-only loop as anything but a
        private draft (a private draft was never public — the clip is free
        to publish)."""
        for row in self.state_store.get_upload_rows(clip_key):
            if str(row.get("publish_status") or "") == "scheduled":
                return True  # already holds a slot
            if str(row.get("privacy_status") or "").lower() not in ("", "private"):
                return True  # went out public through another path
        return False

    def eligible_clips(self, now: datetime, summary: ScheduleRunSummary) -> List[OutputClipCandidate]:
        candidates = scan_output_candidates(
            output_root=self.output_root,
            since_exclusive=None,
            until_inclusive=now.astimezone(),
            allowed_source_channel_labels=self.schedule.source_labels or None,
        )
        summary.scanned_clips = len(candidates)
        taken = self._taken_clip_keys()
        max_age = timedelta(days=self.schedule.max_age_days)
        eligible = []
        for clip in candidates:
            if clip.dedupe_key in taken or self._published_elsewhere(clip.dedupe_key):
                continue
            if clip.score < self.schedule.min_score:
                continue
            if now - freshness_time(clip, self.published_at_by_source) > max_age:
                continue
            eligible.append(clip)
        summary.eligible_clips = len(eligible)
        return eligible

    # ------------------------------------------------------------ Tebar <-> state

    def reconcile(self, now: datetime, summary: Optional[ScheduleRunSummary] = None) -> None:
        """Mirror Tebar post statuses into state.

        A post that Tebar reports canceled while our books call it alive was
        canceled by a human in the Tebar dashboard (our own cancels are
        recorded as such before the DELETE goes out): the slot stays empty
        and the clip is never planned again.
        """
        changed = False
        for key, record in sorted(self.slots.items()):
            post_id = record.get("post_id")
            if (
                not post_id
                or self._attempt_state(record) != "alive"
                or record.get("post_status") in TERMINAL_POST_STATUSES
            ):
                continue
            post: Optional[Dict[str, Any]] = None
            try:
                post = self.client.get_post(post_id)
                status = post.get("status")
            except TebarError as exc:
                if exc.fatal:
                    raise  # auth / plan / account: nothing else in this cycle can work
                if exc.status_code != 404:
                    self.logger.warning(
                        "Schedule %s: could not refresh post %s (slot %s): %s",
                        self.schedule.name, post_id, key, exc,
                    )
                    continue
                status = "canceled"  # deleted outright
            record["post_status"] = status
            record["targets"] = _target_statuses(post or {})
            record["updated_at"] = utc_iso(now)
            changed = True

            if status == "canceled":
                self._close_canceled_slot(key, record, now)
            elif status in TERMINAL_POST_STATUSES:
                record["final"] = status
                if summary is not None:  # counted on the transition only: `final` skips the slot from here on
                    if status == "published":
                        summary.published += 1
                    else:
                        summary.post_failed += 1
                if status == "published":
                    self.logger.info("Schedule %s: slot %s published", self.schedule.name, key)
                    if not record.get("logged"):
                        # No cycle ran between the lock and the slot (the scheduler was
                        # down): write the row now, or the clip would be in no book at all.
                        self._append_upload_log(record, now, publish_status=status)
                else:
                    self.logger.error(
                        "Schedule %s: slot %s ended as %s — %s (retry it from the Tebar dashboard)",
                        self.schedule.name, key, status, _describe_targets(record["targets"]),
                    )
        if changed:
            self.state.save()

    def _close_canceled_slot(self, key: str, record: Dict[str, Any], now: datetime) -> None:
        clip_key = record.get("clip")
        record["post_id"] = None
        if record.get("attempt"):
            record["attempt"]["state"] = "dead"
        record["final"] = "canceled"
        if clip_key and clip_key not in self.rejected:
            self.rejected.append(clip_key)
        self.logger.warning(
            "Schedule %s: post for slot %s was canceled in Tebar — slot skipped, clip %s excluded from planning",
            self.schedule.name, key, clip_key,
        )

    def settle(self, now: datetime) -> None:
        """Resolve what a crashed or timed-out cycle left open in any slot:
        a create with unknown outcome (replay the stored key + body) and a
        cancel that never got confirmed."""
        for key, record in sorted(self.slots.items()):
            try:
                attempt_state = self._attempt_state(record)
                if attempt_state == "canceling" and record.get("post_id"):
                    self._cancel_slot_post(key, record)
                elif attempt_state == "unknown":
                    slot_at = parse_iso(record.get("slot_at"))
                    if slot_at is not None and now >= slot_at:
                        # Too late to find out safely: the replay could still create
                        # the post, and Tebar may send it at once. A missed slot is the
                        # failure mode — never one that goes out late. lock_due_slots()
                        # reports it; the record keeps its clip out of the pool.
                        self.logger.error(
                            "Schedule %s: slot %s passed with an unconfirmed create — check the Tebar dashboard",
                            self.schedule.name, key,
                        )
                        continue
                    attempt = record["attempt"]
                    self._create_post(key, record, attempt["idempotency_key"], attempt["body"], now)
            except TebarError as exc:
                if exc.fatal:
                    raise
                self.logger.error("Schedule %s: slot %s is still unsettled: %s", self.schedule.name, key, exc)

    def lock_due_slots(self, now: datetime, *, dry_run: bool, summary: ScheduleRunSummary) -> None:
        """Freeze every slot that entered its lead window: no more swaps."""
        lead = timedelta(minutes=self.schedule.min_lead_minutes)
        for key, record in sorted(self.slots.items()):
            if record.get("locked") or record.get("final"):
                continue
            slot_at = parse_iso(record.get("slot_at"))
            if slot_at is None or now < slot_at - lead:
                continue
            if dry_run:
                self.logger.info("DRY RUN schedule %s: slot %s would lock now", self.schedule.name, key)
                continue

            record["locked"] = True
            summary.locked += 1
            attempt_state = self._attempt_state(record)
            if record.get("post_id") and attempt_state == "alive":
                if not record.get("logged"):
                    self._append_upload_log(record, now)
            elif attempt_state in ("unknown", "canceling"):
                # A live post may exist (or be on its way out) without a
                # confirmed outcome: never call this missed — settle() keeps
                # replaying / re-canceling for it.
                self.logger.error(
                    "Schedule %s: slot %s locked with an unconfirmed %s — check the Tebar dashboard",
                    self.schedule.name, key, "create" if attempt_state == "unknown" else "cancel",
                )
            else:
                record["final"] = "missed"
                summary.missed += 1
                self.logger.warning("Schedule %s: slot %s has no post — missed", self.schedule.name, key)
            record["updated_at"] = utc_iso(now)
            self.state.save()

    def lock_planned_slots(self, now: datetime, *, dry_run: bool, summary: ScheduleRunSummary) -> None:
        """lock_on_plan: freeze every slot that already holds its post.

        The freeze lock_due_slots() applies inside the lead window — the post
        stays, its clip leaves the pool, the upload row is written — moved to
        the moment the slot was filled, so no later cycle that day re-plans
        it. A slot without a confirmed post stays open: the next run retries it."""
        changed = False
        for key, record in sorted(self.slots.items()):
            if record.get("locked") or record.get("final"):
                continue
            if not record.get("post_id") or self._attempt_state(record) != "alive":
                continue
            if dry_run:
                self.logger.info("DRY RUN schedule %s: slot %s would lock now", self.schedule.name, key)
                continue
            record["locked"] = True
            record["updated_at"] = utc_iso(now)
            summary.locked += 1
            changed = True
            if not record.get("logged"):
                self._append_upload_log(record, now)  # the row first, then the record with it
        if changed:
            self.state.save()

    def _append_upload_log(self, record: Dict[str, Any], now: datetime, *, publish_status: str = "scheduled") -> None:
        """One row per locked slot in upload_log.json — same fields as the QC
        uploader's rows (the dashboard renders them with its Tebar chip), so
        the upload-only loop never re-uploads a clip this scheduler sent."""
        meta = record.get("clip_meta") or {}
        self.state_store.append_upload_log(
            {
                "dedupe_key": record.get("clip"),
                "source_video_id": meta.get("source_video_id"),
                "source_channel_label": meta.get("source_channel_label"),
                "job_id": meta.get("job_id"),
                "final_clip_id": meta.get("final_clip_id"),
                "quality_score": meta.get("score"),
                "uploaded_youtube_video_id": "",
                "backend": "tebar",
                "tebar_post_id": record.get("post_id"),
                "tebar_media_id": record.get("media_id"),
                "publish_status": publish_status,
                "targets": [
                    {"platform": target.platform, "account_id": target.account_id, "status": publish_status}
                    for target in self.schedule.resolved_targets
                ],
                "upload_profile_id": self.schedule.upload_profile_id,
                "privacy_status": self.schedule.youtube_privacy,
                "uploaded_at": utc_iso(now),
                "scheduled_at": record.get("slot_at"),
                "clip_path": meta.get("clip_path"),
                "archived_clip_path": None,
                "title": meta.get("title"),
                "source": "tebar_scheduler",
            }
        )
        # Same day counter the dashboard and the upload-only loop read.
        today_key = f"{self.schedule.upload_profile_id}:{now.astimezone(self.tz).date().isoformat()}"
        self.state_store.increment_daily_uploaded_count(today_key, 1)
        # Row first, flag second: a crash in between duplicates a log row,
        # the other order could lose the dedupe.
        record["logged"] = True
        self.state.save()

    # ------------------------------------------------------------ media

    def _media_usable(self, media_id: str) -> bool:
        """A cached upload is reused unless Tebar says it is gone. Processing
        is Tebar's job: the QC uploader creates its post right after the
        upload too, and a scheduled post publishes hours later."""
        try:
            media = self.client.get_media(media_id)
        except TebarError as exc:
            if exc.fatal:
                raise
            return False  # gone (404) or unreadable: upload again
        if media.get("missing") or media.get("expired"):
            return False
        return str(media.get("status") or "ready") not in ("failed", "expired")

    def _ensure_media(self, clip: OutputClipCandidate, now: datetime) -> str:
        cached = self.media.get(clip.dedupe_key) or {}
        media_id = cached.get("media_id")
        if media_id and self._media_usable(media_id):
            return media_id
        media_id = self.client.upload_media(clip.clip_path)
        if not media_id:
            raise TebarError("media upload returned no media id", ambiguous=True)
        self.media[clip.dedupe_key] = {"media_id": media_id, "uploaded_at": utc_iso(now)}
        self.state.save()
        return media_id

    # ------------------------------------------------------------ posts

    def _create_post(self, key: str, record: Dict[str, Any], idempotency_key: str, body: Dict[str, Any], now: datetime) -> str:
        """Send (or replay) the create recorded as attempt state "unknown" and
        book the outcome. Returns the post status; raises on failure."""
        attempt = record["attempt"]
        try:
            post = self.client.create_scheduled_post(body, idempotency_key)
        except TebarError as exc:
            if exc.ambiguous:
                # Stays "unknown": the next cycle replays this exact key + body.
                self.logger.warning(
                    "Schedule %s: slot %s create outcome unknown (will replay): %s", self.schedule.name, key, exc
                )
                raise
            if exc.code == "idempotency_conflict":
                # A post with this key exists but differs from the stored body:
                # we cannot learn its id, so stop touching the slot rather
                # than risk a second live post.
                record["final"] = "conflict"
                self.logger.error(
                    "Schedule %s: slot %s has a Tebar post this scheduler cannot identify (idempotency_conflict) — "
                    "check the Tebar dashboard, then remove the slot's `final` in tebar_state.json to plan it again",
                    self.schedule.name, key,
                )
                self.state.save()
                raise
            attempt["state"] = "dead"
            record["definitive_failures"] = int(record.get("definitive_failures", 0)) + 1
            if record["definitive_failures"] >= MAX_DEFINITIVE_FAILURES:
                record["final"] = "failed"
                self.logger.error(
                    "Schedule %s: slot %s given up after %d rejected attempts", self.schedule.name, key,
                    record["definitive_failures"],
                )
            record["updated_at"] = utc_iso(now)
            self.state.save()
            raise

        status = post.get("status")
        if status in ("canceled", "failed"):
            # The replayed key belongs to a post that died earlier: nothing is live.
            attempt["state"] = "dead"
            record["post_id"] = None
            record["post_status"] = status
            self.state.save()
            return status

        attempt["state"] = "alive"
        record["post_id"] = post.get("id")
        record["post_status"] = status
        record["targets"] = _target_statuses(post)
        record["definitive_failures"] = 0
        record["updated_at"] = utc_iso(now)
        self.state.save()
        if status in TERMINAL_POST_STATUSES or status == "publishing":
            # Only possible when Tebar already sent the post: adopt it, never create next to it.
            record["final"] = status if status in TERMINAL_POST_STATUSES else None
            if record["final"]:
                self.state.save()
            self.logger.warning(
                "Schedule %s: slot %s post %s is already %s", self.schedule.name, key, record["post_id"], status
            )
        return status

    def _cancel_slot_post(self, key: str, record: Dict[str, Any]) -> None:
        """Cancel the slot's live post. On an ambiguous failure the record
        stays "canceling" and settle() re-sends the DELETE next cycle."""
        post_id = record["post_id"]
        record["attempt"]["state"] = "canceling"
        # BEFORE the DELETE: reconcile() tells our cancel from a human's by this flag.
        self.state.save()
        try:
            self.client.cancel_post(post_id)
        except TebarError as exc:
            if exc.status_code != 404:
                if exc.definitive:
                    record["attempt"]["state"] = "alive"  # still there, keep tracking it
                    self.state.save()
                raise
        record["post_id"] = None
        record["post_status"] = "canceled"
        record["attempt"]["state"] = "dead"
        self.state.save()

    def _ensure_post(self, slot: Slot, desired: RankedClip, now: datetime) -> str:
        """Make `slot` hold exactly one live Tebar post: the one for `desired`.
        Returns created | replaced | kept."""
        key = slot.key
        replaced = False

        for _ in range(4):
            record = self.slots.get(key)
            if record is None:
                break
            attempt = record.get("attempt") or {}
            if attempt.get("state") == "unknown":
                # A half-finished create may be live in this slot (crash, timeout):
                # replay the stored key + body to find out before anything else.
                status = self._create_post(key, record, attempt["idempotency_key"], attempt["body"], now)
                if status in ("canceled", "failed"):
                    continue  # nothing was live
                if record.get("clip") == desired.key:
                    return "kept"  # the replay confirmed it: already in place
            if record.get("post_id"):
                # Empty the slot first: a failure after this costs the slot, never a double post.
                self._cancel_slot_post(key, record)
                replaced = True
                continue
            break

        record = self.slots.setdefault(key, _new_slot_record(slot, now))
        media_id = self._ensure_media(desired.clip, now)
        body = build_post_body(self.schedule, desired.clip, media_id, slot)
        attempt_number = int(((record.get("attempt") or {}).get("n")) or 0) + 1
        idem = idempotency_key(self.schedule.name, key, desired.key, attempt_number)
        record["clip"] = desired.key
        record["clip_meta"] = _clip_meta(desired.clip)
        record["media_id"] = media_id
        record["post_id"] = None
        record["post_status"] = None
        record["attempt"] = {
            "clip": desired.key,
            "n": attempt_number,
            "state": "unknown",
            "idempotency_key": idem,
            "body": body,
        }
        record["updated_at"] = utc_iso(now)
        # BEFORE the call: a crash right after it replays this exact key + body next cycle.
        self.state.save()

        for _ in range(2):
            status = self._create_post(key, record, idem, body, now)
            if status not in ("canceled", "failed"):
                return "replaced" if replaced else "created"
            # The key replayed a post that died earlier (canceled here before):
            # this attempt is known dead, so the next key is safe to use.
            attempt_number += 1
            idem = idempotency_key(self.schedule.name, key, desired.key, attempt_number)
            record["attempt"] = {"clip": desired.key, "n": attempt_number, "state": "unknown", "idempotency_key": idem, "body": body}
            self.state.save()
        raise RuntimeError("Tebar kept answering a fresh Idempotency-Key with a dead post")

    def plan_view(self, open_slots: List[Slot], plan: Dict[str, RankedClip]) -> List[PlannedSlot]:
        view: List[PlannedSlot] = []
        for slot in open_slots:
            desired = plan.get(slot.key)
            record = self.slots.get(slot.key) or {}
            current = record.get("clip") if record.get("post_id") else None
            if desired is None:
                action = "keep" if current else "empty"
            elif current == desired.key:
                action = "keep"
            else:
                action = "replace" if current else "create"
            view.append(PlannedSlot(slot=slot, clip=desired, current=current, action=action))
        return view

    def apply_plan(self, view: List[PlannedSlot], now: datetime, summary: ScheduleRunSummary) -> None:
        for item in view:
            if item.action == "keep":
                summary.kept += 1
                continue
            if item.clip is None or item.action not in ("create", "replace"):
                continue
            try:
                result = self._ensure_post(item.slot, item.clip, now)
            except (TebarError, RuntimeError) as exc:
                if isinstance(exc, TebarError) and exc.fatal:
                    raise  # auth / plan / account: the other slots cannot succeed either
                summary.failed += 1
                self.logger.error(
                    "Schedule %s: slot %s not planned for %r: %s",
                    self.schedule.name, item.slot.key, item.clip.clip.title, exc,
                )
                continue
            if result == "replaced":
                summary.replaced += 1
                self.logger.info(
                    "Schedule %s: slot %s taken over by %r (score %d, priority %.1f)",
                    self.schedule.name, item.slot.key, item.clip.clip.title, item.clip.clip.score, item.clip.priority,
                )
            elif result == "kept":
                summary.kept += 1
            else:
                summary.created += 1
                self.logger.info(
                    "Schedule %s: slot %s -> %r (score %d, priority %.1f)",
                    self.schedule.name, item.slot.key, item.clip.clip.title, item.clip.clip.score, item.clip.priority,
                )


def _describe_targets(targets: Dict[str, Dict[str, Any]]) -> str:
    if not targets:
        return "no target details"
    parts = []
    for target in targets.values():
        label = target.get("platform") or "?"
        if target.get("error_code"):
            label = f"{label}: {target.get('error_code')} {target.get('error_message') or ''}".strip()
        else:
            label = f"{label}: {target.get('status')}"
        parts.append(label)
    return "; ".join(parts)


# ============================================================
# entry points (used by run_tebar_schedule.py)
# ============================================================

def _published_at_by_source(state_store: StateStore) -> Dict[str, datetime]:
    """Episode publish dates the download loop recorded from the channel feed."""
    out: Dict[str, datetime] = {}
    for video_id, row in state_store.get_processed_source_videos().items():
        published_at = parse_iso((row or {}).get("published_at"))
        if published_at is not None:
            out[video_id] = published_at
    return out


def build_client(api_key: Optional[str] = None) -> Optional[TebarSchedulerClient]:
    """None when TEBAR_API_KEY is empty: the scheduler then only runs with --dry-run."""
    api_key = (api_key or get_tebar_api_key()).strip()
    return TebarSchedulerClient(api_key=api_key) if api_key else None


def _log_youtube_quota(client: TebarSchedulerClient, logger: logging.Logger) -> None:
    """Tebar's YouTube upload quota is shared by every Tebar user. A post
    created now is published hours later, so this never blocks — it only
    says how the quota looks, and warns when a slot may come out late."""
    try:
        quota = client.youtube_upload_quota()
    except TebarError as exc:
        if exc.fatal:
            raise
        logger.warning("Tebar: could not read the YouTube upload quota: %s", exc)
        return
    logger.info(
        "Tebar YouTube quota: shared %s/%s, this account %s/%s, paused=%s, resets %s",
        quota.get("used"), quota.get("limit"), quota.get("user_used"), quota.get("user_limit"),
        quota.get("paused"), quota.get("resets_at"),
    )
    if str(quota.get("paused")).strip().lower() in ("true", "1"):
        logger.warning("Tebar's shared YouTube upload quota is paused: posts wait for the reset and may come out late")
    try:
        if int(quota["user_limit"]) > 0 and int(quota["user_used"]) >= int(quota["user_limit"]):
            logger.warning("This Tebar account's own YouTube quota is used up for today: posts wait for the reset")
    except (KeyError, TypeError, ValueError):
        pass


def run_scheduler(
    *,
    dry_run: bool = False,
    only_schedule: Optional[str] = None,
    now: Optional[datetime] = None,
    client: Optional[TebarSchedulerClient] = None,
    paths: Optional[AppPaths] = None,
) -> List[RunResult]:
    """One cycle over every configured schedule. Raises ValueError on a
    config problem; a failing schedule is reported in its summary so the
    others still run."""
    if paths is None:
        paths = build_paths()
        load_env(paths.root)
    logger = setup_logger(paths.logs_dir)
    channels_config = load_channels_config(paths.config_dir)
    schedules = load_schedules(channels_config)
    if only_schedule:
        schedules = [schedule for schedule in schedules if schedule.name == only_schedule]
        if not schedules:
            raise ValueError(f"no tebar schedule named {only_schedule!r}")

    if client is None:
        client = build_client()
    if client is None and not dry_run:
        raise ValueError("TEBAR_API_KEY is not set — add it to .env (or pass --dry-run)")

    tz_name = get_timezone_name(channels_config.get("policy", {}).get("timezone"))
    tz = ZoneInfo(tz_name)
    now = now or datetime.now(tz)
    state_store = StateStore(
        state_file=paths.state_file,
        upload_state_file=paths.upload_state_file,
        upload_log_file=paths.upload_log_file,
        daily_uploads_file=paths.daily_uploads_file,
        lock_file=paths.data_dir / "tebar.lock",
        timezone_name=tz_name,
    )
    state = TebarState(paths.data_dir / "tebar_state.json")
    published_at_by_source = _published_at_by_source(state_store)

    results: List[RunResult] = []
    with state_store.acquire_run_lock():
        if client is not None:
            _log_youtube_quota(client, logger)
        state.prune(now)
        for schedule in schedules:
            runner = ScheduleRunner(
                schedule,
                tz,
                state=state,
                state_store=state_store,
                output_root=paths.root.parents[1] / "output",
                client=client,
                logger=logger,
                published_at_by_source=published_at_by_source,
            )
            try:
                summary, view = runner.run(now, dry_run=dry_run)
            except Exception as exc:  # one broken schedule must not stop the others
                logger.exception("Schedule %s failed: %s", schedule.name, exc)
                summary, view = ScheduleRunSummary(schedule=schedule.name, dry_run=dry_run, error=str(exc)), []
            results.append(
                RunResult(schedule=schedule, now=now, summary=summary, view=view, runner=runner)
            )
    return results


def verify_setup(*, client: Optional[TebarSchedulerClient] = None, paths: Optional[AppPaths] = None, out=print) -> bool:
    """Check key, configured accounts and Tebar's YouTube quota. Creates
    nothing. Returns False when something needs fixing first."""
    if paths is None:
        paths = build_paths()
        load_env(paths.root)
    schedules = load_schedules(load_channels_config(paths.config_dir))

    if client is None:
        client = build_client()
    if client is None:
        out("TEBAR_API_KEY is not set — create a key in the Tebar dashboard (read+write) and add it to .env")
        return False

    ok = True
    try:
        accounts = client.list_accounts()
    except TebarError as exc:
        out(f"Tebar API: FAILED ({exc})")
        if exc.status_code == 403 and exc.code == "plan_required":
            out("  The Free plan has no API access: Starter or higher is required.")
        return False
    out(f"Tebar API: OK ({len(accounts)} connected account(s))")
    for account in accounts:
        out(
            f"  - {account.get('platform')}: {account.get('display_name') or account.get('username') or '?'} "
            f"@{account.get('username') or '?'} status={account.get('status')} id={account.get('id')}"
        )
    by_id = {str(account.get("id")): account for account in accounts}

    # The scheduler asks this before every create (which slots Tebar already
    # holds): if it does not work, nothing is ever created.
    try:
        listed = client.list_posts(max_pages=1)
    except TebarError as exc:
        out(f"Posts list: FAILED ({exc}) — the scheduler creates nothing until this works")
        ok = False
    else:
        scheduled = sum(1 for post in listed if post.get("status") == "scheduled")
        out(f"Posts list: OK ({len(listed)} listed, {scheduled} scheduled)")

    for schedule in schedules:
        times = ", ".join(moment.strftime("%H:%M") for moment in schedule.times)
        out(
            f"Schedule {schedule.name!r}: {times} (local tz), days_ahead={schedule.days_ahead}, "
            f"min_lead={schedule.min_lead_minutes}m, max {schedule.max_per_episode_per_day}/episode/day"
        )
        for target in schedule.targets:
            if not target.account_id:
                out(f"  [MISSING] {target.label} ({target.platform}): set {target.account_source} — target skipped until then")
                ok = False
                continue
            account = by_id.get(target.account_id)
            if account is None:
                out(f"  [NOT FOUND] {target.label} ({target.platform}): account id {target.account_id} is not connected to Tebar")
                ok = False
                continue
            platform = str(account.get("platform") or "")
            note = ""
            if platform and platform != target.platform:
                note = f" — WARNING: Tebar says this account is {platform}"
                ok = False
            elif account.get("status") != "active":
                note = f" — WARNING: status is {account.get('status')}"
            name = account.get("display_name") or account.get("username") or "?"
            out(f"  [OK] {target.label} -> {platform} {name} @{account.get('username')}{note}")

    if any(target.platform == "youtube" for schedule in schedules for target in schedule.resolved_targets):
        try:
            quota = client.youtube_upload_quota()
        except TebarError as exc:
            out(f"YouTube upload quota: not readable ({exc}) — non-fatal, continuing")
        else:
            out(f"YouTube upload quota: {quota}")
            if quota.get("paused"):
                out("  WARNING: Tebar's shared YouTube upload quota is paused — posts wait for the reset (~14.00-15.00 WIB)")
    return ok
