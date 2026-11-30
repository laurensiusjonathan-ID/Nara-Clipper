# VPS Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A small self-hosted dashboard on the nara-vps server for: YouTube OAuth login (paste-flow, no browser on VPS), cookies.txt upload/validation, and job + upload monitoring (success/failure) — plus system health info.

**Architecture:** Extend the existing nara-vps Flask server (`vps/main_pipeline.py`) with `/dashboard` (one static HTML file, vanilla JS, no framework/CDN) and `/api/dashboard/*` JSON endpoints. Agent visibility via one new compose mount (`../agent-data` into the server container — the same host dir the agent already mounts). OAuth uses the loopback-paste flow: server builds the Google auth URL, user opens it on their PC (via SSH tunnel the dashboard itself is reachable), pastes the redirect URL back, server exchanges the code and writes the token file in the exact format the agent uploader already loads.

**Tech stack:** Flask (existing), google-auth-oauthlib (already in the image via agent requirements), vanilla HTML/JS/CSS single file. No new pip dependencies. No build step.

**Parent spec/plan:** extends `vps/` (see `2026-10-02-vps-pipeline-design.md` + its implementation plan). Branch: continue on `feat/vps-pipeline` (or a follow-up branch off it after merge — implementer's call at execution time).

---

## Design Decisions

| # | Decision | Reason |
|---|---|---|
| D1 | Dashboard = 1 static file `vps/dashboard.html` + vanilla JS `fetch()` to the API, served by Flask at `/dashboard` | "Small" as requested; no build step/CDN (offline-friendly VPS); zero new dependencies |
| D2 | New endpoints on the same server (`main_pipeline.py`), not a separate service | One process, one guard, one deploy unit; saves VPS resources |
| D3 | New mount `../agent-data:/app/agent-data` (rw) on the `nara-vps` service | The server needs to READ agent state (upload log, daily cap) and WRITE OAuth tokens; the same host dir is already mounted by the agent, so what the server writes is immediately visible to the agent |
| D4 | OAuth uses the **loopback-paste flow**: auth URL with `redirect_uri=http://localhost:1` → user opens it in a PC browser → Google redirects to localhost (connection fails, expected) → user copies the full URL → pastes it in the dashboard → server `fetch_token(code)` + verifies the channel + writes `tokens/token_<profile_id>.json` (`creds.to_json()` format — exactly what `Credentials.from_authorized_user_file` in the uploader expects) | The only flow that works without a browser on the VPS and without an extra port; the agent's `run_local_server(port=0)` cannot be used headless |
| D5 | Auth model unchanged: bind 127.0.0.1 + SSH tunnel + same-origin guard on every new POST | Consistent with the whole API; no extra password (SSH = trust boundary). `DASHBOARD_PASSWORD` noted as optional backlog |
| D6 | Dashboard is read-mostly: the only write actions = cookie upload + OAuth start/finish | "Clean temp"/"restart" buttons deliberately excluded from v1 (pipeline health must not be one mis-click away); noted as backlog |

## Endpoint Spec

| Method | Path | Function |
|---|---|---|
| GET | `/dashboard` | Serve `dashboard.html` |
| GET | `/api/dashboard/summary` | Jobs (active from memory + history via `history_scanner.scan_output_folder`, 60s cache) + agent uploads (today count vs `MAX_DAILY_UPLOADS`, recent upload log, pending spool manifest count) |
| GET | `/api/dashboard/system` | Disk (total/free + size per folder downloads/temp/output, 60s cache), cookies status (exists/size/mtime + detection of the "Docker created a directory instead of a file" footgun), OAuth status per profile (token/client_secret file present, expiry — file-level only, no Google calls), config sanity (`LLM_API_KEY` set? `VPS_TRANSCRIPT_MODE`?) |
| POST | `/api/dashboard/cookies` | Multipart upload `cookiesfile` → validate Netscape format → write to `/app/cookies/cookies.txt` (directory mount; the same host file both legs read via the existing mount) → return status; if the target turns out to be a directory (footgun) → 409 with repair instructions |
| POST | `/api/dashboard/oauth/start` | `{profile_id}` → discard any old flow state, build an `InstalledAppFlow` from the profile's client_secret, `authorization_url(redirect_uri="http://localhost:1", access_type="offline", prompt="consent")` → return `{auth_url}`; state kept in memory (one active flow per profile) |
| POST | `/api/dashboard/oauth/finish` | `{profile_id, redirected_url}` → parse `code` from the URL → `fetch_token(code, same redirect_uri)` → `creds.to_json()` written to `tokens/token_<profile_id>.json` → verify with `get_authenticated_channel_info` → return `{channel_id, title, custom_url}` |
| GET | `/api/jobs`, `/api/status/<id>` | Already exist — the dashboard uses them to poll active jobs |

Every new POST goes through `_require_same_origin` (the existing pattern). Data sources: channels.json read by the server from `/app/automation/nara-youtube-agent/config/channels.json` (COPIED into the server image); agent state from `/app/agent-data/data/*.json`; token status reuses `YouTubeUploader.get_auth_status` (the google libs are already in the image).

## Additional Information Recommended (shipped in v1)

1. **Pipeline upload agent**: today's uploads vs the daily cap (3/day), the 5 most recent uploads (title → YouTube link), pending spool manifest count.
2. **Access health**: cookies status (present/size/age) + OAuth token status per profile (missing/valid/expired) — the two most common VPS failure causes.
3. **Job failure reason**: a FAILED job card shows the `error` field from the status API (not just red).
4. **Disk**: VPS total/free + sizes of `downloads/`, `temp/`, `output/` — a full disk is a documented failure mode.
5. **Config sanity**: `LLM_API_KEY` empty? (title metadata degrades), active `VPS_TRANSCRIPT_MODE`, clip count per finished job.
6. **Processing time** per finished job (started_at → finished) — material for watching the ≤40 min per 1-hour-source target.

Backlog (outside v1): clean `temp/`/`downloads/` buttons, service restart, notifications (Telegram/email) on job failure, `DASHBOARD_PASSWORD`, success/failure trend charts.

## File Structure

```
vps/
├── dashboard.html                # NEW — single-file UI (HTML+CSS+JS inline)
├── main_pipeline.py              # MODIFY — /dashboard + /api/dashboard/* routes
├── dashboard_service.py          # NEW — aggregation logic (summary/system), separated from routes
├── oauth_flow.py                 # NEW — OAuth flow state + exchange + verify (small diagram, testable)
├── docker/docker-compose.yml     # MODIFY — mount ../agent-data:/app/agent-data (rw) on nara-vps
├── tests/
│   ├── test_dashboard_api.py     # NEW — summary/system/cookies (mock fs & scanner)
│   └── test_oauth_flow.py        # NEW — start/finish (InstalledAppFlow mocked), channel verification
├── DEPLOYMENT.md                 # MODIFY — "Dashboard" section (tunnel access, OAuth paste-flow, cookie upload)
├── TESTING.md                    # MODIFY — integration layer: open /dashboard via the tunnel, check panels
└── README.md                     # MODIFY — mention the dashboard
```

---

### Task 1: Backend aggregation — `dashboard_service.py` + GET endpoints

**Files:** Create `vps/dashboard_service.py`, `vps/tests/test_dashboard_api.py`; Modify `vps/main_pipeline.py`.

- [ ] TDD: tests for `build_summary()` — active jobs (from `job_flow.jobs`), history from `scan_output_folder` (mocked, 60s cache), uploads from `/app/agent-data/data/upload_log.json` + `daily_uploads.json` (JSON fixtures), pending spool count (fixture dir). Red → green.
- [ ] TDD: tests for `build_system()` — disk (`shutil.disk_usage` mocked), folder sizes (mocked `du` subprocess, 60s cache), cookies status (3 cases: ok file / missing / **directory footgun**), oauth status per profile (mocked `YouTubeUploader.get_auth_status`), config sanity. Red → green.
- [ ] `GET /api/dashboard/summary` + `/api/dashboard/system` routes in main_pipeline (delegating to dashboard_service).
- [ ] Full suite green in both dirs. Commit: `feat(vps): dashboard summary and system endpoints`.

### Task 2: Cookie upload

**Files:** Modify `vps/dashboard_service.py`, `vps/main_pipeline.py`, `vps/tests/test_dashboard_api.py`.

- [ ] TDD: validation (Netscape header OR ≥1 line with 7 tab-separated columns), writing to `/app/cookies/cookies.txt`, directory-target case → 409 + repair message, max size (e.g. 1MB). Red → green.
- [ ] `POST /api/dashboard/cookies` route (multipart) + same-origin guard.
- [ ] Suite green. Commit: `feat(vps): cookies upload endpoint with validation`.

### Task 3: OAuth loopback-paste flow

**Files:** Create `vps/oauth_flow.py`, `vps/tests/test_oauth_flow.py`; Modify `vps/main_pipeline.py`.

- [ ] TDD: `start(profile_id)` → auth_url contains `redirect_uri=http://localhost:1` + `access_type=offline` + `prompt=consent` (InstalledAppFlow mocked); `finish(profile_id, url)` → parse code → fetch_token → write `creds.to_json()` to the profile's token path → verify channel (mocked) → return info; cases: unknown profile, missing client_secret, invalid code, redirected_url without a code. Red → green.
- [ ] `POST /api/dashboard/oauth/start|finish` routes + guard + in-memory flow state (one active per profile; a new start discards the old one).
- [ ] Suite green. Commit: `feat(vps): oauth loopback-paste flow endpoints`.

### Task 4: Frontend `dashboard.html`

**Files:** Create `vps/dashboard.html`; Modify `vps/main_pipeline.py` (GET /dashboard route).

- [ ] Single file: header + 4 panels (Jobs, Uploads, Access, System); poll `summary` every 15s + `system` on-load/manual; active jobs poll `/api/jobs` every 10s with a per-state progress bar; FAILED cards show `error`; cookie upload form (multipart fetch); OAuth: profile dropdown → "Login YouTube" button (opens auth_url in a new tab) → textarea to paste the redirect URL → finish button → show the bound channel. Simple dark inline CSS, no external dependencies.
- [ ] `GET /dashboard` route (`send_file`). Test: status 200 + text/html content-type.
- [ ] Commit: `feat(vps): dashboard ui`.

### Task 5: Compose mount + documentation

**Files:** Modify `vps/docker/docker-compose.yml`, `vps/DEPLOYMENT.md`, `vps/TESTING.md`, `vps/README.md`.

- [ ] Compose: add `../agent-data:/app/agent-data` (rw) on nara-vps + a comment (server reads state & writes tokens; the agent sees the same host dir).
- [ ] DEPLOYMENT.md: "Dashboard" section — access via `ssh -L 5000:127.0.0.1:5000` → open `http://127.0.0.1:5000/dashboard`; the OAuth paste-flow step by step (including "the browser will say it cannot connect — that is expected, copy the URL"); how to upload cookies from the dashboard replacing the manual touch (keep mentioning the footgun). TESTING.md: add dashboard verification steps (panels populated, OAuth paste yields a bound channel, cookie upload detected). README: one line.
- [ ] `docker compose build` + boot check + open /dashboard via curl (HTML served) — when Docker is available.
- [ ] Commit: `feat(vps): agent-data mount and dashboard docs`.

### Task 6: Review

- [ ] Spec + quality review (the 2-stage pattern used before): endpoint contracts, guard on every new POST, no new dependencies, accurate docs, suite green.

---

## Acceptance Criteria

1. From a PC (via the SSH tunnel), `http://127.0.0.1:5000/dashboard` shows 4 panels with real data.
2. OAuth: signing in from the dashboard produces `tokens/token_<profile_id>.json` that the agent uses IMMEDIATELY, without a restart (the uploader loads the token when needed), and shows the bound channel name.
3. Cookie upload through the dashboard: the file is validated + the panel status updates; the directory footgun is detected with a repair message.
4. Failed jobs are visible with their reasons; today's uploads vs the daily cap are visible.
5. Every dashboard POST is protected by the same-origin guard; no new pip dependencies; the suite stays green (78 + the new N).
