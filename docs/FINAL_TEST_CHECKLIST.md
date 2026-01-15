# 🚀 Final Test Checklist - Video Clipper

**Test Date:** 2026-01-07
**Version:** 1.0.0-beta
**Test Video:** 30-minute podcast/interview

---

## ✅ Pre-Test Configuration

### **Environment Setup:**
- [x] Python 3.11.9 installed
- [x] Virtual environment activated
- [x] All dependencies installed
- [x] HuggingFace token set in `.env`
- [x] Pyannote models accepted (speaker-diarization-3.0, segmentation-3.0)

### **Active Features:**
- [x] **Whisper Model:** `small` (Indonesian optimized)
- [x] **Face Detection:** YOLOv12n-face.pt (custom model)
- [x] **Face Centering:** ENABLED (with outlier filtering)
- [x] **Speaker Detection:** ENABLED (Pyannote 3.0)
- [x] **Reframing:** ENABLED (9:16, 4:5, 1:1)
- [x] **Smart Clip Algorithm:** ENABLED (30-60s target)

---

## 🧪 Test Phases

### **PHASE 1: Transcription (Whisper)**

**Expected:**
- ✅ Model loads successfully (Whisper "small")
- ✅ Transcription accuracy 85-90% for Indonesian
- ✅ Processing time: ~10 min for 30-min video
- ✅ Output: `transcript.json` with 1000+ segments

**Check:**
```bash
# Monitor logs for:
INFO - Whisper model loaded successfully
INFO - Starting transcription for: ...
INFO - Detected language: id
INFO - Transcription complete. Segments: XXXX
```

**Validation:**
```bash
cd temp/<job_id>
cat transcript.json | grep -c "\"text\"" # Should be 1000+
```

---

### **PHASE 2: Face Detection (YOLOv12n-face)**

**Expected:**
- ✅ Custom model loads from `models/yolov12n-face.pt`
- ✅ 10 frames sampled for face positions
- ✅ Outliers filtered (if multiple faces detected)
- ✅ Output: `face_positions.json` with average center

**Check Logs:**
```bash
INFO - Loading custom face model from: .../models/yolov12n-face.pt
INFO - Custom YOLO face detection model loaded successfully
INFO - Detecting faces in video: ...
INFO - Sampling 10 frames
INFO - Filtered X outlier face detections
INFO - Face detection complete. Detected X face instances
```

**Validation:**
```bash
cd temp/<job_id>
cat face_positions.json
# Check: average_center_x should be close to video center (960 for 1920px)
# Check: average_center_y should be reasonable
```

---

### **PHASE 3: Speaker Detection (Pyannote)**

**Expected:**
- ✅ Pyannote model loads successfully
- ✅ Speaker diarization completes
- ✅ Output: `speaker_data.json` with speaker segments
- ✅ Processing time: ~5-8 min for 30-min video

**Check Logs:**
```bash
INFO - Loading Pyannote model: pyannote/speaker-diarization-3.0
INFO - Pyannote model loaded successfully
INFO - Detecting speakers in: ...
INFO - Speaker detection complete. Found X speakers
INFO - Total segments: XXX
```

**Validation:**
```bash
cd temp/<job_id>
cat speaker_data.json
# Check: "total_speakers" should be 1-2
# Check: "segments" should have speaker labels
```

---

### **PHASE 4: Clip Generation (Smart Algorithm)**

**Expected:**
- ✅ Smart grouping algorithm (30-60s target)
- ✅ ~15-25 clips generated (NOT 100+)
- ✅ Quality scores calculated (0.0-1.0)
- ✅ Output: `clips.json` with clip metadata

**Check Logs:**
```bash
INFO - Analyzing transcript for clip generation
INFO - Smart algorithm generated X clips (avg: 40-50s per clip)
```

**Validation:**
```bash
cd temp/<job_id>
cat clips.json | grep -c "\"clip_id\"" # Should be 15-25 for 30-min video
# Check first clip:
head -30 clips.json
# Verify: duration should be 30-60s
# Verify: quality_score should be 0.4-1.0
```

---

### **PHASE 5: Video Cutting (FFmpeg 16:9)**

**Expected:**
- ✅ All clips cut from source video
- ✅ Audio preserved in 16:9 clips
- ✅ Files: `clip_001_16x9.mp4`, `clip_002_16x9.mp4`, etc.

**Check Logs:**
```bash
INFO - Cutting video: 0.0s to 45.3s
INFO - Video cut successfully: .../clip_001_16x9.mp4
```

**Validation:**
```bash
cd temp/<job_id>
ls -lh clip_*_16x9.mp4
# Play one clip to verify audio exists
```

---

### **PHASE 6: Video Reframing (9:16, 4:5, 1:1)**

