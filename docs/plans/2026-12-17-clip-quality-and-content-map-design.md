# Clip Quality and Content Map — Design Plan

> **Date:** 2026-12-17
> **Status:** Proposed — not implemented. Nothing in this document has been built yet.
> **Scope:** VPS pipeline (`vps/`), Suara Berkelas podcast → Obrolan GenZi (YouTube via Tebar).
> **Language:** English, per `docs/` convention. A summary was given to the owner in Indonesian.

## 1) Context

The pipeline publishes 3 Shorts/day. Five clean clips published on 15–16 Dec got
1,215–1,649 views each; one clip that contained a 33-second sponsor insert got 115.
Frame-by-frame review of real output shows the opening is the weakest part: a 2.5 s
blurred hook card with synthetic voice, then teaser tail, a black frame, and podcast
greetings before any content.

Three evidence streams were combined for this plan:

1. Frame-level analysis of two high-performing Shorts (a Dr. Tirta clip channel
   video with 1.48 M views on a 4.4 K-subscriber channel, and a Raditya Dika short).
2. Measurements of 8 real pipeline outputs and the channel's own Tebar history (272 posts).
3. Transcript mapping of the 6 published clips onto 5 Suara Berkelas episodes.

## 2) Evidence

### 2.1 What the benchmark Shorts do

| Aspect | Dr. Tirta clip (1.48 M views) | Raditya Dika (334 K views) |
|---|---|---|
| Channel size | 4,430 subs | 12 M subs |
| First spoken word | 0.44 s (the punchline) | 1.7 s (greeting) |
| On-screen hook | 5-word question sticker, gone before 1 s | none |
| Structure | closing punchline moved to the front; ending kept → loops | contiguous performance |
| Host question | removed (14 s), replaced by the sticker | n/a |
| Picture | static centre crop + added punch-ins every 3–5 s | multi-cam, 3–5 cuts/min |
| Pauses ≥ 0.7 s | 5% of runtime | 0% |
| Loudness | −10.5 LUFS | −20.8 LUFS |
| Like rate | 1.95% | 2.63% |

Control check on the Dr. Tirta channel: 4 sibling clips use the **identical**
technique (sticker at frame 0, cold-open punchline, loop, crop) and sit at
1.1 K–38 K views. The channel's other 44 shorts have a median of ~6.5 K views.
Technique is the channel's constant; the outlier differed by **topic** (a question
everyone applies to themselves) and by a sticker phrased as the viewer's own question.
Top clips of that channel cluster on eating/fasting.

### 2.2 What the pipeline produces today (8 real outputs)

| Measurement | Real outputs | Benchmark #1 |
|---|---|---|
| Opening | 2.5 s blurred card + TTS quote; teaser tail at 3–4.5 s; ~1 s black frame; greetings from 6 s; hook sentence spoken at ~25 s ("Cucu Habibie") | punchline at 0.44 s |
| Pauses ≥ 0.7 s | 8–17% of runtime (5.0–12.4 s per clip) | 5% |
| Pauses ≥ 0.4 s | 14–24% | 14% (short breaths are normal) |
| Integrated loudness | −16.9 to −19.7 LUFS (target −16) | −10.5 LUFS |
| Wide-shot "thin strip" | 20–25% of duration in some clips | none |
| Captions | ASR word chunks, uppercase; e.g. hook text `"NAMAKU SELALU KUTULUS NADIA H. TIKTOK"` | human-made captions from the source |
| Duration | 44.7–91.8 s | 119 s |

Short breaths (0.4–0.7 s) are not a problem — the benchmark has them. Only long
pauses differ, so pause trimming must target gaps ≥ 0.7 s.

### 2.3 Where the 6 published clips came from

| Clip (views) | Episode | Source range | Zone |
|---|---|---|---|
| Cucu Pertama Habibie… (1,226) | Berdamai dengan Diri | 01:16–02:43 | **intro**: 21 s before content starts |
| Worst advice… (115) | Terluka Karena Asumsi | 16:53–18:13 | **sponsor insert**: ~34 s |
| Nasihat keuangan terburuk (1,305) | Jebakan Melekat Pada Uang | 72:19–73:44 | clean (closing rapid-fire Q&A) |
| Kata Mama Setelah Amputasi (1,673) | Kenapa Kita Mudah Nyerah | 45:50–47:19 | clean; covers an editor-highlight moment (46:18) |
| Alasan Pasangan Milih Aku (1,349) | Kenapa Kita Mudah Nyerah | 49:09–49:54 | clean |
| Satu kalimat yang mengubah hidupku (1,527) | Terluka Karena Asumsi | 60:54–61:58 | clean |

