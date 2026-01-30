# Unified Output Storage Design

## Problem

Current system has multiple storage duplications:
1. **Video duplication**: `downloads/video.mp4` + `temp/{job_id}/video.mp4`
2. **Final output duplication**: `temp/{job_id}/final/` + `output/{lang}/{folder}/`
3. **Open folder points to wrong location**: Opens temp/final instead of organized output
4. **Job ID unreadable**: UUID format hard to identify
5. **Clip ordering inconsistent**: Clips not sorted by score, captions.md random order

## Solution

### 1. New Job ID Format

```
{yyyymmdd}-{channel}-{title}-{short_uuid}

Examples:
20260124-DeddyCorbuzier-TentangHidup-a1b2c3
20260124-LexFridman-AIFuture-x7y8z9
20260124-Unknown-video-k3m4n5
```

| Component | Source | Fallback | Max Length |
|-----------|--------|----------|------------|
| date | today | - | 8 |
| channel | YouTube metadata / user input | "Unknown" | 30 |
| title | YouTube title / filename (sanitized) | "video" | 20 |
| short_uuid | 6 char random | - | 6 |

Sanitize rules:
- Remove special chars (keep alphanumeric only)
- CamelCase (spaces removed)
- Truncate to max length

### 2. Folder Structure

**Temp folder** (workspace + all processing data):
```
temp/20260124-DeddyCorbuzier-TentangHidup-a1b2c3/
├── source.mp4          ← video langsung disini (no downloads/ folder)
├── metadata.json       ← includes output_folder path
├── transcript.json
├── clips.json
├── final_clips.json
├── segments/
├── clips/
└── reframed/
```

**Output folder** (final deliverables only):
```
output/
└── id/
    └── 20260124-DeddyCorbuzier-TentangHidup-a1b2c3/
        ├── clip_01_score92_45s.mp4   ← highest score
        ├── clip_02_score85_38s.mp4   ← second highest
        ├── clip_03_score78_52s.mp4
        ├── captions.md               ← sorted by score
        └── summary.json              ← final metadata
```

**Removed:**
- `downloads/` folder (deprecated)
- `temp/{job_id}/final/` folder (skip, write direct to output)

### 3. Clip Ordering by Score

All clips sorted by `quality_score` DESC before output:

```python
# Sort ONCE, use everywhere
sorted_clips = sorted(final_clips, key=lambda x: x.get('quality_score', 0), reverse=True)

# Assign final clip numbers
for idx, clip in enumerate(sorted_clips, 1):
    clip['final_clip_id'] = idx  # 1, 2, 3...

# Use sorted_clips for:
# 1. Writing final videos (clip_01, clip_02...)
# 2. Generating captions.md
# 3. Writing summary.json
```

Result:
- `clip_01` = highest score
- `clip_02` = second highest
- etc.

### 4. Output Files

**summary.json:**
```json
{
  "job_id": "20260124-DeddyCorbuzier-TentangHidup-a1b2c3",
  "source": "temp/.../source.mp4",
  "source_channel": "Deddy Corbuzier",
  "language": "id",
  "total_clips": 3,
  "processed_at": "2026-01-24T14:30:00",
  "processing_duration_seconds": 342,
  "clips": [
    {"file": "clip_01_score92_45s.mp4", "score": 92, "duration": 45, "start": 120.5, "end": 165.5},
    {"file": "clip_02_score85_38s.mp4", "score": 85, "duration": 38, "start": 450.2, "end": 488.2},
    {"file": "clip_03_score78_52s.mp4", "score": 78, "duration": 52, "start": 890.0, "end": 942.0}
  ]
}
```

**captions.md** (sorted by score):
```markdown
# Clip 01 (score: 92, 45s)
## TikTok
...

## Instagram
...

---

# Clip 02 (score: 85, 38s)
## TikTok
...

---

# Clip 03 (score: 78, 52s)
...
```

**metadata.json** (in temp folder, add output_folder field):
```json
{
  "job_id": "20260124-DeddyCorbuzier-TentangHidup-a1b2c3",
  "source": "temp/.../source.mp4",
  "output_folder": "output/id/20260124-DeddyCorbuzier-TentangHidup-a1b2c3/",
  "created_at": "2026-01-24T10:00:00",
  "completed_at": "2026-01-24T10:05:42",
  ...
}
```

### 5. Open Folder

Change to open output folder instead of temp/final:

```python
# Before (main.py):
job_dir = os.path.join(config.TEMP_DIR, job_id)
final_dir = os.path.join(job_dir, "final")

# After:
metadata = load_json(os.path.join(config.TEMP_DIR, job_id, 'metadata.json'))
output_folder = metadata.get('output_folder')
os.startfile(output_folder)  # Windows
```

### 6. Reprocess Flow

Reprocess reads from temp, overwrites to same output folder:

