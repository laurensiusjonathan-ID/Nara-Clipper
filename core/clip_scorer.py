"""
Clip Scorer Service
Scores and ranks clips using keyword analysis and LLM for viral potential
"""

import json
import os
import re
import requests
from typing import Dict, List, Optional, Tuple
import config
from core.utils import logger


class ClipScorer:
    """
    Two-phase clip scoring:
    1. Keyword-based scoring (fast, free)
    2. LLM-based ranking (accurate, low cost)
    """

    def __init__(self):
        """Initialize clip scorer with keywords from config file"""
        self.keywords = self._load_keywords()
        self.api_url = config.LLM_API_URL
        self.api_key = config.LLM_API_KEY
        self.model = config.LLM_MODEL
        logger.info("ClipScorer initialized")

    def _load_keywords(self) -> Dict:
        """Load engagement keywords from JSON config file"""
        keywords_path = os.path.join(config.BASE_DIR, "config", "engagement_keywords.json")

        try:
            with open(keywords_path, 'r', encoding='utf-8') as f:
                data = json.load(f)

            # Filter out metadata keys (starting with _)
            keywords = {k: v for k, v in data.items() if not k.startswith('_')}
            logger.info(f"Loaded {len(keywords)} keyword categories")
            return keywords

        except FileNotFoundError:
            logger.warning(f"Keywords file not found: {keywords_path}")
            return {}
        except json.JSONDecodeError as e:
            logger.error(f"Invalid JSON in keywords file: {e}")
            return {}

    def score_with_keywords(self, clips: List[Dict]) -> List[Dict]:
        """
        Score clips based on engagement keywords.

        Args:
            clips: List of clip dictionaries with 'text' field

        Returns:
            Clips with added 'keyword_score' and 'keyword_matches' fields,
            sorted by score descending
        """
        if not self.keywords:
            logger.warning("No keywords loaded, skipping keyword scoring")
            return clips

        scored_clips = []

        for clip in clips:
            text = clip.get('text', '').lower()
            total_score = 0
            matches = {}

            for category, data in self.keywords.items():
                weight = data.get('weight', 1)
                keywords = data.get('keywords', [])
                category_matches = []

                for keyword in keywords:
                    keyword_lower = keyword.lower()
                    # Count occurrences
                    count = len(re.findall(re.escape(keyword_lower), text))
                    if count > 0:
                        total_score += weight * count
                        category_matches.append(keyword)

                if category_matches:
                    matches[category] = category_matches

            clip_copy = clip.copy()
            clip_copy['keyword_score'] = total_score
            clip_copy['keyword_matches'] = matches
            scored_clips.append(clip_copy)

        # Sort by keyword score descending
        scored_clips.sort(key=lambda x: x['keyword_score'], reverse=True)

        logger.info(f"Keyword scoring complete. Score range: {scored_clips[-1]['keyword_score'] if scored_clips else 0} - {scored_clips[0]['keyword_score'] if scored_clips else 0}")

        return scored_clips

    def filter_by_keyword_score(
        self,
        clips: List[Dict],
        threshold: int = None,
        max_clips: int = None
    ) -> List[Dict]:
        """
        Filter clips by keyword score threshold.

        Args:
            clips: List of clips with keyword_score
            threshold: Minimum score to keep (default: config.KEYWORD_SCORE_THRESHOLD)
            max_clips: Maximum clips to return (optional)

        Returns:
            Filtered list of clips
        """
        threshold = threshold or config.KEYWORD_SCORE_THRESHOLD

        # Filter by threshold
        filtered = [c for c in clips if c.get('keyword_score', 0) >= threshold]

        # If we still have too many, take top N
        if max_clips and len(filtered) > max_clips:
            filtered = filtered[:max_clips]

        logger.info(f"Keyword filter: {len(clips)} → {len(filtered)} clips (threshold: {threshold})")

        return filtered

    def score_with_llm(self, clips: List[Dict]) -> List[Dict]:
        """
        Score clips using LLM for viral potential.
        Sends batch request to minimize API calls.

        Args:
            clips: List of clips to score

        Returns:
            Clips with added 'llm_score' and 'llm_reason' fields
        """
        if not clips:
            return clips

        if not self.api_key:
            logger.warning("LLM API key not configured, skipping LLM scoring")
            return clips

        logger.info(f"Sending {len(clips)} clips to LLM for scoring...")

        # Build the prompt
        system_prompt = self._build_system_prompt()
        user_prompt = self._build_user_prompt(clips)

        try:
            response = self._call_llm_api(system_prompt, user_prompt)

            if response:
                clips = self._parse_llm_response(clips, response)
                # Sort by LLM score
                clips.sort(key=lambda x: x.get('llm_score', 0), reverse=True)
                logger.info("LLM scoring complete")
            else:
                logger.warning("No response from LLM, using keyword scores only")

        except Exception as e:
            logger.error(f"LLM scoring failed: {e}")
            # Continue without LLM scores

        return clips

    def _build_system_prompt(self) -> str:
        """Build system prompt for LLM scoring"""
        return """Kamu adalah expert content strategist untuk konten short-form (TikTok, Reels, Shorts).

Tugasmu: Analisa potongan transkrip podcast dan beri skor 1-10 untuk VIRAL POTENTIAL.

KRITERIA SCORING:
- 9-10: Hook kuat, emosional, shareable, pasti viral
- 7-8: Menarik, ada value, kemungkinan viral tinggi
- 5-6: Cukup bagus, worth posting
- 3-4: Biasa saja, skip jika ada pilihan lebih baik
- 1-2: Boring, tidak menarik, jangan pakai

YANG MEMBUAT CLIP VIRAL:
1. Ada "hook" di 3 detik pertama (pertanyaan, statement kontroversial, surprise)
2. Satu topik jelas, tidak kemana-mana
3. Ada punchline atau insight yang memorable
4. Emosi terasa (lucu, inspiring, shocking, relatable)
5. Penonton ingin share ke teman

YANG MEMBUAT CLIP JELEK:
1. Mulai di tengah kalimat, konteks hilang
2. Terlalu panjang tanpa payoff
3. Topik membosankan atau terlalu teknis
4. Tidak ada momen "wow"

PENTING: Response HARUS dalam format JSON valid."""

    def _build_user_prompt(self, clips: List[Dict]) -> str:
        """Build user prompt with all clips"""
        clips_text = []

        for clip in clips:
            clip_id = clip.get('clip_id', 0)
            start = clip.get('start', 0)
            end = clip.get('end', 0)
            text = clip.get('text', '')[:500]  # Limit text length

            # Format timestamp
            start_str = f"{int(start//60):02d}:{int(start%60):02d}"
            end_str = f"{int(end//60):02d}:{int(end%60):02d}"

            clips_text.append(f"""---
Clip {clip_id} ({start_str} - {end_str}):
\"{text}\"""")

        prompt = f"""Berikut {len(clips)} potongan transkrip dari podcast.
Beri skor 1-10 dan alasan singkat (max 10 kata) untuk setiap clip.

FORMAT OUTPUT (JSON ONLY, no other text):
{{
  "scores": [
    {{"clip_id": 1, "score": 8, "reason": "Hook kuat, insight tentang X"}},
    {{"clip_id": 2, "score": 5, "reason": "Topik bagus tapi mulai awkward"}}
  ]
}}

CLIPS:
{chr(10).join(clips_text)}
"""
        return prompt

    def _call_llm_api(self, system_prompt: str, user_prompt: str) -> Optional[str]:
        """Call LLM API and return response text"""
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
            "max_tokens": 2048,
            "temperature": 0.3  # Lower temperature for consistent scoring
        }

        try:
            response = requests.post(
                self.api_url,
                headers=headers,
                json=payload,
                timeout=60
            )
            response.raise_for_status()

            data = response.json()

            # Handle OpenAI-compatible response format
            if 'choices' in data and len(data['choices']) > 0:
                return data['choices'][0]['message']['content']

            # Handle Anthropic-compatible response format
            if 'content' in data:
                if isinstance(data['content'], list):
                    return data['content'][0].get('text', '')
                return data['content']

            logger.warning(f"Unexpected API response format: {data}")
            return None

        except requests.exceptions.RequestException as e:
            logger.error(f"API request failed: {e}")
            return None

    def _parse_llm_response(self, clips: List[Dict], response: str) -> List[Dict]:
        """Parse LLM response and add scores to clips"""
        try:
            # Try to extract JSON from response
            # Sometimes LLM adds extra text before/after JSON
            json_match = re.search(r'\{[\s\S]*\}', response)
            if not json_match:
                logger.warning("No JSON found in LLM response")
                return clips

            json_str = json_match.group()
            data = json.loads(json_str)

            scores = data.get('scores', [])

            # Build lookup by clip_id
            score_lookup = {s['clip_id']: s for s in scores}

            # Add scores to clips
            for clip in clips:
                clip_id = clip.get('clip_id', 0)
                if clip_id in score_lookup:
                    clip['llm_score'] = score_lookup[clip_id].get('score', 5)
                    clip['llm_reason'] = score_lookup[clip_id].get('reason', '')
                else:
                    clip['llm_score'] = 5  # Default score
                    clip['llm_reason'] = 'Tidak dinilai'

            logger.info(f"Parsed {len(scores)} LLM scores")

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse LLM JSON: {e}")
            logger.debug(f"Raw response: {response[:500]}")

        return clips

    def get_top_clips(
        self,
        clips: List[Dict],
        target_count: int = None,
        min_llm_score: int = None
    ) -> List[Dict]:
        """
        Get top clips based on combined scoring.

        Args:
            clips: Clips with keyword_score and optionally llm_score
            target_count: Target number of clips (default: config.TARGET_CLIP_COUNT)
            min_llm_score: Minimum LLM score (default: config.LLM_SCORE_THRESHOLD)

        Returns:
            Top clips sorted by score
        """
        target_count = target_count or config.TARGET_CLIP_COUNT
        min_llm_score = min_llm_score or config.LLM_SCORE_THRESHOLD

        # Filter by LLM score if available
        if any('llm_score' in c for c in clips):
            clips = [c for c in clips if c.get('llm_score', 0) >= min_llm_score]
            # Sort by LLM score (primary), keyword score (secondary)
            clips.sort(key=lambda x: (x.get('llm_score', 0), x.get('keyword_score', 0)), reverse=True)
        else:
            # Sort by keyword score only
            clips.sort(key=lambda x: x.get('keyword_score', 0), reverse=True)

        # Take top N
        top_clips = clips[:target_count]

        # Re-sort by timestamp for sequential processing
        top_clips.sort(key=lambda x: x.get('start', 0))

        logger.info(f"Selected top {len(top_clips)} clips from {len(clips)}")

        return top_clips

    def score_and_filter(self, clips: List[Dict]) -> List[Dict]:
        """
        Full scoring pipeline: keyword filter → LLM scoring → top selection.

        Args:
            clips: Raw clips from ClipGenerator

        Returns:
            Top clips ready for video cutting
        """
        if not config.CLIP_SCORING_ENABLED:
            logger.info("Clip scoring disabled, returning all clips")
            return clips

        logger.info(f"Starting clip scoring pipeline with {len(clips)} clips")

        # Phase 1: Keyword scoring
        clips = self.score_with_keywords(clips)

        # Phase 1.5: Keyword filter (reduce to manageable size for LLM)
        max_for_llm = min(30, len(clips))  # Don't send more than 30 to LLM
        filtered_clips = self.filter_by_keyword_score(clips, max_clips=max_for_llm)

        # Phase 2: LLM scoring (only if API is configured)
        if self.api_key and len(filtered_clips) > 0:
            filtered_clips = self.score_with_llm(filtered_clips)

        # Phase 3: Select top clips
        final_clips = self.get_top_clips(filtered_clips)

        logger.info(f"Clip scoring complete: {len(clips)} → {len(final_clips)} clips")

        return final_clips