- 2 of 6 clips came from non-content zones. The sponsor clip got 91% fewer views
  than its siblings.
- The final filename `clip_NN` is a **score rank** (`job_flow.py:1161-1163`), so
  `clip_01` = highest-scored clip. The highest-scored clip kept being the episode
  opening, because the montage consists of punchy highlight lines.
- Only 1 of 6 clips covers a moment the episode's own editor chose for the montage.
  That clip is the best performer of the batch (single data point — suggestive, not proof).

### 2.4 Episode structure (consistent across 5 episodes)

| Episode | Duration | Intro anchor | Content starts | Sponsor inserts |
|---|---|---|---|---|
| Kenapa Kita Mudah Nyerah (`37If9bMcyoU`) | 70:30 | 01:15 | 01:57 | 25:04–26:02, 55:16–56:14 |
| Berdamai dengan Diri (`E0LtgfrbgPQ`) | 62:09 | 00:58 | 01:36 | 16:23–17:19, 50:50–51:47 |
| Orang Di Sekitar Meragukan Mimpimu (`M9Oa8ewYz8U`) | 60:19 | 01:17 | 01:53 | 25:17–26:12, 51:20–52:15 |
| Terluka Karena Asumsi (`OkgfDjJJGUg`) | 110:01 | 01:21 | 02:03 | 16:50–17:28, 78:03–78:41 |
| Jebakan Melekat Pada Uang (`yPjrKhuwK2U`) | 75:03 | 01:06 | 01:49 | 47:45–48:43 |

Zone order inside an episode:

1. **Montage** 0:00–~1:10 — highlight lines. Not content, but a list of the
   editor's own highlights.
2. **Intro** — anchor phrase *"sebelum kita mulai episode hari ini"*, subscribe
   reminder, *"Halo semuanya, kembali lagi di podcast Suara Berkelas"*, guest intro,
   guest thanks.
3. **Body** — the first real question follows immediately and is usually well framed.
4. **Sponsor inserts** — 9 found across the 5 episodes (1–2 each, 33–55 s).
   Opener: *"Terima kasih sudah menonton sampai di menit ini"* (or
   *"Halo semuanya, aku membawa berita baik"*). Closer: *"Sampai jumpa di sana."*
   Brands: `kreatifberkelas.com`, *voucher code KREATIF*, *tiket berkelas*.
   The conversation resumes mid-flow right after the closer.
5. **Audience Q&A** — *"Tiga pertanyaan dari teman-teman Suara Berkelas … dari <username>"*.
6. **Closing rapid-fire question** — e.g. *"the worst advice yang pernah terima?"*

Montage lines can be traced back to their body position (3-gram alignment, same
audio → same ASR words). Editor-highlight moments located per episode: 3–5.

Detector validation on these transcripts:
- Content start: **5/5** within ~2 s of the manual reading.
- Sponsor inserts: previous prototype found 2 of 9; anchor-based v2 finds **9 of 9**
  (window end currently overshoots ~3–4 s into the resumed conversation — pad to tune).

### 2.5 Own-channel numbers (Tebar history)

| Period | n | Median views | ≥ 1 K | Like rate | Median comments |
|---|---|---|---|---|---|
| Jan–Jun 2026 | 266 | 560 | 12% | — | — |
| Mar–Jun 2026 | 146 | 719 | 15% | 1.19% | 0 |
| Dec 2026 (5 clean clips, day 1–2) | 5 | 1,349 | 100% | 1.2% | 0 |

- Benchmark like rates are 1.95% and 2.63%; the channel sits at ~1.2%.
- Old top clips are money / scandal / health topics with well-known names
  ("Dikasih 2 Miliar Malah Miskin?" 12.8 K; "Skandal Dana Pendidikan 20% APBN" 5.9 K).
- Title shape is weakly related to views (question titles median 778 vs 700, n=26).
- `average_view_duration` / `average_view_percentage` exist in the Tebar schema but
  are null for all 272 posts. Until they populate, retention must come from Studio.
- Nothing in the repo fetches post-publish metrics (`vps/retention.py` is a disk cleaner).

### 2.6 Root causes in code

