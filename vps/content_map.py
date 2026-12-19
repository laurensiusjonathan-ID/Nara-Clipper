"""Content zones of one episode, derived from its transcript (pure functions).

Why this exists
---------------
A podcast episode is not 100% conversation. Five Suara Berkelas episodes
checked on 2026-12-17 all share one layout:

  0:00      highlight montage (the episode's most quotable lines, NOT content)
  ~1:10     "sebelum kita mulai episode hari ini" + subscribe reminder
            + greetings + guest intro + guest thanks
  1:36-2:03 first real question            <- content starts here
  25-30% /  sponsor insert, opened by "Terima kasih sudah menonton sampai di
  75-85%    menit ini", closed by "Sampai jumpa di sana"
  ~80%      audience Q&A ("Tiga pertanyaan dari teman-teman ... dari <username>")
  end       closing rapid-fire question

Two of the first six published clips came from the non-content zones (one
opened with 21 s of greetings, one carried 34 s of a sponsor insert and got
91% fewer views than its siblings), and the montage lines kept winning the
LLM's top score because they ARE the most quotable sentences of the episode.

This module turns a transcript into a map of where clipping is allowed and
which moments the episode's own editor highlighted:

  build_content_map(transcript)  content_start, sponsor windows, editor highlights
  mask_transcript(transcript, m) transcript limited to allowed zones (LLM input)
  gate_clips(clips, m)           drop or shift clips that touch a forbidden zone
  rank_clips(clips, m)           rank_score incl. topic breadth + editor highlight
  trim_clip_heads(clips, words)  strip a leading run of filler / hand-over words

Everything here is pure: no I/O, no logging, no config reads at call time.
The default rule pack is Suara Berkelas; pass ``rules=`` for another source.
"""

import math
import re
from typing import Dict, List, Optional, Sequence

