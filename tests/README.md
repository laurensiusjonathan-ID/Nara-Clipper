# Test Scripts

Test scripts untuk development dan debugging.

## Available Tests

### 1. `test_caption_standalone.py`
Test CaptionGenerator tanpa dependency cv2.

**Usage:**
```bash
python tests/test_caption_standalone.py
```

**Output:**
- `temp/test-caption/test_simple.ass` - Simple style caption
- `temp/test-caption/test_capcut.ass` - CapCut style caption (word-by-word highlight)
- `temp/test-caption/test_clipped.ass` - Clipped segment example

### 2. `test_caption_reframe.py`
Test caption generation + reframe dengan FFmpeg langsung (tanpa cv2).

**Usage:**
```bash
python tests/test_caption_reframe.py
```

**Requirements:**
- Video files di `temp/test-reframe/*.mp4`

**Output:**
- `temp/test-reframe/output/clip_001_9x16_nocap.mp4` - Scale-to-fit tanpa caption
- `temp/test-reframe/output/clip_001_9x16_captioned.mp4` - Scale-to-fit + CapCut caption

**Note:** Uses mock transcript. Caption tidak sync dengan audio asli.

### 3. `test_reframe.py`
Test reframing dengan berbagai mode.

**Usage:**
```bash
# Test reframe saja
python tests/test_reframe.py

# Test caption + reframe (requires cv2)
python tests/test_reframe.py --caption

# Test semua
python tests/test_reframe.py --all
```

**Requirements:**
- OpenCV (cv2) harus terinstall
- Video files di `temp/test-reframe/*.mp4`

## Full Pipeline Test

Untuk test full cycle dengan transcription, face detection, speaker detection, AI clip detection, caption generation, dan reframing:

```bash
# Start Flask server
python main.py

# Upload video via UI
# http://localhost:5000
```

Atau manual test dengan script Python:
```python
import requests

# Upload video
files = {'video': open('video.mp4', 'rb')}
response = requests.post('http://localhost:5000/api/upload', files=files)
job_id = response.json()['job_id']

# Check status
status = requests.get(f'http://localhost:5000/api/status/{job_id}').json()
print(status)
```

## Caption Configuration

Edit `config.py` untuk settings:

```python
CAPTION_ENABLED = True          # Enable/disable captions
CAPTION_STYLE = "capcut"        # "simple" or "capcut"
```

Edit `config/caption_styles.json` untuk customize style (font, warna, size, dll).
