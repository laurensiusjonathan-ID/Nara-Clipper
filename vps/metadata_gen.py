"""Per-clip YouTube metadata generation via one batched LLM call (torch-free).

Root generates title/caption/hashtags inside full/ai_clip_detector (LLM prompt
asks for a per-clip `youtube` object; _parse_response copies it onto each clip,
main prompt :368-386 / :613-615). That module is NOT vendored, so VPS clips used
to reach the agent with 'youtube': {} and degrade to "Clip NN" titles. This
module replaces ONLY the metadata leg: one LLM call per job, all clips batched,
transcript excerpts per clip as context.

Consumer contract (automation/nara-youtube-agent/src/result_picker.py:64-69):
    title    = youtube.get("title")    (agent truncates to 100 chars)
    caption  = youtube.get("caption")
    hashtags = youtube.get("hashtags") (agent normalizes '#' prefixes)
Missing key or any failure returns {} — job_flow keeps the clips' empty youtube
fields and the agent's "Clip NN" fallback applies. Metadata generation NEVER
fails a job.

The same LLM call also writes a TikTok caption per clip (flat tiktok_* keys in
the response). job_flow moves it to clip['tiktok'], generate_captions_file
renders it as a `### TikTok` section, and the Tebar scheduler's
tiktok_content() sends it as the TikTok caption (hook line first). Clips that
get no tiktok fields keep the YouTube caption as TikTok fallback.

Provider handling mirrors root ai_clip_detector._call_llm_api (:423): OpenAI-
compatible or Anthropic request format, chosen via
config.LLM_API_PROVIDERS[provider]["format"]; response parsing accepts both
shapes (clip_scorer._call_llm_api pattern)."""
import json
import re
from typing import Dict, List, Optional

import requests

import config
from core.utils import logger

_EXCERPT_CHARS = 500

# The channel's best clips all carry short titles; 60+ char titles only appear
# from months when views were near zero (docs/plans/2026-12-17-clip-quality-and-
# content-map-design.md §5.9).
TITLE_MAX_CHARS = 45
TIKTOK_TITLE_MAX_CHARS = 40


def _build_system_prompt(lang: str) -> str:
    """Metadata-writer system prompt (metadata-only counterpart of root's
    ai_clip_detector system prompts :236-352 — same persona, no clip selection)."""
    if lang != 'id':
        return (
            "You are an expert YouTube Shorts metadata writer. "
            "You receive clip excerpts (clip_id, timestamp, duration, text) from one podcast video. "
            "For EACH clip write YouTube metadata in the SAME language as the excerpt:\n"
            "- title: at most 45 characters, everyday language, the sentence a viewer would "
            "search for (a question is fine); no clickbait lies\n"
            "- caption: 1-2 sentences, adds context or a takeaway, and credits the full "
            "episode with the clip's minute mark\n"
            "- hashtags: 3-5 niche, content-descriptive tags, always include #Shorts and "
            "#podcast; never generic spam like #fyp #viral #trending\n"
            "- tiktok_title: TikTok caption hook, at most 40 characters, sharp everyday "
            "language; the line that stops the scroll (a question or bold statement is "
            "fine); no false clickbait\n"
            "- tiktok_caption: at most ONE short sentence (max 80 characters) sharpening "
            "the hook or teasing the payoff; NO episode credit\n"
            "- tiktok_hashtags: 3-5 tags, 1-2 generic TikTok tags (#fyp, #fypindonesia) "
            "plus niche ones; generic tags are fine on TikTok (unlike YouTube)\n"
            "Respond with JSON only."
        )
    return (
        "Kamu expert penulis metadata YouTube Shorts. "
        "Kamu menerima potongan transkrip (clip_id, menit, durasi, teks) dari satu video podcast. "
        "Untuk SETIAP clip tulis metadata YouTube dalam bahasa yang sama dengan kutipannya:\n"
        "- title: maksimal 45 karakter, bahasa sehari-hari, kalimat yang dicari penonton "
        "(boleh bentuk pertanyaan); tanpa clickbait palsu\n"
        "- caption: 1-2 kalimat, beri konteks atau kesimpulan, lalu kredit ke episode aslinya "
        "dengan menit cuplikannya\n"
        "- hashtags: 3-5 tag niche yang deskriptif, selalu sertakan #Shorts dan #podcast; "
        "jangan tag generik seperti #fyp #viral #trending\n"
        "- tiktok_title: hook pembuka caption TikTok, maksimal 40 karakter, bahasa "
        "sehari-hari yang tajam; kalimat yang bikin jempol berhenti scroll (boleh "
        "pertanyaan atau pernyataan berani); tanpa clickbait palsu\n"
        "- tiktok_caption: maksimal SATU kalimat pendek (maksimal 80 karakter) yang "
        "menajamkan hook atau menggoda isi clip; TANPA kredit episode\n"
        "- tiktok_hashtags: 3-5 tag, campuran 1-2 tag umum TikTok (#fyp, #fypindonesia) "
        "dan sisanya tag niche; di TikTok tag umum memang wajar (beda dari YouTube)\n"
        "Balas HANYA dengan JSON."
    )