**Expected:**
- ✅ All clips reframed to 3 formats
- ✅ Face centering active (with outlier filtering)
- ✅ Audio preserved in all formats
- ✅ Crop offset logged for debugging

**Check Logs:**
```bash
INFO - Face centering ENABLED
INFO - Face center: (960.5, 630.2)
INFO - Video center: (960.0, 540.0)
INFO - Crop offset from center: X=0.5, Y=90.2
INFO - Running FFmpeg reframing...
INFO - Reframing complete: .../clip_001_9x16.mp4
```

**Validation:**
```bash
cd temp/<job_id>
ls -lh clip_001_*.mp4
# Should have 4 files per clip:
# clip_001_16x9.mp4
# clip_001_9x16.mp4
# clip_001_4x5.mp4
# clip_001_1x1.mp4

# Play 9x16 clip:
# - Verify speaker is centered (not cut off)
# - Verify audio exists
# - Verify no black bars
```

---

## 📊 Success Criteria

### **Performance:**
- [ ] Total processing time: **≤30 minutes** for 30-min video (CPU)
- [ ] Whisper transcription: **≤12 minutes**
- [ ] Face detection: **≤2 minutes**
- [ ] Speaker detection: **≤8 minutes**
- [ ] Clip generation + cutting: **≤5 minutes**
- [ ] Reframing all clips: **≤10 minutes**

### **Quality:**
- [ ] Transcription accuracy: **≥85%** for Indonesian
- [ ] Clip count: **15-25 clips** (not 100+)
- [ ] Average clip duration: **40-50 seconds**
- [ ] Face centering: **Speaker visible and centered**
- [ ] Audio quality: **No degradation, full clarity**
- [ ] Speaker detection: **1-2 speakers identified**

### **Output Files:**
- [ ] `transcript.json` exists with 1000+ segments
- [ ] `face_positions.json` exists with valid positions
- [ ] `speaker_data.json` exists with speaker segments
- [ ] `clips.json` exists with 15-25 clip metadata
- [ ] All clips have **4 formats** (16x9, 9x16, 4x5, 1x1)
- [ ] **All clips have audio** in all formats

---

## 🐛 Known Issues to Watch

### **1. Face Centering "Gak Jelas"**
**Fix Applied:** Outlier filtering with MAD algorithm
**Test:** Check logs for "Filtered X outlier face detections"
**Fallback:** Set `FACE_CENTERING = False` in config.py

### **2. No Audio in Reframed Clips**
**Fix Applied:** FFmpeg with `-c:a copy` flag
**Test:** Play 9x16 clip and verify audio exists
**Note:** Should be fixed now

### **3. Too Many Clips (100+)**
**Fix Applied:** Smart grouping algorithm (30-60s target)
**Test:** Count clips in `clips.json`
**Expected:** 15-25 clips for 30-min video

### **4. Transcription Errors (Indonesian)**
**Fix Applied:** Upgraded to Whisper "small" model
**Test:** Check transcript.json for accuracy
**Alternative:** Upgrade to "medium" if still many errors

---

## 📝 Test Log Template

```
=== FINAL TEST RUN ===
Date: 2026-01-07
Video: <video_name>.mp4
Duration: <duration> minutes

PHASE 1 - Transcription:
- Model: small ✅
- Segments: <count>
- Accuracy: <visual_check>%
- Time: <minutes>

PHASE 2 - Face Detection:
- Model loaded: ✅/❌
- Faces detected: <count>
- Outliers filtered: <count>
- Average position: (<x>, <y>)

PHASE 3 - Speaker Detection:
- Model loaded: ✅/❌
- Speakers found: <count>
- Segments: <count>
- Time: <minutes>

PHASE 4 - Clip Generation:
- Algorithm: Smart grouping
- Clips generated: <count>
- Avg duration: <seconds>s
- Quality scores: <range>

PHASE 5 - Video Cutting:
- 16x9 clips: <count>
- Audio preserved: ✅/❌

PHASE 6 - Reframing:
- Formats: 9:16, 4:5, 1:1
- Face centering: ✅/❌
- Audio preserved: ✅/❌
- Crop quality: Good/Bad

TOTAL TIME: <minutes> minutes

ISSUES FOUND:
- <list any issues>

OVERALL RESULT: ✅ PASS / ❌ FAIL
```

---

## 🚀 Ready to Test!

**Start Command:**
```bash
cd "D:\__ 01 Vibe coding\00 PROJECT\Nara Clipper"
venv\Scripts\activate
python main.py
```

**Monitor Logs:**
```bash
# Watch real-time logs
tail -f logs/app_20260107.log
```

**After Completion:**
```bash
# Verify output
cd temp/<job_id>
ls -lh
# Play test clips
```

---

**Good luck with the test! 🎯**
