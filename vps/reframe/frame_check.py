"""First-frame check for a cold open (docs/plans/2026-12-17-clip-quality-and-content-map-design.md §5.4).

The frame a clip opens on doubles as the Shorts thumbnail: it must show a
face and must not be black. This reads ONE frame and runs the same MediaPipe
FaceDetection graph reframe/face_sampler.py uses (same model, same
confidence), so "face" means exactly what the crop decision means. It never
touches sampling, shot modes or crop geometry.

luma is measured INSIDE the detected face box, not over the whole frame: a
night-stage talk with black side bars or a dark background is a normal frame
(a face is visible), while a real black frame has no face and a luma near 0
everywhere.
"""
import cv2

# Mean grey level (0-255) below which the face region counts as black. A fade
# from black or a black title card sits well under this; real footage with a
# visible face measured 18 on the FULL frame of a dark, pillarboxed stage.
MIN_LUMA = 8.0


def inspect_frame(video_path: str, t: float, frame_index: int = None) -> dict:
    """{'face': bool, 'luma': float, 'boxes': [[x0, y0, x1, y1], ...]} of the
    frame shown at time t (box coordinates relative to the raw frame).

    frame_index: when given, the frame is addressed by index (exact) instead
    of by time — job_flow computes it from the clip's real frame grid.

    luma is the mean grey level (0-255) of the face region when a face is
    found, else of the whole frame. A frame that cannot be read reports
    face=False, luma=0.0 — the caller then treats the opening as unusable.
    boxes is what the topic sticker uses to stay off the faces."""
    from reframe.face_sampler import _detector

    cap = cv2.VideoCapture(video_path)
    try:
        if frame_index is not None:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(frame_index))
        else:
            cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, float(t)) * 1000.0)
        ok, frame = cap.read()
        if not ok or frame is None:
            return {"face": False, "luma": 0.0, "boxes": []}
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        result = _detector().process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        detections = result.detections or []
        if not detections:
            return {"face": False, "luma": float(gray.mean()), "boxes": []}
        boxes = [d.location_data.relative_bounding_box for d in detections]
        h, w = gray.shape
        box = boxes[0]
        x0, x1 = max(0, int(box.xmin * w)), min(w, int((box.xmin + box.width) * w))
        y0, y1 = max(0, int(box.ymin * h)), min(h, int((box.ymin + box.height) * h))
        region = gray[y0:y1, x0:x1]
        luma = float(region.mean()) if region.size else float(gray.mean())
        return {"face": True, "luma": luma,
                "boxes": [[round(b.xmin, 4), round(b.ymin, 4),
                           round(b.xmin + b.width, 4), round(b.ymin + b.height, 4)] for b in boxes]}
    finally:
        cap.release()