def _clip_excerpt(transcript_data: Dict, clip: Dict) -> str:
    """Transcript text overlapping the clip window (clip['text'] fallback)."""
    segments = (transcript_data or {}).get('segments', []) or []
    start, end = clip.get('start', 0), clip.get('end', 0)
    texts = [
        (seg.get('text') or '').strip()
        for seg in segments
        if seg.get('start') is not None and seg.get('end') is not None
        and seg.get('start') < end and seg.get('end') > start
    ]
    text = ' '.join(t for t in texts if t) or (clip.get('text') or '')
    return text[:_EXCERPT_CHARS]


def _build_user_prompt(transcript_data: Dict, clips: List[Dict]) -> str:
    """One batched prompt: every clip with id/duration/excerpt (root pattern
    ai_clip_detector._build_user_prompt :354-386, metadata-only)."""
    blocks = []
    for clip in clips:
        clip_id = clip.get('clip_id', 0)
        duration = clip.get('duration') or (clip.get('end', 0) - clip.get('start', 0))
        excerpt = _clip_excerpt(transcript_data, clip)
        minutes, seconds = divmod(int(clip.get('start') or 0), 60)
        blocks.append(f"---\nclip_id: {clip_id}\ntimestamp: {minutes:02d}:{seconds:02d}\n"
                      f"duration: {float(duration):.0f}s\nexcerpt: \"{excerpt}\"")

    return (
        f"{len(clips)} clips from one video. For each clip_id output "
        '{"clip_id": <int>, "title": "<=45 chars", "caption": "1-2 sentences", '
        '"hashtags": ["#Shorts", "#..."], "tiktok_title": "<=40 char hook", '
        '"tiktok_caption": "<=80 chars", "tiktok_hashtags": ["#fyp", "#..."]}\n\n'
        'OUTPUT JSON ONLY:\n{"clips": [{"clip_id": 1, "title": "...", "caption": "...", '
        '"hashtags": ["#Shorts"], "tiktok_title": "...", "tiktok_caption": "...", '
        '"tiktok_hashtags": ["#fyp"]}]\n}\n\nCLIPS:\n' + "\n".join(blocks)
    )


def _call_llm(system_prompt: str, user_prompt: str) -> Optional[str]:
    """Single LLM call; returns response text or None (never raises).
    Request format per provider config (root ai_clip_detector:430-464); response
    format accepted from both providers (clip_scorer:259-271)."""
    provider = config.LLM_API_PROVIDERS.get(config.LLM_API_PROVIDER, {})
    is_anthropic = provider.get("format") == "anthropic"

    if is_anthropic:
        headers = {
            "Content-Type": "application/json",
            "x-api-key": config.get_llm_api_key(),
            "anthropic-version": "2023-06-01",
        }
        payload = {
            "model": config.LLM_MODEL,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
            "max_tokens": 4096,
            "temperature": 0.3,
        }
    else:
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.get_llm_api_key()}",
        }
        payload = {
            "model": config.LLM_MODEL,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "max_tokens": 4096,
            "temperature": 0.3,
        }

    response = requests.post(config.get_llm_api_url(), headers=headers, json=payload, timeout=90)
    response.raise_for_status()
    data = response.json()

    if 'choices' in data and data['choices']:
        return data['choices'][0]['message']['content']
    if 'content' in data:
        content = data['content']
        if isinstance(content, list):
            # GLM-4.7 via z.ai's Anthropic-compatible endpoint prepends
            # thinking blocks before the text block — prefer typed text
            # blocks, fall back to any block with a non-empty 'text' (same
            # fix as ai_clip_detector; blind content[0] returned '').
            blocks = [b for b in content if isinstance(b, dict)]
            chosen = next(
                (b for b in blocks if b.get('type') == 'text' and b.get('text')),
                next((b for b in blocks if b.get('text')), None))
            return (chosen or {}).get('text', '')
        return content
    logger.warning(f"Unexpected LLM response format: keys={list(data.keys())}")
    return None


