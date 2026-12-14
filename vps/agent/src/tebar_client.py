"""Scheduler-facing client for tebar.app, built on the QC uploader's transport.

`TebarUploader` (tebar_uploader.py, verified live) already owns auth, the
429 retry, media upload and account binding for the immediate private posts
of the QC phase. The scheduler needs a little more: posts with a
`scheduled_at` and several targets, and reading / listing / cancelling them.
`TebarSchedulerClient` adds exactly that on top of the same `_request`, so
the agent keeps ONE HTTP path to Tebar and the uploader's error contract.

The uploader's two error classes surface here as one TebarError:
`fatal` (UploaderError: auth / plan / binding — every further call would fail
the same way) or `ambiguous` (no answer, 408, 5xx: the request may or may not
have been processed).
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .tebar_uploader import TebarUploader
from .uploader_base import ClipUploadError, UploaderError


class TebarError(Exception):
    """A failed Tebar call, normalized for the scheduler's state machine.

    ambiguous=True means the request may or may not have been processed
    (timeout, connection error, 5xx). Callers must not read it as "nothing
    happened": for POST /posts the scheduler replays the same Idempotency-Key
    and body instead of assuming the post was never created.
    fatal=True means auth / plan / account trouble: stop the whole cycle.
    """

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        code: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        ambiguous: bool = False,
        fatal: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.details = details
        self.ambiguous = ambiguous
        self.fatal = fatal

    @property
    def definitive(self) -> bool:
        """The request was rejected and never processed."""
        return self.status_code is not None and not self.ambiguous


# TebarUploader formats its fatal errors as "Tebar API error (HTTP 403, code=plan_required): ...".
_FATAL_STATUS_RE = re.compile(r"HTTP (\d+)")
_FATAL_CODE_RE = re.compile(r"code=(\S+?)\)")


def _as_tebar_error(exc: Exception) -> TebarError:
    if isinstance(exc, UploaderError):
        status = _FATAL_STATUS_RE.search(str(exc))
        code = _FATAL_CODE_RE.search(str(exc))
        return TebarError(
            str(exc),
            status_code=int(status.group(1)) if status else None,
            code=code.group(1) if code else None,
            fatal=True,
        )
    if isinstance(exc, ClipUploadError):
        # No status = the request never got an answer; 408/5xx may have been processed.
        status = exc.status
        ambiguous = status is None or status >= 500 or status == 408
        return TebarError(str(exc), status_code=status, code=exc.code, ambiguous=ambiguous)
    return TebarError(str(exc), ambiguous=True)


class TebarSchedulerClient(TebarUploader):
    def _call(self, method: str, path: str, *, params=None, json_body=None, headers=None) -> Any:
        """`TebarUploader._request` with its error classes mapped onto TebarError."""
        try:
            return self._request(method, path, params=params, json_body=json_body, headers=headers)
        except (UploaderError, ClipUploadError) as exc:
            raise _as_tebar_error(exc) from exc

    # ------------------------------------------------------------
    # the inherited calls the scheduler uses, with the same error mapping
    # ------------------------------------------------------------

    def list_accounts(self) -> List[Dict[str, Any]]:
        try:
            return super().list_accounts()
        except (UploaderError, ClipUploadError) as exc:
            raise _as_tebar_error(exc) from exc

    def youtube_upload_quota(self) -> Dict[str, Any]:
        try:
            return super().youtube_upload_quota()
        except (UploaderError, ClipUploadError) as exc:
            raise _as_tebar_error(exc) from exc

    def upload_media(self, path) -> str:
        """The QC uploader's upload (raw <= 95 MB, chunked above), media id back."""
        try:
            return super().upload_media(path)
        except (UploaderError, ClipUploadError) as exc:
            raise _as_tebar_error(exc) from exc

    # ------------------------------------------------------------
    # reading posts
    # ------------------------------------------------------------

    def get_post(self, post_id: str) -> Dict[str, Any]:
        payload = self._call("GET", f"/posts/{post_id}")
        if not isinstance(payload, dict) or not payload.get("id"):
            raise TebarError(f"GET /posts/{post_id}: response has no post id", ambiguous=True)
        return payload

    def list_posts(self, extra_params: Optional[Dict[str, Any]] = None, max_pages: int = 5) -> List[Dict[str, Any]]:
        """GET /posts page by page (`data` + `next_cursor`), newest first."""
        rows: List[Dict[str, Any]] = []
        cursor: Optional[str] = None
        for _ in range(max_pages):
            params = dict(extra_params or {})
            params["limit"] = 100
            if cursor:
                params["cursor"] = cursor
            payload = self._call("GET", "/posts", params=params)
            if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
                raise TebarError("GET /posts: unexpected response shape", ambiguous=True)
            rows.extend(row for row in payload["data"] if isinstance(row, dict))
            cursor = payload.get("next_cursor")
            if not cursor:
                break
        return rows

    def list_scheduled_posts(self, start: str, end: str, account_ids: List[str]) -> List[Dict[str, Any]]:
        """Posts Tebar holds for these accounts, scheduled in [start, end).

        Uses the status / account / time filters; if Tebar rejects one of them
        it falls back to the plain list and leaves the filtering to the caller.
        """
        posts: List[Dict[str, Any]] = []
        for account_id in account_ids:
            try:
                posts += self.list_posts({"status": "scheduled", "account_id": account_id, "from": start, "to": end})
            except TebarError as exc:
                if exc.fatal or exc.ambiguous or exc.status_code in (404, 429):
                    raise
                posts += self.list_posts()
        return posts

    def get_media(self, media_id: str) -> Dict[str, Any]:
        payload = self._call("GET", f"/media/{media_id}")
        return payload if isinstance(payload, dict) else {}

    # ------------------------------------------------------------
    # writing posts
    # ------------------------------------------------------------

    def create_scheduled_post(self, body: Dict[str, Any], idempotency_key: str) -> Dict[str, Any]:
        """Create one post for every target in `body` at `body["scheduled_at"]`.
        Same key + same body replays the existing post."""
        payload = self._call("POST", "/posts", json_body=body, headers={"Idempotency-Key": idempotency_key})
        if not isinstance(payload, dict) or not payload.get("id"):
            raise TebarError("POST /posts: response has no post id", ambiguous=True)
        return payload

    def cancel_post(self, post_id: str) -> Dict[str, Any]:
        """Cancel a scheduled post or draft (DELETE /v1/posts/{id})."""
        payload = self._call("DELETE", f"/posts/{post_id}")
        return payload if isinstance(payload, dict) else {}
