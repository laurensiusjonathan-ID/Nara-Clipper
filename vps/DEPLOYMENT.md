# Panduan Deployment — Nara VPS Pipeline

Panduan ini mendokumentasikan deployment folder `vps/` ke sebuah VPS 2 core / 4 GB.
Semua path dan command di bawah mengacu ke `docker/docker-compose.yml`, `docker/Dockerfile`,
`docker/entrypoint.sh`, `.env.example`, dan `config.py` apa adanya.

---

## 1. Prasyarat

**Spesifikasi VPS**

- 2 vCPU, 4 GB RAM (pipeline memakai `mem_limit: 3g` untuk server + `512m` untuk agent).
- Disk 20 GB+ (source video 1 jam ≈ 2–4 GB, cache model Whisper ≈ 460 MB, output clips).
- Ubuntu 22.04 / 24.04.

**Swap 2 GB** (wajib — puncak RAM realistis ~2–2,5 GB dari 4 GB):

```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
# permanen:
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

**Install Docker Engine + Compose plugin:**

```bash
curl -fsSL https://get.docker.com | sh
# atau via apt: sudo apt install docker.io docker-compose-v2
sudo usermod -aG docker $USER   # logout/login agar efek
```

**Firewall (ufw) — hanya SSH:**

```bash
sudo ufw allow OpenSSH
sudo ufw enable
```

> **JANGAN buka port 5000.** Server Flask bind ke `127.0.0.1` di network namespace host
> (`network_mode: host` + `config.HOST` default `127.0.0.1`), jadi port 5000 tidak
> pernah ter-expose ke internet. Akses browser hanya lewat SSH tunnel (bagian 2).

---

## 2. Deploy

Dari root repo di PC lokal, copy **hanya folder `vps/`** ke VPS
(`venv-vps/` ada di root repo, bukan di dalam `vps/`, jadi tidak ikut):

```bash
rsync -av vps/ user@vps:~/nara-vps/
```

**Buat `vps/.env` SEBELUM build.** Compose memuat `env_file: ../.env` untuk kedua
service, dan file itu harus sudah ada saat `docker compose` membaca project:

```bash
cd ~/nara-vps
cp .env.example .env
# edit .env — minimal isi LLM_API_KEY
```

> **Efek runtime `LLM_API_KEY`:** dipakai untuk generate judul/caption/hashtag
> YouTube per clip (`metadata_gen.py`, satu panggilan batch LLM per job). Key
> kosong → job tetap jalan sampai COMPLETED, tapi judul upload jatuh ke fallback
> generik "Clip NN" di sisi agent — isi key ini agar hasil upload berjudul
> bermakna. Provider/model ditetapkan di `config.py` (`LLM_API_PROVIDER`).

Build dan jalankan server:

```bash
cd ~/nara-vps/docker
docker compose build
docker compose up -d nara-vps
```

Verifikasi:

```bash
curl http://127.0.0.1:5000/api/health
# -> {"app_mode":"vps","torch_free":true,"version":"1.0.0"}
```

**Topologi akses (penting):** server berjalan dengan `network_mode: host` dan bind
`127.0.0.1:5000` langsung di loopback host. Ini disengaja — same-origin guard hanya
meloloskan request yang `remote_addr`-nya loopback asli; jika memakai publish port
(`-p 127.0.0.1:5000:5000`), trafik ter-NAT lewat userland-proxy Docker sehingga server
melihat client sebagai `172.17.0.1` dan setiap POST browser akan 403.

Akses browser **hanya** via SSH tunnel:

```bash
ssh -L 5000:127.0.0.1:5000 user@vps
# lalu buka http://127.0.0.1:5000 di browser lokal
```

Semua POST yang lewat tunnel tiba di server sebagai `127.0.0.1` (loopback asli) sehingga
lolos guard; sumber non-lokal otomatis 403 (`Forbidden origin`).

---

## 3. Cookie yt-dlp

Satu file cookies di host dipakai oleh **dua leg** sekaligus (keduanya read-only):

| Mount di `docker-compose.yml` | Tujuan di container | Dipakai oleh |
|---|---|---|
| `../cookies/cookies.txt:/app/cookies.txt:ro` | `/app/cookies.txt` | Leg download — `core/downloader.py` membaca `config.COOKIES_FILE` |
| `../cookies:/app/cookies:ro` (mount direktori) | `/app/cookies/` — file efektif yang dibaca: `/app/cookies/cookies.txt` | Leg transkrip — `transcript/provider.py` membaca `YTDLP_COOKIEFILE` |

**FOOTGUN — buat file kosong SEBELUM `up` pertama:**

```bash
mkdir -p ~/nara-vps/cookies
touch ~/nara-vps/cookies/cookies.txt
```

Docker membuat **DIREKTORI** pada bind source yang tidak ada. Kalau `cookies.txt`
dibiarkan tidak ada saat `up` pertama, Docker menciptakan direktori `cookies/cookies.txt`
di host, mount-nya "berhasil", dan pipeline berperilaku salah secara diam-diam
(yt-dlp gagal membaca cookies).

**Mengekspor cookies** dari browser yang sudah login YouTube, di PC lokal:

```bash
yt-dlp --cookies-from-browser firefox --cookies cookies.txt "https://www.youtube.com"
```

(ganti `firefox` dengan `chrome`/`edge`/`brave`; tutup browser tersebut dulu jika
database-nya terkunci — atau pakai ekstensi browser "Get cookies.txt LOCALLY").
Format harus Netscape. Upload ke VPS:

```bash
scp cookies.txt user@vps:~/nara-vps/cookies/cookies.txt
```

**Perpanjangan (cookies kedaluwarsa):** tanda di log `docker logs nara-vps` adalah
error auth/sign-in dari yt-dlp pada leg download atau transkrip. Solusi:

1. Ekspor ulang cookies dari browser (langkah di atas).
2. Ganti isi file di VPS: `cat cookies.txt > ~/nara-vps/cookies/cookies.txt`.
3. Restart kedua service bersamaan: `docker compose restart`
   (restart `nara-vps` saja membuat agent tertinggal di network namespace mati — lihat bagian 5).

---

## 4. Agent auto-upload (profile `auto`)

Service `agent` (container `nara-agent`) adalah pekerja auto-upload yang opt-in
(`profiles: ["auto"]`) dan berbagi network namespace server — request-nya berasal dari
`127.0.0.1` sehingga `NARA_BASE_URL=http://127.0.0.1:5000` dan same-origin guard lolos.