def _normalize_hashtags(tags: List) -> List[str]:
    """Ensure each tag starts with '#', drop empties (agent-side parity,
    result_picker._normalize_hashtags)."""
    out = []
    for tag in tags or []:
        tag = str(tag or '').strip()
        if not tag:
            continue
        out.append(tag if tag.startswith('#') else f"#{tag}")
    return out


def _fit_title(title, max_chars: int = TITLE_MAX_CHARS) -> str:
    """Title cut to max_chars on a word boundary ('…' marks the cut). A title
    that opens with one long word keeps its first max_chars instead."""
    text = str(title or '').strip()
    if len(text) <= max_chars:
        return text
    head = text[:max_chars].rstrip(' ,;:-')
    cut_at = head.rfind(' ')
    if cut_at < 12:                      # (almost) one long word: nothing to cut back to
        return head
    return head[:cut_at].rstrip(' ,;:-') + "…"


def _parse_response(response: str) -> Dict[int, Dict]:
    """Parse the LLM JSON into {clip_id: {title, caption, hashtags[, tiktok]}}.
    Malformed/missing data -> {} (caller keeps fallbacks)."""
    json_match = re.search(r'\{[\s\S]*\}', response or '')
    if not json_match:
        logger.warning("No JSON found in LLM metadata response")
        return {}
    try:
        data = json.loads(json_match.group())
    except json.JSONDecodeError as e:
        logger.warning(f"Failed to parse LLM metadata JSON: {e}")
        return {}

    parsed: Dict[int, Dict] = {}
    for entry in data.get('clips', []):
        if not isinstance(entry, dict):
            continue
        try:
            clip_id = int(entry.get('clip_id'))
        except (TypeError, ValueError):
            continue
        hashtags = entry.get('hashtags', [])
        parsed[clip_id] = {
            'title': _fit_title(entry.get('title')),
            'caption': str(entry.get('caption', '') or '').strip(),
            'hashtags': _normalize_hashtags(hashtags if isinstance(hashtags, list) else []),
        }
        tiktok_title = str(entry.get('tiktok_title') or '').strip()
        tiktok_caption = str(entry.get('tiktok_caption') or '').strip()
        tiktok_hashtags = entry.get('tiktok_hashtags')
        if tiktok_title or tiktok_caption:
            parsed[clip_id]['tiktok'] = {
                'title': _fit_title(tiktok_title, TIKTOK_TITLE_MAX_CHARS),
                'caption': tiktok_caption,
                'hashtags': _normalize_hashtags(
                    tiktok_hashtags if isinstance(tiktok_hashtags, list) else []),
            }
    return parsed


def generate_clip_metadata(transcript_data: Dict, clips: List[Dict],
                           language: str = None) -> Dict[int, Dict]:
    """Generate per-clip YouTube + TikTok metadata with ONE batched LLM call.

    Args:
        transcript_data: full transcript (segments used as excerpt context)
        clips: clip dicts (clip_id/start/end required, 'text' fallback)
        language: prompt language hint; falls back to transcript/config

    Returns:
        {clip_id: {"title": str, "caption": str, "hashtags": [str],
                   "tiktok": {"title": str, "caption": str, "hashtags": [str]}}} —
        the "tiktok" key is absent when the LLM sent no tiktok fields. {} when
        LLM_API_KEY is missing or the call/parse fails (never raises).
    """
    if not clips:
        return {}

    if not config.get_llm_api_key():
        logger.warning(
            "LLM_API_KEY not configured - skipping YouTube metadata generation "
            "(clips keep fallback 'Clip NN' titles)")
        return {}

    lang = language or (transcript_data or {}).get('language') or config.WHISPER_LANGUAGE or 'id'

    try:
        system_prompt = _build_system_prompt(lang)
        user_prompt = _build_user_prompt(transcript_data or {}, clips)
        logger.info(f"Generating YouTube metadata for {len(clips)} clips (1 LLM call, lang={lang})")
        response = _call_llm(system_prompt, user_prompt)
        if not response:
            logger.warning("No response from LLM API, skipping YouTube metadata")
            return {}
        metadata = _parse_response(response)
        logger.info(f"YouTube metadata generated for {len(metadata)}/{len(clips)} clips")
        return metadata
    except Exception as e:
        logger.warning(f"YouTube metadata generation failed (non-fatal): {e}")
        return {}
