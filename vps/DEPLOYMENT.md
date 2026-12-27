# Deployment Guide — Nara VPS Pipeline

This guide documents deploying the `vps/` folder to a 2-core / 4 GB VPS. Every path and
command below refers to `docker/docker-compose.yml`, `docker/Dockerfile`,
`docker/entrypoint.sh`, `.env.example`, and `config.py` exactly as they are.

---

## 0. First-time setup (first connection to the VPS)

> Skip this section if the VPS already has a working non-root user + SSH key.

**0.1 First connection** — the VPS provider gives you an IP + the `root` password (check
the provider's panel). From your PC (Git Bash on Windows already has `ssh`):

```bash
ssh root@<VPS_IP>
# accept the fingerprint (yes), enter the password from the provider's panel
```

**0.2 Update + create a working user** (this guide uses a non-root user; example: `nara` —
in the sections that follow, `user@vps` means this user):

```bash
apt update && apt upgrade -y
adduser nara              # set a password, press Enter for the rest
usermod -aG sudo nara
```

**0.3 Install your SSH key from the PC** (Windows OpenSSH has no `ssh-copy-id`;
the `cat` pipe below does the same job):

```bash
ssh-keygen -t ed25519     # only if you have no key yet (saved to ~/.ssh/id_ed25519)

cat ~/.ssh/id_ed25519.pub | ssh nara@<VPS_IP> "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 700 ~/.ssh && chmod 600 ~/.ssh/authorized_keys"

ssh nara@<VPS_IP>         # must log in WITHOUT a password — only then continue
```

**0.4 (Optional, hardening)** once the key is confirmed working, disable root/password
login: edit `/etc/ssh/sshd_config` → `PermitRootLogin no` and `PasswordAuthentication no`,
then `sudo systemctl restart ssh`. Keep your existing SSH session open while testing —
do not lock yourself out.

---

## 1. Prerequisites

**VPS specification**

- 2 vCPU, 4 GB RAM (the pipeline uses `mem_limit: 3g` for the server + `512m` for the agent).
- 20 GB+ disk (a 1-hour source video ≈ 2–4 GB, Whisper model cache ≈ 460 MB, output clips).
- Ubuntu 22.04 / 24.04.

**2 GB swap** (mandatory — the realistic RAM peak is ~2–2.5 GB out of 4 GB):

```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
# make it permanent:
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

**Install Docker Engine + Compose plugin:**

```bash
curl -fsSL https://get.docker.com | sh
# or via apt: sudo apt install docker.io docker-compose-v2
sudo usermod -aG docker $USER   # log out and back in for it to take effect
```

**Firewall (ufw) — SSH only:**

```bash
sudo ufw allow OpenSSH
sudo ufw enable
```

> **Do NOT open port 5000.** The Flask server binds to `127.0.0.1` in the host network
> namespace (`network_mode: host` + `config.HOST` default `127.0.0.1`), so port 5000 is
> never exposed to the internet. Browser access is through an SSH tunnel only (section 2).

---

## 2. Deploy

From the repo root on your local PC, copy **only the `vps/` folder** to the VPS
(`venv-vps/` lives at the repo root, not inside `vps/`, so it does not come along):

```bash
# macOS / Linux / WSL:
rsync -av vps/ nara@<VPS_IP>:~/nara-vps/

# Windows (Git Bash — rsync is not available, use one of these):
scp -r vps nara@<VPS_IP>:~/nara-vps
#   (if ~/nara-vps already exists this nests as ~/nara-vps/vps — remove it first)
# or cleaner, without __pycache__:
tar -cz vps | ssh nara@<VPS_IP> "mkdir -p nara-vps && tar -xz --strip-components=1 -C nara-vps"
```

**Create `vps/.env` BEFORE building.** Compose loads `env_file: ../.env` for both
services, and that file must already exist when `docker compose` reads the project:

```bash
cd ~/nara-vps
cp .env.example .env
# edit .env — at minimum fill in ZAI_API_KEY (or LLM_API_KEY)
```

> **Runtime effect of the LLM key (REQUIRED for clip selection):** it is used by
> `core/ai_clip_detector.py` — the LLM that **picks the clip moments** (time ranges,
> hook, `hook_type`, viral score, per-platform metadata) from the transcript, one call
> per transcript chunk (`AI_CLIP_CHUNK_CHARS`, default 60K characters — a 1-hour episode
> is usually 2–3 chunks). Empty key or LLM failure → the job **FAILS** with the reason
> shown in the dashboard (there is no fallback to non-AI selection; re-run the job once
> the key/endpoint is fixed). After selection succeeds, `metadata_gen.py` only fills in
> metadata for clips the detector returned without a title.
>
> **Default provider: `zai`** (Anthropic-compatible endpoint
> `api.z.ai/api/anthropic/v1/messages`, model `glm-4.7`) — the key comes from
> `ZAI_API_KEY` (the same variable name as the main pipeline's `.env`) or the generic
> `LLM_API_KEY` slot. Switch provider via `LLM_API_PROVIDER` (`vibede` is currently not
> resolving; `clipoxy` is for a local, keyless proxy).
>
> The selection prompt also embeds **campaign guardrails**
> (`CAMPAIGN_CLIP_RULES`, default: the Suara Berkelas campaign rules — no diagnosis,
> no overclaim, no extreme narratives, no attacks on groups, no drama; prefer a
> warm/reflective tone). Override it through the env var for another campaign; set it
> empty to disable.

Build and start the server:

```bash
cd ~/nara-vps/docker
docker compose build
docker compose up -d nara-vps
```

Verify:

```bash
curl http://127.0.0.1:5000/api/health
# -> {"app_mode":"vps","torch_free":true,"version":"1.0.0"}
```

**Access topology (important):** the server runs with `network_mode: host` and binds
`127.0.0.1:5000` directly on the host's loopback. This is deliberate — the same-origin
guard only lets through requests whose `remote_addr` is genuine loopback; with a
published port (`-p 127.0.0.1:5000:5000`) traffic is NATed through Docker's userland
proxy, the server sees the client as `172.17.0.1`, and every browser POST gets a 403.

Browser access is **only** through an SSH tunnel:

```bash
ssh -L 5000:127.0.0.1:5000 user@vps
# then open http://127.0.0.1:5000 in your local browser
```

Every POST arriving through the tunnel reaches the server as `127.0.0.1` (genuine
loopback) and passes the guard; non-local sources get a 403 (`Forbidden origin`).

---

## 3. yt-dlp cookies

One cookies file on the host is used by **two legs** at once (both read-only):

| Mount in `docker-compose.yml` | Destination in the container | Used by |
|---|---|---|
| `../cookies/cookies.txt:/app/cookies.txt:ro` | `/app/cookies.txt` | Download leg — `core/downloader.py` reads `config.COOKIES_FILE` |
| `../cookies:/app/cookies:ro` (directory mount) | `/app/cookies/` — the effective file read: `/app/cookies/cookies.txt` | Transcript leg — `transcript/provider.py` reads `YTDLP_COOKIEFILE` |

**FOOTGUN — create the empty file BEFORE the first `up`:**

```bash
mkdir -p ~/nara-vps/cookies
touch ~/nara-vps/cookies/cookies.txt
# OAuth token folder (dashboard + agent) — create it NOW as your user,
# rather than letting Docker create it as root on the first `up`:
mkdir -p ~/nara-vps/agent-data/tokens
```

Check the token folder's ownership: `ls -ld ~/nara-vps/agent-data/tokens` must be owned
by your user; if it is `root` (Docker already created it during `docker compose up`), fix
it: `sudo chown -R $USER ~/nara-vps/agent-data` — otherwise `scp`-ing the client secret,
or the dashboard writing a token, fails with permission denied.

Docker creates a **DIRECTORY** at a bind source that does not exist. If `cookies.txt` is
missing on the first `up`, Docker creates a `cookies/cookies.txt` directory on the host,
the mount "succeeds", and the pipeline misbehaves silently (yt-dlp cannot read the
cookies).

**Exporting cookies** from a browser that is signed in to YouTube, on the local PC:

```bash
yt-dlp --cookies-from-browser firefox --cookies cookies.txt "https://www.youtube.com"
```

(replace `firefox` with `chrome`/`edge`/`brave`; close that browser first if its database
is locked — or use the "Get cookies.txt LOCALLY" browser extension). The format must be
Netscape. Upload it to the VPS:

```bash
scp cookies.txt user@vps:~/nara-vps/cookies/cookies.txt
```

**Renewal (expired cookies):** the tell-tale sign in `docker logs nara-vps` is auth /
sign-in errors from yt-dlp on the download or transcript leg. Fix:

1. Re-export the cookies from the browser (step above).
2. Replace the file's contents on the VPS: `cat cookies.txt > ~/nara-vps/cookies/cookies.txt`.
3. Restart both services together: `docker compose restart`
   (restarting `nara-vps` alone strands the agent in a dead network namespace — see section 6).

---

## 4. Auto-upload agent (profile `auto`)

The `agent` service (container `nara-agent`) is an opt-in auto-upload worker
(`profiles: ["auto"]`) that shares the server's network namespace — its requests originate
from `127.0.0.1`, so `NARA_BASE_URL=http://127.0.0.1:5000` works and the same-origin guard
passes.

### 4.1 Channel configuration

On the VPS:

```bash
cd ~/nara-vps/agent/config
cp channels.example.json channels.json
```

Edit `channels.json`:

- `sources[].source_channel_id` — the source channel ID (`UC...`) to watch.
- `routes[]` — the mapping `source_channel_id` → `upload_profile_id`
  (routing a source channel to a target upload profile).
- `policy` — `timezone` (default `Asia/Jakarta`), `max_daily_uploads` (default 3),
  `max_clips_per_source`, `privacy_status` (`private`).

The loader (`agent/src/settings.py`) looks for `channels.local.json` → `channels.json` →
`channels.example.json` — the first one found is used.

### 4.2 OAuth bootstrap on the LOCAL PC (not on the VPS)

> **Easier route: the dashboard** (section 5) — sign in to YouTube straight from your
> browser through the SSH tunnel, without installing the agent's dependencies on your PC.
> The paste-flow is described in §5.3. The manual path below still works as a fallback.

The OAuth flow opens a local browser, so do this on your PC:

```bash
# 0. From the repo root, enter the vps/ folder
cd vps

# 1. Install the agent's dependencies
pip install -r agent/requirements.txt

# 2. Prepare the config + client secret
cd agent/config && cp channels.example.json channels.json  # keep it identical to the one on the VPS
cd ..
mkdir -p tokens
# download the OAuth client (Desktop type) from Google Cloud Console,
# save it as tokens/client_secret_main.json
# (the file name follows client_secret_file in the profile in channels.json)

# 3. OAuth flow — a browser opens, the token is saved automatically
python run_profile_whoami.py --upload-profile-id main-upload
```

`--upload-profile-id` must match the `profile_id` in `channels.json` (the example above
uses `main-upload` from `channels.example.json`). The script runs the browser flow and
writes the token to `agent/tokens/token_<profile_id>.json` → with this example:
`token_main-upload.json`. The whoami output shows the authenticated channel.

### 4.3 Copy the token to the VPS

The host folder `agent-data/tokens/` is bind-mounted to
`/app/automation/nara-youtube-agent/tokens` inside the container. Still from the `vps/`
folder on the local PC (same cwd as §4.2):

```bash
scp agent/tokens/token_main-upload.json agent/tokens/client_secret_main.json \
    user@vps:~/nara-vps/agent-data/tokens/
```

No rebuild needed — this folder is a bind mount, not part of the image.

### 4.4 Run the agent

```bash
cd ~/nara-vps/docker
docker compose --profile auto up -d
```

Results are reviewed in **YouTube Studio**. Uploads are always `privacy_status: private`,
so clips appear as **private drafts** on the target channel — review them manually before
publishing. (This is the default mode; [4.5](#45-publish-through-tebarapp-scheduled-public-posts)
replaces it with scheduled public posts through tebar.app.)

**Tuning** (in `~/nara-vps/.env`, then recreate the container):

- `MAX_DAILY_UPLOADS` — upload cap per day per profile (default 3; the env override wins
  over the `channels.json` policy value).
- `AGENT_INTERVAL_SECONDS` — the agent's loop delay between cycles (default 3600; if the
  value is invalid, the entrypoint falls back to a 60-second sleep).

**First-run bootstrap:** the first cycle only initializes the checkpoint (it does not
backfill old videos). To process historical uploads manually:

```bash
docker exec nara-agent python /app/automation/nara-youtube-agent/run_once.py --backfill-on-first-run
```

### 4.5 Publish through tebar.app (scheduled public posts)

Two publish phases talk to tebar.app, both switched on by `TEBAR_API_KEY`:

- **QC loop** (`run_upload_only.py`, the default): the top clips of the day become
  **private** Tebar posts right away — for review.
- **Scheduler** (`run_tebar_schedule.py`): each cycle it decides which clip goes into which
  upcoming time slot and creates **one Tebar post per slot — YouTube + TikTok together —
  public, at the scheduled time**.

Adding a `tebar` block to `channels.json` switches the agent loop from the first to the
second. Until then the QC loop keeps running, so nothing goes quiet by accident.

**Requirements**

- A paid Tebar plan — Starter or higher. The Free plan has no API access (`403
  plan_required`). Starter allows videos up to 500 MB; clips are 30–90 s.
- A Tebar API key with write access.
- The YouTube channel (and, for TikTok, a **public** TikTok account) connected in the
  Tebar dashboard.

**Setup**

```bash
# 1. ~/nara-vps/.env — TEBAR_API_KEY and TEBAR_YOUTUBE_ACCOUNT_ID are the QC loop's
#    variables and the scheduler reuses them. The TikTok target has its own:
TEBAR_TIKTOK_ACCOUNT_ID=<id>        # may stay empty: YouTube then starts alone

# 2. ~/nara-vps/agent/config/channels.json — put the object from
#    agent/config/tebar.example.json under a top-level "tebar" key (schedule,
#    targets, platform options). It is deliberately not part of channels.example.json:
#    that file is the fallback when channels.json is missing, and it must never
#    switch a deployment to public posts.
#    The YouTube target posts to upload_profiles[].tebar_account_id, the binding
#    the QC uploader already uses (TEBAR_YOUTUBE_ACCOUNT_ID as fallback).

# 3. with the agent container (profile auto): its config is baked into the image
cd ~/nara-vps/docker
docker compose build agent && docker compose --profile auto up -d agent

# 4. check key, accounts, YouTube upload quota and the posts endpoint — creates nothing
docker exec nara-agent python /app/automation/nara-youtube-agent/run_tebar_schedule.py --verify

# 5. the plan for the open slots — nothing uploaded, created, cancelled or locked
docker exec nara-agent python /app/automation/nara-youtube-agent/run_tebar_schedule.py --dry-run
```

**Without the agent container** (a deployment that runs the pipeline container only, as in
the Dokploy variant): the scheduler just needs to run regularly — hourly is enough, since
posts live in Tebar once created, or twice in the morning with the decide-once settings
(further down). For example from cron, against the `nara-vps` container:

```bash
docker exec nara-vps python /app/automation/nara-youtube-agent/run_tebar_schedule.py
```

Exit codes: `0` fine · `1` a slot failed or was missed, or a scheduled post ended `failed`/`partial`
in Tebar (retry it from the Tebar dashboard) · `2` config problem · `3` no `tebar` block in
`channels.json`.

The cycle line ends with `published=N post_failed=N` — what Tebar did since the previous cycle —
and the slot list with permalinks is printed when either is non-zero, so an hourly wrapper only
has to forward the output of those cycles (and of every non-zero exit).

**How the schedule is decided** (each cycle: download check → scheduler)

| Step | What happens |
|---|---|
| Window | Only slots inside `days_ahead` are planned (default 2 = today + tomorrow). Nothing is scheduled further out, so a new episode never queues behind old content. |
| Choice | `priority = score + freshness bonus` (the bonus decays to zero over `freshness_horizon_hours`). The best clip of the day gets the day's **last** slot (evening), at most `max_per_episode_per_day` clips per episode per day. `min_score` and `max_age_days` filter the pool. Locked and published slots count towards that cap, and one episode does not take two slots in a row while another episode has a clip. |
| Takeover | A slot further away than `min_lead_minutes` is re-planned every cycle (not with `lock_on_plan`, see below): when a fresh episode outranks what an older clip is holding, the old post is cancelled **first** and the new one created after it. |
| Lock | Inside the lead window the slot is frozen and written to `upload_log.json` (it shows up under uploads in the dashboard). |
| After the slot | The next cycle reads the outcome from Tebar. `published` closes the slot; `failed`/`partial` makes the cycle exit `1` — nothing is retried behind your back. |
| Human veto | A post cancelled by hand in the Tebar dashboard leaves that slot empty and excludes that clip for good. A slot that already holds a Tebar post the scheduler did not create is tracked but never touched. |

Defaults: `07:00`, `12:30`, `20:00` in the agent timezone, 3 per day, 30-minute lead,
at most 2 clips per episode per day.

**Decide once a day** (`lock_on_plan` + `last_day_until`)

The rolling window re-plans every open slot on every cycle, so a slot keeps moving until it
is 30 minutes out. That pays off with hourly cycles after every job; when the clipper runs
once in the morning it only churns — and an hourly cycle right after midnight fills the
whole window from yesterday's pool. Decide once instead: the settings below make the window
"the rest of today + tomorrow's first slot" and freeze every slot the moment its post
exists.

```json
"days_ahead": 2,
"last_day_until": "07:00",
"lock_on_plan": true
```

| Setting | Effect |
|---|---|
| `lock_on_plan` | A slot is frozen as soon as its post is created — the freeze of the lead window, upload row included — and never re-planned. A run only fills slots that are still empty, so a second run the same day is a retry and nothing else. |
| `last_day_until` | On the last day of the window only the slots up to this time are planned; `07:00` leaves tomorrow's later slots for tomorrow. Needs `days_ahead >= 2`. |

Run it twice in the morning. On the production VPS that is two Hermes cron jobs
([`vps/skills/hermes-tebar-scheduler`](skills/hermes-tebar-scheduler/README.md)). Plain cron
works too, but Debian/Ubuntu cron **ignores `CRON_TZ`**: write the times in the host's time
zone. The lines below are for a host on Asia/Jakarta — shift them on a UTC or UTC+8 host:

```cron
0 11 * * *   docker exec nara-vps python /app/automation/nara-youtube-agent/run_tebar_schedule.py
30 11 * * *  docker exec nara-vps python /app/automation/nara-youtube-agent/run_tebar_schedule.py
```

- **11:00 is the decision.** The morning's clips are in the pool (the production VPS finishes
  them by about 07:00). It has to be at least `min_lead_minutes` before the first slot of the
  day: 12:00 is already too late for a 12:30 slot.
