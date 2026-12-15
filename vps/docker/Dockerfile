FROM python:3.11-slim

# ffmpeg: media processing. libgl1+libglib2.0: required by mediapipe wheels.
# fonts-dejavu-core: base glyphs for libass caption burning (slim ships none).
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg libgl1 libglib2.0-0 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Agent deps first, server deps second: the server's requirements.txt bumps
# most often, so on a dep change only its layer (and everything after it)
# invalidates while the agent layer stays cached. Enforcement block stays last.
COPY agent/requirements.txt /tmp/agent-requirements.txt
RUN pip install --no-cache-dir -r /tmp/agent-requirements.txt

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && rm -f /tmp/agent-requirements.txt

# mediapipe unconditionally pulls opencv-contrib-python (GUI, needs libGL).
# Enforce headless cv2 AFTER pip install, then smoke-test both imports.
# The symbol_database assertion guards the protobuf pin in requirements.txt:
# mediapipe 0.10.9's solutions API calls SymbolDatabase.GetPrototype at
# process() time, which protobuf >= 5 removed — plain "import mediapipe"
# does NOT catch it (build stays green, runtime crashes).
RUN pip uninstall -y opencv-contrib-python opencv-python && \
    pip install --no-deps --force-reinstall opencv-python-headless==4.10.0.84 && \
    python -c "import cv2, mediapipe; from google.protobuf import symbol_database; symbol_database.Default().GetPrototype"

# YouTube download path, pinned as a pair to what the production VPS proved
# (a yt-dlp nightly + the EJS challenge solver it needs). requirements.txt's
# floor resolves to a stable yt-dlp WITHOUT the solver, and on a datacenter
# IP yt-dlp then drops every media format silently (LLM.md §4). deno has to
# be on PATH as well — bind mount or image layer. Bump the two together.
RUN pip install --no-cache-dir "yt-dlp==2026.12.10.232943.dev0" "yt-dlp-ejs==0.9.0" && \
    python -c "import yt_dlp_ejs, yt_dlp; print('yt-dlp', yt_dlp.version.__version__, '+ ejs ok')"

COPY . /app

# Relocate the vendored agent two levels below /app. Its path math requires it:
#   agent/src/settings.py  ROOT_DIR = Path(__file__).resolve().parents[1]
#   agent/src/runner.py:130  repo_root = paths.root.parents[1]  (temp/, output/)
# At /app/agent the repo_root would resolve to "/" and break locate_job_outputs;
# at /app/automation/nara-youtube-agent it resolves to /app — the mounted
# temp/ (final_clips.json) and output/ (clip files) the server writes. Runtime
# state (data/tokens/spool/logs) is bind-mounted over it, see docker-compose.yml.
# Single copy via mv — no duplicated layer.
RUN mkdir -p /app/automation && mv /app/agent /app/automation/nara-youtube-agent

ENV PYTHONUNBUFFERED=1
EXPOSE 5000
ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["server"]
