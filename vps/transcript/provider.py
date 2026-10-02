"""Transcript provider with fallback chain (spec §4):
force_subs -> manual/auto YouTube subtitles only
force_whisper -> faster-whisper only
auto -> subtitles first, faster-whisper fallback."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from core.utils import logger, save_json
from transcript.youtube_subs import fetch_subtitles
from transcript.whisper_cpu import transcribe_cpu

_COOKIEFILE = os.getenv("YTDLP_COOKIEFILE")  # optional, mounted volume path


def _save(job_dir: str, transcript: dict) -> dict:
    save_json(os.path.join(job_dir, "transcript.json"), transcript)
    return transcript


def get_transcript(url: str, audio_path: str, job_dir: str,
                   language: str = None) -> dict:
    """Produce transcript.json for the job dir.

    Raises on hard failure: RuntimeError when VPS_TRANSCRIPT_MODE=force_subs and
    no subtitle track exists; yt_dlp/network/model errors propagate from the
    underlying legs (fetch_subtitles / transcribe_cpu) and are NOT caught here.
    """
    # Read mode at call time so tests (and runtime env changes) can monkeypatch it.
    mode = config.VPS_TRANSCRIPT_MODE
    lang = language or config.WHISPER_LANGUAGE

    if mode == "force_whisper":
        logger.info(f"Transcript mode force_whisper: transcribing {audio_path}")
        return _save(job_dir, transcribe_cpu(audio_path, lang))

    transcript = fetch_subtitles(url, job_dir, language=lang, cookiefile=_COOKIEFILE)
    if transcript is not None:
        logger.info(f"Transcript from YouTube subtitles ({lang}): {len(transcript.get('segments', []))} segments")
        return _save(job_dir, transcript)

    if mode == "force_subs":
        raise RuntimeError(f"No subtitle track available for {url} and VPS_TRANSCRIPT_MODE=force_subs")

    logger.info("No subtitles found; falling back to faster-whisper (this may take a while)")
    return _save(job_dir, transcribe_cpu(audio_path, lang))