- **11:30 is the retry.** A post Tebar did not accept at 11:00, or whose answer never
  arrived, is completed here. When everything is in place the run changes nothing.
- An optional evening run reads the day's outcome while it is still fresh
  (`published=` / `post_failed=` in the cycle line).
- Not with hourly cycles (the agent container's loop, an hourly cron): the cycle right after
  midnight would fill the window from yesterday's pool and freeze it.
- Posts already in Tebar when the settings are added are frozen as they are by the first run.
  `--dry-run` shows only what is still open, so `open slots: 0` after a decision is normal;
  `--status` lists the frozen slots.
- A create whose outcome is still unknown once its slot has passed is not replayed: the slot
  counts as missed, the log says `check the Tebar dashboard`.

**State**

- `agent-data/data/tebar_state.json` is the scheduler's record of which Tebar post sits in
  which slot. Back it up with the rest of `agent-data/`. If it is lost, the scheduler asks
  Tebar which slots are already taken and leaves those alone instead of posting twice; if
  it cannot be read, the scheduler stops rather than guessing.
- State is saved before every call that changes something in Tebar, and a create whose
  outcome is unknown is replayed with the same idempotency key. The failure mode is an
  empty slot, never a double post.

**Operating notes**

```bash
# upcoming slots + their Tebar post status
docker exec nara-agent python /app/automation/nara-youtube-agent/run_tebar_schedule.py --status
```

- Tebar publishes at the scheduled time itself, so a stopped VPS does not delay posts that
  are already scheduled.
- YouTube through Tebar uses an **upload quota shared by every Tebar user** (and 10 videos
  per day for your own Tebar account — the QC loop's private posts count too). The quota
  resets around 14.00–15.00 WIB; when it is used up, posts wait and go out after the reset:
  the 20:00 slot is the safe one, a morning slot may come out late. `--verify` prints the
  quota.
- `MAX_DAILY_UPLOADS` does not apply to the scheduler — the number of slots per day is the
  cap.
- **Cutting over from the QC loop:** stop whatever triggers `run_upload_only.py` (the agent
  loop switches by itself; a cron job does not). Left running, it keeps turning the newest
  clips into private posts next to the scheduler's public ones. Private posts never block a
  clip — only a public or scheduled upload does — so nothing is posted twice either way.
- A row is written to `upload_log.json` when a slot locks (same fields as the QC loop's
  rows), which is also what stops `run_upload_only.py` from ever re-uploading a scheduled
  clip.
- The first cycle that creates a post is the real test of the scheduled post shape (read
  calls were verified against the live API on 2026-12-14): watch the Tebar calendar and
  `agent-data/logs/agent.log` on day one. To validate the chain without anything going
  public, start with `"privacy": "unlisted"` in the YouTube target options and switch to
  `"public"` once the first posts have gone out.

---

## 5. Dashboard

The server ships a single-file dashboard (`dashboard.html`, no external dependencies) for
monitoring the pipeline, managing cookies, and signing in to YouTube through OAuth straight
from the browser.

### 5.1 Access

The trust model is the same as the API: loopback-bound server + same-origin guard on every
dashboard POST (no extra password — SSH is the trust boundary). Open it through the same
SSH tunnel:

```bash
ssh -L 5000:127.0.0.1:5000 user@vps
# then open http://127.0.0.1:5000/dashboard in your local browser
```

The dashboard reads the agent's state through the `../agent-data:/app/agent-data` mount
(see `docker/docker-compose.yml`) — the same host folder the agent uses, so an upload
log/token written by the server is visible to the agent immediately, without a restart.

**Panels:**

| Panel | Contents |
|---|---|
| **Jobs** | Active jobs (state + progress bar + message; a FAILED job shows its **failure reason**) and a history table of finished jobs (title, date, clip count, processing time). |
| **Uploads** | Today's uploads vs the daily cap (default 3), the 5 most recent uploads (title → YouTube link), number of manifests waiting in the spool. |
| **Access** | Cookie status per path (present/size/age; directory-footgun detection) + upload form; OAuth token status per profile + paste-flow login. |
| **System** | Disk (free/total), size of the downloads/temp/output folders, config sanity (`LLM_API_KEY`, transcript mode, clip scoring). |

### 5.2 Uploading cookies from the dashboard

An alternative to the manual `scp` in section 3: export `cookies.txt` from a browser that
is signed in to YouTube (`yt-dlp --cookies-from-browser <browser>` or the "Get cookies.txt
LOCALLY" extension, Netscape format), then in the **Access** panel choose the file →
**Upload cookies.txt**. The file is validated (Netscape header / 7 tab-separated columns
per line), written atomically to the file both legs read, and the panel immediately shows
the new size/age. After uploading, run `docker compose restart` so the download leg uses
the new cookies (the transcript leg picks them up automatically — it reads the same file).

If the upload is rejected with **409**, the target path is a DIRECTORY (the Docker footgun
from section 3): run the repair command shown in the message
(`rm -rf cookies/cookies.txt && touch cookies/cookies.txt` on the host), then try again.

### 5.3 YouTube login (OAuth paste-flow)

The only OAuth flow that works without a browser on the VPS: the loopback redirect fails
to connect **by design** — it is the URL that gets pasted.

1. **Prepare the client secret** in `~/nara-vps/agent-data/tokens/` — download an OAuth
   client (**Desktop app** type, YouTube Data API v3) from Google Cloud Console and save
   it as `client_secret_main.json` (the name follows `client_secret_file` in the profile
   in `channels.json`, section 4.1). This folder is the same bind mount the agent reads.
2. In the dashboard, panel **Access** → pick a profile (the dropdown is filled from
   `channels.json`) → **Login YouTube** — a new tab opens the Google login page.
3. Choose the target account/channel → consent. The browser then redirects to
   `localhost:1` and **FAILS to connect — that is expected**; copy the full URL from the
   address bar.
4. Paste the URL into the textarea in the dashboard → **Selesaikan** ("Finish"). The
   channel name appearing means the token is saved to
   `agent-data/tokens/token_<profile_id>.json` and **the agent picks it up immediately,
   without a restart** (the uploader loads the token when it needs it).
5. If you instead see a note like "token saved, but channel verification failed": the
   token is safe — check the VPS's connectivity to `googleapis.com`, then refresh the
   page; the Access panel shows the bound channel once the token is valid.

---

## 6. Operations

**Upgrading** — copy the `vps/` folder again (commands in section 2, including the
Windows variants), then rebuild:

```bash
rsync -av vps/ user@vps:~/nara-vps/
cd ~/nara-vps/docker
docker compose build
docker compose up -d
```

> **Restart BOTH services together.** `agent` shares the server's network namespace
> (`network_mode: "service:nara-vps"`). Restarting `nara-vps` alone strands the agent in
> a netns that is already dead until the next restart. `docker compose up -d` recreates
> both services whose image changed; when in doubt, use
> `docker compose up -d --force-recreate`.

**Logs:**

```bash
docker logs -f nara-vps    # server (pipeline + API)
docker logs -f nara-agent  # agent (download/upload cycles)
```

**HuggingFace model cache** persists in `models/hf/` (bound to `/root/.cache/huggingface`).
The first faster-whisper fallback downloads ≈460 MB — expect one very long `TRANSCRIBING`
stage on the first job without subtitles. After that the model is cached and not
downloaded again.

**Disk hygiene (automatic retention)** — one 1-hour job leaves ≈1.7 GB in `temp/` (source
+ intermediates) and ≈160 MB in `output/` (final clips). Without cleanup, a 60–80 GB disk
fills up in 2–3 weeks. Use the `retention.py` script (at the root of `vps/`, stdlib-only):

```bash
# dry-run first (the default) — see what would be deleted:
python3 retention.py
# delete for real: temp > 7 days, output > 30 days
python3 retention.py --apply
```

Install a daily off-peak cron job:

```cron
0 4 * * * cd /home/user/nara-vps && python3 retention.py --apply >> logs/retention.log 2>&1
```

> **`output/` retention MUST be longer than the agent's upload window.** Clips that have
> not been uploaded yet wait in `output/` until the daily quota allows (realistically at
> most ~5 days for 13 clips at 3 uploads/day). The default of 30 days gives a 6x margin —
> do not shorten it below the window, or clips that have not gone up yet are lost. 7 days
> for `temp/` is safe: nothing reads its contents once the job is COMPLETED. The script
> only touches job folders by age (mtime); stray files outside job folders are left alone.

---

## 7. Security

- **Loopback-only bind** — the server binds `127.0.0.1:5000` in the host netns; no port is
  published outward. Opening only SSH in ufw is enough.
- **Same-origin guard on every POST** — `main_pipeline.py` installs `_require_same_origin()`
  on every POST route (`/api/download-video`, `/api/batch/*`, `/api/reframe/*`); only
  loopback sources with a local Origin/Referer pass, everything else gets a 403
  `Forbidden origin`. The agent passes because it originates from the same loopback netns.
- **The SSH tunnel is the trusted access path** — the only way a browser reaches the UI.
- **Never commit `.env`, cookies, or OAuth tokens.** `.env` stays out of the image (it is
  in `.dockerignore`); cookies and `agent-data/tokens/` are runtime bind mounts only. The
  repository `.gitignore` covers all of them — keep it that way.
- **Secret rotation** — change `LLM_API_KEY` (or install a new token) in `~/nara-vps/.env`,
  then `docker compose up -d --force-recreate` so the env_file is reloaded into the
  container.
