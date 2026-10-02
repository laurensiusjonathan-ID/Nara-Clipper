FROM python:3.11-slim

# ffmpeg: media processing. libgl1+libglib2.0: required by mediapipe wheels.
# fonts-dejavu-core: base glyphs for libass caption burning (slim ships none).
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg libgl1 libglib2.0-0 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# The vendored agent (docker/entrypoint.sh "agent" mode) needs its own deps
# (google-api-python-client, google-auth-oauthlib, ...) which are intentionally
# NOT in the server's requirements.txt. Install them BEFORE the opencv
# enforcement below so the headless reinstall stays the last pip operation.
COPY agent/requirements.txt /tmp/agent-requirements.txt
RUN pip install --no-cache-dir -r /tmp/agent-requirements.txt && rm -f /tmp/agent-requirements.txt

# mediapipe unconditionally pulls opencv-contrib-python (GUI, needs libGL).
# Enforce headless cv2 AFTER pip install, then smoke-test both imports.
RUN pip uninstall -y opencv-contrib-python opencv-python && \
    pip install --no-deps --force-reinstall opencv-python-headless==4.10.0.84 && \
    python -c "import cv2, mediapipe"

COPY . /app

# Relocate the vendored agent two levels below /app. Its path math requires it:
#   agent/src/settings.py  ROOT_DIR = Path(__file__).resolve().parents[1]
#   agent/src/runner.py:130  repo_root = paths.root.parents[1]  (temp/, output/)
# At /app/agent the repo_root would resolve to "/" and break locate_job_outputs;
# at /app/automation/nara-youtube-agent it resolves to /app — the mounted
# temp/ (final_clips.json) and output/ (clip files) the server writes. Runtime
# state (data/tokens/spool/logs) is bind-mounted over it, see docker-compose.yml.
RUN rm -rf /app/agent
COPY agent/ /app/automation/nara-youtube-agent/

ENV PYTHONUNBUFFERED=1
EXPOSE 5000
ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["server"]
