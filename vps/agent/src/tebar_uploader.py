"""Tebar REST API uploader (https://api.tebar.app/v1) for the VPS QC pipeline.

Implements the companion contract (tebar-api-contract.md, verified live
2026-12-03) on top of `requests` — no MCP/LLM in the batch path:

- Auth: `Authorization: Bearer <TEBAR_API_KEY>` header only (the key is never
  logged, never put in a query string).
- Pre-check: `GET /accounts/youtube/upload-quota` once per run; paused or
  exhausted quota — or an empty/incomplete quota payload (fail-closed) —
  pauses the whole run BEFORE any media upload; never a silent fallback to
  the OAuth backend.
- Binding: explicit YouTube account id per upload profile
  (channels.json upload_profiles[].tebar_account_id) with env fallback
  (TEBAR_YOUTUBE_ACCOUNT_ID); no auto-pick. Unresolvable/unknown binding is a
  run-level failure listing the active YouTube accounts (id + username).
  The account list is cached per instance (per run), so resolving the binding
  for N clips costs one GET /accounts.
- Media: raw binary upload <= 95 MB (POST /media/upload?name=<file>), chunked
  (initiate -> PUT parts with exact part_size -> complete) above it. The
  complete step retries briefly on `409 media_processing`, and the total
  sent byte count is verified against the file size before completing
  (truncated uploads fail the clip instead of silently publishing).
- Posts: `POST /posts` with a deterministic `Idempotency-Key`
  (UUIDv5 of seed + profile id + account id) so crash-retries never create
  duplicate posts. A 2xx answer without an `id` is a per-clip failure, never
  a fake success. `201` is recorded immediately as tebar_post_id with
  publish_status "submitted" — no permalink polling; Tebar manages publish
  (including youtube_quota_waiting queues) on its side.
- Rate limit: HTTP 429 retried once honoring Retry-After / retry_after_seconds
  (capped at 120 s); a second 429 fails the clip.

Error mapping (UploaderError = run-level fatal, ClipUploadError = per-clip):
- fatal: HTTP 401/403, and codes invalid_api_key / insufficient_scope /
  plan_required / account_expired / permission_missing /
  youtube_channel_required / youtube_posting_paused.
- per-clip: every other 4xx/5xx (payload validation, idempotency_conflict,
  youtube_quota_paused, timeouts, network errors, exhausted retries, local
  file read/stat errors).
"""
from __future__ import annotations

import logging
import math
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from .models import UploadOutcome
from .settings import (
    get_tebar_api_base_url,
    get_tebar_api_key,
    get_tebar_youtube_account_id,
)
from .uploader_base import ClipUploadError, UploaderError


# Child of the agent's configured logger (vps/agent/src/logger.py names it
# "nara_youtube_agent"): warning sanitasi/429/weak-dedupe dari modul ini harus
# mendarat di agent.log lewat handler parent, bukan hanya stderr lastResort.
LOGGER = logging.getLogger("nara_youtube_agent.tebar_uploader")

# Raw single-request upload cap (Tebar API): above this use the chunked flow.
RAW_UPLOAD_MAX_BYTES = 95 * 1024 * 1024

# Non-media / media request timeouts (seconds).
DEFAULT_TIMEOUT_S = 30.0
MEDIA_TIMEOUT_S = 300.0

# 429 handling: a single retry honoring Retry-After, wait capped at 120 s.
RATE_LIMIT_MAX_RETRIES = 1
RATE_LIMIT_MAX_WAIT_S = 120.0
RATE_LIMIT_DEFAULT_WAIT_S = 5.0

# /media/{id}/complete retry on `409 media_processing` (video still processing).
COMPLETE_RETRY_ATTEMPTS = 5
COMPLETE_RETRY_DELAY_S = 2.0

# YouTube defaults for the QC phase (mirror the old uploader's behavior).
DEFAULT_PRIVACY = "private"
DEFAULT_CATEGORY_ID = "22"
TITLE_MAX_CHARS = 100
CONTENT_MAX_CHARS = 5000

# Quota payload keys that must be present and integer-parseable — a missing
# or malformed value fails the pre-check CLOSED (cannot verify quota == pause).
QUOTA_REQUIRED_INT_FIELDS = ("used", "limit", "user_used", "user_limit")

