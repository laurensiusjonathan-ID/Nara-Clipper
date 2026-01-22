# Organized Output Folder Design

## Problem
- Output folders use auto-generated UUIDs - hard to identify source podcast/channel
- `captions.md` shows clips in random order (08, 04, 02...) instead of sequential
- Final videos stuck in `temp/{uuid}/final/`, need organized output folder

## Solution

### New Folder Structure
```
output/
├── en/
│   ├── JayShettyPodcast_2025-01-19/
│   │   ├── JayShetty_clip01_score85_45s.mp4
│   │   ├── JayShetty_clip02_score78_60s.mp4
│   │   └── captions.md
│   └── LexFridman_2025-01-19/
└── id/
    └── DeddyCorbuzier_2025-01-21/
```

### Folder Naming
- **Language**: From `metadata.json` → `whisper_language` (fallback: "id")
- **Channel**: From `metadata.json` → `source_channel` (fallback: sanitized filename)
- **Date**: From `metadata.json` → `created_at` (YYYY-MM-DD format)

### Output Contents
1. **Final videos** - Copied from `temp/{job_id}/final/final_XX.mp4`
   - Renamed to: `{Channel}_clip{NN}_score{score}_{duration}s.mp4`
   - Captions already burned-in, no .ass files needed

2. **captions.md** - Platform titles/captions/hashtags for copy-paste when posting
   - Must be sorted by clip_id (01, 02, 03...)

## Implementation

### Change 1: Sort clips in `generate_captions_file()`
**File:** `main.py` line ~1358

```python
# Before iterating, sort by clip_id
sorted_clips = sorted(clips, key=lambda x: x.get('clip_id', 0))
for clip in sorted_clips:
    ...
```

### Change 2: New function `copy_to_organized_output()`
**File:** `main.py` (new function)

```python
def copy_to_organized_output(job_id: str) -> str:
    """
    Copy final videos and captions.md to organized output folder.

    Returns:
        Path to output folder
    """
    job_dir = get_job_dir(job_id)
    metadata = load_json(os.path.join(job_dir, 'metadata.json'))

    # Extract folder components
    lang = metadata.get('whisper_language', 'id').split('-')[0].lower()
    channel = metadata.get('source_channel', '')
    if not channel:
        # Fallback to sanitized source filename
        source = metadata.get('source', 'Unknown')
        channel = sanitize_channel_name(source)

    created_at = metadata.get('created_at', '')
    date_str = created_at[:10] if created_at else datetime.now().strftime('%Y-%m-%d')

    # Build output path
    folder_name = f"{sanitize_channel_name(channel)}_{date_str}"
    output_dir = os.path.join(config.OUTPUT_DIR, lang, folder_name)

    # Handle duplicate: append suffix if exists
    if os.path.exists(output_dir):
        suffix = 2
        while os.path.exists(f"{output_dir}_{suffix:02d}"):
            suffix += 1
        output_dir = f"{output_dir}_{suffix:02d}"

    os.makedirs(output_dir, exist_ok=True)

    # Copy final videos with new naming
    final_dir = os.path.join(job_dir, 'final')
    final_clips = load_json(os.path.join(job_dir, 'final_clips.json'))

    for clip in sorted(final_clips, key=lambda x: x.get('clip_id', 0)):
        clip_id = clip.get('clip_id', 0)
        score = int(clip.get('quality_score', 0))
        duration = int(clip.get('duration', 0))

        src = os.path.join(final_dir, f"final_{clip_id:02d}.mp4")
        if os.path.exists(src):
            dst_name = f"{sanitize_channel_name(channel)}_clip{clip_id:02d}_score{score}_{duration}s.mp4"
            shutil.copy2(src, os.path.join(output_dir, dst_name))

    # Copy captions.md
    captions_src = os.path.join(final_dir, 'captions.md')
    if os.path.exists(captions_src):
        shutil.copy2(captions_src, os.path.join(output_dir, 'captions.md'))

    logger.info(f"Copied final output to: {output_dir}")
    return output_dir


def sanitize_channel_name(name: str) -> str:
    """Sanitize channel name for folder/file naming."""
    # Remove file extension if present
    name = os.path.splitext(name)[0]
    # Keep only alphanumeric and spaces
    sanitized = ''.join(c for c in name if c.isalnum() or c == ' ')
    # Replace spaces with nothing (CamelCase) or underscore
    sanitized = sanitized.replace(' ', '')
    # Limit length
    return sanitized[:30] if sanitized else 'Unknown'
```

### Change 3: Call after composition complete
**File:** `main.py` - In `process_composing_phase()` after `generate_captions_file()`

```python
# After generate_captions_file()
generate_captions_file(job_id, final_clips)

# NEW: Copy to organized output folder
output_folder = copy_to_organized_output(job_id)
update_job_metadata(job_id, {'output_folder': output_folder})
```

Same for `reprocess_job()` when step == 'all'.

### Change 4: Update config.py EXPORT_CONFIG
**File:** `config.py`

```python
EXPORT_CONFIG = {
    "output_folder": "output/{lang}/{channel}_{date}/",  # New pattern
    "naming_pattern": "{channel}_clip{num:02d}_score{score}_{duration}s.mp4",
    "auto_open_folder": True,
    "overwrite_existing": False,
}
```

## Edge Cases

| Case | Handling |
|------|----------|
| No source_channel | Use sanitized filename from source |
| Same channel + same date | Append suffix: `_02`, `_03` |
| Invalid chars in channel | Remove non-alphanumeric |
| No whisper_language | Default to "id" |
| Missing final videos | Skip, log warning |

## Files to Modify

1. `main.py` - Add `copy_to_organized_output()`, `sanitize_channel_name()`, sort in `generate_captions_file()`
2. `config.py` - Update EXPORT_CONFIG pattern (optional, for documentation)

## Testing

1. Process a job with source_channel set
2. Verify output folder: `output/{lang}/{channel}_{date}/`
3. Verify captions.md sorted by clip number
4. Verify all final videos copied with correct naming
5. Process same channel same day - verify suffix added
