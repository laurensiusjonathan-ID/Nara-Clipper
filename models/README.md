# Models Directory

This directory contains custom AI models for face detection.

## Current Models

### YOLOv12n-face.pt
- **Purpose:** Face-specific detection for intelligent video reframing
- **Size:** ~5.3MB
- **Accuracy:** Optimized for face detection (better than general YOLOv8n)
- **Usage:** Automatically loaded by `face_detector.py`

## How to Add Models

1. Download face detection model (e.g., from YOLOv12-face repository)
2. Place the `.pt` file in this directory: `models/yolov12n-face.pt`
3. Update `config.py`:
   ```python
   FACE_DETECTION_MODEL = "yolov12n-face.pt"
   ```
4. Restart the application

## Fallback Behavior

If the custom face model is not found, the application will automatically fall back to:
- **YOLOv8n** (standard Ultralytics model, cached automatically)
- Still works for face detection, but slightly lower accuracy

## Model Sources

- **YOLOv12-face**: https://github.com/akanametov/yolov12-face
- **YOLOv8-face**: https://github.com/akanametov/yolov8-face
- **Ultralytics YOLOv8**: Auto-downloaded from Ultralytics hub

## Notes

- Model files (`.pt`) are git-ignored for size reasons
- Only the `.gitkeep` file is tracked to preserve directory structure
- First load may take a few seconds to initialize the model
- Models are cached in memory after first load for subsequent jobs