| Symptom | Cause | Location |
|---|---|---|
| Opening block wins the score | montage + intro text is sent to the LLM like any other content | `core/ai_clip_detector.py:539-574` |
| Sponsor inside a clip | no code-level rule; only prompt text | `job_flow.py:531-556` |
| Clip starts on filler | START snap only moves backward (max 3 s) | `job_flow.py:387-503` |
| Blurred card + synthetic voice | cover generated unconditionally; no flag | `job_flow.py:824`, `core/hook_cover_generator.py:59` |
| Thin-strip wide shots | one sample with ≥ 2 faces flips the whole shot to "fill"; crop width fixed at 608 px; face size never recorded | `reframe/hybrid_reframer.py:24-43`, `reframe/face_sampler.py:73-77` |
| Loudness undershoot | single-pass `loudnorm` (dynamic mode) | `core/clip_composer.py:302-315` |
| Captions would desync if the clip is cut | ASS timings are rebased to a single clip start | `core/caption_generator.py:187-191` |
| No reordering possible | a clip is exactly one `{start, end}` window | extraction `core/clip_extractor.py:105` |
| Extra LLM fields dropped | `_parse_response` builds an explicit dict | `core/ai_clip_detector.py:756-782` |
| Metadata loses hook fields | `build_final_clip_metadata` whitelists keys | `core/pipeline_helpers.py:349-368` |
| No metrics | no insights endpoint implemented | `agent/src/tebar_client.py` |

## 3) Goals and success metrics

| Metric | Baseline | Target |
|---|---|---|
| Clips overlapping intro or sponsor zones | 2 of 6 | 0 (enforced by gate + test) |
| First meaningful spoken word | 3–6 s (hook sentence at ~25 s) | ≤ 1.0 s |
| Long pauses (≥ 0.7 s) | 8–17% of runtime | ≤ 5% |
| Integrated loudness | −16.9 … −19.7 LUFS | −14 ± 1 LUFS on 100% of outputs |
| "Fill" (thin strip) share per clip | up to 25% | ≤ 10% |
| Black frames ≥ 0.3 s inside a clip | observed | 0 |
| Median day-7 views per clean clip | ~1,350 (day 2) | ≥ 3,000 within 6 weeks |
| Like rate | ~1.2% | ≥ 1.8% |

Targets are hypotheses to be tested, not commitments; §8 defines how they are measured.

## 4) Scope

**In:** content-zone detection and clip gating; moment selection and scoring; opening
structure (cold open, topic sticker, hook cover off); head and pause trimming; two-pass
loudness; wide-shot and punch-in reframing; caption text hygiene; title template;
post-publish metrics store and experiment framework.

**Out (follow-ups):** enabling the TikTok target; the second (English) pipeline;
comment seeding; custom thumbnails. The rule-pack design (§5.1) is meant to be reusable
for a second source channel.

## 5) Design

### 5.1 Content map — where clipping may start

New pure module `vps/content_map.py` (no I/O) plus a per-channel rule pack.

```
build_content_map(transcript, rules) -> {
  "intro_anchor": float | None,
  "content_start": float,            # first real sentence after the guest's thanks
  "promos": [[start, end], ...],     # padded sponsor windows
  "editor_highlights": [{"t": float, "text": str}],
  "allowed": [[start, end], ...],    # [content_start, duration] minus promos
  "source": "rules" | "llm" | "default"
}
```

Rules (validated on 5 episodes, see §2.4), stored in `vps/config/sources/suara_berkelas.json`:

- Intro anchors: `sebelum kita mulai`, `belum subscribe`, `kembali lagi di podcast`, `selamat menonton`.
  `content_start` = first sentence after the guest's thanks that has ≥ 6 words and no greeting word.
- Promo openers: `sudah menonton sampai di menit ini`, `membawa berita baik`,
  `kabar baiknya di akhir tahun`, `voucher code`, `kode voucher`, `kode promo`,
  `didukung oleh`, `sponsor episode ini`. Closers: `sampai jumpa di sana`, `aku ulangi`.
  Window = opener − 4 s … closer + 2.5 s; unclosed window falls back to opener … opener + 60 s; max 120 s.
- Brands as a secondary signal (≥ 3 hits within 40 s): `berkelas.com`, `kreatif berkelas`, `tiket berkelas`.

Robustness:

- Fuzzy anchor matching (token edit distance ≤ 1, or a 3-gram partial) so a Whisper
  misspelling does not disable the map. The subtitle-first path is the common case.
