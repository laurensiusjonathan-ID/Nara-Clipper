from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

STATE_VERSION = 1
KEEP_DAYS = 30


def utc_iso(dt: datetime) -> str:
    """ISO-8601 in UTC ending in Z — the shape of the upload rows the
    dashboard already parses."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(tzinfo=None).isoformat() + "Z"


def parse_iso(value: Any) -> Optional[datetime]:
    """Aware datetime from an ISO string; a naive one is taken as UTC."""
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed


class TebarState:
    """The scheduler's own state file (data/tebar_state.json).

    Per schedule:
      slots     slot key ("2026-12-15T07:00") -> what is planned there and in
                which Tebar post (record shape: tebar_scheduler._new_slot_record)
      media     clip dedupe key -> the Tebar media id it was uploaded as, so a
                clip that moves to another slot is not uploaded again
      rejected  clips whose post a human canceled in the Tebar dashboard

    Accessors hand out the live dicts; mutate freely, then call save() — and
    ALWAYS save before the API call a change guards (see tebar_scheduler).
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.data = self._load()

    def _load(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {"version": STATE_VERSION, "schedules": {}}
        try:
            with self.path.open("r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as exc:
            # Fail closed: running with empty books would re-create posts for
            # slots whose posts are still alive in Tebar.
            raise RuntimeError(f"{self.path} exists but cannot be read ({exc}) — restore it or remove it on purpose")
        if not isinstance(data, dict) or not isinstance(data.get("schedules"), dict):
            raise RuntimeError(f"{self.path} is not a tebar state file — restore it or remove it on purpose")
        return data

    def save(self) -> None:
        """Atomic write: a crash mid-write must never lose the record of a live post."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)

    def schedules(self) -> Dict[str, Dict[str, Any]]:
        return self.data["schedules"]

    def schedule(self, name: str) -> Dict[str, Any]:
        return self.data["schedules"].setdefault(name, {"slots": {}, "media": {}, "rejected": []})

    def prune(self, now: datetime, keep_days: int = KEEP_DAYS) -> int:
        """Drop slots (and media cache entries) older than keep_days. Returns the number of slots removed."""
        cutoff = now - timedelta(days=keep_days)
        removed = 0
        for schedule in self.schedules().values():
            for key, record in list(schedule.get("slots", {}).items()):
                slot_at = parse_iso(record.get("slot_at"))
                if slot_at is not None and slot_at < cutoff:
                    del schedule["slots"][key]
                    removed += 1
            for clip_key, entry in list(schedule.get("media", {}).items()):
                uploaded_at = parse_iso(entry.get("uploaded_at"))
                if uploaded_at is not None and uploaded_at < cutoff:
                    del schedule["media"][clip_key]
        if removed:
            self.save()
        return removed
