"""Sample MediaPipe face detections at low fps (spec §5). CPU-friendly:
grab() decodes every frame but skips color conversion + copy; conversion and
inference happen only every 1/sample_fps seconds — 1-2 fps sampling keeps a
1-hour video to a few thousand inferences on a 2-core VPS."""
import threading

import cv2
import mediapipe as mp

_FACE_DETECTION = None
_LOCK = threading.Lock()


def _detector():
    """Build the FaceDetection graph once, lazily.

    Callers today serialize (batch manager, one job at a time); the
    double-checked lock guards future concurrent callers from double graph
    init. Note process() itself must stay serialized — the MediaPipe graph
    is not thread-safe.
    """
    global _FACE_DETECTION
    if _FACE_DETECTION is None:
        with _LOCK:
            if _FACE_DETECTION is None:
                _FACE_DETECTION = mp.solutions.face_detection.FaceDetection(
                    model_selection=1, min_detection_confidence=0.5)
    return _FACE_DETECTION


def sample_faces(video_path: str, sample_fps: float = 2.0) -> list:
    """Return [{t, n, cx: [face_center_x...]}] per sampled timestamp (seconds).

    t = frame_index / fps; cx values are relative (0-1) frame coordinates
    (bounding box xmin + width/2). Frames are grabbed sequentially; grab()
    still decodes every frame — color conversion + inference happen only
    every `interval` frames. An empty return is always abnormal (every
    sampled frame appends a record, even with n=0) and is logged, never
    silent.
    """
    from core.utils import logger  # lazy, like whisper_cpu: keeps module import light

    detector = _detector()
    cap = cv2.VideoCapture(video_path)
    try:
        if not cap.isOpened():
            logger.warning(f"sample_faces: could not open {video_path}; no samples, reframe will center-crop")
            return []
        fps = cap.get(cv2.CAP_PROP_FPS)
        # Metadata fps is authoritative for t labeling: a 0-fps file that is
        # really 25fps would mislabel every t; 30 is a safe default.
        if not (fps > 0):  # False for NaN too — `fps or 30.0` would NOT catch NaN
            fps = 30.0
        count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        total = int(count) if count == count else 0  # nan != nan; int(nan) would raise
        if not (total > 0):
            total = 0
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
        if not samples:
            logger.warning(f"sample_faces: 0 samples from {video_path} (grab failed immediately or frame_count=0)")
        return samples
    finally:
        cap.release()