### 4.1 Konfigurasi channel

Di VPS:

```bash
cd ~/nara-vps/agent/config
cp channels.example.json channels.json
```

Edit `channels.json`:

- `sources[].source_channel_id` — ID channel sumber (`UC...`) yang dipantau.
- `routes[]` — pemetaan `source_channel_id` → `upload_profile_id`
  (routing channel sumber ke profil upload tujuan).
- `policy` — `timezone` (default `Asia/Jakarta`), `max_daily_uploads` (default 3),
  `max_clips_per_source`, `privacy_status` (`private`).

Loader (`agent/src/settings.py`) mencari `channels.local.json` → `channels.json` →
`channels.example.json` — yang pertama ditemukan yang dipakai.

### 4.2 OAuth bootstrap di PC LOKAL (bukan di VPS)

Flow OAuth membuka browser lokal, jadi lakukan ini di PC:

```bash
# 0. Dari root repo, masuk folder vps/
cd vps

# 1. Install dependensi agent
pip install -r agent/requirements.txt

# 2. Siapkan config + client secret
cd agent/config && cp channels.example.json channels.json  # samakan dengan di VPS
cd ..
mkdir -p tokens
# unduh OAuth client (tipe Desktop) dari Google Cloud Console,
# simpan sebagai tokens/client_secret_main.json
# (nama file mengikuti client_secret_file pada profil di channels.json)

# 3. Flow OAuth — browser terbuka, token tersimpan otomatis
python run_profile_whoami.py --upload-profile-id main-upload
```

`--upload-profile-id` harus sama dengan `profile_id` di `channels.json` (contoh di atas
memakai `main-upload` dari `channels.example.json`). Script melakukan flow browser dan
menulis token ke `agent/tokens/token_<profile_id>.json` → dengan contoh ini:
`token_main-upload.json`. Output whoami menampilkan channel yang terautentikasi.

