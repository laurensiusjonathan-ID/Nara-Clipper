from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List


@dataclass
class SourceVideo:
    source_channel_id: str
    source_channel_label: str
    video_id: str
    video_url: str
    title: str
    published_at: datetime


@dataclass
class ClipCandidate:
    source_video_id: str
    source_channel_id: str
    source_channel_label: str
    job_id: str
    final_clip_id: int
    quality_score: float
    clip_path: Path
    title: str
    description: str
    hashtags: List[str]
    raw_clip: Dict[str, Any]


@dataclass
class UploadResult:
    upload_profile_id: str
    youtube_video_id: str
    uploaded_at_iso: str


@dataclass
class UploadOutcome:
    """Cross-backend result of one clip upload.

    ``video_id`` carries the YouTube video id for the OAuth backend and stays
    empty for Tebar posts (publish is async on Tebar's side; ``post_id`` is the
    validation handle recorded as ``tebar_post_id``). ``targets`` keeps
    per-platform results so a future multi-platform phase can fill more than
    one target without a schema migration on upload_log.json.
    """

    backend: str
    video_id: str = ""
    post_id: str = ""
    media_id: str = ""
    permalink: str = ""
    publish_status: str = ""
    targets: List[Dict[str, Any]] = field(default_factory=list)