DEFAULT_RULES: Dict = {
    # --- intro: where the episode's own opening block starts and ends ---
    "intro_anchors": (
        "sebelum kita mulai",
        "belum subscribe",
        "kembali lagi di podcast",
        "selamat menonton",
    ),
    "intro_anchor_min_s": 30.0,      # the montage runs ~1 min; an earlier hit is a quote
    "intro_anchor_max_s": 900.0,     # the anchor always sits near the top of an episode
    "intro_window_s": 150.0,         # how far past the anchor the first real sentence may sit
    "thanks": re.compile(r"\b(terima kasih|makasih|thanks|thank you|sudah diundang|sudah hadir)\b"),
    "cta": re.compile(r"\b(subscribe|langganan|like|komentar|selamat menonton|share|bagikan|notifikasi|lonceng)\b"),
    "greeting_prefixes": ("halo", "hai", "assalamualaikum", "selamat datang", "selamat pagi",
                          "selamat siang", "selamat sore", "selamat malam"),
    "content_min_words": 6,          # a "real" first sentence is at least this long
    "default_content_start_s": 150.0,  # no anchor found: skip the longest intro seen (2:03) + margin
    # --- sponsor inserts ---
    # Start cues open an insert; end cues close one and also catch inserts whose
    # opening wording is unknown (the read is then assumed to have begun up to
    # end_cue_pad_before_s earlier). Both lists are matched EXACTLY: a fuzzy
    # "sebelum kita lanjut" used to fire on "Nah, kita lanjut ya" and on
    # "Sebelum kita tutup obrolan hari ini" (the closing Q&A).
    "promo_start_cues": (
        "sudah menonton sampai di menit ini",
        "sudah menonton sampai menit ini",
        "membawa berita baik",
        "didukung oleh",
        "sponsor episode ini",
        "episode ini disponsori",
        "sponsor kali ini",
    ),
    "promo_end_cues": (
        "sampai jumpa di sana",
        "cukup sekian",
        "voucher code",
        "kode voucher",
        "kode promo",
        "kode unik",
        "link di deskripsi",
        "ada di deskripsi",
        "cek deskripsi",
        "link di bio",
        "lanjut ke obrolan",
        "balik ke obrolan",
        "kembali ke obrolan",
    ),
    "brands": re.compile(
        r"\b(berkelas\s?com|kreatif\s?berkelas|kreatev\s?berkelas|tiket\s?berkelas"
        r"|voucher\s?code|live podcast di gedung|top praktisi)\b"),
    "promo_max_s": 120.0,            # an insert never runs longer than this
    "promo_fallback_len_s": 60.0,    # start cue without an end cue: assume this length
    "end_cue_pad_before_s": 45.0,    # end cue without a start cue: the read began at most this much earlier
    "promo_overlap_tolerance_s": 1.0,  # less overlap than this is a boundary brush, not a hit
    "brand_cluster_hits": 3,         # brand-only detection: this many hits ...
    "brand_cluster_window_s": 40.0,  # ... inside this window make an insert
    "brand_pad_before_s": 25.0,
    "brand_pad_after_s": 15.0,
    "min_keep_ratio": 0.7,           # a clip shifted OUT of the montage/intro must keep this share of
                                     # its length; promo/outro shifts only need a long enough tail
    # --- outro: thanks that end the episode (the closing Q&A before it IS content) ---
    "outro_anchors": (
        "terima kasih banyak",
        "terima kasih semuanya",
        "makasih semuanya",
        "thank you semuanya",
        "terima kasih sudah menonton",
        "sampai jumpa di episode",
        "see you di episode",
        "selamat tinggal",
        "wassalamualaikum",
    ),
    "outro_search_tail_s": 120.0,    # only the last stretch of the episode is searched
    # --- editor highlights: montage lines traced back into the body ---
    "montage_min_words": 4,
    "highlight_min_share": 0.5,      # share of a line's 3-grams that must match in the body
    "highlight_merge_s": 12.0,       # matches closer than this are one moment
    # --- shared speech cues ---
    "sentence_gap_s": 0.5,
    "pause_s": 0.35,
    # --- head trim ---
    "filler_tokens": frozenset(("ee", "e", "mm", "m", "uh", "um", "ah", "hmm", "uhm", "aaa", "eh")),
    "handover_phrases": (
        "terima kasih", "makasih", "thanks", "thank you", "sudah hadir", "sudah diundang",
        "halo", "hai", "assalamualaikum", "selamat datang", "oke", "ok", "okay", "iya",
        "ya", "nah", "siap",
    ),
    "head_trim_max_s": 8.0,
}

_TERMINAL = ('.', '!', '?', '…', '。', '！', '？')
_NON_ALNUM = re.compile(r"[^\w]+", re.UNICODE)


# ============================================================
# Words + tokens
# ============================================================