### 4.3 Salin token ke VPS

Folder `agent-data/tokens/` di host di-bind ke
`/app/automation/nara-youtube-agent/tokens` di dalam container. Masih dari folder
`vps/` di PC lokal (cwd yang sama dengan §4.2):

```bash
scp agent/tokens/token_main-upload.json agent/tokens/client_secret_main.json \
    user@vps:~/nara-vps/agent-data/tokens/
```

Tidak perlu rebuild — folder ini bind mount, bukan bagian image.

### 4.4 Jalankan agent

```bash
cd ~/nara-vps/docker
docker compose --profile auto up -d
```

Review hasil = **YouTube Studio**. Upload selalu `privacy_status: private`, jadi clip
muncul sebagai **draft private** di channel tujuan — tinjau manual sebelum dipublikasi.

**Tuning** (di `~/nara-vps/.env`, lalu recreate container):

- `MAX_DAILY_UPLOADS` — batas upload per hari per profil (default 3; override env di
  atas nilai policy `channels.json`).
- `AGENT_INTERVAL_SECONDS` — jeda loop agent antar siklus (default 3600; bila tidak
  valid, entrypoint jatuh ke sleep 60 detik).

**Bootstrap run pertama:** siklus pertama hanya menginisialisasi checkpoint (tidak
backfill video lama). Untuk memproses unggahan historis secara manual:

```bash
docker exec nara-agent python /app/automation/nara-youtube-agent/run_once.py --backfill-on-first-run
```

---

## 5. Operasional

**Update versi** — rsync ulang dari repo root, lalu rebuild:

```bash
rsync -av vps/ user@vps:~/nara-vps/
cd ~/nara-vps/docker
docker compose build
docker compose up -d
```

> **Restart KEDUA service bersamaan.** `agent` berbagi network namespace server
> (`network_mode: "service:nara-vps"`). Me-restart `nara-vps` saja membuat agent
> tertinggal di netns yang sudah mati sampai restart berikutnya. `docker compose up -d`
> me-recreate kedua service yang image-nya berubah; bila ragu, pakai
> `docker compose up -d --force-recreate`.

**Log:**

```bash
docker logs -f nara-vps    # server (pipeline + API)
docker logs -f nara-agent  # agent (siklus download/upload)
```

**Cache model HuggingFace** persist di `models/hf/` (bind ke `/root/.cache/huggingface`).
Fallback faster-whisper pertama kali mengunduh ±460 MB — bersiap mengalami satu stage
`TRANSCRIBING` yang lama sekali pada job pertama tanpa subtitle. Setelah itu model
ter-cache dan tidak diunduh lagi.

**Kebersihan disk** — folder `downloads/` dan `temp/` menumpuk file antara; folder
`output/` adalah arsip clip final (JANGAN dihapus — agent membaca dari situ). Contoh
cron hapus file `downloads/` dan `temp/` lebih tua dari 7 hari:

```cron
0 4 * * * find /home/user/nara-vps/downloads /home/user/nara-vps/temp -type f -mtime +7 -delete
```

---

## 6. Keamanan

- **Loopback-only bind** — server bind `127.0.0.1:5000` di netns host; tidak ada port
  yang dipublish ke luar. Ufw cukup membuka SSH saja.
- **Same-origin guard pada semua POST** — `main_pipeline.py` memasang
  `_require_same_origin()` pada setiap route POST (`/api/download-video`, `/api/batch/*`,
  `/api/reframe/*`); hanya sumber loopback dengan Origin/Referer lokal yang lolos,
  sisanya 403 `Forbidden origin`. Agent lolos karena berasal dari loopback netns yang sama.
- **SSH tunnel adalah jalur akses tepercaya** — satu-satunya cara browser mencapai UI.
- **Jangan pernah commit `.env`, cookies, atau token OAuth.** `.env` tidak ikut ke dalam
  image (ada di `.dockerignore`); cookies dan `agent-data/tokens/` hanya bind mount runtime.
- **Rotasi secret** — ganti `LLM_API_KEY` (atau pasang token baru) di `~/nara-vps/.env`
  lalu `docker compose up -d --force-recreate` agar env_file dimuat ulang ke container.
