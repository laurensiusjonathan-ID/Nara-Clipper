"""CPU-only ASR fallback (faster-whisper / CTranslate2, int8). Torch-free.
The model import is lazy so tests and the subtitle path never load it.

Callers today serialize transcription (the batch manager runs one job at a
time); the singleton lock guards future concurrent callers from racing into
a double model download."""
import threading
from typing import Iterator, Optional

_MODEL = None
_LOCK = threading.Lock()


def _get_model(size: str = "small", device: str = "cpu", compute_type: str = "int8"):
    global _MODEL
    if _MODEL is None:
        with _LOCK:
            if _MODEL is None:
                from core.utils import logger
                logger.info(f"Loading faster-whisper '{size}' ({compute_type}/{device}); first run downloads ~460MB from HuggingFace")
                from faster_whisper import WhisperModel
                _MODEL = WhisperModel(size, device=device, compute_type=compute_type)
                logger.info("faster-whisper model loaded")
    return _MODEL


def _segments_to_transcript(segments: Iterator, language: str) -> dict:
    out = []
    for i, s in enumerate(segments):
        words = [
            {"word": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3),
             "probability": round(w.probability, 3)}
            for w in (getattr(s, "words", None) or [])
        ]
        out.append({
            "id": i, "start": round(s.start, 3), "end": round(s.end, 3),
            "text": s.text.strip(), "words": words,
        })
    return {
        "text": " ".join(s["text"] for s in out),
        "language": language,
        "segments": out,
        "source": "faster_whisper",
    }


def transcribe_cpu(audio_path: str, language: Optional[str] = None) -> dict:
    model = _get_model()
    kwargs = {"word_timestamps": True, "vad_filter": True}
    if language:
        kwargs["language"] = language
    segments, info = model.transcribe(audio_path, **kwargs)
    return _segments_to_transcript(segments, info.language)
