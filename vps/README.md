# Nara VPS Pipeline

A **self-contained, torch-free** automated clipping pipeline, built for a
2-core / 4 GB VPS:

- **Subtitle-first transcript** — uses the video's YouTube subtitle track (manual →
  auto-subs json3); falls back to **faster-whisper `small` int8** (CTranslate2) only
  for videos without subtitles. No torch, no GPU Whisper, no YOLO.
- **Hybrid MediaPipe reframe** — `crop` + `fill` mode per shot → 9:16 output (1080x1920).
- **Mandatory 1080p gate** — sources below 1080p on the short side are rejected with 422
  before any download.
- **Private-draft auto-upload** — an opt-in agent (`profile auto`) watches source channels
  and uploads clips as private drafts to the target channel (through tebar.app when
  `TEBAR_API_KEY` is set). A `tebar` schedule in `channels.json` turns that into
  **scheduled public posts through tebar.app** (YouTube + TikTok, fixed daily slots, fresh
  episodes first) — see [`DEPLOYMENT.md`](DEPLOYMENT.md) § 4.5.

## Quick start

```bash
rsync -av vps/ user@vps:~/nara-vps/          # from the repo root
cp ~/nara-vps/.env.example ~/nara-vps/.env   # fill in ZAI_API_KEY (before building! — REQUIRED for clip selection + metadata)
cd ~/nara-vps/docker
docker compose build && docker compose up -d nara-vps
# browser access goes through an SSH tunnel: ssh -L 5000:127.0.0.1:5000 user@vps
# monitoring dashboard + cookies/OAuth: open http://127.0.0.1:5000/dashboard (same tunnel)
docker compose --profile auto up -d          # optional: auto-upload agent
```

On Windows, Git Bash has no `rsync` — use the `scp`/`tar` variants in
[`DEPLOYMENT.md`](DEPLOYMENT.md) (section 2).

Results are reviewed in YouTube Studio (private drafts), or in the Tebar calendar when the
agent publishes through tebar.app. Full deployment and testing guides are linked below.

## Status

- **Proven on a real source:** a 1-hour podcast episode produced 17 captioned shorts in
  one run — download → transcript → LLM selection → reframing → captioning.
- **Fresh-clone verified (2026-11-30):** with no `.env` at all, both test suites pass
  (`vps/tests/`: 192/192) and the Docker image builds and boots from a clean clone.
- **Not covered by that verification:** a real YouTube upload and a full job processed
  inside the container. Both are E2E procedures on a live VPS — see
  [`TESTING.md`](TESTING.md), section 3. Auto-upload is opt-in.

## Documentation

- **Design/architecture**: [`../docs/superpowers/specs/2026-10-02-vps-pipeline-design.md`](../docs/superpowers/specs/2026-10-02-vps-pipeline-design.md)
- **Deployment (VPS, cookies, agent, operations, security)**: [`DEPLOYMENT.md`](DEPLOYMENT.md)
- **Testing (unit / integration / E2E) and evidence**: [`TESTING.md`](TESTING.md)

The `vps/` folder **deploys standalone** — nothing is imported from any other folder in
the repo; every dependency is listed in `requirements.txt` and `agent/requirements.txt`.
