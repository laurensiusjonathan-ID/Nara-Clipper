"""Sample MediaPipe face detections at low fps (spec §5). CPU-friendly:
process() only every 1/sample_fps seconds — 1-2 fps sampling keeps a 1-hour
video to a few thousand inferences on a 2-core VPS."""
import cv2
import mediapipe as mp

_FACE_DETECTION = None


def _detector():
    global _FACE_DETECTION
    if _FACE_DETECTION is None:
        _FACE_DETECTION = mp.solutions.face_detection.FaceDetection(
            model_selection=1, min_detection_confidence=0.5)
    return _FACE_DETECTION


def sample_faces(video_path: str, sample_fps: float = 2.0) -> list:
    """Return [{t, n, cx: [face_center_x...]}] per sampled timestamp (seconds).

    t = frame_index / fps; cx values are relative (0-1) frame coordinates
    (bounding box xmin + width/2). Frames are grabbed sequentially; full
    decode+inference happens only every `interval` frames.
    """
    detector = _detector()
    cap = cv2.VideoCapture(video_path)
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        interval = max(1, int(round(fps / sample_fps)))
        samples = []
        frame_idx = 0
        while frame_idx < total:
            ok = cap.grab()
            if not ok:
                break
            if frame_idx % interval == 0:
                ok, frame = cap.retrieve()
                if not ok or frame is None:
                    frame_idx += 1
                    continue
                res = detector.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                dets = res.detections or []
                boxes = [d.location_data.relative_bounding_box for d in dets]
                samples.append({
                    "t": round(frame_idx / fps, 3),
                    "n": len(boxes),
                    "cx": [round(b.xmin + b.width / 2, 4) for b in boxes],
                })
            frame_idx += 1
        return samples
    finally:
        cap.release()
