# Panduan Deployment — Nara VPS Pipeline

Panduan ini mendokumentasikan deployment folder `vps/` ke sebuah VPS 2 core / 4 GB.
Semua path dan command di bawah mengacu ke `docker/docker-compose.yml`, `docker/Dockerfile`,
`docker/entrypoint.sh`, `.env.example`, dan `config.py` apa adanya.

---

## 0. Persiapan awal (konek VPS pertama kali)

> Lewati bagian ini kalau VPS sudah punya user non-root + SSH key yang jalan.

**0.1 Koneksi pertama** — provider VPS memberi IP + password `root` (cek panel provider).
Dari PC (Git Bash di Windows sudah punya `ssh`):

```bash
ssh root@<IP_VPS>
# terima fingerprint (yes), masukkan password dari panel provider
```

**0.2 Update + buat user kerja** (panduan ini memakai user non-root; contoh: `nara` —
di bagian-bagian berikutnya, `user@vps` = user ini):

```bash
apt update && apt upgrade -y
adduser nara              # isi password, sisanya enter
usermod -aG sudo nara
```

**0.3 Pasang SSH key dari PC** (Windows OpenSSH tidak punya `ssh-copy-id`;
pipe `cat` di bawah fungsinya sama):

```bash
ssh-keygen -t ed25519     # kalau belum punya key (tersimpan di ~/.ssh/id_ed25519)

cat ~/.ssh/id_ed25519.pub | ssh nara@<IP_VPS> "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 700 ~/.ssh && chmod 600 ~/.ssh/authorized_keys"

ssh nara@<IP_VPS>         # harus masuk TANPA password — baru lanjut
```

**0.4 (Opsional, hardening)** setelah key pasti jalan, matikan login root/password:
edit `/etc/ssh/sshd_config` → `PermitRootLogin no` dan `PasswordAuthentication no`,
lalu `sudo systemctl restart ssh`. Pastikan sesi SSH yang lama masih terbuka saat
menguji, jangan lock diri sendiri keluar.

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
# macOS / Linux / WSL:
rsync -av vps/ nara@<IP_VPS>:~/nara-vps/

# Windows (Git Bash — rsync tidak tersedia, pakai salah satu dari ini):
scp -r vps nara@<IP_VPS>:~/nara-vps
#   (kalau ~/nara-vps sudah ada, hasilnya nyarang jadi ~/nara-vps/vps — hapus dulu)
# atau lebih bersih tanpa __pycache__:
tar -cz vps | ssh nara@<IP_VPS> "mkdir -p nara-vps && tar -xz --strip-components=1 -C nara-vps"
```

**Buat `vps/.env` SEBELUM build.** Compose memuat `env_file: ../.env` untuk kedua
service, dan file itu harus sudah ada saat `docker compose` membaca project:

```bash
cd ~/nara-vps
cp .env.example .env
# edit .env — minimal isi ZAI_API_KEY (atau LLM_API_KEY)
```

> **Efek runtime key LLM (WAJIB untuk seleksi clip):** dipakai oleh
> `core/ai_clip_detector.py` — LLM yang **memilih momen clip** (batas waktu,
> hook, `hook_type`, skor viral, metadata per platform) dari transkrip,
> satu panggilan per chunk transkrip (`AI_CLIP_CHUNK_CHARS`, default 60K
> karakter — episode 1 jam biasanya 2–3 chunk). Key kosong atau LLM gagal →
> job **FAILED** dengan alasan di dashboard (tidak ada fallback ke seleksi
> non-AI; re-run job setelah key/endpoint beres). Setelah seleksi sukses,
> `metadata_gen.py` hanya mengisi metadata untuk clip yang detector lewatkan
> tanpa judul.
>
> **Provider default: `zai`** (endpoint Anthropic-compatible
> `api.z.ai/api/anthropic/v1/messages`, model `glm-4.7`) — key diisi via
> `ZAI_API_KEY` (nama var yang sama dengan `.env` pipeline utama) atau slot
> generik `LLM_API_KEY`. Ganti provider via `LLM_API_PROVIDER` (`vibede`
> sedang tidak resolve; `clipoxy` untuk proxy lokal tanpa key).
>
> Prompt seleksi juga menyematkan **campaign guardrails**
> (`CAMPAIGN_CLIP_RULES`, default: rules campaign Suara Berkelas — no
> diagnosis, no overclaim, no narasi ekstrem, no serangan kelompok, no
> drama; utamakan nada hangat/reflektif). Override via env untuk campaign
> lain; kosongkan untuk menonaktifkan.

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
# folder token OAuth (dashboard + agent) — buat SEKARANG sebagai user,
# bukan dibiarkan Docker buat otomatis sebagai root saat `up` pertama:
mkdir -p ~/nara-vps/agent-data/tokens
```

Cek kepemilikan folder token: `ls -ld ~/nara-vps/agent-data/tokens` harus milik
user anda; kalau `root` (terlanjur dibuat `docker compose up`), perbaiki:
`sudo chown -R $USER ~/nara-vps/agent-data` — kalau tidak, `scp` client secret
atau penulisan token dari dashboard akan gagal permission denied.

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
   (restart `nara-vps` saja membuat agent tertinggal di network namespace mati — lihat bagian 6).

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

> **Cara lebih mudah: dashboard** (bagian 5) — login YouTube langsung dari browser
> lewat SSH tunnel, tanpa install dependensi agent di PC. Paste-flow-nya dijelaskan
> di §5.3. Jalur manual di bawah tetap berlaku sebagai fallback.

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