- **LLM fallback** for `content_start` when no anchor matches: one small call on the
  first 4 minutes of transcript, JSON answer. If that fails too: conservative default
  `content_start = 150 s` (max observed 123 s + margin) and a warning.
- **LLM verify** for low-confidence promo windows (brand hits without an opener):
  send only the candidate ± 60 s, ask "is this a sponsor/CTA insert?".
- Editor highlights: montage sentences (before the anchor) aligned to the body by
  3-gram voting; keep matches covering ≥ 80% of the sentence; merge matches within 12 s.

Persistence: `temp/<job>/content_map.json`, written right after `get_transcript`
(`job_flow.py:1051`), next to `transcript.json`. One summary log line per job.

### 5.2 Clip gate

New pure function `gate_clips(clips, content_map, cfg)` applied inside the `detect_clips`
wrapper **after** `_snap_clip_boundaries` and **before** `clips.json` is written
(`job_flow.py:547-555`). Every decision is recorded in `clip['gate']` and logged.

| Situation | Action |
|---|---|
| clip starts before the intro anchor (montage) | drop — `dropped:montage` |
| clip starts in the intro zone | move START to `content_start`, snapped to a sentence onset; drop if remainder < MIN duration — `shifted:intro` |
| overlaps a promo window by > 1.0 s | try moving START to the promo end + sentence onset if the remainder is ≥ MIN duration **and** ≥ 70% of the original length; otherwise drop — `shifted:promo` / `dropped:promo` |
| fewer than `AI_CLIP_MIN_COUNT` clips survive | log a warning and surface it in the daily skill report; do **not** backfill |

A clip is never allowed to start before `content_start`.

### 5.3 Moment selection

**Masked transcript.** `_format_transcript` receives only allowed segments, plus a
short header: `CONTENT STARTS 01:57. SPONSOR WINDOWS: [25:04-26:02, …]. EDITOR
HIGHLIGHTS (prefer moments containing these lines): "…" @14:55, …`. This removes the
opening block's unfair score advantage and turns the montage into a positive prior.

**Prompt changes** (`ai_clip_detector.py:446-503`, Indonesian and English variants):

- Replace "Q&A lengkap: pertanyaan [H] + jawaban [G] utuh" with a minimum-context rule:
  include the host question only if it is ≤ 8 s; otherwise start at the answer and
  supply the question as `question_text`.
- Never select greetings, subscribe reminders, sponsor inserts, username read-outs.
- The clip's **first sentence must stand alone**; the **last sentence should pay off**
  the first (so the clip loops).
