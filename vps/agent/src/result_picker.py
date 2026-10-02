from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

from .models import ClipCandidate
from .state_store import StateStore


def _normalize_hashtags(tags: List[str]) -> List[str]:
    out: List[str] = []
    for tag in tags:
        tag = (tag or "").strip()
        if not tag:
            continue
        if not tag.startswith("#"):
            tag = f"#{tag}"
        out.append(tag)
    return out


def _build_description(caption: str, hashtags: List[str]) -> str:
    cap = (caption or "").strip()
    tags_line = " ".join(hashtags).strip()
    if cap and tags_line:
        return f"{cap}\n\n{tags_line}"
    if tags_line:
        return tags_line
    return cap


def build_clip_candidates(
    final_json_path: Path,
    source_video_id: str,
    source_channel_id: str,
    source_channel_label: str,
    job_id: str,
    state_store: StateStore,
    upload_profile_id: str | None = None,
) -> List[ClipCandidate]:
    with final_json_path.open("r", encoding="utf-8") as f:
        clips: List[Dict] = json.load(f)

    candidates: List[ClipCandidate] = []
    for clip in clips:
        final_clip_id = int(clip.get("final_clip_id") or clip.get("clip_id") or 0)
        if final_clip_id <= 0:
            continue

        if state_store.was_clip_uploaded(
            source_video_id,
            job_id,
            final_clip_id,
            upload_profile_id=upload_profile_id,
        ):
            continue

        clip_path = clip.get("final_path")
        if not clip_path:
            continue
        clip_file = Path(clip_path)
        if not clip_file.exists():
            continue

        youtube_meta = clip.get("youtube", {}) or {}
        title = youtube_meta.get("title") or clip.get("hook") or f"Clip {final_clip_id:02d}"
        caption = youtube_meta.get("caption") or clip.get("reason") or clip.get("text") or ""
        hashtags = _normalize_hashtags(youtube_meta.get("hashtags") or [])

        candidates.append(
            ClipCandidate(
                source_video_id=source_video_id,
                source_channel_id=source_channel_id,
                source_channel_label=source_channel_label,
                job_id=job_id,
                final_clip_id=final_clip_id,
                quality_score=float(clip.get("quality_score") or 0.0),
                clip_path=clip_file,
                title=title[:100],
                description=_build_description(caption, hashtags),
                hashtags=hashtags,
                raw_clip=clip,
            )
        )

    candidates.sort(key=lambda c: c.quality_score, reverse=True)
    return candidates


def select_candidates(candidates: List[ClipCandidate], remaining_quota: int, max_per_source: int) -> List[ClipCandidate]:
    if remaining_quota <= 0:
        return []
    return candidates[: min(len(candidates), remaining_quota, max_per_source)]
