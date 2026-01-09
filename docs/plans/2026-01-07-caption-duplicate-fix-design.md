# Caption Duplicate Text Bug - Design Document

**Date:** 2026-01-07
**Status:** Approved for Implementation
**Priority:** High

## Problem Statement

CapCut-style captions display duplicate text where highlighted words appear on separate lines instead of inline highlighting.

### Observed Behavior
- Word "sebenarnya" appears twice: once in main text and once highlighted below
- Creates visual clutter and breaks the single-line caption design
- Screenshot: `bug-caption.png`

### Root Cause
The `_generate_capcut_events()` method in `services/caption_generator.py` creates overlapping dialogue events:
1. Each word gets its own separate event
2. Events use invisible alpha tags (`{\\alpha&HFF&}`) for previous words
3. Multiple events render simultaneously, causing duplicate text display

## Solution Design

### Approach: ASS Karaoke Tags (`\k`)

Replace the multi-event approach with single events using ASS karaoke tags for sequential word highlighting.

### Technical Changes

**File:** `services/caption_generator.py`
**Method:** `_generate_capcut_events()` (lines 229-279)

#### Before (Current - Flawed)
```python
for i, word_data in enumerate(group):
    parts = [
        "{\\alpha&HFF&}" + prefix_text,      # Invisible
        word,                                    # Yellow
        "{\\alpha&H00&\\c&HFFFFFF&}" + suffix_text  # White
    ]
    highlight_text = ' '.join(parts)

    events.append({
        'layer': 1,
        'start': word_start,
        'end': word_end,
        'style': 'Highlight',
        'text': highlight_text
    })
# Creates N events per word group (N = number of words)
```

#### After (Fixed)
```python
for group in groups:
    text_parts = []

    for i, word_data in enumerate(group):
        word = word_data['word']
        word_end = word_data['end']

        # Cumulative timing from group start
        elapsed = word_end - group_start
        duration_cs = int(elapsed * 100)

        if i == 0:
            text_parts.append(f"\\k{duration_cs}{word}")
        else:
            text_parts.append(f" \\k{duration_cs}{word}")

    karaoke_text = ''.join(text_parts)

    events.append({
        'layer': 1,
        'start': group_start,
        'end': group_end,
        'style': 'Highlight',
        'text': karaoke_text
    })
# Creates 1 event per word group
```

### Key Design Decisions

1. **Single Event Per Group**
   - Eliminates overlapping events
   - Reduces event count from N to 1 per word group
   - Cleaner ASS file output

2. **ASS `\k` Karaoke Tags**
   - Native ASS feature for timed highlighting
   - Duration in centiseconds (1/100 sec)
   - Widely supported across video players

3. **Cumulative Timing**
   - Each `\k` tag contains time from group start to word end
   - Creates sequential highlighting effect
   - Smooth progression through words

4. **Color Handling**
   - `Highlight` style defines yellow color (already configured)
   - Karaoke automatically transitions colors
   - No manual alpha/color override tags needed

5. **No Breaking Changes**
   - API signature unchanged
   - Return type unchanged
   - Word grouping logic preserved

## Implementation

### Changes Required

| File | Method | Lines | Type |
|------|--------|-------|------|
| `services/caption_generator.py` | `_generate_capcut_events()` | 229-279 | Replace |

### Testing Strategy

1. **Unit Test**: `tests/test_caption_fix.py`
   - Verify single event per word group
   - Check for karaoke tags in output
   - Ensure no duplicate words in text

2. **Integration Test**: `test_caption_final.py`
   - Generate full video with captions
   - Visual verification of output

3. **Manual Verification**
   - Check single-line rendering
   - Verify sequential yellow highlighting
   - Confirm no duplicate text

### Rollback Plan

If issues occur:
1. Restore from `services/caption_generator.py.backup`
2. Apply alternative fix (non-overlapping event timing)
3. Document lessons learned

## Expected Outcomes

### Before Fix
```
Event 1: "{\\alpha&HFF&}that is interesting"
Event 2: "that {\\alpha&HFF&}is interesting"
Event 3: "that is {\\alpha&HFF&}interesting"
Result: Duplicate text rendering
```

### After Fix
```
Event 1: "\k50that \k80is \k150interesting"
Result: Single line, sequential highlighting
```

## Success Criteria

- [ ] Captions render on single line
- [ ] Words highlight sequentially in yellow
- [ ] No duplicate text visible
- [ ] Timing matches speech accurately
- [ ] Works across VLC, FFmpeg, and other players
- [ ] No regressions in simple caption style

## Risks & Mitigations

| Risk | Probability | Impact | Mitigation |
|------|-------------|--------|------------|
| Karaoke timing drift | Low | Medium | Adjust duration calculation formula |
| Player incompatibility | Low | Low | Test on multiple players; fallback available |
| Word grouping edge cases | Medium | Low | Grouping logic unchanged from working version |

## References

- Original issue: Screenshot in `bug-caption.png`
- Current implementation: `services/caption_generator.py:229-279`
- ASS karaoke spec: https://aegisub.org/docs/latest/ass_tags/
