"""
AI Clip Detector Service (vendored from root full/ai_clip_detector.py)

Detects optimal clip boundaries using LLM for better quality clips with
complete Q&A context. Root module is torch-free (requests + stdlib only,
no full/ imports), so it vendors cleanly into the self-contained vps/
layout: `import config` / `from core.utils import logger` resolve to the
vendored copies.

Vendored edits (keep this list when syncing from root):
1. CAMPAIGN RULES injection — system prompt appends config.CAMPAIGN_CLIP_RULES
   (default: Suara Berkelas campaign guardrails: no diagnosis/overclaim/
   extreme-narrative/group-attack/drama clips, prefer warm-reflective tone).
   Override or clear via env CAMPAIGN_CLIP_RULES for other campaigns.
2. Long-transcript chunking — root truncates the formatted transcript at
   80K chars, silently dropping the tail of 1h+ podcast episodes (~120-150K
   chars formatted). Above config.AI_CLIP_CHUNK_CHARS (default 60K) the
   transcript splits at segment boundaries into per-chunk detect calls,
   then merges (overlap IoU > 0.5 deduped by viral_score, trimmed to the
   overall target). A failed chunk logs an error but does not sink the job
   while other chunks produced clips; zero clips overall still raises.
3. _detect_clips_single_stage takes an optional duration_limit so chunked
   calls validate timestamps against the chunk's ABSOLUTE end time, not
   the chunk span (a 60:00-67:00 chunk must allow clip start > 3600).
4. Dead hook_ssml field dropped (never consumed downstream in root or vps).
"""

import json
import os
import re
import requests
from typing import Dict, List, Optional
import config
from core.utils import logger


class AIClipDetectionError(Exception):
    """Raised when AI clip detection fails and should not fallback."""
    pass


