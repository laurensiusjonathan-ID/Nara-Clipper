"""Shared uploader contract + backend factory for the VPS upload paths.

`build_uploader(paths, channels_config)` is the single decision point for the
upload backend (see settings.resolve_upload_backend):

- TEBAR_API_KEY set (or UPLOAD_BACKEND=tebar) -> TebarBackend, a thin wrapper
  around tebar_uploader.TebarUploader (REST api.tebar.app/v1).
- otherwise -> YouTubeBackend, a thin adapter around the existing
  YouTubeUploader OAuth class (unchanged behavior, kept as fallback).

Error contract (binding for BOTH runners, run_once and run_upload_only):
- UploaderError   -> run-level fatal (auth/plan/binding/quota pause); the run
  stops before touching any further media.
- ClipUploadError -> per-clip failure; the batch continues with the next clip
  and the failure is accumulated in the run summary (failed_clips).

Both backends expose a ``backend`` attribute ("youtube" | "tebar") and return
models.UploadOutcome from upload_video so call sites can log backend-specific
fields (video_id / post_id / media_id / targets) without knowing which backend
ran.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Union

from .models import UploadOutcome
from .settings import resolve_upload_backend
from .youtube_uploader import YouTubeUploader


class UploaderError(RuntimeError):
    """Run-level fatal uploader failure — aborts the whole run."""


class ClipUploadError(RuntimeError):
    """Per-clip upload failure — the batch continues with the next clip."""

    def __init__(self, message: str, *, status: int | None = None, code: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


class YouTubeBackend:
    """Adapter wrapping the existing OAuth YouTubeUploader as-is."""

    backend = "youtube"

    def __init__(self, uploader: YouTubeUploader) -> None:
        self._uploader = uploader

    def check_ready(self) -> Dict[str, Any]:
        # No remote pre-check on the OAuth path (behavior preserved verbatim).
        return {"backend": self.backend, "ok": True}

    def upload_video(
        self,
        upload_profile: Dict,
        file_path: Path,
        title: str,
        description: str,
        privacy_status: str = "private",
        publish_at: str | None = None,
        idempotency_seed: str | None = None,
    ) -> UploadOutcome:
        video_id = self._uploader.upload_video(
            upload_profile=upload_profile,
            file_path=file_path,
            title=title,
            description=description,
            privacy_status=privacy_status,
            publish_at=publish_at,
        )
        return UploadOutcome(
            backend=self.backend,
            video_id=str(video_id or ""),
            publish_status="published",
            targets=[{"platform": "youtube", "account_id": "", "status": "published"}],
        )

    def get_authenticated_channel_info(self, upload_profile: Dict) -> Dict[str, Any]:
        return self._uploader.get_authenticated_channel_info(upload_profile)


class TebarBackend:
    """Adapter delegating to tebar_uploader.TebarUploader."""

    backend = "tebar"

    def __init__(self, uploader) -> None:
        self._uploader = uploader

    def check_ready(self) -> Dict[str, Any]:
        return self._uploader.check_ready()

    def upload_video(
        self,
        upload_profile: Dict,
        file_path: Path,
        title: str,
        description: str,
        privacy_status: str = "private",
        publish_at: str | None = None,
        idempotency_seed: str | None = None,
    ) -> UploadOutcome:
        return self._uploader.upload_video(
            upload_profile=upload_profile,
            file_path=file_path,
            title=title,
            description=description,
            privacy_status=privacy_status,
            publish_at=publish_at,
            idempotency_seed=idempotency_seed,
        )

    def resolve_account(self, upload_profile: Dict) -> Dict[str, Any]:
        return self._uploader.resolve_account(upload_profile)

    def youtube_upload_quota(self) -> Dict[str, Any]:
        return self._uploader.youtube_upload_quota()

    def list_accounts(self):
        return self._uploader.list_accounts()


def build_uploader(paths, channels_config: Dict[str, Any] | None = None) -> Union[TebarBackend, YouTubeBackend]:
    """Build the upload backend selected by env (auto-detect or override)."""
    backend_name = resolve_upload_backend(channels_config)
    if backend_name == "tebar":
        # Local import: tebar_uploader imports the shared error classes from
        # this module, so the dependency must stay one-directional at import
        # time to avoid a circular import.
        from .tebar_uploader import TebarUploader

        return TebarBackend(TebarUploader())
    return YouTubeBackend(YouTubeUploader(tokens_dir=paths.tokens_dir, root_dir=paths.root))
