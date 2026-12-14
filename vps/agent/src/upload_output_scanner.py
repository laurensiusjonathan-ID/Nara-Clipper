from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List
from urllib.parse import parse_qs, urlparse


@dataclass
class OutputClipCandidate:
    dedupe_key: str
    source_video_id: str
    source_channel_label: str
    job_id: str
    clip_number: int
    score: int
    clip_path: Path
    title: str
    description: str
    hashtags: List[str]
    output_dir: Path
    # Tebar scheduler extras (empty when captions.md has no TikTok section —
    # the VPS pipeline only generates YouTube metadata)
    tiktok_title: str = ""
    tiktok_description: str = ""


def _extract_source_video_id(source_url: str) -> str:
    if not source_url:
        return "unknown"
    parsed = urlparse(source_url)
    if parsed.netloc.endswith("youtu.be"):
        return parsed.path.strip("/") or "unknown"
    query = parse_qs(parsed.query)
    return (query.get("v") or ["unknown"])[0]


def _parse_platform_sections(captions_md_path: Path, header: str) -> Dict[int, Dict[str, str | List[str]]]:
    text = captions_md_path.read_text(encoding="utf-8")
    sections: Dict[int, Dict[str, str | List[str]]] = {}

    clip_blocks = re.finditer(r"## Clip\s+(\d+).*?(?=\n## Clip\s+\d+|\Z)", text, re.DOTALL)
    for block in clip_blocks:
        clip_num = int(block.group(1))
        content = block.group(0)

        yt_match = re.search(rf"### {re.escape(header)}\n(.*?)(?:\n### |\n## |\Z)", content, re.DOTALL)
        if not yt_match:
            continue
        yt = yt_match.group(1)

        title_match = re.search(r"\*\*Title:\*\*\s*(.+)", yt)
        title = title_match.group(1).strip() if title_match else f"Clip {clip_num:02d}"

        caption_match = re.search(r"\*\*Caption:\*\*\n(.*?)(?:\n\n\*\*Hashtags:\*\*|\n\n---|\Z)", yt, re.DOTALL)
        caption = caption_match.group(1).strip() if caption_match else ""

        tags_match = re.search(r"\*\*Hashtags:\*\*\s*(.+)", yt)
        tags_raw = tags_match.group(1) if tags_match else ""
        tags = re.findall(r"`([^`]+)`", tags_raw)
        tags = [t if t.startswith("#") else f"#{t}" for t in tags]

        description = caption
        if tags:
            description = f"{caption}\n\n{' '.join(tags)}" if caption else " ".join(tags)

        sections[clip_num] = {
            "title": title,
            "description": description,
            "hashtags": tags,
        }

    return sections


def _parse_youtube_sections(captions_md_path: Path) -> Dict[int, Dict[str, str | List[str]]]:
    return _parse_platform_sections(captions_md_path, "YouTube Shorts")


def scan_output_candidates(
    output_root: Path,
    since_exclusive: datetime | None,
    until_inclusive: datetime,
    allowed_source_channel_labels: List[str] | None = None,
) -> List[OutputClipCandidate]:
    candidates: List[OutputClipCandidate] = []
    if not output_root.exists():
        return candidates

    for lang_dir in [p for p in output_root.iterdir() if p.is_dir()]:
        for job_dir in [p for p in lang_dir.iterdir() if p.is_dir()]:
            folder_mtime = datetime.fromtimestamp(job_dir.stat().st_mtime).astimezone()
            if since_exclusive and folder_mtime <= since_exclusive:
                continue
            if folder_mtime > until_inclusive:
                continue

            metadata_path = job_dir / "metadata.json"
            summary_path = job_dir / "summary.json"
            captions_path = job_dir / "captions.md"
            if not (metadata_path.exists() and summary_path.exists() and captions_path.exists()):
                continue

            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            youtube_meta = _parse_youtube_sections(captions_path)
            tiktok_meta = _parse_platform_sections(captions_path, "TikTok")

            source_video_id = _extract_source_video_id(str(metadata.get("source", "")))
            source_channel_label = str(metadata.get("source_channel", "Unknown"))
            job_id = str(metadata.get("job_id", job_dir.name))

            if allowed_source_channel_labels:
                normalized = {s.lower().strip() for s in allowed_source_channel_labels}
                if source_channel_label.lower().strip() not in normalized:
                    continue

            for row in summary.get("clips", []):
                file_name = str(row.get("file", ""))
                clip_match = re.search(r"clip_(\d+)_", file_name)
                if not clip_match:
                    continue
                clip_number = int(clip_match.group(1))
                clip_file = job_dir / file_name
                if not clip_file.exists():
                    continue

                yt_row = youtube_meta.get(clip_number, {})
                tiktok_row = tiktok_meta.get(clip_number, {})
                title = str(yt_row.get("title") or f"Clip {clip_number:02d}")
                description = str(yt_row.get("description") or "")
                hashtags = list(yt_row.get("hashtags") or [])
                score = int(row.get("score") or 0)

                dedupe_key = f"output:{source_video_id}:{job_id}:{clip_number}"
                candidates.append(
                    OutputClipCandidate(
                        dedupe_key=dedupe_key,
                        source_video_id=source_video_id,
                        source_channel_label=source_channel_label,
                        job_id=job_id,
                        clip_number=clip_number,
                        score=score,
                        clip_path=clip_file,
                        title=title[:100],
                        description=description[:5000],
                        hashtags=hashtags,
                        output_dir=job_dir,
                        tiktok_title=str(tiktok_row.get("title") or "")[:150],
                        tiktok_description=str(tiktok_row.get("description") or ""),
                    )
                )

    candidates.sort(key=lambda c: c.score, reverse=True)
    return candidates
