from __future__ import annotations

from dataclasses import dataclass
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