class AIClipDetector:
    """
    AI-powered clip detection that identifies viral-worthy moments.

    Uses LLM to understand context, keep Q&A pairs together,
    and score clips in one pass.
    """

    def __init__(self):
        """Initialize AI clip detector."""
        self.api_url = config.get_llm_api_url()
        self.api_key = config.get_llm_api_key()
        self.model = config.LLM_MODEL
        self.keywords = {}  # Language -> keywords mapping
        self._load_all_keywords()
        self.total_tokens_used = 0
        self.language = 'id'  # Default language
        logger.info(f"AIClipDetector initialized (provider: {config.LLM_API_PROVIDER})")
        logger.info(f"Using API URL: {self.api_url}")
        logger.info(f"Using model: {self.model}")
        logger.info(f"API key configured: {'Yes' if self.api_key else 'No'}")

    def _get_speaker_at_time(self, timestamp: float, speaker_segments: List[Dict]) -> str:
        """
        Find which speaker is talking at a given timestamp.

        Args:
            timestamp: Time in seconds
            speaker_segments: List of speaker segments from SpeakerDetector

        Returns:
            Speaker label: "[HOST]", "[GUEST]", or "" if no speaker
        """
        for seg in speaker_segments:
            seg_start = seg.get('start', 0)
            seg_end = seg.get('end', 0)
            if seg_start <= timestamp < seg_end:
                speaker = seg.get('speaker', 'Speaker 1')
                # Convention: Speaker 1 = HOST (interviewer), Speaker 2 = GUEST
                if '1' in speaker:
                    return "[HOST]"
                else:
                    return "[GUEST]"
        return ""  # No speaker detected (silence/transition)

    def _load_all_keywords(self) -> None:
        """Load keywords for all supported languages"""
        # Load Indonesian keywords
        self.keywords['id'] = self._load_keywords_for_language('id')
        # Load English keywords
        self.keywords['en'] = self._load_keywords_for_language('en')

    def _load_keywords_for_language(self, lang: str) -> List[str]:
        """Load high-value keywords from config for a specific language"""
        if lang == 'en':
            keywords_path = os.path.join(config.BASE_DIR, "config", "engagement_keywords_en.json")
        else:
            keywords_path = os.path.join(config.BASE_DIR, "config", "engagement_keywords.json")

        try:
            with open(keywords_path, 'r', encoding='utf-8') as f:
                data = json.load(f)

            # Extract all keywords, prioritize high weight categories
            all_keywords = []
            for category, info in data.items():
                if category.startswith('_'):
                    continue
                weight = info.get('weight', 1)
                keywords = info.get('keywords', [])
                # Add high-weight keywords first
                if weight >= 3:
                    all_keywords = keywords[:10] + all_keywords
                elif weight >= 2:
                    all_keywords.extend(keywords[:5])

            # Limit to top 30 keywords for prompt
            return all_keywords[:30]

        except (FileNotFoundError, json.JSONDecodeError) as e:
            logger.warning(f"Could not load keywords for {lang}: {e}")
            # Fallback keywords
            if lang == 'en':
                return ["secret", "actually", "here's why", "the truth", "nobody talks about",
                        "game changer", "mistake", "lesson", "breakthrough", "revealed"]
            return ["rahasia", "ternyata", "tips", "kenapa"]

    def _get_keywords_for_language(self) -> List[str]:
        """Get keywords for current language with fallback"""
        lang = self.language if self.language in self.keywords else 'en'
        return self.keywords.get(lang, self.keywords.get('en', []))

    def calculate_target_clips(self, video_duration_seconds: float) -> int:
        """
        Calculate target clip count based on video duration.

        Ratio: ~1 clip per 4 minutes of content
        Minimum: 8 clips (from config)
        Maximum: 25 clips (from config)
        """
        duration_minutes = video_duration_seconds / 60
        target = int(duration_minutes / config.AI_CLIP_TARGET_RATIO)
        return max(config.AI_CLIP_MIN_COUNT, min(config.AI_CLIP_MAX_COUNT, target))

    def detect_clips(
        self,
        transcript: Dict,
        video_duration_seconds: float,
        speaker_data: Dict = None,
        language: str = None
    ) -> List[Dict]:
        """
        Detect optimal clips using single-pass AI approach (chunked for long
        transcripts — vendored edit #2).

        Args:
            transcript: Whisper transcript with segments
            video_duration_seconds: Total video duration
            speaker_data: Optional speaker diarization data for Q&A context
            language: Language code (id, en, etc.) for prompt selection

        Returns:
            List of clip candidates with start, end, score, and metadata

        Raises:
            AIClipDetectionError: on hard failures; caller must fail the job
            (root main.py semantics — no silent fallback to rule-based).
        """
        self._speaker_data = speaker_data
        # Set language for prompt selection (default to config or 'id')
        self.language = language or config.WHISPER_LANGUAGE or 'id'
        logger.info(f"AI Clip Detection using language: {self.language}")

        if not transcript.get('segments'):
            logger.warning("No transcript segments provided")
            return []

        if not self.api_key:
            raise AIClipDetectionError("LLM API key not configured")

        target_count = self.calculate_target_clips(video_duration_seconds)
        duration_minutes = int(video_duration_seconds / 60)

        logger.info(f"AI Clip Detection: {duration_minutes}min video, target {target_count} clips")

        if self._estimate_transcript_chars(transcript) > config.AI_CLIP_CHUNK_CHARS:
            return self._detect_clips_chunked(transcript, video_duration_seconds, target_count)
        return self._detect_clips_single_stage(transcript, video_duration_seconds, target_count)

    # ============================================================
    # Chunked detection (vendored edit #2 — root single-pass would
    # truncate the transcript at 80K chars and lose the video tail)
    # ============================================================

    @staticmethod
    def _estimate_transcript_chars(transcript: Dict) -> int:
        """Cheap upper-bound estimate of the formatted transcript size:
        per segment "[MM:SS][H] " prefix + newline ≈ 16 chars overhead."""
        return sum(len((seg.get('text') or '').strip()) + 16
                   for seg in transcript.get('segments', []))

    def _split_transcript(self, transcript: Dict) -> List[Dict]:
        """Split transcript into chunks that format to <= AI_CLIP_CHUNK_CHARS,
        cut only at segment boundaries. Segment times stay absolute."""
        segments = transcript.get('segments', [])
        limit = config.AI_CLIP_CHUNK_CHARS
        chunks, current, current_chars = [], [], 0
        for seg in segments:
            size = len((seg.get('text') or '').strip()) + 16
            if current and current_chars + size > limit:
                chunks.append(current)
                current, current_chars = [], 0
            current.append(seg)
            current_chars += size
        if current:
            chunks.append(current)
        return [{**transcript, 'segments': segs} for segs in chunks]

    def _detect_clips_chunked(
        self,
        transcript: Dict,
        video_duration_seconds: float,
        target_count: int
    ) -> List[Dict]:
        """Detect clips per chunk, then merge/dedupe/trim to the overall target.

        A chunk that fails (LLM error / 0 clips) logs an error and is skipped
        while other chunks produced clips — partial coverage beats failing a
        3-call job because one call hiccuped. Zero clips overall raises."""
        chunks = self._split_transcript(transcript)
        logger.info(
            f"Transcript > {config.AI_CLIP_CHUNK_CHARS} chars; "
            f"detecting in {len(chunks)} chunks (target {target_count} total)")

        all_clips: List[Dict] = []
        first_error: Optional[AIClipDetectionError] = None
        for i, chunk in enumerate(chunks, 1):
            segs = chunk['segments']
            span = max(seg['end'] for seg in segs) - segs[0]['start']
            absolute_end = max(seg['end'] for seg in segs)
            chunk_target = max(1, round(target_count * span / max(video_duration_seconds, 1.0)))
            logger.info(f"Chunk {i}/{len(chunks)}: {span/60:.0f}min, target {chunk_target} clips")
            try:
                all_clips.extend(
                    self._detect_clips_single_stage(chunk, span, chunk_target,
                                                    duration_limit=absolute_end))
            except AIClipDetectionError as e:
                logger.error(f"Chunk {i}/{len(chunks)} clip detection failed: {e}")
                first_error = first_error or e

        if not all_clips:
            raise first_error or AIClipDetectionError("AI detected 0 clips across all chunks")
        if first_error:
            logger.warning(
                f"Proceeding with {len(all_clips)} clips despite a failed chunk "
                f"(re-run the job if coverage matters)")

        return self._merge_chunk_clips(all_clips, target_count)

    @staticmethod
    def _overlap_iou(a: Dict, b: Dict) -> float:
        """Time-window Intersection over Union between two clips."""
        inter = max(0.0, min(a['end'], b['end']) - max(a['start'], b['start']))
        if inter <= 0:
            return 0.0
        union = (a['end'] - a['start']) + (b['end'] - b['start']) - inter
        return inter / union if union > 0 else 0.0

    def _merge_chunk_clips(self, clips: List[Dict], target_count: int) -> List[Dict]:
        """Merge per-chunk results: drop overlaps (IoU > 0.5) keeping the
        higher viral_score, trim to target BY VIRAL RANK (so the best clips
        survive, not just the earliest), then sort chronologically and
        reassign ids."""
        ranked = sorted(clips, key=lambda c: c.get('viral_score', 0), reverse=True)
        kept: List[Dict] = []
        for clip in ranked:
            if all(self._overlap_iou(clip, other) <= 0.5 for other in kept):
                kept.append(clip)
        dropped = len(clips) - len(kept)
        if dropped:
            logger.info(f"Merged chunks: dropped {dropped} overlapping clips (IoU > 0.5)")
        if target_count and len(kept) > target_count:
            kept = kept[:target_count]
        kept = sorted(kept, key=lambda c: c['start'])
        for i, clip in enumerate(kept, 1):
            clip['clip_id'] = i
        return kept

    # ============================================================
    # Single-pass detection (root verbatim, plus duration_limit)
    # ============================================================

    def _detect_clips_single_stage(
        self,
        transcript: Dict,
        video_duration_seconds: float,
        target_count: int,
        duration_limit: Optional[float] = None
    ) -> List[Dict]:
        """Single-pass clip detection - works for all video lengths.

        duration_limit (vendored edit #3): absolute timestamp ceiling for
        _validate_clips. Defaults to video_duration_seconds (root behavior);
        chunked calls pass their chunk's absolute end so late-video clips
        (start > chunk span) are not wrongly clamped away."""
        duration_minutes = int(video_duration_seconds / 60)

        # Build prompts
        system_prompt = self._build_system_prompt()
        user_prompt = self._build_user_prompt(
            transcript,
            duration_minutes,
            target_count
        )

        try:
            response, tokens = self._call_llm_api(system_prompt, user_prompt)

            if response:
                clips = self._parse_response(response)

                # Debug: log threshold being used
                logger.info(f"Filtering clips with viral_score >= {config.VIRAL_SCORE_THRESHOLD}")
                before_count = len(clips)

                # Filter by minimum viral score (0-100 scale)
                clips = [c for c in clips if c.get('viral_score', 0) >= config.VIRAL_SCORE_THRESHOLD]

                logger.info(f"Filtered: {before_count} -> {len(clips)} clips (threshold={config.VIRAL_SCORE_THRESHOLD})")

                # Validate and fix timestamps
                clips = self._validate_clips(clips, duration_limit or video_duration_seconds)

                # Sort by viral score descending
                clips.sort(key=lambda x: x.get('viral_score', 0), reverse=True)

                logger.info(f"AI detected {len(clips)} clips (viral_score >= {config.VIRAL_SCORE_THRESHOLD})")

                # Log token usage
                logger.info(f"Total tokens used: {self.total_tokens_used:,}")
                logger.info(f"Tokens per clip: {self.total_tokens_used // len(clips) if clips else 0:,}")

                # Check for 0 clips detected
                if len(clips) == 0:
                    raise AIClipDetectionError("AI detected 0 clips")

                return clips
            else:
                raise AIClipDetectionError("No response from LLM API")

        except AIClipDetectionError:
            raise
        except requests.exceptions.Timeout:
            raise AIClipDetectionError("LLM API timeout")
        except requests.exceptions.RequestException as e:
            raise AIClipDetectionError(f"LLM API request failed: {e}")
        except json.JSONDecodeError as e:
            raise AIClipDetectionError(f"Failed to parse LLM response: {e}")
        except Exception as e:
            raise AIClipDetectionError(f"AI clip detection failed: {e}")

    # ============================================================
    # Prompt building (root verbatim + campaign rules block, edit #1)
    # ============================================================

    def _campaign_rules_block(self) -> str:
        """Vendored edit #1: optional campaign guardrails appended to the
        system prompt. Empty string when CAMPAIGN_CLIP_RULES is cleared."""
        rules = (getattr(config, 'CAMPAIGN_CLIP_RULES', '') or '').strip()
        if not rules:
            return ""
        return (f"\nCAMPAIGN RULES (WAJIB - clips violating ANY rule MUST NOT be "
                f"selected):\n{rules}\n")

    def _build_system_prompt(self) -> str:
        """Build optimized system prompt for clip detection based on language"""
        keywords = self._get_keywords_for_language()
        keywords_hint = ", ".join(keywords[:15]) if keywords else "secret, actually, tips, why"

        # Use English prompt for non-Indonesian languages
        if self.language != 'id':
            return self._build_english_system_prompt(keywords_hint)
        else:
            return self._build_indonesian_system_prompt(keywords_hint)

    def _build_english_system_prompt(self, keywords_hint: str) -> str:
        """Build English system prompt for clip detection"""
        return f"""Expert content strategist for TikTok/Reels/Shorts.

TASK: Identify viral moments from podcast interview transcript.

TRANSCRIPT FORMAT: [MM:SS][H]=host, [MM:SS][G]=guest

GOOD CLIP CRITERIA:
1. Strong hook in first 3 seconds (shocking/question/emotional)
2. Complete Q&A: full host question [H] + complete guest answer [G], NEVER cut mid-answer
3. Single focused topic with payoff/insight at the end
4. Duration {config.AI_CLIP_MIN_DURATION}-{config.AI_CLIP_MAX_DURATION} seconds (10-20 transcript lines)

HOOK TEXT (max {config.HOOK_COVER_CONFIG['max_words']} words, for cover & VO):
✓ "How did you become a TV host?" / "I slept on the streets for 3 months"
✗ "An interesting question about work differences" (too descriptive)

SCORING 0-100 (MUST BE CONSISTENT):
hook_strength:
- 90-100: Guaranteed scroll-stopper (shocking/unexpected)
- 70-89: Very likely to stop scroll
- 50-69: Average
- <50: Skip

emotional_intensity:
- 90-100: Highly emotional (funny/inspiring/shocking/relatable)
- 70-89: Makes you feel something
- 50-69: Slightly emotional
- <50: Flat

shareability:
- 90-100: Quotable, taggable, debate-worthy
- 70-89: Likely to share with friends
- 50-69: Save but not share
- <50: Not shareable

HOOK TYPES: shocking, question, controversial, emotional, quote, reaction

PRIORITY KEYWORDS: {keywords_hint}

TIME RULES:
- Output in SECONDS (180.0 = 3 minutes)
- CORRECT: start:180, end:285 = 105 seconds ✓
- WRONG: start:3.6, end:4.5 = 0.9 seconds ✗ TOO SHORT!

METADATA PER CLIP (for posting):
Generate title, caption, hashtags for 3 platforms (ALL IN ENGLISH):
1. youtube: title (SEO, <40 chars), caption (informative), hashtags (3-4, always include #Shorts)
2. tiktok: title (casual/trendy), caption (conversational), hashtags (5-6 niche tags)
3. instagram: title (polished, emoji OK), caption (include CTA), hashtags (5-8 mix)

HASHTAG RULES:
- AVOID: #fyp, #foryou, #viral, #trending (generic spam)
- USE: niche-specific, content-descriptive, topic-relevant
- Formula: [1 platform tag] + [2-3 niche] + [1-2 content-specific]
{self._campaign_rules_block()}
Response: JSON only."""

    def _build_indonesian_system_prompt(self, keywords_hint: str) -> str:
        """Build Indonesian system prompt for clip detection"""
        return f"""Expert content strategist untuk TikTok/Reels/Shorts.

TUGAS: Identifikasi momen viral dari transkrip podcast interview.

FORMAT TRANSCRIPT: [MM:SS][H]=host, [MM:SS][G]=guest

KRITERIA CLIP BAGUS:
1. Hook kuat 3 detik pertama (shocking/question/emotional)
2. Q&A lengkap: pertanyaan [H] + jawaban [G] utuh, JANGAN potong tengah jawaban
3. Satu topik fokus dengan payoff/insight di akhir
4. Durasi {config.AI_CLIP_MIN_DURATION}-{config.AI_CLIP_MAX_DURATION} detik (10-20 baris transkrip)

HOOK TEXT (max {config.HOOK_COVER_CONFIG['max_words']} kata, untuk cover & VO):
✓ "Kok bisa jadi host TV?" / "Ternyata tidur di jalan 3 bulan"
✗ "Pertanyaan menarik tentang perbedaan cara kerja" (terlalu deskriptif)

SCORING 0-100 (WAJIB KONSISTEN):
hook_strength:
- 90-100: Pasti stop scroll (shocking/unexpected)
- 70-89: Kemungkinan besar stop scroll
- 50-69: Biasa saja
- <50: Skip

emotional_intensity:
- 90-100: Sangat emosional (lucu/inspiring/shocking/relatable)
- 70-89: Bikin feel something
- 50-69: Sedikit emosi
- <50: Datar

shareability:
- 90-100: Quotable, taggable, debate-worthy
- 70-89: Kemungkinan share ke teman
- 50-69: Save tapi tidak share
- <50: Tidak shareable

HOOK TYPES: shocking, question, controversial, emotional, quote, reaction

KEYWORDS PRIORITAS: {keywords_hint}

ATURAN WAKTU:
- Output dalam DETIK (180.0 = 3 menit)
- BENAR: start:180, end:285 = 105 detik ✓
- SALAH: start:3.6, end:4.5 = 0.9 detik ✗ TERLALU PENDEK!

METADATA PER CLIP (untuk posting):
Generate title, caption, hashtags untuk 3 platform:
1. youtube: title (SEO, <40 chars), caption (informative), hashtags (3-4, always include #Shorts)
2. tiktok: title (casual/trendy), caption (conversational), hashtags (5-6 niche tags)
3. instagram: title (polished, emoji OK), caption (include CTA), hashtags (5-8 mix)

HASHTAG RULES:
- AVOID: #fyp, #foryou, #viral, #trending (generic spam)
- USE: niche-specific, content-descriptive, topic-relevant
- Formula: [1 platform tag] + [2-3 niche] + [1-2 content-specific]
{self._campaign_rules_block()}
Response: JSON only."""

    def _build_user_prompt(
        self,
        transcript: Dict,
        duration_minutes: int,
        target_count: int
    ) -> str:
        """Build optimized user prompt based on language"""
        formatted_transcript = self._format_transcript(transcript, getattr(self, '_speaker_data', None))

        if self.language != 'id':
            return self._build_english_user_prompt(formatted_transcript, duration_minutes, target_count)
        else:
            return self._build_indonesian_user_prompt(formatted_transcript, duration_minutes, target_count)

    def _build_english_user_prompt(self, formatted_transcript: str, duration_minutes: int, target_count: int) -> str:
        """Build English user prompt"""
        return f"""Transcript {duration_minutes} minutes. Target: {target_count} clips (score >= {config.VIRAL_SCORE_THRESHOLD}).

OUTPUT JSON:
{{"clips": [{{"start": 180.0, "end": 285.0, "hook_strength": 85, "emotional_intensity": 70, "shareability": 90, "hook": "How did you become a TV host?", "reason": "Complete Q&A with insight", "hook_type": "question", "youtube": {{"title": "Secret to becoming TV host", "caption": "The journey was longer than expected...", "hashtags": ["#Shorts", "#Career", "#Inspiration"]}}, "tiktok": {{"title": "POV: becoming a TV host", "caption": "I got rejected 50 times before...", "hashtags": ["#storytime", "#career", "#success", "#hosting", "#tips"]}}, "instagram": {{"title": "Journey to TV host 🎤", "caption": "Save for motivation! Real story...", "hashtags": ["#reels", "#hosting", "#career", "#inspiration", "#success", "#motivation"]}}}}]}}

TRANSCRIPT:
{formatted_transcript}"""

    def _build_indonesian_user_prompt(self, formatted_transcript: str, duration_minutes: int, target_count: int) -> str:
        """Build Indonesian user prompt"""
        return f"""Transkrip {duration_minutes} menit. Target: {target_count} clip (score >= {config.VIRAL_SCORE_THRESHOLD}).

OUTPUT JSON:
{{"clips": [{{"start": 180.0, "end": 285.0, "hook_strength": 85, "emotional_intensity": 70, "shareability": 90, "hook": "Kok bisa jadi host TV?", "reason": "Q&A lengkap", "hook_type": "question", "youtube": {{"title": "Rahasia jadi host TV", "caption": "Ternyata jalannya panjang...", "hashtags": ["#Shorts", "#Karir", "#Inspirasi"]}}, "tiktok": {{"title": "POV: jadi host TV", "caption": "Gue ditolak 50 kali sebelum...", "hashtags": ["#storytime", "#karir", "#sukses", "#hosting", "#tips"]}}, "instagram": {{"title": "Perjalanan jadi host TV 🎤", "caption": "Save buat motivasi! Kisah nyata...", "hashtags": ["#reels", "#hosting", "#karir", "#inspirasi", "#sukses", "#motivasi"]}}}}]}}

TRANSKRIP:
{formatted_transcript}"""

    def _format_transcript(self, transcript: Dict, speaker_data: Dict = None) -> str:
        """Format transcript with timestamps and speaker labels (optimized for tokens)."""
        segments = transcript.get('segments', [])
        speaker_segments = speaker_data.get('segments', []) if speaker_data else []
        lines = []

        for seg in segments:
            start = seg.get('start', 0)
            text = seg.get('text', '').strip()

            if not text:
                continue

            # Compact format: [MM:SS] [H/G] text
            minutes = int(start // 60)
            seconds = int(start % 60)
            timestamp = f"[{minutes:02d}:{seconds:02d}]"

            speaker_label = self._get_speaker_at_time(start, speaker_segments)
            if speaker_label:
                # Use compact labels: [H] for HOST, [G] for GUEST
                short_label = "[H]" if "HOST" in speaker_label else "[G]"
                lines.append(f"{timestamp}{short_label} {text}")
            else:
                lines.append(f"{timestamp} {text}")

        full_text = "\n".join(lines)

        # Limit transcript size to reduce upstream load and 5xx risk
        # (chunked detection normally keeps chunks under this; the cap stays
        # as a safety net for oversize single chunks — root behavior)
        if len(full_text) > 80000:
            logger.warning(f"Transcript {len(full_text)} chars, truncating to 80K")
            full_text = full_text[:80000] + "\n...[truncated]"

        return full_text

    def _call_llm_api(self, system_prompt: str, user_prompt: str) -> tuple[Optional[str], int]:
        """
        Call LLM API and return response with token usage.

        Returns:
            tuple: (response_content, total_tokens_used)
        """
        provider = config.LLM_API_PROVIDERS.get(config.LLM_API_PROVIDER, {})
        request_format = provider.get("format", "openai")

        # Estimate input tokens (rough estimate: ~4 chars per token)
        estimated_input_tokens = (len(system_prompt) + len(user_prompt)) // 4

        if request_format == "anthropic":
            headers = {
                "Content-Type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
            }
            payload = {
                "model": self.model,
                "system": system_prompt,
                "messages": [
                    {"role": "user", "content": user_prompt}
                ],
                "max_tokens": 80000,
                "temperature": 0.3,
            }
        else:
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}"
            }
            payload = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                "max_tokens": 80000,
                "temperature": 0.3  # Lower for consistent output
            }

        try:
            response = requests.post(
                self.api_url,
                headers=headers,
                json=payload,
                timeout=120  # Longer timeout for large transcripts
            )
            if response.status_code >= 400:
                body_preview = response.text[:1000] if response.text else ""
                logger.error(
                    "LLM API HTTP %s from %s (provider=%s, model=%s)",
                    response.status_code,
                    self.api_url,
                    config.LLM_API_PROVIDER,
                    self.model,
                )
                if body_preview:
                    logger.error("LLM API error body (first 1000 chars): %s", body_preview)
            response.raise_for_status()

            data = response.json()

            # DEBUG: Log response structure
            logger.debug(f"LLM API response keys: {list(data.keys())}")
            if 'error' in data:
                logger.error(f"LLM API error: {data.get('error')}")
                return None, 0

            content = None
            output_tokens = 0

            # Handle OpenAI-compatible format with usage
            if 'choices' in data and len(data['choices']) > 0:
                content = data['choices'][0]['message']['content']
                # Try to get actual token usage from response
                if 'usage' in data:
                    output_tokens = data['usage'].get('completion_tokens', 0)
                    input_tokens = data['usage'].get('prompt_tokens', estimated_input_tokens)
                else:
                    input_tokens = estimated_input_tokens
                    output_tokens = len(content) // 4 if content else 0

            # Handle Anthropic format
            elif 'content' in data:
                if isinstance(data['content'], list):
                    # GLM-4.7 via z.ai's Anthropic-compatible endpoint prepends
                    # thinking blocks: [{'type':'thinking','thinking':...},
                    # {'type':'text','text':...}]. Blindly reading content[0]
                    # yielded '' and silently ate the whole generation
                    # (vendored edit #5). Prefer typed text blocks; fall back
                    # to any block carrying a non-empty 'text' (some
                    # anthropic-compatible gateways omit 'type').
                    blocks = [b for b in data['content'] if isinstance(b, dict)]
                    chosen = next(
                        (b for b in blocks if b.get('type') == 'text' and b.get('text')),
                        next((b for b in blocks if b.get('text')), None))
                    content = (chosen or {}).get('text', '')
                else:
                    content = data['content']

                # Try to get usage from Anthropic format
                if 'usage' in data:
                    output_tokens = data['usage'].get('output_tokens', 0)
                    input_tokens = data['usage'].get('input_tokens', estimated_input_tokens)
                else:
                    input_tokens = estimated_input_tokens
                    output_tokens = len(content) // 4 if content else 0
            else:
                logger.warning(f"Unexpected API response format. Keys: {list(data.keys())}")
                logger.warning(f"Response sample: {str(data)[:500]}")
                return None, 0

            # Track token usage
            total_tokens = input_tokens + output_tokens
            self.total_tokens_used += total_tokens

            logger.info(f"API Call: ~{input_tokens:,} input + {output_tokens:,} output = {total_tokens:,} tokens")
            logger.info(f"Total tokens used so far: {self.total_tokens_used:,}")

            return content, total_tokens

        except requests.exceptions.Timeout:
            logger.error("LLM API timeout (120s)")
            return None, 0
        except requests.exceptions.RequestException as e:
            logger.error(f"LLM API request failed: {e}")
            if hasattr(e, 'response') and e.response is not None:
                logger.error(f"Status code: {e.response.status_code}")
                logger.error(f"Response text: {e.response.text[:500]}")
            return None, 0

    def _parse_response(self, response: str) -> List[Dict]:
        """Parse LLM response into clip list with multi-dimensional viral scoring"""
        try:
            # Extract JSON from response
            json_match = re.search(r'\{[\s\S]*\}', response)
            if not json_match:
                logger.warning("No JSON found in LLM response")
                return []

            json_str = json_match.group()
            data = json.loads(json_str)

            clips = data.get('clips', [])

            # Debug: log first clip to see structure
            if clips:
                logger.info(f"DEBUG: First clip from LLM: {clips[0]}")

            # Convert to standard format with multi-dimensional scores
            result = []
            for i, clip in enumerate(clips):
                # Extract multi-dimensional scores (0-100 scale)
                hook_strength = self._safe_int(clip.get('hook_strength', 0), 0, 100)
                emotional_intensity = self._safe_int(clip.get('emotional_intensity', 0), 0, 100)
                shareability = self._safe_int(clip.get('shareability', 0), 0, 100)

                # Fallback: if new format not present, convert from old score (1-10)
                if hook_strength == 0 and emotional_intensity == 0 and shareability == 0:
                    old_score = self._safe_int(clip.get('score', 5), 1, 10)
                    # Convert 1-10 to 0-100 and distribute across dimensions
                    base_score = old_score * 10
                    hook_strength = base_score
                    emotional_intensity = base_score
                    shareability = base_score

                # Calculate platform-specific scores
                platform_scores = self._calculate_platform_scores(
                    hook_strength, emotional_intensity, shareability
                )

                # Find best platform
                best_platform = max(platform_scores, key=platform_scores.get)

                # Average score for filtering
                avg_score = (hook_strength + emotional_intensity + shareability) / 3

                parsed_clip = {
                    "clip_id": i + 1,
                    "start": float(clip.get('start', 0)),
                    "end": float(clip.get('end', 0)),
                    "duration": float(clip.get('end', 0)) - float(clip.get('start', 0)),
                    # Multi-dimensional scores
                    "hook_strength": hook_strength,
                    "emotional_intensity": emotional_intensity,
                    "shareability": shareability,
                    # Platform-specific scores
                    "platform_scores": platform_scores,
                    "best_platform": best_platform,
                    # Aggregate scores
                    "viral_score": avg_score,  # 0-100 scale
                    "quality_score": avg_score / 100.0,  # Normalize to 0-1 for compatibility
                    # Metadata
                    "text": clip.get('hook', ''),
                    "reason": clip.get('reason', 'AI detected'),
                    "hook_type": clip.get('hook_type', ''),
                    # Platform metadata for captions
                    "youtube": clip.get('youtube', {}),
                    "tiktok": clip.get('tiktok', {}),
                    "instagram": clip.get('instagram', {}),
                    # Legacy fields for backward compatibility
                    "llm_score": int(avg_score / 10),  # Convert to 1-10 scale
                    "llm_reason": clip.get('reason', '')
                }
                result.append(parsed_clip)
                logger.debug(f"Parsed clip {i+1}: viral_score={avg_score:.1f}, best={best_platform}, start={parsed_clip['start']}")

            logger.info(f"Parsed {len(result)} clips from LLM response")
            if result:
                scores = [c['viral_score'] for c in result]
                logger.info(f"DEBUG: Viral scores: {scores}")

            return result

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse LLM JSON: {e}")
            logger.debug(f"Raw response: {response[:500]}")
            return []

    def _safe_int(self, value, min_val: int, max_val: int) -> int:
        """Safely convert value to int within range"""
        try:
            if isinstance(value, str):
                value = int(value)
            value = int(value)
            return max(min_val, min(max_val, value))
        except (ValueError, TypeError):
            return min_val

    def _calculate_platform_scores(
        self,
        hook_strength: int,
        emotional_intensity: int,
        shareability: int
    ) -> Dict[str, float]:
        """
        Calculate platform-specific viral scores using weighted dimensions.

        Returns:
            Dict with scores for each platform (tiktok, shorts, reels)
        """
        platform_scores = {}

        for platform in config.VIRAL_PLATFORMS:
            # Get weights from config
            hook_weight = config.VIRAL_DIMENSIONS['hook_strength'].get(f'weight_{platform}', 0.33)
            emotion_weight = config.VIRAL_DIMENSIONS['emotional_intensity'].get(f'weight_{platform}', 0.33)
            share_weight = config.VIRAL_DIMENSIONS['shareability'].get(f'weight_{platform}', 0.34)

            # Calculate weighted score
            score = (
                hook_strength * hook_weight +
                emotional_intensity * emotion_weight +
                shareability * share_weight
            )
            platform_scores[platform] = round(score, 1)

        return platform_scores

    def _validate_clips(
        self,
        clips: List[Dict],
        video_duration: float
    ) -> List[Dict]:
        """Validate and fix clip timestamps"""
        valid_clips = []

        for clip in clips:
            start = clip.get('start', 0)
            end = clip.get('end', 0)
            duration = end - start

            # Fix invalid timestamps
            if start < 0:
                start = 0
            if end > video_duration:
                end = video_duration
            if start >= end:
                continue

            # Check duration bounds
            if duration < config.AI_CLIP_MIN_DURATION:
                logger.debug(f"Clip {clip.get('clip_id')} too short ({duration:.1f}s), skipping")
                continue
            if duration > config.AI_CLIP_MAX_DURATION:
                logger.debug(f"Clip {clip.get('clip_id')} too long ({duration:.1f}s), trimming")
                end = start + config.AI_CLIP_MAX_DURATION

            clip['start'] = start
            clip['end'] = end
            clip['duration'] = end - start
            valid_clips.append(clip)

        # Sort by start time
        valid_clips.sort(key=lambda x: x['start'])

        # Re-assign clip IDs
        for i, clip in enumerate(valid_clips):
            clip['clip_id'] = i + 1

        return valid_clips
