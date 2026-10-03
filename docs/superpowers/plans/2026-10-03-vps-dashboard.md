# VPS Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A small self-hosted dashboard on the nara-vps server for: YouTube OAuth login (paste-flow, no browser on VPS), cookies.txt upload/validation, and job + upload monitoring (success/failure) — plus system health info.

**Architecture:** Extend the existing nara-vps Flask server (`vps/main_pipeline.py`) with `/dashboard` (one static HTML file, vanilla JS, no framework/CDN) and `/api/dashboard/*` JSON endpoints. Agent visibility via one new compose mount (`../agent-data` into the server container — the same host dir the agent already mounts). OAuth uses the loopback-paste flow: server builds the Google auth URL, user opens it on their PC (via SSH tunnel the dashboard itself is reachable), pastes the redirect URL back, server exchanges the code and writes the token file in the exact format the agent uploader already loads.

**Tech stack:** Flask (existing), google-auth-oauthlib (already in the image via agent requirements), vanilla HTML/JS/CSS single file. No new pip dependencies. No build step.

**Parent spec/plan:** extends `vps/` (see `2026-10-02-vps-pipeline-design.md` + its implementation plan). Branch: continue on `feat/vps-pipeline` (or a follow-up branch off it after merge — implementer's call at execution time).

---

## Keputusan Desain

| # | Keputusan | Alasan |
|---|---|---|
| D1 | Dashboard = 1 file statis `vps/dashboard.html` + vanilla JS `fetch()` ke API, diserve Flask di `/dashboard` | "Small" sesuai permintaan; tanpa build step/CDN (VPS ramah offline); nol dependensi baru |
| D2 | Endpoint baru di server yang sama (`main_pipeline.py`), bukan service terpisah | Satu process, satu guard, satu titik deploy; resource VPS hemat |
| D3 | Mount baru `../agent-data:/app/agent-data` (rw) di service `nara-vps` | Server perlu BACA state agent (upload log, daily cap) dan TULIS token OAuth; host dir yang sama sudah di-mount agent, jadi tulisan server langsung terlihat agent |
| D4 | OAuth pakai **loopback-paste flow**: auth URL dengan `redirect_uri=http://localhost:1` → user buka di browser PC → Google redirect ke localhost (gagal koneksi, wajar) → user copy URL lengkap → paste di dashboard → server `fetch_token(code)` + verifikasi channel + tulis `tokens/token_<profile_id>.json` (format `creds.to_json()` — persis yang `Credentials.from_authorized_user_file` di uploader harapkan) | Satu-satunya flow yang jalan tanpa browser di VPS dan tanpa port tambahan; `run_local_server(port=0)` agent tidak bisa dipakai di headless |
| D5 | Model auth tetap: bind 127.0.0.1 + SSH tunnel + same-origin guard di semua POST baru | Konsisten dengan seluruh API; tanpa password tambahan (SSH = trust boundary). `DASHBOARD_PASSWORD` dicatat sebagai backlog opsional |
| D6 | Dashboard read-mostly: satu-satunya aksi tulis = upload cookies + OAuth start/finish | Tombol "clean temp"/"restart" sengaja tidak masuk v1 (kesehatan pipeline jangan bisa diklik salah); dicatat sebagai backlog |

## Endpoint Spec

| Method | Path | Fungsi |
|---|---|---|
| GET | `/dashboard` | Serve `dashboard.html` |
| GET | `/api/dashboard/summary` | Jobs (aktif dari memory + riwayat via `history_scanner.scan_output_folder`, cache 60s) + uploads agent (today count vs `MAX_DAILY_UPLOADS`, recent upload log, jumlah manifest spool/pending) |
| GET | `/api/dashboard/system` | Disk (total/free + size per folder downloads/temp/output, cache 60s), cookies status (exists/size/mtime + deteksi footgun "Docker buat direktori bukan file"), OAuth status per profil (file token/client_secret ada, expiry — file-level saja, tanpa panggilan Google), config sanity (`LLM_API_KEY` terisi? `VPS_TRANSCRIPT_MODE`?) |
| POST | `/api/dashboard/cookies` | Upload multipart `cookiesfile` → validasi format Netscape → tulis ke `/app/cookies/cookies.txt` (dir-mount; host file yang sama dibaca kedua leg via mount yang ada) → return status; kalau target ternyata direktori (footgun) → error 409 dengan instruksi perbaikan |
| POST | `/api/dashboard/oauth/start` | `{profile_id}` → buang state flow lama, buat `InstalledAppFlow` dari client_secret profil, `authorization_url(redirect_uri="http://localhost:1", access_type="offline", prompt="consent")` → return `{auth_url}`; state disimpan in-memory (satu flow aktif per profil) |
| POST | `/api/dashboard/oauth/finish` | `{profile_id, redirected_url}` → parse `code` dari URL → `fetch_token(code, redirect_uri sama)` → `creds.to_json()` ditulis ke `tokens/token_<profile_id>.json` → verifikasi dengan `get_authenticated_channel_info` → return `{channel_id, title, custom_url}` |
| GET | `/api/jobs`, `/api/status/<id>` | Sudah ada — dashboard pakai untuk polling job aktif |

Semua POST baru masuk `_require_same_origin` (pola yang sudah ada). Sumber data: channels.json server baca dari `/app/automation/nara-youtube-agent/config/channels.json` (ikut ter-COPY ke image server); state agent dari `/app/agent-data/data/*.json`; token status reuse `YouTubeUploader.get_auth_status` (google libs sudah ada di image).

## Informasi Tambahan yang Direkomendasikan (terpasang di v1)

1. **Pipeline upload agent**: upload hari ini vs daily cap (3/hari), 5 upload terakhir (judul → link YouTube), jumlah manifest pending di spool.
2. **Kesehatan akses**: status cookies (ada/ukuran/umur) + status token OAuth per profil (missing/valid/expired) — dua penyebab gagal paling umum di VPS.
3. **Alasan kegagalan job**: kartu job FAILED menampilkan field `error` dari status API (bukan cuma merah).
4. **Disk**: total/free VPS + size `downloads/`, `temp/`, `output/` — disk penuh adalah failure mode terdokumentasi.
5. **Config sanity**: `LLM_API_KEY` kosong? (metadata judul degrades), `VPS_TRANSCRIPT_MODE` aktif, jumlah clip per job riwayat.
6. **Durasi proses** per job selesai (started_at → selesai) — bahan memantau target ≤40 menit/1 jam source.

Backlog (di luar v1): tombol bersihkan `temp/`/`downloads/`, restart service, notifikasi (Telegram/email) saat job gagal, `DASHBOARD_PASSWORD`, grafik tren sukses/gagal.

## File Structure

```
vps/
├── dashboard.html                # BARU — UI satu file (HTML+CSS+JS inline)
├── main_pipeline.py              # MODIFY — routes /dashboard + /api/dashboard/*
├── dashboard_service.py          # BARU — logika agregasi (summary/system), pemisah dari routes
├── oauth_flow.py                 # BARU — state flow OAuth + exchange + verify (diagram kecil, testable)
├── docker/docker-compose.yml     # MODIFY — mount ../agent-data:/app/agent-data (rw) di nara-vps
├── tests/
│   ├── test_dashboard_api.py     # BARU — summary/system/cookies (mock fs & scanner)
│   └── test_oauth_flow.py        # BARU — start/finish (InstalledAppFlow dimock), verifikasi channel
├── DEPLOYMENT.md                 # MODIFY — section "Dashboard" (cara akses via tunnel, OAuth paste-flow, upload cookies)
├── TESTING.md                    # MODIFY — layer integration: buka /dashboard via tunnel, cek panel
└── README.md                     # MODIFY — sebutkan dashboard
```

---

### Task 1: Agregasi backend — `dashboard_service.py` + endpoint GET

**Files:** Create `vps/dashboard_service.py`, `vps/tests/test_dashboard_api.py`; Modify `vps/main_pipeline.py`.

- [ ] TDD: test untuk `build_summary()` — jobs aktif (dari `job_flow.jobs`), riwayat dari `scan_output_folder` (dimock, cache 60s), uploads dari `/app/agent-data/data/upload_log.json` + `daily_uploads.json` (fixture JSON), pending spool count (fixture dir). Red → green.
- [ ] TDD: test `build_system()` — disk (`shutil.disk_usage` dimock), folder sizes (subprocess `du` dimock, cache 60s), cookies status (3 kasus: file ok / tidak ada / **footgun direktori**), oauth status per profil (dimock `YouTubeUploader.get_auth_status`), config sanity. Red → green.
- [ ] Routes `GET /api/dashboard/summary` + `/api/dashboard/system` di main_pipeline (delegasi ke dashboard_service).
- [ ] Full suite green kedua dir. Commit: `feat(vps): dashboard summary and system endpoints`.

### Task 2: Upload cookies

**Files:** Modify `vps/dashboard_service.py`, `vps/main_pipeline.py`, `vps/tests/test_dashboard_api.py`.

- [ ] TDD: validasi (Netscape header ATAU ≥1 baris 7 kolom tab), penulisan ke `/app/cookies/cookies.txt`, kasus target-direktori → 409 + pesan perbaikan, ukuran maks (mis. 1MB). Red → green.
- [ ] Route `POST /api/dashboard/cookies` (multipart) + same-origin guard.
- [ ] Suite green. Commit: `feat(vps): cookies upload endpoint with validation`.

### Task 3: OAuth loopback-paste flow

**Files:** Create `vps/oauth_flow.py`, `vps/tests/test_oauth_flow.py`; Modify `vps/main_pipeline.py`.

- [ ] TDD: `start(profile_id)` → auth_url berisi `redirect_uri=http://localhost:1` + `access_type=offline` + `prompt=consent` (InstalledAppFlow dimock); `finish(profile_id, url)` → parse code → fetch_token → tulis `creds.to_json()` ke path token profil → verifikasi channel (dimock) → return info; kasus: profil tidak ada, client_secret hilang, code invalid, redirected_url tanpa code. Red → green.
- [ ] Routes `POST /api/dashboard/oauth/start|finish` + guard + in-memory flow state (satu aktif per profil, start baru membuang yang lama).
- [ ] Suite green. Commit: `feat(vps): oauth loopback-paste flow endpoints`.

### Task 4: Frontend `dashboard.html`

**Files:** Create `vps/dashboard.html`; Modify `vps/main_pipeline.py` (route GET /dashboard).

- [ ] Satu file: header + 4 panel (Jobs, Uploads, Access, System); polling `summary` tiap 15s + `system` on-load/manual; job aktif polling `/api/jobs` tiap 10s dengan progress bar per state; kartu FAILED menampilkan `error`; form upload cookies (multipart fetch); OAuth: dropdown profil → tombol "Login YouTube" (buka auth_url di tab baru) → textarea paste redirect URL → tombol selesaikan → tampilkan channel terikat. Inline CSS gelap sederhana, tanpa dependensi eksternal.
- [ ] Route `GET /dashboard` (`send_file`). Test: status 200 + content-type text/html.
- [ ] Commit: `feat(vps): dashboard ui`.

### Task 5: Compose mount + dokumentasi

**Files:** Modify `vps/docker/docker-compose.yml`, `vps/DEPLOYMENT.md`, `vps/TESTING.md`, `vps/README.md`.

- [ ] Compose: tambah `../agent-data:/app/agent-data` (rw) di nara-vps + komentar (server baca state & tulis token; agent melihat host dir sama).
- [ ] DEPLOYMENT.md: section "Dashboard" — akses via `ssh -L 5000:127.0.0.1:5000` → buka `http://127.0.0.1:5000/dashboard`; cara OAuth paste-flow step-by-step (termasuk "browser akan bilang tidak bisa connect — itu wajar, copy URL-nya"); cara upload cookies dari dashboard menggantikan touch manual (footgun tetap disebut). TESTING.md: tambah langkah verifikasi dashboard (panel terisi, OAuth paste menghasilkan channel terikat, upload cookies terdeteksi). README: satu baris.
- [ ] `docker compose build` + boot check + buka /dashboard via curl (HTML ter-serve) — jika Docker tersedia.
- [ ] Commit: `feat(vps): agent-data mount and dashboard docs`.

### Task 6: Review

- [ ] Spec + quality review (pola 2-tahap seperti sebelumnya): kontrak endpoint, guard di semua POST baru, tanpa dependensi baru, docs akurat, suite green.

---

## Acceptance Criteria

1. Dari PC (via SSH tunnel), `http://127.0.0.1:5000/dashboard` menampilkan 4 panel dengan data nyata.
2. OAuth: login dari dashboard menghasilkan `tokens/token_<profile_id>.json` yang langsung dipakai agent TANPA restart (uploader memuat token saat butuh) dan menampilkan nama channel terikat.
3. Upload cookies lewat dashboard: file tervalidasi + status panel ikut berubah; footgun direktori terdeteksi dengan pesan perbaikan.
4. Job gagal terlihat dengan alasannya; upload hari ini vs daily cap terlihat.
5. Semua POST dashboard dilindungi same-origin guard; tanpa dependensi pip baru; suite tetap green (78 + N baru).