## 5. Dashboard

Server menyertakan dashboard satu file (`dashboard.html`, tanpa dependensi eksternal)
untuk memantau pipeline, mengelola cookies, dan login YouTube OAuth langsung dari
browser.

### 5.1 Akses

Model kepercayaan sama dengan API: server bind loopback + same-origin guard di semua
POST dashboard (tanpa password tambahan — SSH adalah trust boundary). Buka lewat
SSH tunnel yang sama:

```bash
ssh -L 5000:127.0.0.1:5000 user@vps
# lalu buka http://127.0.0.1:5000/dashboard di browser lokal
```

Dashboard membaca state agent lewat mount baru `../agent-data:/app/agent-data`
(lihat `docker/docker-compose.yml`) — folder host yang sama yang dipakai agent, jadi
upload log/token yang ditulis server langsung terlihat agent tanpa restart.

**Isi panel:**

| Panel | Isi |
|---|---|
| **Jobs** | Job aktif (state + progress bar + pesan; job FAILED menampilkan **alasan gagal**-nya) dan tabel riwayat job selesai (judul, tanggal, jumlah clip, durasi proses). |
| **Uploads** | Upload hari ini vs batas harian (default 3), 5 upload terakhir (judul → link YouTube), jumlah manifest menunggu di spool. |
| **Access** | Status cookies per path (ada/ukuran/umur; deteksi footgun direktori) + form upload; status token OAuth per profil + login paste-flow. |
| **System** | Disk (bebas/total), ukuran folder downloads/temp/output, sanity config (`LLM_API_KEY`, mode transkrip, clip scoring). |

### 5.2 Upload cookies dari dashboard

Alternatif `scp` manual di bagian 3: ekspor `cookies.txt` dari browser yang login
YouTube (`yt-dlp --cookies-from-browser <browser>` atau ekstensi "Get cookies.txt
LOCALLY", format Netscape), lalu di panel **Access** pilih file → **Upload
cookies.txt**. File tervalidasi (header Netscape / baris 7 kolom tab), ditulis atomik
ke file yang dibaca kedua leg, dan panel langsung menampilkan ukuran/umur terbaru.
Setelah upload, jalankan `docker compose restart` agar leg download memakai cookies
baru (leg transkrip otomatis — membaca file yang sama).

Kalau upload ditolak **409** berarti path target ternyata DIREKTORI (footgun Docker —
bagian 3): jalankan perintah perbaikan yang ditampilkan di pesan
(`rm -rf cookies/cookies.txt && touch cookies/cookies.txt` di host), lalu coba lagi.

### 5.3 Login YouTube (OAuth paste-flow)

Satu-satunya flow OAuth yang jalan tanpa browser di VPS: redirect loopback gagal
connect **by design**, URL-nya yang di-paste.

1. **Siapkan client secret** di `~/nara-vps/agent-data/tokens/` — unduh OAuth client
   (tipe **Desktop app**, YouTube Data API v3) dari Google Cloud Console, simpan
   sebagai `client_secret_main.json` (nama mengikuti `client_secret_file` pada profil
   di `channels.json`, bagian 4.1). Folder ini bind mount yang sama dengan yang
   dibaca agent.
2. Di dashboard, panel **Access** → pilih profil (dropdown terisi dari
   `channels.json`) → **Login YouTube** — tab baru membuka halaman login Google.
3. Pilih akun/channel tujuan → setuju. Browser lalu redirect ke `localhost:1` dan
   **GAGAL connect — itu wajar**; copy URL lengkap dari address bar.
4. Paste URL ke textarea di dashboard → **Selesaikan**. Nama channel muncul =
   token tersimpan di `agent-data/tokens/token_<profile_id>.json` dan **langsung
   dipakai agent tanpa restart** (uploader memuat token saat dibutuhkan).
5. Kalau yang muncul catatan "token tersimpan, tapi verifikasi channel gagal":
   token sudah aman — cek konektivitas VPS ke `googleapis.com`, lalu refresh
   halaman; panel Access akan menampilkan channel terikat setelah token valid.

---

## 6. Operasional

**Update versi** — copy ulang folder `vps/` (perintah di bagian 2, termasuk varian
Windows), lalu rebuild:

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

**Kebersihan disk (retensi otomatis)** — satu job 1 jam menghasilkan ±1,7 GB di
`temp/` (source + intermediates) dan ±160 MB di `output/` (clip final). Tanpa
pembersihan, disk 60–80 GB penuh dalam 2–3 minggu. Gunakan script `retention.py`
(di root `vps/`, stdlib-only):

```bash
# dry-run dulu (default) — lihat apa yang akan dihapus:
python3 retention.py
# hapus beneran: temp > 7 hari, output > 30 hari
python3 retention.py --apply
```

Pasang cron harian jam off-peak:

```cron
0 4 * * * cd /home/user/nara-vps && python3 retention.py --apply >> logs/retention.log 2>&1
```

> **Retensi `output/` HARUS lebih panjang dari window upload agent.** Clip yang
> belum ke-upload menunggu di `output/` sampai kuota harian tersedia (realistis
> maksimal ~5 hari untuk 13 clip @ 3 upload/hari). Default 30 hari memberi
> margin 6x — jangan diperpendek melewati window, clip yang belum naik akan
> hilang. `temp/` 7 hari aman: setelah job COMPLETED isinya tidak dibaca lagi.
> Script hanya menyentuh folder job berdasarkan umur (mtime); file liar di
> luar folder job tidak disentuh.

---

## 7. Keamanan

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
