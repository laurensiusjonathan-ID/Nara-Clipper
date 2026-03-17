from __future__ import annotations

from datetime import datetime
from typing import List

import feedparser
from dateutil import parser as dt_parser

from .models import SourceVideo


def _build_feed_url(channel_id: str) -> str:
    return f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"


def _is_shorts_link(video_url: str | None) -> bool:
    return "/shorts/" in (video_url or "").lower()


def fetch_new_videos_for_source(
    source_channel_id: str,
    source_channel_label: str,
    since_exclusive: datetime | None,
    until_inclusive: datetime,
) -> List[SourceVideo]:
    parsed = feedparser.parse(_build_feed_url(source_channel_id))
    rows: List[SourceVideo] = []

    for entry in parsed.entries:
        video_id = getattr(entry, "yt_videoid", None)
        link = getattr(entry, "link", "") or ""
        title = getattr(entry, "title", "Untitled")
        published_raw = getattr(entry, "published", None)

        if not video_id or not published_raw:
            continue

        if _is_shorts_link(link):
            continue

        published_at = dt_parser.isoparse(published_raw)

        if since_exclusive and published_at <= since_exclusive:
            continue
        if published_at > until_inclusive:
            continue

        rows.append(
            SourceVideo(
                source_channel_id=source_channel_id,
                source_channel_label=source_channel_label,
                video_id=video_id,
                video_url=link,
                title=title,
                published_at=published_at,
            )
        )

    rows.sort(key=lambda r: r.published_at)
    return rows
