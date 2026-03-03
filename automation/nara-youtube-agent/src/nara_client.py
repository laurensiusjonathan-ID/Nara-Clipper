from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import requests


class NaraClient:
    def __init__(self, base_url: str, repo_root: Path):
        self.base_url = base_url.rstrip("/")
        self.repo_root = repo_root
        self.session = requests.Session()

    def start_download_job(self, url: str, language: str | None = None) -> str:
        payload: Dict[str, Any] = {"url": url}
        if language:
            payload["language"] = language

        resp = self.session.post(f"{self.base_url}/api/download-video", json=payload, timeout=60)
        resp.raise_for_status()
        data = resp.json()
        job_id = data.get("job_id")
        if not job_id:
            raise RuntimeError(f"Nara API did not return job_id: {data}")
        return job_id

    def get_job_status(self, job_id: str) -> Dict[str, Any]:
        resp = self.session.get(f"{self.base_url}/api/status/{job_id}", timeout=30)
        resp.raise_for_status()
        return resp.json()

    def wait_until_done(self, job_id: str, poll_seconds: int = 10, timeout_seconds: int = 8 * 3600) -> Dict[str, Any]:
        start = time.time()
        last_status: Dict[str, Any] | None = None

        while True:
            last_status = self.get_job_status(job_id)
            state = (last_status.get("state") or "").upper()
            if state == "COMPLETED":
                return last_status
            if state == "FAILED":
                raise RuntimeError(f"Nara job failed: {last_status.get('error') or last_status}")

            if (time.time() - start) > timeout_seconds:
                raise TimeoutError(f"Timeout waiting for Nara job {job_id}; last status={last_status}")

            time.sleep(poll_seconds)

    def locate_job_outputs(self, job_id: str) -> Tuple[Path, Path, Optional[Path]]:
        temp_job_dir = self.repo_root / "temp" / job_id
        output_root = self.repo_root / "output"

        if not temp_job_dir.exists():
            raise FileNotFoundError(f"Job temp dir not found: {temp_job_dir}")

        final_json = temp_job_dir / "final_clips.json"
        if not final_json.exists():
            raise FileNotFoundError(f"final_clips.json not found: {final_json}")

        captions_md: Optional[Path] = None
        if output_root.exists():
            matches = sorted(output_root.glob(f"**/{job_id}/captions.md"), key=lambda p: p.stat().st_mtime, reverse=True)
            if matches:
                captions_md = matches[0]

        return temp_job_dir, final_json, captions_md