# Error codes that abort the whole run (auth / plan / account connection /
# service pause). Everything else (payload validation, idempotency_conflict,
# youtube_quota_paused, 5xx, timeouts) fails only the clip at hand.
FATAL_ERROR_CODES = frozenset(
    {
        "invalid_api_key",
        "insufficient_scope",
        "plan_required",
        "account_expired",
        "permission_missing",
        "youtube_channel_required",
        "youtube_posting_paused",
    }
)


class TebarUploader:
    """Thin `requests` client for the Tebar v1 endpoints used by the runner."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = DEFAULT_TIMEOUT_S,
        media_timeout: float = MEDIA_TIMEOUT_S,
    ) -> None:
        self.api_key = api_key if api_key is not None else get_tebar_api_key()
        self.base_url = (base_url or get_tebar_api_base_url()).rstrip("/")
        self.timeout = timeout
        self.media_timeout = media_timeout
        self._session = requests.Session()
        # Per-instance account list cache (guard d): resolve_account for N
        # clips of one run performs a single GET /accounts.
        self._accounts_cache: Optional[List[Dict[str, Any]]] = None

    # ------------------------------------------------------------
    # transport
    # ------------------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, str]] = None,
        json_body: Any = None,
        data: Any = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
        media: bool = False,
    ) -> Any:
        """One API call with auth header + 429 retry. Returns parsed JSON.

        Raises UploaderError for run-level failures, ClipUploadError for
        per-clip failures (see module docstring for the mapping).
        """
        url = f"{self.base_url}{path}"
        req_headers: Dict[str, str] = {}
        if self.api_key:
            # Bearer header only — never a query parameter.
            req_headers["Authorization"] = f"Bearer {self.api_key}"
        if headers:
            req_headers.update(headers)

        effective_timeout = timeout or (self.media_timeout if media else self.timeout)
        attempt = 0
        while True:
            try:
                resp = self._session.request(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    data=data,
                    headers=req_headers,
                    timeout=effective_timeout,
                )
            except requests.RequestException as exc:
                # Timeouts / connection errors fail the clip at hand only.
                raise ClipUploadError(f"Tebar API request failed: {exc}") from exc

            if (
                resp.status_code == 429
                and attempt < RATE_LIMIT_MAX_RETRIES
            ):
                wait_s = self._retry_after_seconds(resp)
                LOGGER.warning(
                    "Tebar API rate limited (429); retrying once in %.1fs", wait_s
                )
                time.sleep(wait_s)
                attempt += 1
                continue
            break

        if 200 <= resp.status_code < 300:
            return self._parse_json_body(resp)
        self._raise_for_status(resp)

    @staticmethod
    def _parse_json_body(resp: requests.Response) -> Any:
        if not resp.content:
            return {}
        try:
            return resp.json()
        except ValueError:
            return {}

    @classmethod
    def _error_code(cls, resp: requests.Response) -> str:
        """Best-effort error code extraction from the documented Tebar codes."""
        data = cls._parse_json_body(resp)
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict) and err.get("code"):
                return str(err["code"])
            if isinstance(err, str) and err:
                return err
            if data.get("code"):
                return str(data["code"])
        return ""

    @classmethod
    def _error_message(cls, resp: requests.Response) -> str:
        data = cls._parse_json_body(resp)
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict) and err.get("message"):
                return str(err["message"])
            if isinstance(err, str) and err:
                return err
            if data.get("message"):
                return str(data["message"])
        return ""

    def _raise_for_status(self, resp: requests.Response) -> None:
        status = resp.status_code
        code = self._error_code(resp)
        detail = self._error_message(resp)
        suffix = f": {detail}" if detail else ""
        code_part = f", code={code}" if code else ""
        message = f"Tebar API error (HTTP {status}{code_part}){suffix}"
        if status in (401, 403) or code in FATAL_ERROR_CODES:
            raise UploaderError(message)
        raise ClipUploadError(message, status=status, code=code)

    @classmethod
    def _retry_after_seconds(cls, resp: requests.Response) -> float:
        raw = resp.headers.get("Retry-After")
        if raw is None:
            data = cls._parse_json_body(resp)
            if isinstance(data, dict):
                raw = data.get("retry_after_seconds")
        try:
            return max(0.0, min(float(raw), RATE_LIMIT_MAX_WAIT_S))
        except (TypeError, ValueError):
            return RATE_LIMIT_DEFAULT_WAIT_S

    # ------------------------------------------------------------
    # accounts / quota
    # ------------------------------------------------------------

    def list_accounts(self) -> List[Dict[str, Any]]:
        """Connected Tebar accounts; cached per instance (one fetch per run)."""
        if self._accounts_cache is None:
            payload = self._request("GET", "/accounts")
            self._accounts_cache = self._extract_list(payload, "accounts", "data")
        return self._accounts_cache

    @staticmethod
    def _extract_list(payload: Any, *keys: str) -> List[Dict[str, Any]]:
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        if isinstance(payload, dict):
            for key in keys:
                value = payload.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
        return []

    def youtube_upload_quota(self) -> Dict[str, Any]:
        payload = self._request("GET", "/accounts/youtube/upload-quota")
        return payload if isinstance(payload, dict) else {}

    @staticmethod
    def _quota_paused(quota: Dict[str, Any]) -> bool:
        """Tolerant `paused` parsing (guard a): the API must send a boolean,
        but "true"/"1" strings must never be silently treated as not paused."""
        value = quota.get("paused")
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("true", "1")

    def check_ready(self) -> Dict[str, Any]:
        """Pre-check YouTube quota/pause once per run (CAP-3), fail-closed.

        Raises UploaderError (run stops before any media upload, no OAuth
        fallback) when the service is paused, the user/global quota is
        exhausted, or the quota payload is empty/incomplete (an unverifiable
        quota state pauses the run too). Transport-level failures are promoted
        to run-level as well: an unreachable Tebar is a pause, not a fallback.
        Returns the quota payload otherwise.
        """
        try:
            quota = self.youtube_upload_quota()
        except ClipUploadError as exc:
            raise UploaderError(f"Tebar upload pre-check failed: {exc}") from exc

        if not quota:
            raise UploaderError(
                "Tebar upload pre-check failed: quota payload is empty; "
                "refusing to upload without a verified quota state."
            )
        missing = [f for f in QUOTA_REQUIRED_INT_FIELDS if quota.get(f) is None]
        if missing:
            raise UploaderError(
                "Tebar upload pre-check failed: quota payload incomplete "
                f"(missing {', '.join(missing)}); refusing to upload without "
                "a verified quota state."
            )
        resets_at = quota.get("resets_at")
        if self._quota_paused(quota):
            raise UploaderError(
                "Tebar YouTube posting is paused; run stopped before any "
                f"upload (resets_at={resets_at})."
            )
        try:
            used = int(quota["used"])
            limit = int(quota["limit"])
            user_used = int(quota["user_used"])
            user_limit = int(quota["user_limit"])
        except (TypeError, ValueError) as exc:
            raise UploaderError(
                f"Tebar upload quota response malformed: {quota!r}"
            ) from exc

        if limit <= 0:
            # Guard (g, review pass 2): a zero/negative limit is a BLOCKED
            # quota, not "no cap enforced" — fail closed like an exhaustion.
            raise UploaderError(
                f"Tebar global YouTube quota blocked (limit={limit}); run "
                f"stopped before any upload (resets_at={resets_at})."
            )
        if used >= limit:
            raise UploaderError(
                f"Tebar global YouTube quota exhausted ({used}/{limit}); run "
                f"stopped (resets_at={resets_at})."
            )
        if user_limit <= 0:
            raise UploaderError(
                f"Tebar YouTube quota blocked for this account "
                f"(user_limit={user_limit}); run stopped before any upload "
                f"(resets_at={resets_at})."
            )
        if user_used >= user_limit:
            raise UploaderError(
                f"Tebar YouTube quota exhausted for this account "
                f"({user_used}/{user_limit}); run stopped "
                f"(resets_at={resets_at})."
            )
        return quota

    # ------------------------------------------------------------
    # account binding (explicit, no auto-pick)
    # ------------------------------------------------------------

    def _active_youtube_accounts(self) -> List[Dict[str, Any]]:
        return [
            account
            for account in self.list_accounts()
            if account.get("platform") == "youtube"
            and account.get("status") == "active"
        ]

    @staticmethod
    def _format_accounts(accounts: List[Dict[str, Any]]) -> str:
        if not accounts:
            return "  (no active YouTube accounts connected in Tebar)"
        lines = []
        for account in accounts:
            name = account.get("username") or account.get("display_name") or "?"
            lines.append(f"  - id={account.get('id')} username={name}")
        return "\n".join(lines)

    def resolve_account(self, upload_profile: Dict[str, Any]) -> Dict[str, Any]:
        """Resolve the explicit Tebar YouTube account for an upload profile.

        Order: upload_profiles[].tebar_account_id -> env
        TEBAR_YOUTUBE_ACCOUNT_ID -> run-level failure listing the active
        YouTube accounts. The resolved id must be an active YouTube account
        known to Tebar, otherwise the run fails with the same list. The
        underlying GET /accounts is cached per instance, so resolving the
        binding for every clip of a run costs one request.
        """
        accounts = self._active_youtube_accounts()

        explicit = str(upload_profile.get("tebar_account_id") or "").strip()
        env_fallback = get_tebar_youtube_account_id()
        resolved_id = explicit or env_fallback

        if not resolved_id:
            raise UploaderError(
                "No Tebar YouTube account binding for upload profile "
                f"{upload_profile.get('profile_id')!r}: set "
                "upload_profiles[].tebar_account_id in channels.json (or env "
                "TEBAR_YOUTUBE_ACCOUNT_ID). Active YouTube accounts in Tebar:\n"
                f"{self._format_accounts(accounts)}"
            )
        account = next(
            (item for item in accounts if str(item.get("id") or "") == resolved_id),
            None,
        )
        if account is None:
            raise UploaderError(
                f"tebar_account_id {resolved_id!r} is not an active YouTube "
                "account in Tebar (source: "
                f"{'channels.json' if explicit else 'env TEBAR_YOUTUBE_ACCOUNT_ID'}). "
                "Active YouTube accounts:\n"
                f"{self._format_accounts(accounts)}"
            )
        return account

    # ------------------------------------------------------------
    # media upload
    # ------------------------------------------------------------

    def upload_media(self, path: Path) -> str:
        """Upload one MP4 to Tebar; returns the media id.

        <= 95 MB: single raw-binary POST. Larger: chunked initiate -> PUT
        parts (exact part_size, last part may be shorter) -> complete (brief
        retry on `409 media_processing`). Local file errors (stat/open/read
        OSError) fail the clip, not the run (guard e).
        """
        path = Path(path)
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise ClipUploadError(f"Cannot stat media file {path}: {exc}") from exc

        try:
            if size <= RAW_UPLOAD_MAX_BYTES:
                return self._upload_media_raw(path)
            return self._upload_media_chunked(path, size)
        except OSError as exc:
            # open()/read() failures on the local file — per-clip, not run-level.
            raise ClipUploadError(f"Cannot read media file {path}: {exc}") from exc

    def _upload_media_raw(self, path: Path) -> str:
        # Read fully: the 429 retry resends the body, so a live file handle
        # (consumed by the first attempt) would silently retry empty.
        with path.open("rb") as fh:
            body = fh.read()
        payload = self._request(
            "POST",
            "/media/upload",
            params={"name": path.name},
            data=body,
            headers={"Content-Type": "video/mp4"},
            media=True,
        )
        media_id = payload.get("id") if isinstance(payload, dict) else None
        if not media_id:
            raise ClipUploadError("Tebar media upload response has no id")
        return str(media_id)

    def _upload_media_chunked(self, path: Path, size: int) -> str:
        initiate = self._request(
            "POST",
            "/media/uploads",
            json_body={"mime_type": "video/mp4", "size_bytes": size},
        )
        if not isinstance(initiate, dict):
            raise ClipUploadError("Tebar chunked initiate response malformed")
        media_id = initiate.get("id")
        if not media_id:
            raise ClipUploadError("Tebar chunked initiate response has no id")
        media_id = str(media_id)
        try:
            part_size = int(initiate.get("part_size") or 0)
        except (TypeError, ValueError):
            part_size = 0
        if part_size <= 0:
            raise ClipUploadError("Tebar chunked initiate response has no part_size")
        try:
            part_count = int(initiate.get("part_count") or 0)
        except (TypeError, ValueError):
            part_count = 0
        if part_count <= 0:
            part_count = max(1, math.ceil(size / part_size))

        sent_bytes = 0
        with path.open("rb") as fh:
            for part_number in range(1, part_count + 1):
                chunk = fh.read(part_size)
                if not chunk:
                    break
                self._request(
                    "PUT",
                    f"/media/{media_id}/parts/{part_number}",
                    data=chunk,
                    headers={"Content-Type": "application/octet-stream"},
                    media=True,
                )
                sent_bytes += len(chunk)

        # Guard (b): never complete a truncated upload — it would publish a
        # silently corrupted video.
        if sent_bytes != size:
            raise ClipUploadError(
                f"Chunked upload incomplete: sent {sent_bytes} of {size} bytes "
                f"for {path.name}; refusing to complete."
            )

        last_error: Optional[ClipUploadError] = None
        for attempt in range(1, COMPLETE_RETRY_ATTEMPTS + 1):
            try:
                self._request("POST", f"/media/{media_id}/complete")
                return media_id
            except ClipUploadError as exc:
                last_error = exc
                if exc.code == "media_processing" and attempt < COMPLETE_RETRY_ATTEMPTS:
                    time.sleep(COMPLETE_RETRY_DELAY_S)
                    continue
                raise
        raise last_error  # pragma: no cover - loop always returns or raises

    # ------------------------------------------------------------
    # posts
    # ------------------------------------------------------------

    @staticmethod
    def _sanitize_text(value: str, max_chars: int) -> str:
        """Drop `<`/`>` (Tebar rejects them) and clamp to the platform limit.

        Guard (f): the change is logged so silent content mutation is visible
        in run logs.
        """
        original = str(value or "")
        cleaned = original.replace("<", "").replace(">", "")
        result = cleaned[:max_chars]
        if result != original:
            LOGGER.warning(
                "Sanitized text for Tebar: stripped </> and/or truncated "
                "(%d -> %d chars).",
                len(original),
                len(result),
            )
        return result

    @staticmethod
    def build_idempotency_key(seed: str, profile_id: str, account_id: str) -> str:
        """Deterministic UUIDv5: same (seed, profile, account) -> same key."""
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{seed}:{profile_id}:{account_id}"))

    def create_post(
        self,
        *,
        content: str,
        media_id: str,
        account_id: str,
        title: str,
        privacy: str = DEFAULT_PRIVACY,
        made_for_kids: bool = False,
        category_id: str = DEFAULT_CATEGORY_ID,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        headers: Dict[str, str] = {}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        payload = {
            "content": self._sanitize_text(content, CONTENT_MAX_CHARS),
            "media_ids": [media_id],
            "targets": [
                {
                    "account_id": account_id,
                    "options": {
                        "title": self._sanitize_text(title, TITLE_MAX_CHARS),
                        "made_for_kids": bool(made_for_kids),
                        "privacy": privacy or DEFAULT_PRIVACY,
                        "category_id": str(category_id),
                    },
                }
            ],
        }
        result = self._request("POST", "/posts", json_body=payload, headers=headers)
        # Guard (c): a 2xx answer without a post id is a per-clip failure,
        # never a fake success (tebar_post_id is the only validation handle).
        if not isinstance(result, dict) or not result.get("id"):
            raise ClipUploadError(
                f"Tebar posts response has no post id (payload: {result!r})"
            )
        return result

    # ------------------------------------------------------------
    # high-level entry point used by the runners
    # ------------------------------------------------------------

    def upload_video(
        self,
        upload_profile: Dict[str, Any],
        file_path: Path,
        title: str,
        description: str,
        privacy_status: str = DEFAULT_PRIVACY,
        publish_at: Optional[str] = None,
        idempotency_seed: Optional[str] = None,
    ) -> UploadOutcome:
        """Upload media + create the YouTube post; returns an UploadOutcome.

        Resolve-first: binding failures raise UploaderError before any media
        is uploaded. Post `201` is returned immediately (publish_status
        "submitted") — Tebar manages publishing, no permalink polling.
        """
        if publish_at:
            # scheduled_at is explicitly out of scope for the QC phase.
            LOGGER.warning(
                "Tebar backend ignores publish_at in this phase "
                "(no scheduled_at support); posting immediately."
            )

        profile_id = str(upload_profile.get("profile_id") or "")
        account = self.resolve_account(upload_profile)
        account_id = str(account.get("id") or "")

        seed = (idempotency_seed or "").strip()
        if not seed:
            seed = Path(file_path).name
            LOGGER.warning(
                "idempotency_seed empty for %s; falling back to the file name "
                "(weak dedupe — same-named clips across runs share one key).",
                file_path,
            )
        idempotency_key = self.build_idempotency_key(seed, profile_id, account_id)

        media_id = self.upload_media(Path(file_path))
        payload = self.create_post(
            content=description,
            media_id=media_id,
            account_id=account_id,
            title=title,
            privacy=privacy_status,
            idempotency_key=idempotency_key,
        )
        post_id = str(payload.get("id") or "")
        return UploadOutcome(
            backend="tebar",
            video_id="",  # publish is async on Tebar's side; no polling here
            post_id=post_id,
            media_id=media_id,
            permalink="",
            publish_status="submitted",
            targets=[
                {
                    "platform": "youtube",
                    "account_id": account_id,
                    "status": "submitted",
                }
            ],
        )
