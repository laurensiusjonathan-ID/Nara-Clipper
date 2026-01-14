"""
AI Clip Detector Service
Detects optimal clip boundaries using LLM for better quality clips with complete Q&A context
"""

import json
import os
import re
import requests
from typing import Dict, List, Optional
import config
from utils import logger


class AIClipDetector:
    """
    AI-powered clip detection that identifies viral-worthy moments.

    Uses LLM to understand context, keep Q&A pairs together,
    and score clips in one pass.
    """

    def __init__(self):
        """Initialize AI clip detector."""
        self.api_url = config.LLM_API_URL
        self.api_key = config.LLM_API_KEY
        self.model = config.LLM_MODEL
        self.keywords = self._load_keywords()
        self.total_tokens_used = 0
        logger.info("AIClipDetector initialized")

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

    def _load_keywords(self) -> List[str]:
        """Load high-value keywords from config for prompt hints"""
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
            logger.warning(f"Could not load keywords: {e}")
            return []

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
        speaker_data: Dict = None
    ) -> List[Dict]:
        """
        Detect optimal clips using two-stage AI approach.

        Stage 1: Break transcript into chunks, generate summaries with key moments
        Stage 2: Analyze summaries to identify promising segments, then detailed analysis

        Args:
            transcript: Whisper transcript with segments
            video_duration_seconds: Total video duration
            speaker_data: Optional speaker diarization data for Q&A context

        Returns:
            List of clip candidates with start, end, score, and metadata
        """
        # Store speaker_data for use in formatting
        self._speaker_data = speaker_data

        if not transcript.get('segments'):
            logger.warning("No transcript segments provided")
            return []

        if not self.api_key:
            logger.warning("LLM API key not configured, falling back to rule-based")
            return self._fallback_detection(transcript)

        target_count = self.calculate_target_clips(video_duration_seconds)
        duration_minutes = int(video_duration_seconds / 60)

        logger.info(f"AI Clip Detection (Two-Stage): {duration_minutes}min video, target {target_count} clips")

        # Use two-stage approach for long content (> 30 minutes)
        if duration_minutes > 30:
            logger.info("Using two-stage approach for long content")
            return self._detect_clips_two_stage(transcript, video_duration_seconds, target_count)
        else:
            logger.info("Using single-stage approach for shorter content")
            return self._detect_clips_single_stage(transcript, video_duration_seconds, target_count)

    def _detect_clips_single_stage(
        self,
        transcript: Dict,
        video_duration_seconds: float,
        target_count: int
    ) -> List[Dict]:
        """Single-stage clip detection for shorter content (< 30 minutes)"""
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

                # Filter by minimum viral score (0-100 scale)
                clips = [c for c in clips if c.get('viral_score', 0) >= config.VIRAL_SCORE_THRESHOLD]

                # Validate and fix timestamps
                clips = self._validate_clips(clips, video_duration_seconds)

                # Sort by viral score descending
                clips.sort(key=lambda x: x.get('viral_score', 0), reverse=True)

                logger.info(f"AI detected {len(clips)} clips (viral_score >= {config.VIRAL_SCORE_THRESHOLD})")

                # Log token usage
                logger.info(f"Total tokens used: {self.total_tokens_used:,}")
                logger.info(f"Tokens per clip: {self.total_tokens_used // len(clips) if clips else 0:,}")

                return clips
            else:
                logger.warning("No response from LLM, falling back to rule-based")
                return self._fallback_detection(transcript)

        except Exception as e:
            logger.error(f"AI clip detection failed: {e}")
            return self._fallback_detection(transcript)

    def _detect_clips_two_stage(
        self,
        transcript: Dict,
        video_duration_seconds: float,
        target_count: int
    ) -> List[Dict]:
        """
        Two-stage clip detection for long content (> 30 minutes).

        Stage 1: Chunk transcript and generate summaries
        Stage 2: Analyze summaries and do detailed detection on promising segments
        """
        try:
            # STAGE 1: Chunk transcript and generate summaries
            logger.info("Stage 1: Chunking transcript and generating summaries...")
            chunks = self._chunk_transcript(transcript, video_duration_seconds)
            logger.info(f"Created {len(chunks)} chunks")

            summaries = []
            for i, chunk in enumerate(chunks):
                logger.info(f"Generating summary for chunk {i+1}/{len(chunks)}...")
                summary = self._generate_chunk_summary(chunk, i)
                if summary:
                    summaries.append(summary)

            if not summaries:
                logger.warning("No summaries generated, falling back to single-stage")
                return self._detect_clips_single_stage(transcript, video_duration_seconds, target_count)

            # STAGE 2: Analyze summaries to identify promising segments
            logger.info("Stage 2: Analyzing summaries to identify promising segments...")
            promising_segments = self._analyze_summaries(summaries, target_count, video_duration_seconds)

            if not promising_segments:
                logger.warning("No promising segments identified, falling back to single-stage")
                return self._detect_clips_single_stage(transcript, video_duration_seconds, target_count)

            logger.info(f"Identified {len(promising_segments)} promising segments")

            # STAGE 3: Detailed clip detection on promising segments only
            logger.info("Stage 3: Detailed clip detection on promising segments...")
            all_clips = []

            for seg in promising_segments:
                seg_start = seg['start']
                seg_end = seg['end']
                seg_target = seg['clip_count']

                # Extract transcript segment
                seg_transcript = self._extract_transcript_segment(
                    transcript,
                    seg_start,
                    seg_end
                )

                if not seg_transcript.get('segments'):
                    continue

                # Detect clips in this segment
                system_prompt = self._build_system_prompt()
                user_prompt = self._build_user_prompt(
                    seg_transcript,
                    int((seg_end - seg_start) / 60),
                    seg_target
                )

                response, tokens = self._call_llm_api(system_prompt, user_prompt)

                if response:
                    clips = self._parse_response(response)
                    # Adjust timestamps to global time
                    for clip in clips:
                        clip['start'] += seg_start
                        clip['end'] += seg_start
                        clip['duration'] = clip['end'] - clip['start']
                        clip['source_segment'] = f"{seg_start:.0f}-{seg_end:.0f}"

                    all_clips.extend(clips)

            # Filter, validate, and deduplicate using viral_score (0-100 scale)
            all_clips = [c for c in all_clips if c.get('viral_score', 0) >= config.VIRAL_SCORE_THRESHOLD]
            all_clips = self._validate_clips(all_clips, video_duration_seconds)
            all_clips = self._deduplicate_clips(all_clips)

            # Sort by viral score descending
            all_clips.sort(key=lambda x: x.get('viral_score', 0), reverse=True)

            # Log token usage summary
            logger.info("=" * 60)
            logger.info("TWO-STAGE TOKEN USAGE SUMMARY")
            logger.info("=" * 60)
            logger.info(f"Total tokens used: {self.total_tokens_used:,}")
            logger.info(f"Clips detected: {len(all_clips)} (viral_score >= {config.VIRAL_SCORE_THRESHOLD})")
            logger.info(f"Tokens per clip: {self.total_tokens_used // len(all_clips) if all_clips else 0:,}")

            # Estimate single-stage tokens for comparison
            # Rough estimate: full transcript would be ~3-4x larger than summaries
            estimated_single_stage = self.total_tokens_used * 3
            savings = estimated_single_stage - self.total_tokens_used
            savings_percent = (savings / estimated_single_stage * 100) if estimated_single_stage > 0 else 0

            logger.info(f"Estimated single-stage would use: ~{estimated_single_stage:,} tokens")
            logger.info(f"Token savings: ~{savings:,} ({savings_percent:.1f}%)")
            logger.info("=" * 60)

            return all_clips

        except Exception as e:
            logger.error(f"Two-stage clip detection failed: {e}")
            logger.info("Falling back to single-stage detection")
            return self._detect_clips_single_stage(transcript, video_duration_seconds, target_count)

    def _build_system_prompt(self) -> str:
        """Build system prompt for clip detection with multi-dimensional viral scoring"""
        keywords_hint = ", ".join(self.keywords[:20]) if self.keywords else "rahasia, ternyata, tips, kenapa, bagaimana"

        return f"""Kamu adalah expert content strategist untuk short-form content (TikTok, Reels, Shorts).

TUGAS: Analisa transkrip podcast INTERVIEW dan identifikasi momen-momen terbaik untuk dijadikan clip viral.

FORMAT TRANSCRIPT:
[MM:SS] [HOST] = Pertanyaan/komentar dari host (interviewer)
[MM:SS] [GUEST] = Jawaban/cerita dari guest (narasumber)
[MM:SS] tanpa label = speaker tidak terdeteksi

KRITERIA CLIP BAGUS:
1. HOOK KUAT - 3 detik pertama harus menarik (pertanyaan menarik, statement shocking, atau setup yang bikin penasaran)
2. CONTEXT LENGKAP - Jika ada pertanyaan, HARUS include jawaban. Jika ada jawaban, HARUS include pertanyaan sebelumnya.
3. SATU TOPIK - Fokus pada satu ide/cerita, tidak loncat-loncat
4. ADA PAYOFF - Ada insight, punchline, atau momen "wow" di akhir
5. DURASI WAJIB - Minimal {config.AI_CLIP_MIN_DURATION} detik, Maksimal {config.AI_CLIP_MAX_DURATION} detik

HOOK TEXT RULES (SANGAT PENTING!):
- MAKSIMAL {config.HOOK_COVER_CONFIG['max_words']} KATA - hook harus pendek dan punchy!
- Gunakan salah satu formula hook viral:
  * Question Hook: "Kok bisa dia jadi host TV?"
  * Shock Hook: "Ternyata dia tidur di jalan 3 bulan"
  * Curiosity Hook: "Rahasia dia tembus 1M followers"
  * Bold Statement: "Kuliah itu tidak penting"
  * Emotional Hook: "Dia bilang ini ke ibunya..."
- HINDARI hook panjang/bertele-tele seperti: "Pertanyaan menarik tentang perbedaan cara kerja di Korea vs Indonesia"
- FOKUS ke inti yang bikin penasaran, bukan deskripsi
- Hook = yang akan muncul di cover dan dibaca VO, harus catchy!

MULTI-DIMENSIONAL VIRAL SCORING (WAJIB 0-100 SCALE):
Setiap clip HARUS dinilai dengan 3 dimensi:

1. hook_strength (0-100): Seberapa kuat opening 3 detik pertama?
   - 90-100: Sangat shocking/menarik, pasti bikin orang stop scroll
   - 70-89: Cukup menarik, kemungkinan besar stop scroll
   - 50-69: Biasa saja
   - 0-49: Lemah, skip

2. emotional_intensity (0-100): Seberapa kuat emotional response?
   - 90-100: Sangat emosional (humor, inspirasi, shock, relatable)
   - 70-89: Emosional, bikin orang feel something
   - 50-69: Ada sedikit emosi
   - 0-49: Datar

3. shareability (0-100): Seberapa besar kemungkinan di-share?
   - 90-100: Quotable, taggable, debate-worthy
   - 70-89: Orang kemungkinan share ke teman
   - 50-69: Mungkin save tapi tidak share
   - 0-49: Tidak shareable

KATA KUNCI HIGH-VALUE (prioritaskan clip yang mengandung):
{keywords_hint}

HOOK TYPE (pilih yang paling sesuai):
- "shocking" = statement mengejutkan/tak terduga
- "question" = pertanyaan yang bikin penasaran
- "controversial" = opini kontroversial/debatable
- "emotional" = cerita yang menyentuh hati
- "quote" = kutipan kuat dari narasumber
- "reaction" = momen lucu/kaget

ATURAN Q&A INTERVIEW (WAJIB DIPATUHI):
- Jika clip dimulai dengan [HOST] pertanyaan, WAJIB include [GUEST] response LENGKAP
- Jika clip berisi [GUEST] jawaban menarik, pastikan ada [HOST] pertanyaan sebelumnya sebagai context
- JANGAN PERNAH potong di tengah jawaban [GUEST] - tunggu sampai selesai
- JANGAN PERNAH mulai clip dari tengah jawaban tanpa context pertanyaan
- Lebih baik clip 10-15 detik lebih panjang daripada kehilangan context Q&A

ATURAN WAKTU (PENTING!):
- Timestamp dalam format DETIK (bukan menit:detik)
- Contoh: 125.5 = 2 menit 5.5 detik, 178.3 = 2 menit 58.3 detik
- Durasi clip = end - start, HARUS antara {config.AI_CLIP_MIN_DURATION}-{config.AI_CLIP_MAX_DURATION} detik
- Satu clip biasanya mencakup 10-20 baris transkrip, BUKAN 1-2 baris saja

CONTOH CLIP YANG BENAR:
- start: 180.0, end: 285.0 → durasi 105 detik (1 menit 45 detik) ✓
- start: 125.5, end: 178.3 → durasi 52.8 detik ✓

CONTOH CLIP YANG SALAH (JANGAN BUAT GINI!):
- start: 3.6, end: 4.55 → durasi 0.95 detik ✗ TERLALU PENDEK!
- start: 10, end: 15 → durasi 5 detik ✗ TERLALU PENDEK!

ATURAN UMUM:
- JANGAN potong di tengah kalimat
- SELALU mulai dari awal pertanyaan/topik, bukan dari tengah
- Hanya return clip dengan rata-rata score >= 75
- Pastikan durasi antara {config.AI_CLIP_MIN_DURATION}-{config.AI_CLIP_MAX_DURATION} detik

PENTING: Response HARUS dalam format JSON valid, tidak ada text lain."""

    def _build_user_prompt(
        self,
        transcript: Dict,
        duration_minutes: int,
        target_count: int
    ) -> str:
        """Build user prompt with transcript and multi-dimensional scoring format"""
        # Format transcript with speaker labels if available
        formatted_transcript = self._format_transcript(transcript, getattr(self, '_speaker_data', None))

        return f"""Berikut transkrip podcast berdurasi {duration_minutes} menit.
Identifikasi maksimal {target_count} momen terbaik untuk dijadikan clip short-form.
Hanya return clip dengan rata-rata score >= {config.VIRAL_SCORE_THRESHOLD}.

PERHATIAN: Timestamp dalam DETIK (bukan menit:detik).
- start: 180.0 = 3 menit (180 detik)
- start: 285.0 = 4 menit 45 detik (285 detik)
- Durasi HARUS {config.AI_CLIP_MIN_DURATION}-{config.AI_CLIP_MAX_DURATION} detik

FORMAT OUTPUT (JSON ONLY, tidak ada text lain):
{{
  "clips": [
    {{
      "start": 180.0,
      "end": 285.0,
      "hook_strength": 85,
      "emotional_intensity": 70,
      "shareability": 90,
      "hook": "Kok bisa jadi host TV di Korea?",
      "reason": "Culture shock insight dengan Q&A lengkap",
      "hook_type": "question"
    }}
  ]
}}

CONTOH HOOK YANG BENAR (pendek, punchy, max 10 kata):
✓ "Ternyata dia tidur di jalan 3 bulan"
✓ "Kok bisa jadi host TV di Korea?"
✓ "Pendidikan formal itu tidak penting"
✓ "Dia bilang ini ke ibunya sebelum pergi"

CONTOH HOOK YANG SALAH (terlalu panjang/deskriptif):
✗ "Pertanyaan menarik tentang perbedaan cara kerja di Korea vs Indonesia"
✗ "Cerita inspiratif tentang bagaimana dia bisa sukses menjadi content creator"

CONTOH DURASI YANG BENAR:
- [02:00] sampai [03:30] = start: 120, end: 210 (durasi 90 detik) ✓
- [05:00] sampai [05:45] = start: 300, end: 345 (durasi 45 detik) ✓

CONTOH DURASI YANG SALAH (JANGAN BUAT!):
- start: 3.6, end: 4.55 = durasi 0.95 detik ✗ TERLALU PENDEK!
- start: 10, end: 12 = durasi 2 detik ✗ TERLALU PENDEK!

Setiap clip harus mencakup 10-20 baris transkrip minimal, bukan 1-2 baris.

TRANSKRIP:
{formatted_transcript}"""

    def _format_transcript(self, transcript: Dict, speaker_data: Dict = None) -> str:
        """
        Format transcript with timestamps and speaker labels for AI.

        Note: Intentionally excludes 'words' array to save ~70% tokens.
        AI only needs segment-level text + timing for scoring.
        Word-level timing preserved in original transcript for caption generation.

        Args:
            transcript: Whisper transcript with segments
            speaker_data: Optional speaker diarization data from SpeakerDetector
        """
        segments = transcript.get('segments', [])
        speaker_segments = speaker_data.get('segments', []) if speaker_data else []
        lines = []

        for seg in segments:
            start = seg.get('start', 0)
            text = seg.get('text', '').strip()
            # Skip 'words' array - not needed for AI scoring

            if not text:
                continue

            # Format: [MM:SS] [SPEAKER] text
            minutes = int(start // 60)
            seconds = int(start % 60)
            timestamp = f"[{minutes:02d}:{seconds:02d}]"

            # Get speaker label if speaker data available
            speaker_label = self._get_speaker_at_time(start, speaker_segments)
            if speaker_label:
                lines.append(f"{timestamp} {speaker_label} {text}")
            else:
                lines.append(f"{timestamp} {text}")

        # Join with newlines, limit total length if needed
        full_text = "\n".join(lines)

        # Limit to ~50K characters to stay within token limits (Gemini Flash supports 1M)
        # 50K chars ≈ 12-15K tokens, safe for most models
        if len(full_text) > 50000:
            logger.warning(f"Transcript too long ({len(full_text)} chars), truncating to 50K")
            full_text = full_text[:50000] + "\n...[truncated]"

        return full_text

    def _call_llm_api(self, system_prompt: str, user_prompt: str) -> tuple[Optional[str], int]:
        """
        Call LLM API and return response with token usage.

        Returns:
            tuple: (response_content, total_tokens_used)
        """
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}"
        }

        # Estimate input tokens (rough estimate: ~4 chars per token)
        estimated_input_tokens = (len(system_prompt) + len(user_prompt)) // 4

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            "max_tokens": 4096,
            "temperature": 0.3  # Lower for consistent output
        }

        try:
            response = requests.post(
                self.api_url,
                headers=headers,
                json=payload,
                timeout=120  # Longer timeout for large transcripts
            )
            response.raise_for_status()

            data = response.json()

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
                    content = data['content'][0].get('text', '')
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
                logger.warning(f"Unexpected API response format")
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
                    "hook_ssml": clip.get('hook_ssml', ''),  # SSML version for expressive TTS
                    "reason": clip.get('reason', 'AI detected'),
                    "hook_type": clip.get('hook_type', ''),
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

    def _fallback_detection(self, transcript: Dict) -> List[Dict]:
        """Fallback to simple rule-based detection if AI fails"""
        logger.info("Using fallback rule-based detection")

        segments = transcript.get('segments', [])
        if not segments:
            return []

        clips = []
        clip_id = 1
        current_start = 0
        current_text = []

        for i, seg in enumerate(segments):
            current_text.append(seg.get('text', ''))
            current_end = seg.get('end', 0)
            duration = current_end - current_start

            # Simple rule: create clip every 45-60 seconds at sentence end
            is_sentence_end = seg.get('text', '').strip().endswith(('.', '!', '?'))
            is_last = i == len(segments) - 1

            if (duration >= 45 and is_sentence_end) or (is_last and duration >= 30):
                clips.append({
                    "clip_id": clip_id,
                    "start": current_start,
                    "end": current_end,
                    "duration": duration,
                    "text": " ".join(current_text).strip(),
                    "quality_score": 0.5,
                    "reason": "Fallback detection"
                })
                clip_id += 1
                current_start = current_end
                current_text = []

        return clips

    def _chunk_transcript(
        self,
        transcript: Dict,
        video_duration_seconds: float
    ) -> List[Dict]:
        """
        Break transcript into chunks for two-stage processing.

        Chunks: 10 minutes each with 1-minute overlap
        This ensures no clips are missed at boundaries
        """
        segments = transcript.get('segments', [])
        if not segments:
            return []

        chunk_duration = 10 * 60  # 10 minutes in seconds
        overlap = 60  # 1 minute overlap in seconds

        chunks = []
        current_start = 0

        while current_start < video_duration_seconds:
            chunk_end = min(current_start + chunk_duration, video_duration_seconds)

            # Extract segments for this chunk
            chunk_segments = []
            for seg in segments:
                seg_start = seg.get('start', 0)
                seg_end = seg.get('end', 0)

                # Include segments that overlap with chunk (including overlap buffer)
                if seg_end >= current_start - overlap and seg_start <= chunk_end:
                    chunk_segments.append(seg)

            if chunk_segments:
                chunks.append({
                    'start': current_start,
                    'end': chunk_end,
                    'segments': chunk_segments,
                    'chunk_id': len(chunks)
                })

            # Move to next chunk (accounting for overlap)
            current_start = chunk_end - overlap

            # Prevent infinite loop
            if current_start >= chunk_end:
                break

        logger.info(f"Created {len(chunks)} chunks (10min each, 1min overlap)")
        return chunks

    def _generate_chunk_summary(self, chunk: Dict, chunk_index: int) -> Optional[Dict]:
        """
        Generate summary for a chunk with key moments and timestamps.

        Returns:
            Dict with chunk info, summary, and potential clip moments
        """
        try:
            segments = chunk.get('segments', [])
            chunk_start = chunk.get('start', 0)
            chunk_end = chunk.get('end', 0)

            # Get speaker segments for this chunk
            speaker_data = getattr(self, '_speaker_data', None)
            speaker_segments = speaker_data.get('segments', []) if speaker_data else []

            # Format transcript for this chunk WITH speaker labels
            lines = []
            for seg in segments:
                abs_start = seg.get('start', 0)  # Absolute time for speaker lookup
                rel_start = abs_start - chunk_start  # Relative to chunk start for display
                text = seg.get('text', '').strip()
                if not text:
                    continue

                minutes = int(rel_start // 60)
                seconds = int(rel_start % 60)
                timestamp = f"[{minutes:02d}:{seconds:02d}]"

                # Get speaker label using absolute time
                speaker_label = self._get_speaker_at_time(abs_start, speaker_segments)
                if speaker_label:
                    lines.append(f"{timestamp} {speaker_label} {text}")
                else:
                    lines.append(f"{timestamp} {text}")

            chunk_text = "\n".join(lines)

            system_prompt = """Kamu adalah expert content analyst untuk podcast INTERVIEW.

TUGAS: Buat ringkasan singkat dari transkrip podcast chunk dan identifikasi momen-momen yang berpotensi viral.

FORMAT TRANSCRIPT:
[MM:SS] [HOST] = Pertanyaan/komentar dari host (interviewer)
[MM:SS] [GUEST] = Jawaban/cerita dari guest (narasumber)

OUTPUT FORMAT (JSON only):
{
  "summary": "Ringkasan singkat topik yang dibahas (2-3 kalimat)",
  "key_topics": ["topik1", "topik2"],
  "viral_moments": [
    {
      "time": 125,
      "description": "Deskripsi singkat momen yang menarik",
      "hook_type": "shocking/funny/educational/emotional",
      "potential_score": 8,
      "is_complete_qa": true
    }
  ]
}

KRITERIA VIRAL MOMENT:
- Hook yang menarik di awal (pertanyaan HOST yang provokatif atau statement GUEST yang shocking)
- Konten yang emosional/shocking/educational
- Ada insight atau payoff dari GUEST
- Potensi shareable
- Q&A LENGKAP - pertanyaan HOST + jawaban GUEST utuh
- Durasi minimal 30 detik (mencakup 10+ baris transkrip)

ATURAN WAKTU:
- "time" adalah timestamp dalam DETIK dari awal chunk
- Contoh: [02:05] = time: 125, [03:00] = time: 180
- Momen biasanya mencakup 10-20 baris transkrip, bukan 1-2 baris
- Jangan pilih momen yang hanya 1-3 detik!

PENTING:
- Hanya return momen dengan potential_score >= 7
- Prioritaskan momen dengan Q&A lengkap (is_complete_qa: true)
- Catat waktu MULAI dari pertanyaan HOST, bukan dari tengah jawaban
- Pastikan momen cukup panjang (30+ detik)"""

            user_prompt = f"""Berikut transkrip podcast chunk ({int((chunk_end - chunk_start)/60)} menit).

Buat ringkasan dan identifikasi momen-momen yang berpotensi viral.

TRANSKRIP:
{chunk_text}"""

            response, tokens = self._call_llm_api(system_prompt, user_prompt)

            if response:
                # Parse JSON response
                json_match = re.search(r'\{[\s\S]*\}', response)
                if json_match:
                    data = json.loads(json_match.group())

                    # Convert relative times to absolute times
                    for moment in data.get('viral_moments', []):
                        moment['absolute_time'] = moment['time'] + chunk_start

                    return {
                        'chunk_id': chunk_index,
                        'start': chunk_start,
                        'end': chunk_end,
                        'summary': data.get('summary', ''),
                        'key_topics': data.get('key_topics', []),
                        'viral_moments': data.get('viral_moments', [])
                    }

            return None

        except Exception as e:
            logger.error(f"Failed to generate summary for chunk {chunk_index}: {e}")
            return None

    def _analyze_summaries(
        self,
        summaries: List[Dict],
        target_count: int,
        video_duration: float
    ) -> List[Dict]:
        """
        Analyze all summaries to identify the most promising segments.

        Returns:
            List of segments to analyze in detail, with clip count per segment
        """
        try:
            # Build summary text for analysis
            summary_text = ""
            for s in summaries:
                chunk_id = s.get('chunk_id', 0)
                start_min = int(s.get('start', 0) / 60)
                end_min = int(s.get('end', 0) / 60)
                summary = s.get('summary', '')
                topics = ", ".join(s.get('key_topics', []))
                moments = s.get('viral_moments', [])

                moment_str = ""
                for m in moments:
                    time_min = int(m.get('absolute_time', 0) / 60)
                    time_sec = int(m.get('absolute_time', 0) % 60)
                    desc = m.get('description', '')
                    score = m.get('potential_score', 0)
                    hook = m.get('hook_type', '')
                    moment_str += f"  - [{time_min}:{time_sec:02d}] {desc} (score:{score}, type:{hook})\n"

                summary_text += f"Chunk {chunk_id} ({start_min}-{end_min}min)\n"
                summary_text += f"Summary: {summary}\n"
                summary_text += f"Topics: {topics}\n"
                summary_text += f"Viral Moments:\n{moment_str}\n\n"

            system_prompt = """Kamu adalah expert content strategist.

TUGAS: Analisa ringkasan podcast dan tentukan chunk mana yang paling berpotensi mengandung clip viral.

PERTIMBANGAN:
1. Chunk dengan viral moment score tinggi (>= 8)
2. Chunk dengan topik menarik/controversial
3. Distribusi seimbang (jangan fokus di 1-2 chunk saja)

OUTPUT FORMAT (JSON only):
{
  "promising_segments": [
    {
      "chunk_id": 2,
      "start": 600,
      "end": 1200,
      "clip_count": 3,
      "reason": "Ada 2 viral moments dengan score 9 dan 8"
    }
  ]
}

ATURAN:
- Total clip_count harus mendekati target_count
- Pilih 3-5 chunk terbaik
- Setiap chunk maximal 5 clip"""

            user_prompt = f"""Berikut ringkasan dari semua chunk podcast ({int(video_duration/60)} menit total).

Analisa dan tentukan chunk mana yang paling berpotensi untuk dijadikan clip. Target total: {target_count} clip.

RINGKASAN:
{summary_text}"""

            response, tokens = self._call_llm_api(system_prompt, user_prompt)

            if response:
                json_match = re.search(r'\{[\s\S]*\}', response)
                if json_match:
                    data = json.loads(json_match.group())
                    segments = data.get('promising_segments', [])

                    # Validate segments
                    for seg in segments:
                        start = seg.get('start', 0)
                        end = seg.get('end', 0)
                        if end > video_duration:
                            seg['end'] = video_duration

                    logger.info(f"Identified {len(segments)} promising segments")
                    return segments

            # Fallback: select chunks with highest viral moment scores
            logger.info("Using fallback segment selection")
            return self._fallback_segment_selection(summaries, target_count)

        except Exception as e:
            logger.error(f"Failed to analyze summaries: {e}")
            return self._fallback_segment_selection(summaries, target_count)

    def _fallback_segment_selection(
        self,
        summaries: List[Dict],
        target_count: int
    ) -> List[Dict]:
        """
        Fallback: Select chunks based on viral moment scores
        """
        # Score each chunk based on viral moments
        chunk_scores = []
        for s in summaries:
            chunk_id = s.get('chunk_id', 0)
            moments = s.get('viral_moments', [])

            # Calculate score: sum of (score - 6) for moments with score >= 7
            score = sum(m.get('potential_score', 0) - 6 for m in moments if m.get('potential_score', 0) >= 7)

            chunk_scores.append({
                'chunk_id': chunk_id,
                'score': score,
                'start': s.get('start', 0),
                'end': s.get('end', 0),
                'moment_count': len([m for m in moments if m.get('potential_score', 0) >= 7])
            })

        # Sort by score
        chunk_scores.sort(key=lambda x: x['score'], reverse=True)

        # Select top 3-5 chunks
        selected = chunk_scores[:5]
        selected = [c for c in selected if c['score'] > 0]

        # Allocate clips proportionally
        total_score = sum(c['score'] for c in selected)
        segments = []

        for c in selected:
            if total_score > 0:
                clip_count = max(1, int((c['score'] / total_score) * target_count))
            else:
                clip_count = max(1, target_count // len(selected))

            segments.append({
                'chunk_id': c['chunk_id'],
                'start': c['start'],
                'end': c['end'],
                'clip_count': min(clip_count, 5),  # Max 5 clips per segment
                'reason': f"Fallback: score={c['score']}, moments={c['moment_count']}"
            })

        return segments

    def _extract_transcript_segment(
        self,
        transcript: Dict,
        start_time: float,
        end_time: float
    ) -> Dict:
        """
        Extract transcript segment for a specific time range.
        """
        all_segments = transcript.get('segments', [])

        # Filter segments within range (with 10s buffer)
        filtered_segments = []
        for seg in all_segments:
            seg_start = seg.get('start', 0)
            seg_end = seg.get('end', 0)

            # Include segments that overlap with the range
            if seg_end >= start_time and seg_start <= end_time:
                # Adjust timestamps relative to segment start
                adjusted_seg = seg.copy()
                adjusted_seg['start'] = max(0, seg_start - start_time)
                adjusted_seg['end'] = max(0, seg_end - start_time)
                filtered_segments.append(adjusted_seg)

        return {
            'segments': filtered_segments
        }

    def _deduplicate_clips(self, clips: List[Dict]) -> List[Dict]:
        """
        Remove duplicate clips that overlap significantly.
        Keep the higher-scored clip.
        """
        if not clips:
            return []

        # Sort by score (descending)
        clips_sorted = sorted(clips, key=lambda x: x.get('llm_score', 0), reverse=True)

        deduped = []
        for clip in clips_sorted:
            is_duplicate = False

            for existing in deduped:
                # Check if overlap > 50%
                overlap_start = max(clip['start'], existing['start'])
                overlap_end = min(clip['end'], existing['end'])
                overlap_duration = max(0, overlap_end - overlap_start)

                clip_duration = clip['duration']
                existing_duration = existing['duration']

                if clip_duration > 0 and existing_duration > 0:
                    overlap_ratio = overlap_duration / min(clip_duration, existing_duration)
                    if overlap_ratio > 0.5:
                        is_duplicate = True
                        break

            if not is_duplicate:
                deduped.append(clip)

        if len(deduped) < len(clips):
            logger.info(f"Deduplicated: {len(clips)} -> {len(deduped)} clips")

        return deduped
