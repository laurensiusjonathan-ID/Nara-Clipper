from __future__ import annotations

import json
import os
import ctypes
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterator, List

from zoneinfo import ZoneInfo


def _ensure_json(path: Path, default_data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with path.open("w", encoding="utf-8") as f:
            json.dump(default_data, f, indent=2, ensure_ascii=False)


def _pid_exists(pid: int) -> bool:
    if pid <= 0:
        return False

    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if handle == 0:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True

    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


class StateStore:
    def __init__(
        self,
        state_file: Path,
        upload_state_file: Path,
        upload_log_file: Path,
        daily_uploads_file: Path,
        lock_file: Path,
        timezone_name: str,
    ) -> None:
        self.state_file = state_file
        self.upload_state_file = upload_state_file
        self.upload_log_file = upload_log_file
        self.daily_uploads_file = daily_uploads_file
        self.lock_file = lock_file
        self.tz = ZoneInfo(timezone_name)

        _ensure_json(
            self.state_file,
            {
                "last_scan_completed_at": None,
                "processed_source_videos": {},
                "pipeline_jobs": {},
            },
        )
        _ensure_json(self.upload_state_file, {"last_upload_scan_completed_at": None})
        _ensure_json(self.upload_log_file, {"uploads": []})
        _ensure_json(self.daily_uploads_file, {"counts": {}})

    @contextmanager
    def acquire_run_lock(self) -> Iterator[None]:
        self.lock_file.parent.mkdir(parents=True, exist_ok=True)
        fd = None
        for _ in range(2):
            try:
                fd = os.open(str(self.lock_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except FileExistsError:
                stale = True
                try:
                    raw = self.lock_file.read_text(encoding="utf-8").strip()
                    lock_pid = int(raw)
                    stale = not _pid_exists(lock_pid)
                except Exception:
                    stale = False

                if stale:
                    self.lock_file.unlink(missing_ok=True)
                    continue

                raise RuntimeError("Agent already running (lock exists)")

        if fd is None:
            raise RuntimeError("Failed to acquire lock")

        try:
            os.write(fd, str(os.getpid()).encode("utf-8"))
            os.close(fd)
            yield
        finally:
            if self.lock_file.exists():
                self.lock_file.unlink(missing_ok=True)

    def _read_json(self, path: Path) -> Dict[str, Any]:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)

    def _write_json(self, path: Path, data: Dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    def get_last_scan_completed_at(self) -> datetime | None:
        data = self._read_json(self.state_file)
        value = data.get("last_scan_completed_at")
        if not value:
            return None
        return datetime.fromisoformat(value)

    def set_last_scan_completed_at(self, dt: datetime) -> None:
        data = self._read_json(self.state_file)
        data["last_scan_completed_at"] = dt.isoformat()
        self._write_json(self.state_file, data)

    def get_last_upload_scan_completed_at(self) -> datetime | None:
        data = self._read_json(self.upload_state_file)
        value = data.get("last_upload_scan_completed_at")
        if not value:
            return None
        return datetime.fromisoformat(value)

    def set_last_upload_scan_completed_at(self, dt: datetime) -> None:
        data = self._read_json(self.upload_state_file)
        data["last_upload_scan_completed_at"] = dt.isoformat()
        self._write_json(self.upload_state_file, data)

    def is_source_video_processed(self, video_id: str) -> bool:
        data = self._read_json(self.state_file)
        return video_id in data.get("processed_source_videos", {})

    def get_processed_source_videos(self) -> Dict[str, Any]:
        """source video id -> {source_channel_id, job_id, published_at, processed_at}."""
        return self._read_json(self.state_file).get("processed_source_videos", {})

    def mark_source_video_processed(
        self,
        video_id: str,
        source_channel_id: str,
        job_id: str,
        published_at_iso: str,
    ) -> None:
        data = self._read_json(self.state_file)
        processed = data.setdefault("processed_source_videos", {})
        processed[video_id] = {
            "source_channel_id": source_channel_id,
            "job_id": job_id,
            "published_at": published_at_iso,
            "processed_at": datetime.now(tz=self.tz).isoformat(),
        }
        self._write_json(self.state_file, data)

    def mark_pipeline_job(self, source_video_id: str, job_id: str, state: str) -> None:
        data = self._read_json(self.state_file)
        jobs = data.setdefault("pipeline_jobs", {})
        jobs[source_video_id] = {
            "job_id": job_id,
            "state": state,
            "updated_at": datetime.now(tz=self.tz).isoformat(),
        }
        self._write_json(self.state_file, data)

    def get_pipeline_job(self, source_video_id: str) -> Dict[str, Any] | None:
        data = self._read_json(self.state_file)
        jobs = data.get("pipeline_jobs", {})
        job = jobs.get(source_video_id)
        if not isinstance(job, dict):
            return None
        return job

    def get_daily_uploaded_count(self, date_key: str) -> int:
        data = self._read_json(self.daily_uploads_file)
        return int(data.get("counts", {}).get(date_key, 0))

    def increment_daily_uploaded_count(self, date_key: str, increment: int = 1) -> int:
        data = self._read_json(self.daily_uploads_file)
        counts = data.setdefault("counts", {})
        counts[date_key] = int(counts.get(date_key, 0)) + increment
        self._write_json(self.daily_uploads_file, data)
        return int(counts[date_key])

    def get_today_key(self) -> str:
        return datetime.now(tz=self.tz).date().isoformat()

    def was_clip_uploaded(
        self,
        source_video_id: str,
        job_id: str,
        final_clip_id: int,
        upload_profile_id: str | None = None,
    ) -> bool:
        data = self._read_json(self.upload_log_file)
        key = f"{source_video_id}:{job_id}:{final_clip_id}"
        for row in data.get("uploads", []):
            if row.get("dedupe_key") != key:
                continue
            if upload_profile_id and row.get("upload_profile_id") != upload_profile_id:
                continue
            return True
        return False

    def append_upload_log(self, payload: Dict[str, Any]) -> None:
        data = self._read_json(self.upload_log_file)
        uploads: List[Dict[str, Any]] = data.setdefault("uploads", [])
        uploads.append(payload)
        self._write_json(self.upload_log_file, data)

    def has_upload_dedupe_key(self, dedupe_key: str, upload_profile_id: str | None = None) -> bool:
        data = self._read_json(self.upload_log_file)
        for row in data.get("uploads", []):
            if row.get("dedupe_key") != dedupe_key:
                continue
            if upload_profile_id and row.get("upload_profile_id") != upload_profile_id:
                continue
            return True
        return False

    def get_upload_rows(self, dedupe_key: str) -> List[Dict[str, Any]]:
        """Every upload-log row for one clip, across upload profiles and backends."""
        data = self._read_json(self.upload_log_file)
        return [row for row in data.get("uploads", []) if row.get("dedupe_key") == dedupe_key]

    def update_upload_log_entry(
        self,
        dedupe_key: str,
        upload_profile_id: str | None,
        patch: Dict[str, Any],
    ) -> bool:
        """Patch the FIRST log entry matching (dedupe_key, upload_profile_id)
        — same matching rules as has_upload_dedupe_key — with the given keys.

        Used to back-fill fields that are only known after the log row was
        written (e.g. archived_clip_path once the spool archive succeeded).
        Returns True when a row was found and updated.
        """
        data = self._read_json(self.upload_log_file)
        for row in data.get("uploads", []):
            if row.get("dedupe_key") != dedupe_key:
                continue
            if upload_profile_id and row.get("upload_profile_id") != upload_profile_id:
                continue
            row.update(patch)
            self._write_json(self.upload_log_file, data)
            return True
        return False