def _to_float(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _word_text(word) -> str:
    if not isinstance(word, dict):
        return ''
    for key in ('word', 'text'):
        value = word.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ''


def _ends_terminal(text) -> bool:
    return str(text or '').strip().rstrip('"”\')]').endswith(_TERMINAL)


def _norm(text: str) -> str:
    return _NON_ALNUM.sub(' ', str(text or '').lower()).strip()


def _token(text: str) -> str:
    """A word reduced to its letters/digits ('Tirta,' -> 'tirta')."""
    return _norm(text).replace(' ', '')


def flat_words(transcript: Dict) -> List[Dict]:
    """All word timings as [{'text', 'start', 'end'}], time-sorted. Segments
    without word timings get evenly spaced words so the map still works."""
    words: List[Dict] = []
    for seg in (transcript or {}).get('segments') or []:
        seg_words = [w for w in (seg.get('words') or []) if isinstance(w, dict)]
        if seg_words:
            for w in seg_words:
                start, end, text = _to_float(w.get('start')), _to_float(w.get('end')), _word_text(w)
                if start is None or end is None or not text:
                    continue
                words.append({'text': text, 'start': start, 'end': end})
            continue
        start, end = _to_float(seg.get('start')), _to_float(seg.get('end'))
        toks = str(seg.get('text') or '').split()
        if start is None or not toks:
            continue
        if end is None or end <= start:
            end = start + 0.4 * len(toks)
        step = (end - start) / len(toks)
        for i, text in enumerate(toks):
            words.append({'text': text, 'start': start + i * step, 'end': start + (i + 1) * step})
    words.sort(key=lambda w: (w['start'], w['end']))
    return words


# ============================================================
# Phrase matching (ASR spelling must not disable the map)
# ============================================================

def _within_edits(a: str, b: str, limit: int) -> bool:
    """True when Levenshtein(a, b) <= limit (fast paths for 0/1 edits)."""
    if a == b:
        return True
    if limit <= 0:
        return False
    la, lb = len(a), len(b)
    if abs(la - lb) > limit:
        return False
    if la == lb and limit == 1:
        return sum(1 for x, y in zip(a, b) if x != y) <= 1
    if limit == 1:                      # lengths differ by one: one insertion/deletion
        short, long_ = (a, b) if la < lb else (b, a)
        i = 0
        while i < len(short) and short[i] == long_[i]:
            i += 1
        return short[i:] == long_[i + 1:]
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        if min(cur) > limit:
            return False
        prev = cur
    return prev[lb] <= limit


def _phrase_hits(tokens: Sequence[str], phrase: str, max_edits: int = 0,
                 fuzzy_min_len: int = 0) -> List[int]:
    """Indices i where the LETTERS of tokens[i:i+m] (m = n-1 .. n+1) equal the
    phrase's letters — or sit within `max_edits` typos when the phrase is at
    least `fuzzy_min_len` letters long. Joining letters is what makes
    "di sana" == "disana" and "kreatif berkelas" == "kreatifberkelas"."""
    parts = [t for t in _norm(phrase).split() if t]
    wanted = ''.join(parts)
    n = len(parts)
    hits: List[int] = []
    if not wanted:
        return hits
    edits = max_edits if len(wanted) >= fuzzy_min_len else 0
    for i in range(len(tokens)):
        first = tokens[i]
        if not first or not wanted.startswith(first if edits == 0 else first[:1]):
            continue
        for m in range(max(1, n - 1), n + 2):
            window = tokens[i:i + m]
            if len(window) < m or not all(window):
                break
            if _within_edits(''.join(window), wanted, edits):
                hits.append(i)
                break
    return hits


def _find_all(phrases: Sequence[str], tokens: Sequence[str], max_edits: int = 0,
              fuzzy_min_len: int = 0) -> List[int]:
    found = set()
    for phrase in phrases:
        found.update(_phrase_hits(tokens, phrase, max_edits, fuzzy_min_len))
    return sorted(found)


# ============================================================
# Speech structure helpers
# ============================================================

def _sentences(words: List[Dict], gap_s: float) -> List[tuple]:
    """[(i, j, start, end)] word ranges split on terminal punctuation or a pause."""
    out, i, n = [], 0, len(words)
    while i < n:
        j = i + 1
        while j < n:
            prev, cur = words[j - 1], words[j]
            if _ends_terminal(prev['text']) or cur['start'] - prev['end'] >= gap_s:
                break
            j += 1
        out.append((i, j, words[i]['start'], words[j - 1]['end']))
        i = j
    return out


def _is_onset(words: List[Dict], k: int, pause_s: float) -> bool:
    """Word k starts a sentence (previous word ends terminal) or a speech run (pause before)."""
    if k <= 0:
        return True
    prev = words[k - 1]
    return _ends_terminal(prev['text']) or words[k]['start'] - prev['end'] >= pause_s


def _onsets(words: List[Dict], pause_s: float) -> List[float]:
    return sorted({words[k]['start'] for k in range(1, len(words)) if _is_onset(words, k, pause_s)})


# The same speech cue, public, for other modules (core/timeline.py).
is_sentence_start = _is_onset


def _snap_forward(onsets: Sequence[float], t: float, lookahead: float) -> float:
    """Earliest onset in [t, t + lookahead]; t itself when there is none."""
    for onset in onsets:
        if onset >= t:
            return onset if onset <= t + lookahead else t
    return t


def _sentence_start_index(words: List[Dict], k: int, pause_s: float, max_back_s: float = 8.0) -> int:
    """First word of the sentence / speech run holding word k. Never walks back
    further than max_back_s: subtitle-derived words carry no inter-word gaps,
    so a gap-only rule would run back through the whole conversation."""
    limit = words[k]['start'] - max_back_s
    while k > 0 and words[k - 1]['start'] >= limit \
            and not _ends_terminal(words[k - 1]['text']) \
            and words[k]['start'] - words[k - 1]['end'] < pause_s:
        k -= 1
    return k


def _next_onset_after(words: List[Dict], k: int, pause_s: float, max_s: float) -> Optional[float]:
    """Start of the first sentence/speech run that begins after word k, within max_s."""
    limit = words[k]['end'] + max_s
    for n in range(k + 1, len(words)):
        if words[n]['start'] > limit:
            break
        if _is_onset(words, n, pause_s):
            return words[n]['start']
    return None


def _sentence_text(tokens: Sequence[str], i: int, j: int) -> str:
    return ' '.join(t for t in tokens[i:j] if t)


# ============================================================
# Content map
# ============================================================

def _empty_map() -> Dict:
    return {"intro_anchor": None, "content_start": 0.0, "promos": [], "outro_start": None,
            "editor_highlights": [], "allowed": [], "source": "none", "duration": 0.0,
            "promo_overlap_tolerance_s": 1.0, "min_keep_ratio": 0.7}


def build_content_map(transcript: Dict, rules: Optional[Dict] = None,
                      forced_content_start: Optional[float] = None) -> Dict:
    """Map the non-content zones of one episode.

    Args:
        transcript: pipeline transcript dict (``segments[].words[]`` or plain ``text``)
        rules: overrides merged over DEFAULT_RULES (per source channel)
        forced_content_start: a content start decided elsewhere (LLM fallback)

    Returns:
        {
          "intro_anchor": float | None,   # "sebelum kita mulai ..." time
          "content_start": float,         # first real question; clipping may not start before it
          "promos": [[start, end], ...],  # sponsor / CTA inserts
          "editor_highlights": [{"t": float, "text": str}, ...],
          "allowed": [[start, end], ...], # [content_start, end] minus promos
          "source": "rules" | "llm" | "default" | "none",
          "duration": float,
        }
    """
    r = {**DEFAULT_RULES, **(rules or {})}
    words = flat_words(transcript)
    if not words:
        return _empty_map()

    tokens = [_token(w['text']) for w in words]
    duration = words[-1]['end']
    cmap = _empty_map()
    cmap['duration'] = duration
    cmap['promo_overlap_tolerance_s'] = r['promo_overlap_tolerance_s']
    cmap['min_keep_ratio'] = r['min_keep_ratio']

    # --- intro anchor: first intro phrase after the montage, near the top ---
    hits = [k for k in _find_all(r['intro_anchors'], tokens, max_edits=1, fuzzy_min_len=10)
            if words[k]['start'] <= r['intro_anchor_max_s']]
    anchor_idx = None
    if hits:
        after_montage = [k for k in hits if words[k]['start'] >= r['intro_anchor_min_s']]
        anchor_idx = after_montage[0] if after_montage else hits[0]
        cmap['intro_anchor'] = words[anchor_idx]['start']

    # --- content start ---
    if forced_content_start is not None:
        cmap['content_start'] = max(0.0, min(float(forced_content_start), duration))
        cmap['source'] = 'llm'
    elif anchor_idx is not None:
        cmap['content_start'] = _content_start_from_rules(words, tokens, anchor_idx, r)
        cmap['source'] = 'rules'
    elif duration >= 1.5 * r['default_content_start_s']:
        # No anchor (different wording, or Whisper garbled it): be conservative.
        cmap['content_start'] = r['default_content_start_s']
        cmap['source'] = 'default'
    else:
        # Short, anchor-less source with nothing to base a skip on: no restriction.
        cmap['allowed'] = [[0.0, duration]]
        return cmap

    content_start = cmap['content_start']

    # --- sponsor inserts ---
    cmap['promos'] = _find_promos(words, tokens, content_start, r)

    # --- editor highlights: montage lines traced back into the body ---
    if anchor_idx is not None:
        cmap['editor_highlights'] = _locate_highlights(words, tokens, anchor_idx, content_start, r)

    # --- outro ---
    cmap['outro_start'] = _find_outro(words, tokens, r)
    content_end = cmap['outro_start'] if cmap['outro_start'] is not None else duration

    allowed, cursor = [], content_start
    for start, end in cmap['promos']:
        if start > cursor:
            allowed.append([cursor, min(start, content_end)])
        cursor = max(cursor, end)
    if cursor < content_end:
        allowed.append([cursor, content_end])
    cmap['allowed'] = allowed
    return cmap


def _content_start_from_rules(words: List[Dict], tokens: Sequence[str], anchor_idx: int, r: Dict) -> float:
    """First real sentence after the intro: the first long, non-greeting,
    non-CTA sentence that follows the guest's thanks."""
    anchor_t = words[anchor_idx]['start']
    seen_thanks = False
    for i, j, start, _ in _sentences(words, r['sentence_gap_s']):
        if i < anchor_idx or words[i]['start'] - anchor_t > r['intro_window_s']:
            continue
        text = _sentence_text(tokens, i, j)
        if not text:
            continue
        if r['cta'].search(text):
            seen_thanks = False        # a reminder resets the hunt
            continue
        if r['thanks'].search(text):
            seen_thanks = True
            continue
        if seen_thanks and not text.startswith(tuple(r['greeting_prefixes'])) \
                and len(text.split()) >= r['content_min_words']:
            return start
    return min(anchor_t + 45.0, words[-1]['start'])


def _sentence_end_index(words: List[Dict], k: int, pause_s: float, max_len_s: float = 12.0) -> int:
    """Last word of the sentence / speech run holding word k."""
    e = k
    while e + 1 < len(words) and not _is_onset(words, e + 1, pause_s) \
            and words[e + 1]['start'] - words[k]['start'] <= max_len_s:
        e += 1
    return e


def _brand_hits(tokens: Sequence[str], r: Dict) -> List[int]:
    """Word indices where a brand phrase starts."""
    joined, starts, pos = '', [], 0
    for token in tokens:
        starts.append(pos)
        pos += len(token) + 1
        joined += token + ' '
    return sorted({max(i for i, s in enumerate(starts) if s <= m.start())
                   for m in r['brands'].finditer(joined)})


def _promo_end(words: List[Dict], k: int, brand_hits: Sequence[int], end_cues: Sequence[int],
               pause_s: float) -> float:
    """Where an insert ends: the onset after the cue's sentence, extended while
    the following sentences still read like the ad (a brand or another end cue
    within 12 s — "Sampai jumpa di sana. Aku ulangi ke kreatifberkelas.com ...")."""
    def after(word_idx: int) -> float:
        return _next_onset_after(words, word_idx, pause_s, 15.0) or (words[word_idx]['end'] + 1.5)

    end_word = _sentence_end_index(words, k, pause_s)
    end = after(end_word)
    for _ in range(4):
        later = [j for j in list(brand_hits) + list(end_cues) if end <= words[j]['start'] <= end + 12.0]
        if not later:
            break
        end = after(_sentence_end_index(words, max(later), pause_s))
    return end


def _find_promos(words: List[Dict], tokens: Sequence[str], content_start: float, r: Dict) -> List[List[float]]:
    """Sponsor windows.

    1. start cue -> first end cue within promo_max_s (edges from the speech itself)
    2. end cue without a start cue: the read began at most end_cue_pad_before_s earlier
    3. brand-only clusters (>= N brand hits inside one window)
    """
    pause_s = r['pause_s']
    onsets = _onsets(words, pause_s)
    start_cues = [k for k in _find_all(r['promo_start_cues'], tokens, max_edits=1, fuzzy_min_len=14)
                  if words[k]['start'] >= content_start]
    end_cues = [k for k in _find_all(r['promo_end_cues'], tokens, max_edits=1, fuzzy_min_len=14)
                if words[k]['start'] >= content_start]
    brand_hits = [k for k in _brand_hits(tokens, r) if words[k]['start'] >= content_start]
    windows: List[List[float]] = []
    used_ends = set()

    def covered(t: float) -> bool:
        return any(a <= t <= b for a, b in windows)

    for k in start_cues:
        t0 = words[k]['start']
        if covered(t0):
            continue
        start = max(content_start, words[_sentence_start_index(words, k, pause_s)]['start'])
        cue = next((c for c in end_cues if words[c]['start'] > t0
                    and words[c]['start'] - t0 <= r['promo_max_s']), None)
        if cue is not None:
            end = _promo_end(words, cue, brand_hits, end_cues, pause_s)
            used_ends.add(cue)
        else:
            hits = [h for h in brand_hits if t0 <= words[h]['start'] <= t0 + 90.0]
            last = _sentence_end_index(words, hits[-1], pause_s) if hits else None
            end = (_next_onset_after(words, last, pause_s, 15.0) or words[last]['end'] + 1.5) \
                if last is not None else t0 + r['promo_fallback_len_s']
        windows.append([start, end])

    for cue in end_cues:
        te = words[cue]['start']
        if cue in used_ends or covered(te):
            continue
        end = _promo_end(words, cue, brand_hits, end_cues, pause_s)
        start = _snap_forward(onsets, te - r['end_cue_pad_before_s'], 5.0)
        windows.append([max(content_start, start), end])

    clusters: List[List[int]] = []
    for k in brand_hits:
        if clusters and words[k]['start'] - words[clusters[-1][0]]['start'] <= r['brand_cluster_window_s']:
            clusters[-1].append(k)
        else:
            clusters.append([k])
    for cluster in clusters:
        if len(cluster) < r['brand_cluster_hits']:
            continue
        first, last = cluster[0], cluster[-1]
        if covered(words[first]['start']):
            continue
        start = max(content_start, words[_sentence_start_index(words, first, pause_s)]['start']
                    - r['brand_pad_before_s'])
        windows.append([start, words[last]['end'] + r['brand_pad_after_s']])

    windows.sort()
    merged: List[List[float]] = []
    for start, end in windows:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def _find_outro(words: List[Dict], tokens: Sequence[str], r: Dict) -> Optional[float]:
    """Start of the episode's closing thanks (only the last stretch is
    searched, so a "terima kasih banyak" inside the conversation never
    qualifies). The closing rapid-fire Q&A before it stays allowed."""
    tail_start = words[-1]['end'] - r['outro_search_tail_s']
    hits = [k for k in _find_all(r['outro_anchors'], tokens, max_edits=1, fuzzy_min_len=14)
            if words[k]['start'] >= tail_start]
    if not hits:
        return None
    return words[_sentence_start_index(words, hits[0], r['pause_s'])]['start']


def _locate_highlights(words: List[Dict], tokens: Sequence[str], anchor_idx: int,
                       content_start: float, r: Dict) -> List[Dict]:
    """Montage lines (before the anchor) located in the body by 3-gram voting:
    the same audio is transcribed the same way, so a line quoted in the
    montage matches its body position almost exactly."""
    body_idx = next((k for k in range(anchor_idx, len(words)) if words[k]['start'] >= content_start), None)
    if body_idx is None:
        return []
    index: Dict[tuple, List[int]] = {}
    for k in range(body_idx, len(tokens) - 2):
        gram = tuple(tokens[k:k + 3])
        if all(gram):
            index.setdefault(gram, []).append(k)

    found: List[Dict] = []
    for i, j, _, _ in _sentences(words, r['sentence_gap_s']):
        if j > anchor_idx:
            break
        line = list(tokens[i:j])
        n = len(line)
        if sum(1 for t in line if t) < r['montage_min_words']:
            continue
        votes: Dict[int, int] = {}
        grams = 0
        for off in range(n - 2):
            gram = tuple(line[off:off + 3])
            if not all(gram):
                continue
            grams += 1
            for k in index.get(gram, ()):
                votes[k - off] = votes.get(k - off, 0) + 1
        if not grams or not votes:
            continue
        body_first, count = max(votes.items(), key=lambda kv: kv[1])
        if count < max(1, math.ceil(r['highlight_min_share'] * grams)):
            continue
        t = words[body_first]['start']
        if found and t - found[-1]['t'] <= r['highlight_merge_s']:
            continue
        found.append({'t': t, 'text': ' '.join(w['text'] for w in words[i:j])})
    return found


# ============================================================
# Masked transcript (LLM input)
# ============================================================

def _overlap(a: float, b: float, c: float, d: float) -> float:
    return max(0.0, min(b, d) - max(a, c))


def mask_transcript(transcript: Dict, cmap: Dict) -> Dict:
    """Transcript limited to the allowed zones, for the clip-selection prompt.
    Absolute times are kept. Falls back to the full transcript when masking
    would leave nothing (the LLM must never be starved)."""
    allowed = cmap.get('allowed') or []
    if not allowed:
        return transcript
    kept = []
    for seg in (transcript or {}).get('segments') or []:
        start, end = _to_float(seg.get('start')), _to_float(seg.get('end'))
        if start is None or end is None or end <= start:
            kept.append(seg)
            continue
        if any(_overlap(start, end, a, b) >= 0.5 * (end - start) for a, b in allowed):
            kept.append(seg)
    if not kept:
        return transcript
    return {**transcript, 'segments': kept}


# ============================================================
# Clip gate
# ============================================================

def gate_clips(clips: List[Dict], cmap: Dict, words: Optional[List[Dict]] = None,
               min_duration: float = 30.0, pause_s: float = 0.35,
               snap_lookahead_s: float = 3.0) -> List[Dict]:
    """Drop or shift clips that touch a forbidden zone.

    - starts before the intro anchor (montage) or in the intro: START moves to
      content_start
    - overlaps a sponsor window or the outro by more than the tolerance: keep
      the longer of "start after it" / "end before it"
    A moved clip must still be >= min_duration long, and one shifted out of the
    montage/intro must keep min_keep_ratio of its length, otherwise it is
    dropped. Every decision lands in clip['gate'];
    a clip that loses its cold open to a shift loses the cold open, not the clip.
    Survivors are renumbered 1..n in time order. No zones -> untouched input.
    """
    content_start = float(cmap.get('content_start') or 0.0)
    duration = float(cmap.get('duration') or 0.0)
    outro_start = cmap.get('outro_start')
    blocked = [(p, q, 'promo') for p, q in (cmap.get('promos') or [])]
    if outro_start is not None and duration > 0:
        blocked.append((float(outro_start), duration, 'outro'))
    anchor = cmap.get('intro_anchor')
    if content_start <= 0.0 and not blocked:
        return list(clips)

    onsets = _onsets(words, pause_s) if words else []
    tolerance = float(cmap.get('promo_overlap_tolerance_s') or 1.0)
    min_keep_ratio = float(cmap.get('min_keep_ratio') or 0.7)

    def hit_on(a: float, b: float):
        return next(((p, q, why) for p, q, why in blocked if _overlap(a, b, p, q) > tolerance), None)

    kept: List[Dict] = []
    for clip in clips:
        start, end = _to_float(clip.get('start')), _to_float(clip.get('end'))
        if start is None or end is None or start >= end:
            kept.append(clip)
            continue
        original = (start, end)
        new_start, reason = start, None

        if start < content_start - 0.01:
            reason = 'montage' if (anchor is not None and start < anchor) else 'intro'
            new_start = _snap_forward(onsets, content_start, snap_lookahead_s)

        for _ in range(3):                      # a clip may span more than one window
            hit = hit_on(new_start, end)
            if hit is None:
                break
            p, q, why = hit
            reason = why
            after_start = _snap_forward(onsets, q, snap_lookahead_s)
            if end - after_start >= p - new_start:
                new_start = after_start          # keep the tail: start after the window
            else:
                end = p                          # keep the head: end before the window

        length = end - new_start
        moved = new_start > start + 0.01 or end < original[1] - 0.01
        if moved:
            # A promo/outro shift lands on a natural speech edge (the onset after
            # the insert), so the tail only has to be long enough. A clip that
            # mostly sat in the montage/intro is dropped instead of kept as a stub.
            mostly_opening = reason in ('intro', 'montage') \
                and length < min_keep_ratio * (original[1] - original[0])
            if length < min_duration or mostly_opening:
                clip['gate'] = {'action': 'dropped', 'reason': reason, 'original': list(original)}
                continue
            clip['gate'] = {'action': 'shifted', 'reason': reason, 'original': list(original)}
            clip['start'], clip['end'], clip['duration'] = new_start, end, length
            cold = clip.get('cold_open')
            if cold and (cold['start'] < new_start or cold['end'] > end
                         or hit_on(cold['start'], cold['end']) is not None):
                clip.pop('cold_open', None)
        kept.append(clip)

    kept.sort(key=lambda c: _to_float(c.get('start')) or 0.0)
    for i, clip in enumerate(kept, 1):
        clip['clip_id'] = i
    return kept


# ============================================================
# Rank score
# ============================================================

def rank_clips(clips: List[Dict], cmap: Dict, viral_weight: float = 0.6,
               topic_weight: float = 0.4, highlight_bonus: float = 8.0) -> None:
    """Set clip['rank_score'] (0-100) = weighted viral / topic breadth, plus a
    bonus when the clip covers an editor-highlight moment. Falls back to the
    viral score when the LLM gave no topic breadth."""
    highlights = [h['t'] for h in (cmap.get('editor_highlights') or [])]
    for clip in clips:
        viral = _to_float(clip.get('viral_score'))
        if viral is None:
            quality = _to_float(clip.get('quality_score'))
            viral = quality * 100.0 if quality is not None else 0.0
        topic = _to_float(clip.get('topic_breadth'))
        score = viral if topic is None else viral_weight * viral + topic_weight * topic
        start, end = _to_float(clip.get('start')) or 0.0, _to_float(clip.get('end')) or 0.0
        clip['editor_highlight'] = any(start <= t <= end for t in highlights)
        if clip['editor_highlight']:
            score += highlight_bonus
        clip['rank_score'] = round(min(100.0, score), 1)


# ============================================================
# Head trim
# ============================================================

def trim_clip_heads(clips: List[Dict], words: List[Dict], rules: Optional[Dict] = None,
                    min_duration: float = 0.0) -> List[Dict]:
    """Move a clip's START past a leading run of filler / hand-over words
    ("ee", "mm", "iya, terima kasih", "oke") so the first spoken word carries
    content. Only those tokens are consumed and never more than
    head_trim_max_s; the END never moves and the clip stays at least
    min_duration long. A hand-over phrase is only consumed
    when what follows is a sentence start — "ya, benar itu penting" must not
    become "benar itu penting". The seconds removed land in clip['head_trimmed']."""
    r = {**DEFAULT_RULES, **(rules or {})}
    if not words:
        return clips
    tokens = [_token(w['text']) for w in words]
    fillers = set(r['filler_tokens'])
    handover = sorted(([t for t in _norm(p).split() if t] for p in r['handover_phrases']),
                      key=len, reverse=True)        # longest phrase first
    n = len(words)

    for clip in clips:
        start, end = _to_float(clip.get('start')), _to_float(clip.get('end'))
        if start is None:
            continue
        k = next((i for i in range(n) if words[i]['end'] > start), None)
        if k is None:
            continue
        first, used_phrase = k, False
        progressed = True
        while progressed and k < n:
            progressed = False
            while k < n and tokens[k] in fillers:
                k += 1
                progressed = True
            for phrase in handover:
                if list(tokens[k:k + len(phrase)]) == phrase:
                    k += len(phrase)
                    used_phrase = progressed = True
                    break
        if k == first or k >= n:
            continue
        if used_phrase and not _is_onset(words, k, r['pause_s']):
            continue
        new_start = words[k]['start']
        if not (start < new_start <= start + r['head_trim_max_s']):
            continue
        if end is not None and (new_start >= end or end - new_start < min_duration):
            continue
        clip['head_trimmed'] = round(new_start - start, 2)
        clip['start'] = new_start
        if end is not None:
            clip['duration'] = end - new_start
    return clips
