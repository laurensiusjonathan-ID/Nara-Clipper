# YouTube Uploader (vendored)

YouTube upload client used by the root web app (GPU mode): OAuth token handling,
scheduled draft uploads, upload state and dedupe. Vendored from the legacy
`automation/nara-youtube-agent` (removed 2026-11) so the local web app keeps its
upload feature unchanged; the VPS pipeline ships its own copy in `vps/agent/`.

- `src/settings.py` — paths (config/data/tokens/spool/logs under this folder) and channels config loader
- `src/state_store.py` — upload state, dedupe keys, daily caps
- `src/youtube_uploader.py` — OAuth flow and YouTube uploads

Runtime data (`config/channels.json`, `tokens/`, `data/`) is local-only and
gitignored. Dependencies: `uploader/requirements.txt` (Google API libs, on top of
`requirements/base.txt`).