```
User trigger reprocess clip_02
    ↓
Read temp/{job_id}/final_clips.json
    ↓
Find clip with current ranking #2 (score 85)
    ↓
Re-compose from source segments
    ↓
Read metadata.json → output_folder
    ↓
Overwrite output/{lang}/{job_id}/clip_02_score85_38s.mp4
    ↓
Update summary.json
```

### 7. Job Creation Flow

```
User submit URL/file
    ↓
Extract metadata (yt-dlp for YouTube)
    ↓
Generate job_id: 20260124-DeddyCorbuzier-TentangHidup-a1b2c3
    ↓
Create temp/{job_id}/
    ↓
Download/copy to temp/{job_id}/source.mp4
    ↓
Start processing
    ↓
Composing writes directly to output/{lang}/{job_id}/
    ↓
Save output_folder path to metadata.json
```

## Implementation

### Files to Modify

**1. main.py**
- `generate_job_id()` → new format yyyymmdd-channel-title-shortuuid
- `open_folder()` → read output_folder from metadata, open that
- `copy_to_organized_output()` → rename to `write_to_output()`, write directly (no copy)
- `generate_captions_file()` → use sorted clips
- Composing phase → ffmpeg writes directly to output folder
- Add `generate_summary_json()` function

**2. config.py**
- Update `EXPORT_CONFIG` patterns
- Remove `DOWNLOADS_DIR` if exists

**3. services/job_manager.py**
- `create_job()` → use new ID format
- `download_video()` → save to temp/{job_id}/source.mp4 directly

**4. services/clip_composer.py** (if exists)
- Output path → direct to output folder

### New Functions

```python
def generate_job_id(channel: str = None, title: str = None) -> str:
    """Generate readable job ID: yyyymmdd-channel-title-shortuuid"""
    date_str = datetime.now().strftime('%Y%m%d')
    channel_clean = sanitize_for_id(channel or 'Unknown', max_len=30)
    title_clean = sanitize_for_id(title or 'video', max_len=20)
    short_uuid = uuid.uuid4().hex[:6]
    return f"{date_str}-{channel_clean}-{title_clean}-{short_uuid}"

def sanitize_for_id(text: str, max_len: int) -> str:
    """Sanitize text for use in job ID."""
    # Remove special chars, keep alphanumeric
    clean = ''.join(c for c in text if c.isalnum() or c == ' ')
    # CamelCase
    clean = ''.join(word.capitalize() for word in clean.split())
    return clean[:max_len] if clean else 'Unknown'

def write_to_output(job_id: str, sorted_clips: list) -> str:
    """Write final videos and metadata directly to output folder."""
    # Build output path
    metadata = load_json(...)
    lang = metadata.get('whisper_language', 'id').split('-')[0].lower()
    output_dir = os.path.join(config.OUTPUT_DIR, lang, job_id)
    os.makedirs(output_dir, exist_ok=True)

    # Videos already written by ffmpeg during composing
    # Generate summary.json and captions.md here

    return output_dir

def generate_summary_json(output_dir: str, job_id: str, sorted_clips: list, metadata: dict):
    """Generate summary.json in output folder."""
    summary = {
        "job_id": job_id,
        "source": metadata.get('source'),
        "source_channel": metadata.get('source_channel'),
        "language": metadata.get('whisper_language', 'id'),
        "total_clips": len(sorted_clips),
        "processed_at": datetime.now().isoformat(),
        "processing_duration_seconds": calculate_duration(metadata),
        "clips": [
            {
                "file": f"clip_{i:02d}_score{int(c['quality_score'])}_{int(c['duration'])}s.mp4",
                "score": c['quality_score'],
                "duration": c['duration'],
                "start": c['start_time'],
                "end": c['end_time']
            }
            for i, c in enumerate(sorted_clips, 1)
        ]
    }
    save_json(os.path.join(output_dir, 'summary.json'), summary)
```

## Migration

For existing jobs:
- Old jobs with UUID format will continue to work
- New jobs will use new format
- No migration needed for existing temp/output folders

## Summary of Changes

| Before | After |
|--------|-------|
| Job ID: UUID random | yyyymmdd-channel-title-shortuuid |
| Video: downloads/ + temp/video.mp4 | temp/{job_id}/source.mp4 only |
| Final: temp/final + output/ (copy) | output/ only (direct write) |
| Open folder: temp/final | output folder |
| Clip order: original order | sorted by score DESC |
| captions.md: random order | sorted by score DESC |

## Testing

1. Create new job → verify job ID format
2. Process video → verify source.mp4 in temp only (no downloads/)
3. Complete job → verify output folder has clips sorted by score
4. Verify captions.md order matches clip order
5. Click Open Folder → verify opens output folder
6. Reprocess clip → verify overwrites correct file in output
7. Check summary.json has correct data