- Closing rapid-fire answers and audience Q&A are high-value, self-contained moments.
- New output fields per clip: `topic_breadth` (0–100: how many viewers apply this to
  their own life), `cold_open` `{start, end, text}` (3–8 s, inside the clip, sentence-
  aligned, the single strongest self-contained line — usually the payoff),
  `question_text` (≤ 6 words, the viewer's own question), `keywords` (≤ 3).
- Keep `CAMPAIGN_CLIP_RULES` unchanged.

**Scoring.** `viral_score` stays the mean of the three existing dimensions (so history
stays comparable). Add `rank_score` used only for ordering and scheduling:
`rank_score = 0.60 × viral_score + 0.40 × topic_breadth + 8 if editor_highlight`.
Weights live in `config.py` (`VIRAL_WEIGHTS_SHORTS`).

**Counts.** `AI_CLIP_MIN_COUNT` 8 → 3, `AI_CLIP_MAX_COUNT` 25 → 8, `AI_CLIP_TARGET_RATIO`
4 → 10. The scheduler publishes ≤ 2 clips per episode per day and 3 per day; 3–6 good
clips per episode is the right supply. Ranking within an episode is relative; the
absolute threshold (75) is non-binding today because LLM scores cluster at 85–92.

**Parser.** Extend the explicit dict in `_parse_response` (`ai_clip_detector.py:756-782`)
with the new fields, with validation (`cold_open` must lie inside the clip and outside
every promo window; else drop the field, not the clip).

### 5.4 Opening — timeline, cold open, topic sticker

A clip stops being one window and becomes an ordered list of source spans:

```
clip["timeline"] = [
  {"src_start": 941.20, "src_end": 947.90, "role": "cold_open", "zoom": 1.0},
  {"src_start": 876.40, "src_end": 902.10, "role": "body", "zoom": 1.0},
  ...
]
```

One mechanism then serves three needs: reordering (cold open), cutting (pause trim),
and splicing (a sponsor in the middle of a clip).

- New pure module `vps/core/timeline.py`: `build_timeline(clip, transcript, cfg)`,
  `map_time(t_src) -> t_out`, `output_duration()`.
- `start` / `end` stay on the clip for metadata, dedupe and history; they describe the body.
- Cold-open choice: the validated LLM `cold_open`; fallback = the last sentence of the
  clip if it is ≥ 3 s; otherwise no cold open (clip stays contiguous).
- The payoff stays at the end, so the clip ends on the same line it opens with → loop.

**Render** (`reframe/hybrid_reframer.py`, `job_flow.py:719-754`):

- Shots are detected once on the raw clip and intersected with each span.
- Video chain: per span, the existing per-shot `trim → crop/fill → scale` blocks.
- Audio chain (new): per span `atrim=start=..:end=..,asetpts=PTS-STARTPTS`, then
  `concat=n=N:v=0:a=1`. Today audio is passed through untouched, which is only valid
  for a contiguous clip.
- Spans are joined with a hard cut (no xfade between spans).

**Captions** (`core/caption_generator.py`): `generate_captions` takes the timeline and
rebases each word through `map_time`, so captions cover the cold open and follow every cut.

**Topic sticker.** `question_text` rendered as an ASS event: opaque box (`BorderStyle=3`),
white box, dark bold text (Poppins-Black, already shipped), upper-middle of the frame
(≈ 28% from top, clear of platform UI), visible from 0 to ~1.0 s with a 0.2 s fade-out.
Burned in the same libass pass as captions — no extra ffmpeg step. Frame 0 therefore
doubles as the Shorts thumbnail.

**Hook cover default off.** `HOOK_COVER_ENABLED = _env_flag("VPS_HOOK_COVER", "0")`.
`generate_cover` (`job_flow.py:824`) is skipped when off; `compose_clip` already works
with `hook_cover_path=None`. The TTS voice leaves the default path.

**Frame-0 check.** The first frame must contain a face and must not be black. If it
fails, the cold-open start moves forward to the next sentence onset (max 1.5 s).

### 5.5 Pacing

- **Head trim** (forward snap): new pure step after the gate. If the clip's first words
  are filler or hand-over (`ee`, `mm`, `uh`, `halo`, `terima kasih`, `oke`, `iya`, `nah`,
  repeated `kalau`/`jadi`), move START forward to the first content-bearing sentence
  onset, max 8 s, never below MIN duration. Existing invariants in
  `_snap_clip_boundaries` are untouched.
- **Pause trim** (off by default, enabled by experiment): gaps ≥ 0.7 s between
  consecutive words are shortened to 0.35 s; gaps of 0.4–0.7 s are left alone.
  Minimum kept span 1.2 s; at most 25% of the clip may be removed. Implemented as
  extra timeline spans, so captions and audio follow automatically. Each resulting
  jump cut is masked by alternating the zoom level of the neighbouring spans.

### 5.6 Sound

`_normalize_audio` (`core/clip_composer.py:302-315`) becomes two-pass `loudnorm`:
pass 1 measures (`print_format=json`), pass 2 applies with `measured_*`, target −14 LUFS,
true peak −1.5 dBTP, LRA 9, followed by `aresample=48000`. If normalization fails the
clip is marked `audio_normalized: false` and excluded from upload instead of shipping
silently (today `_copy_video` can ship un-normalized audio).

### 5.7 Picture

- `face_sampler` records face size (`w`, `h` ratios) next to `cx`.
- "Fill" only when ≥ 2 faces are present in ≥ 30% of a shot's samples **and** the faces
  span more than 1.15× the crop width. Otherwise crop between the faces. A single
  two-face frame no longer flips a whole shot to the thin strip.
- Wide single-face shots: crop width adapts down from 608 px so the face height lands
  around 18–22% of the frame, capped at 1.6× (softness limit on a 1080p source).
- Punch-ins (off by default, enabled by experiment): on shots longer than 4.5 s with one
  face and no camera movement, alternate zoom 1.0 ↔ 1.25 every 3–5 s.

### 5.8 Caption hygiene

- Filler tokens (`ee`, `mm`, `uh`) are dropped from caption text only; audio is untouched.
- Proper-noun corrections and `keywords` come from the existing metadata LLM call
  (no extra call): guest names are fixed before burning; up to 3 keywords are colored
  yellow like numbers already are.
- No syllable splitting (declared in config but never implemented — leave as is).

### 5.9 Metadata

- Title: `≤ 45 characters, everyday language, the sentence a viewer would search`,
  question form allowed; template `<hook or question> | <guest name>`.
- Tags: `#shorts #podcast #<topic> #<guest>`. Description: 1–2 sentences + credit to
  the episode with its timestamp.
- Reason for ≤ 45 characters: the old top-15 clips are all ≤ ~35 characters before
  hashtags, and titles of ≥ 60 characters appear only in Jan–Feb 2026, when views were
  near zero.

### 5.10 Feedback loop and experiments

- `tebar_client` gains three **GET-only** methods: `get_account_insights`,
  `get_post_insights`, `get_history`. The single-HTTP-path rule in `LLM.md` applies.
- New `agent/src/metrics_puller.py` + `run_metrics_pull.py`, cron 09:05 WIB (before the
  11:00 scheduling decision). Writes `agent-data/metrics/clips.jsonl` (append snapshots)
  and `metrics_latest.json`. Read-only; a failure never blocks scheduling.
- Join key: Tebar post id ↔ clip file ↔ job/episode ↔ zone flags, hook type, duration,
  cold-open length, pause seconds removed, experiment arm. `build_final_clip_metadata`
  (`core/pipeline_helpers.py:349-368`) and `summary.json` gain these fields so the
  upload log can carry them.
- Dashboard: a clips table with day-1 / day-7 views, like rate, average view percentage
  when Tebar populates it, and the experiment arm.
- Experiment assignment: hash of clip key → arm, configured in
  `agent/config/experiments.json`, recorded in the metrics row.

## 6) Implementation plan

Each task is behind a flag (`_env_flag`, `vps/config.py:100`), lands with tests, and
gets a `CHANGELOG.md` Unreleased entry. Order is deliberate: stop the bleeding first,
then the opening, then polish, then selection tuning.

### Phase 1 — Stop clipping non-content (P0)

| ID | Task | Files | Flag |
|---|---|---|---|
| 1.1 | `content_map.py`: `build_content_map`, `gate_clips`, `mask_transcript`, `montage_highlights` (pure) | `vps/content_map.py` (new) | — |
| 1.2 | Suara Berkelas rule pack + loader | `vps/config/sources/suara_berkelas.json` (new), `vps/config.py` | — |
| 1.3 | Build the map after transcription; save `content_map.json` | `vps/job_flow.py:1051` | `VPS_CONTENT_MAP` (1) |
| 1.4 | Gate after snap, before `clips.json` | `vps/job_flow.py:547-555` | `VPS_CLIP_GATE` (1) |
| 1.5 | Masked transcript + structure header to the LLM | `vps/core/ai_clip_detector.py:539-574` | `VPS_MASK_TRANSCRIPT` (1) |
| 1.6 | LLM fallback for `content_start`; LLM verify for promo windows | `vps/content_map.py`, `vps/core/ai_clip_detector.py` | `VPS_CONTENT_MAP_LLM` (1) |
| 1.7 | Daily skill reports `dropped:*` counts and a low-clip warning | `vps/skills/hermes-daily-channel-clips/SKILL.md` | — |

### Phase 2 — Opening (P0)

| ID | Task | Files | Flag |
|---|---|---|---|
| 2.1 | Timeline model and helpers (pure) | `vps/core/timeline.py` (new) | — |
| 2.2 | New LLM fields: `topic_breadth`, `cold_open`, `question_text`, `keywords`; validation in parser | `vps/core/ai_clip_detector.py:446-537, 756-782` | — |
| 2.3 | Spans in the reframe graph: video trims + audio `atrim`/`concat`; hard cuts | `vps/reframe/hybrid_reframer.py:58-98`, `vps/job_flow.py:719-754` | `VPS_COLD_OPEN` (0 → 1 after regression) |
| 2.4 | Captions on the timeline (`map_time`) | `vps/core/caption_generator.py:85-96, 187-191` | follows 2.3 |
| 2.5 | Topic sticker as an ASS event | `vps/core/caption_generator.py`, `vps/config.py` | `VPS_TOPIC_STICKER` (1) |
| 2.6 | Hook cover off by default | `vps/job_flow.py:824, 904`, `vps/config.py` | `VPS_HOOK_COVER` (0) |
| 2.7 | Frame-0 check (face present, not black) | `vps/job_flow.py` (post-reframe) | `VPS_FRAME0_CHECK` (1) |
| 2.8 | Head trim (forward snap) | `vps/job_flow.py` (after gate) | `VPS_HEAD_TRIM` (1) |

### Phase 3 — Polish (P1)

| ID | Task | Files | Flag |
|---|---|---|---|
| 3.1 | Two-pass loudnorm, −14 LUFS; mark failures | `vps/core/clip_composer.py:302-315` | `VPS_LOUDNORM_TWO_PASS` (1) |
| 3.2 | Face size in sampler; fill rule; adaptive crop | `vps/reframe/face_sampler.py:73-77`, `vps/reframe/hybrid_reframer.py:24-43` | `VPS_WIDE_SHOT_FIX` (1) |
| 3.3 | Pause trim with jump-cut masking | `vps/core/timeline.py`, `vps/job_flow.py` | `VPS_PAUSE_TRIM` (0) |
| 3.4 | Punch-in rhythm | `vps/reframe/hybrid_reframer.py` | `VPS_PUNCH_IN` (0) |
| 3.5 | Caption hygiene: filler drop, name fixes, keyword color | `vps/core/caption_generator.py:303-400` | `VPS_CAPTION_HYGIENE` (1) |
| 3.6 | Output QC: duration vs timeline ± 0.25 s, no black ≥ 0.3 s, loudness −14 ± 1; failed clips excluded from upload | `vps/core/clip_composer.py`, `vps/agent/src/result_picker.py` | `VPS_OUTPUT_QC` (1) |

### Phase 4 — Moment selection and metadata (P1)

| ID | Task | Files | Flag |
|---|---|---|---|
| 4.1 | Prompt: minimum context, standalone first sentence, loop, no greeting/sponsor/username | `vps/core/ai_clip_detector.py:446-503` | — |
| 4.2 | `rank_score` with `topic_breadth` and editor-highlight bonus | `vps/core/ai_clip_detector.py`, `vps/config.py` | `VPS_TOPIC_SCORE` (0 → experiment) |
| 4.3 | Counts: MIN 3, MAX 8, ratio 10 | `vps/config.py:162-164` | — |
| 4.4 | Title template and tag rule | `vps/metadata_gen.py:34-57` | — |
| 4.5 | Pass new fields through final metadata and `summary.json` | `vps/core/pipeline_helpers.py:349-368`, `vps/job_flow.py:154-187` | — |

### Phase 5 — Feedback loop (P0 for measurement)

| ID | Task | Files | Flag |
|---|---|---|---|
| 5.1 | GET-only insights methods | `vps/agent/src/tebar_client.py` | — |
| 5.2 | Metrics puller + cron entry | `vps/agent/src/metrics_puller.py`, `vps/agent/run_metrics_pull.py` (new) | — |
| 5.3 | Dashboard clips table + CSV export | `vps/dashboard_service.py`, `vps/dashboard.html` | — |
| 5.4 | Experiment assignment and logging | `vps/agent/src/tebar_scheduler.py`, `vps/agent/config/experiments.json` (new) | — |

**Rollout order:** 5.1–5.2 and Phase 1 together (they are independent of rendering), then
Phase 2 behind `VPS_COLD_OPEN=0` until the regression run passes, then Phase 3, then
Phase 4. Phase 1 + 5 can ship the same day; nothing after Phase 1 should ship before
metrics are being stored.

**Regression set.** Re-run the pipeline without upload on the 5 known episodes and diff
against §2.3. Expected after Phase 2: 0 zone violations, first word ≤ 1.0 s on every
clip, no black frames, and at least 3 clips per episode covering an editor highlight.

## 7) Test checklist

All tests are hermetic (no network, no LLM key, no real ffmpeg), per `vps/conftest.py`.

- [ ] `test_content_map.py` — on fixtures from the 5 episodes: `content_start` within ± 3 s
      of the manual labels; 9/9 promo windows; anchor miss → LLM fallback → default 150 s.
- [ ] `test_clip_gate.py` — each row of §5.2; MIN-duration edge; disjointness preserved;
      `gate` field and log reason present; never starts before `content_start`.
- [ ] `test_mask_transcript.py` — montage/intro/promo segments absent from the prompt;
      header contains structure and editor highlights; no-op when the map is empty.
- [ ] `test_ai_clip_detector.py` — new fields parsed and validated; `cold_open` outside
      the clip or inside a promo is dropped, not the clip.
- [ ] `test_timeline.py` — `map_time` for cold open, pause trim, splice; duration sum.
- [ ] `test_hybrid_reframer.py` — filter graph string with spans (audio `atrim`/`concat`,
      hard cut); fill rule thresholds; adaptive crop bounds.
- [ ] `test_caption_timeline.py` — ASS events rebased through the timeline; sticker event
      present at 0–1.0 s; filler tokens removed.
- [ ] `test_clip_composer.py` — two-pass loudnorm command shape; failure marks the clip.
- [ ] `test_boundary_snap.py` — unchanged (existing invariants still hold).
- [ ] `test_tebar_client.py` / `test_scheduler` — insights methods are GET-only; metrics
      puller failure does not block scheduling; experiment arm recorded.
- [ ] Full suite: `cd vps && python -m pytest tests/ -v` stays green; count updated in `TESTING.md`.
- [ ] Live evidence on the regression set recorded in `vps/TESTING.md`.

Fixtures: compact word lists (time, text) for the first 4 minutes, each promo ± 60 s and
the last 3 minutes of each of the 5 episodes, stored under `vps/tests/fixtures/sb_zones/`.

## 8) Experiment and measurement plan

One variable at a time; ≥ 21 clips per arm (one week at 3/day); decision on day-7 views
and like rate; average-view percentage added when Tebar populates it. Until then the
owner supplies Studio's "viewed vs swiped away" per clip.

| Week | Variable | Arms | Primary metric |
|---|---|---|---|
| 1 | Opening | cold open + sticker vs. current hook card | day-7 views, swipe-away |
| 2 | Pause trim | on vs. off | average percentage viewed |
| 3 | Duration | 30–50 s vs. 50–90 s | day-7 views |
| 4 | Topic weighting | `rank_score` with vs. without `topic_breadth` | day-7 views |

Decision rules: adopt an arm when its median day-7 views is ≥ 1.3× the other arm; keep
both running when the difference is smaller; revert when worse. Volume is raised only
after the median day-7 views per clip is ≥ 10 K (unchanged from the earlier strategy).

## 9) Risks and mitigation

| Risk | Mitigation |
|---|---|
| Whisper misspells the intro anchor (subtitle-less episodes) | fuzzy matching, LLM fallback, conservative 150 s default with warning |
| New sponsor wording not in the rule pack | opener/closer anchors are wording-independent of the brand; LLM verify; gate also drops any clip the parser flags |
| Cold open confuses without context | only sentence-aligned, LLM-flagged standalone lines; week-1 experiment decides |
| Captions desync after cuts | the timeline is the single source of truth for video, audio and captions; duration QC ± 0.25 s |
| Jump cuts look cheap | zoom alternation on every cut; pause trim off by default until measured |
| Punch-ins soften the image | cap 1.25×; source gate already requires ≥ 1080p short side |
| Fewer clips per episode | intended; 3–6 per episode covers the 3/day cadance; low count is reported, never backfilled |
| Tebar API instability (the `plan_required` incident) | metrics pull is GET-only and non-blocking; scheduler untouched |
| Scheduler expects today's schema | changes to `final_clips.json` / `summary.json` are additive only |
| Extra LLM latency | new fields ride the existing selection call; only the fallback adds a call |

## 10) Decisions needed from the owner

1. **Remove the synthetic-voice hook card from the default path?** Recommended: yes
   (replace with cold open + sticker); keep it as the control arm in week 1.
2. **Minimum clips per episode 3 instead of a forced 8?** Recommended: yes.
3. **Pause trim and punch-ins stay off until measured?** Recommended: yes.
4. **Who provides Studio retention screenshots** until Tebar's average-view fields populate?
5. **Title length cap at 45 characters?** Recommended: yes.

## 11) Definition of done

- No published clip overlaps an intro or sponsor zone (gate + test + log audit).
- Every output starts with a spoken line within 1.0 s and has no black frame.
- Loudness of every output is −14 ± 1 LUFS (QC step).
- Metrics are stored per clip daily and visible in the dashboard.
- Full test suite green; `CHANGELOG.md`, `TESTING.md` and `LLM.md` updated.
- Week-1 experiment has a recorded result.

## Appendix — validation artifacts

All analysis files are temporary and outside the repo (`/tmp/...`); the numbers above
are the record. To rebuild fixtures, fetch Indonesian auto-subs (json3) for the five
episode IDs in §2.4.

Detector v2 used for validation: `zones_v2.py` (intro anchors, thanks → first real
sentence, promo openers/closers with padding). Clip-to-episode mapping: 3-gram offset
voting between each published clip's auto-subs and the episode transcripts.
