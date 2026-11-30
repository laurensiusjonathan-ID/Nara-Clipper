# Panduan Testing — Nara VPS Pipeline

Tiga lapis pengujian: unit (PC lokal), integration (PC lokal, Docker Desktop),
dan E2E (di VPS sungguhan).

---

## 1. Unit test (PC lokal)

Dari folder `vps/` dengan venv khusus VPS (Windows; venv ada di root repo):

```bash
cd vps
../venv-vps/Scripts/python.exe -m pytest tests/ -v
```

Python 3.11 apa pun dengan `vps/requirements.txt` terpasang juga bisa:

```bash
python -m pytest tests/ -v
```

Total **78 test**, mencakup:

| File | Cakupan |
|---|---|
| `tests/test_youtube_subs.py` | Parser subtitle (json3 / auto-subs) |
| `tests/test_gate.py` | Pre-gate 1080p (meta yt-dlp + ffprobe) |
| `tests/test_provider.py` | Rantai transcript provider (subs → whisper) |
| `tests/test_whisper_cpu.py` | Fallback faster-whisper CPU |
| `tests/test_face_sampler.py` | Sampler wajah MediaPipe |
| `tests/test_hybrid_reframer.py` | Reframer hybrid (mode crop/fill, setsar, burn caption) |
| `tests/test_main_pipeline_api.py` | Kontrak API (`/api/download-video`, status, gate 422, merge metadata) |
| `tests/test_metadata_gen.py` | Metadata YouTube per clip via LLM (prompt, parse, graceful fallback) |
| `tests/test_same_origin_guard.py` | Same-origin guard |
| `tests/test_app.py` | Entrypoint `app_vps.py` |

Menjalankan dari **root repo** juga menghasilkan hasil yang sama — `vps/conftest.py`
menghapus `config`, `core`, `main_pipeline`, `job_flow` dari `sys.modules` sehingga
modul root tidak bocor ke dalam test VPS.

---

## 2. Integration test (PC lokal, Docker Desktop)

Pastikan `vps/.env` sudah ada (copy dari `.env.example` — compose menuntutnya saat
membaca project), lalu build:

```bash
cd vps/docker
docker compose build
docker compose up -d nara-vps
curl http://127.0.0.1:5000/api/health
# -> {"app_mode":"vps","torch_free":true,"version":"1.0.0"}
```

### Fixture video uji (60 detik, 1080p, ada audio)

```bash
ffmpeg -f lavfi -i testsrc2=duration=60:size=1920x1080:rate=30 \
       -f lavfi -i sine=frequency=440:duration=60 \
       -c:v libx264 -c:a aac fixture.mp4
```

### Cek perilaku hybrid reframe (crop + fill campuran)

Setelah ada job selesai (atau pakai unit `test_hybrid_reframer.py` untuk level filter),
reframe beberapa clip sekaligus via API:

```bash
curl -H "Origin: http://127.0.0.1:5000" -H "Content-Type: application/json" \
     -d '{"selected_clips":[1,2],"resolutions":["9:16"]}' \
     http://127.0.0.1:5000/api/reframe/<job_id>
```

Poll `GET /api/reframe/<reframe_job_id>/status` hingga `status: "completed"`, lalu
verifikasi file hasil dengan `ffprobe`.

Hasil yang diharapkan: daftar mode campuran `crop` + `fill` menghasilkan file
**1080x1920**. Verifikasi dengan `ffprobe` (dimensi 1080x1920, SAR tetap 1:1).
Regresi `setsar=1` dijaga oleh unit test: tanpa `setsar=1`, crop 608x1080 membawa
SAR 1216:1215 dan jalur fill SAR 10240:10239 — concat menolak stream dengan SAR
berbeda; `test_filter_complex_mixed` mematok tepat satu `setsar=1` per cabang.

### Job nyata via API (video YouTube pendek)

Dari PC lokal melalui tunnel (`ssh -L 5000:127.0.0.1:5000`), atau langsung di mesin
lokal bila server dijalankan di sana — header `Origin` diperlukan agar lolos guard:

```bash
curl -H "Origin: http://127.0.0.1:5000" -H "Content-Type: application/json" \
     -d '{"url":"https://www.youtube.com/watch?v=<VIDEO_PENDEK_DENGAN_AUTO_SUBS>"}' \
     http://127.0.0.1:5000/api/download-video
# -> {"job_id":"...","message":"Download started"}

curl http://127.0.0.1:5000/api/status/<job_id>
```

Yang diharapkan: state berjalan `DOWNLOADING → TRANSCRIBING → ANALYZING → CLIPPING →
COMPOSING → COMPLETED`, clips tersedia di `/api/clips/<job_id>`, dan caption ter-burn
terlihat pada video hasil reframe.

### Metadata YouTube per clip (LLM)

Bila `LLM_API_KEY` terisi, job COMPLETED menyimpan metadata per clip di
`temp/<job_id>/final_clips.json` — cek field `youtube` per clip:

```bash
python -c "import json;c=json.load(open('temp/<job_id>/final_clips.json'));print([(x['final_clip_id'],x['youtube'].get('title')) for x in c])"
```

Yang diharapkan: judul/caption/hashtag bermakna per clip (satu panggilan batch LLM
per job, lihat log server `Generating YouTube metadata for N clips`). Key kosong →
`youtube` tetap `{}` dan job tetap COMPLETED — agent memakai fallback "Clip NN"
(perilaku aman, bukan error). Metadata juga tampak di `output/<lang>/<job_id>/captions.md`.

### Fallback Whisper (video TANPA subtitle)

Set `VPS_TRANSCRIPT_MODE=force_whisper` di `vps/.env`, recreate container
(`docker compose up -d --force-recreate`), lalu proses video tanpa subtitle.
Job harus tetap selesai lewat fallback faster-whisper `small` int8.
Catatan: **run pertama mengunduh ±460 MB** model dari HuggingFace — stage
`TRANSCRIBING` akan sangat lama pada run pertama ini saja; setelah itu model ter-cache
di `models/hf/`.

### Gate 1080p (sumber ≤720p ditolak)

```bash
curl -H "Origin: http://127.0.0.1:5000" -H "Content-Type: application/json" \
     -d '{"url":"https://www.youtube.com/watch?v=<VIDEO_720P>"}' \
     http://127.0.0.1:5000/api/download-video
# -> HTTP 422 {"error":"Source max resolution ...p is below mandatory 1080p","job_id":null}
```

Tidak ada job dan tidak ada unduhan yang dibuat.

### Dashboard (`/dashboard` via tunnel)

Buka `http://127.0.0.1:5000/dashboard` di browser (via tunnel yang sama dengan API).
Yang diverifikasi:

1. **4 panel terisi** — Jobs (riwayat dari `output/`), Uploads (`Hari ini: 0 / 3`
   bila agent belum jalan — normal), Access (status cookies + profil OAuth dari
   `channels.json`), System (disk real, ukuran folder, chip config). Cek juga:
   `curl http://127.0.0.1:5000/api/dashboard/system` → 200 JSON.
2. **OAuth paste-flow menghasilkan channel terikat** — pastikan
   `agent-data/tokens/client_secret_main.json` ada di host, pilih profil →
   "Login YouTube" → selesaikan di tab Google → copy URL redirect (halaman
   `localhost:1` gagal connect — wajar) → paste → "Selesaikan". Yang diharapkan:
   "Terikat: <nama channel>" muncul dan panel Access menampilkan `token: ada`
   dengan expiry. File `agent-data/tokens/token_main-upload.json` tercipta di host
   (sama yang dibaca agent — tanpa restart).
3. **Upload cookies terdeteksi** — upload `cookies.txt` (format Netscape) lewat
   panel Access: hasil hijau "Tersimpan" (dengan catatan `docker compose restart`
   untuk leg download), baris status cookies di panel berubah (ukuran/umur
   terisi), dan file di host `cookies/cookies.txt` berisi sama.
   Kasus 409 footgun: bikin `cookies/cookies.txt` jadi DIREKTORI di host, upload
   lagi → 409 + instruksi perbaikan tampil.
4. **Job FAILED menampilkan alasan** — proses video yang pasti gagal (mis. URL
   video private/hapus lewat `POST /api/download-video`), tunggu state FAILED:
   kartu merah di panel Jobs menampilkan blok "Alasan gagal" (field `error` dari
   `/api/status/<job_id>`).

---

## 3. E2E (di VPS)

Prasyarat: deployment lengkap mengikuti `DEPLOYMENT.md` (server jalan, `channels.json`
terisi, token OAuth tersalin, `docker compose --profile auto up -d`).

### Alur agent end-to-end

1. Upload satu video baru ke channel sumber (atau jalankan backfill manual).
2. Tunggu satu siklus agent (`AGENT_INTERVAL_SECONDS`, default 3600) — atau
   `docker logs -f nara-agent` untuk memantau.
3. Verifikasi: **draft private muncul di YouTube Studio** pada channel tujuan
   (upload selalu `privacy_status: private`).
4. Arsip clip terungkap ada di `agent-data/spool/uploaded/<tanggal>/<job_id>/` di VPS.

### Sumber daya dan throughput

Selama job sumber 1 jam berjalan, pantau:

```bash
docker stats --no-stream
```

Target (spec desain):

- **RAM peak < 2,5 GB** di `docker stats` (limit container `mem_limit: 3g` + swap 2 GB).
- **Wall-clock ≤ 40 menit** untuk sumber 1 jam (realistis 20–40 menit).

### Benchmark leg fallback

Proses satu sumber 1 jam TANPA subtitle (`VPS_TRANSCRIPT_MODE=force_whisper`) dan ukur
durasi stage `TRANSCRIBING` di log `docker logs nara-vps`.

Bila transkripsi Whisper melewati ±30 menit pada 2 core, kecilkan beam dan ukur ulang:
tambahkan `"beam_size": 1` pada dict `kwargs` di `vps/transcript/whisper_cpu.py`
(panggilan `model.transcribe(audio_path, **kwargs)`), lalu rebuild
(`docker compose build && docker compose up -d`). Catatan: plan desain menyebut knob
env `VPS_WHISPER_BEAM_SIZE` (default 5), tetapi knob env itu belum ada di kode —
penyesuaian saat ini dilakukan langsung di `whisper_cpu.py`.

### Drill kegagalan

- **Restart server di tengah job** — `docker compose restart` (restart keduanya; jangan
  server saja — agent berbagi netns server). Percobaan video yang sedang berjalan berakhir
  gagal: log `nara-agent` mencatat `Failed processing source video ...`, video sumber tidak
  di-commit sebagai selesai, dan agent melanjutkan ke siklus berikutnya (video dicoba ulang).
- **Disk < 1 GB tersisa** — isi disk hingga hampir penuh lalu proses satu job: job
  harus gagal secara bersih (state `FAILED`, pesan error di API) tanpa membuat host
  kehabisan memori (OOM).

---

## Bukti run nyata (evidence)

Run live yang dipakai sebagai bukti pipeline utuh (dijalankan lokal via runner
ad-hoc yang mirror route `/api/download-video` tanpa Flask — runner scratch sudah
dihapus, transkrip log lokal untracked):

- **Run #225 — 2026-11-05, video `zFT1y2WJbxg` (SUARA BERKELAS)**:
  `JOB_ID=20261105-SuaraBerkelas-CaraMenyulapKeraguan-9922c9`,
  `FINAL_STATE=COMPLETED`, **17 shorts 9:16 full-bleed + caption**
  (`clip_01`–`clip_17`, `viral_score` per nama file) di
  `output/id/<job_id>/`. Run ini memvalidasi jalan bersama: seleksi clip
  LLM (zai), sentence-boundary snap, adaptive shot detection.
- **Backlog dari pengujian**: saat uji seleksi AI (video `Givhp73Ojkc`),
  fetch subtitle sempat dipatch baca-dari-disk dulu untuk menghindari 429
  YouTube. Native salvage sudah menutup failure case-nya; kandidat
  improvement = jadikan disk-first default di `transcript/youtube_subs`
  (menghindari network call, bukan menutup bug).

### Verifikasi fresh clone (2026-11-30)

Standar bukti sebelum publish: bukti harus datang dari clone bersih, bukan dari
mesin yang menulis kode. Hasil terakhir:

- `git clone` ke folder di luar repo, **tanpa `.env`** — root `tests/` 9/9,
  `vps/tests/` 192/192 (juga 192/192 dengan key dummy di env).
- `docker build -f docker/Dockerfile .` dari clone itu **sukses** — protobuf
  ter-resolve ke 3.20.3, sesuai deklarasi mediapipe 0.10.9 dan image
  terakhir yang pernah jalan.
- Di dalam image: 192/192 test (layout repo disediakan lewat symlink karena
  Dockerfile merelokasi `agent/`), face sampler mendeteksi wajah identik
  dengan baseline mesin dev (40/40 frame uji), client YouTube tersusun
  tanpa network (`videos().insert` + `MediaFileUpload`, tanpa `execute`).
- Container nyala dari entrypoint bawaan; `/api/health` merespons
  `{"app_mode":"vps","torch_free":true,"version":"1.0.0"}` dalam ±6 detik,
  `/dashboard` 200.

Audit ini menemukan dan memperbaiki tiga cacat yang tak terlihat di mesin dev:
pin protobuf yang membuat setiap build bersih gagal sejak 2026-10-05
(tertutup cache layer), shebang CRLF di setiap checkout Windows, dan 3 test
yang hanya lolos karena key asli ada di lingkungan. Yang belum tercakup di
sini: upload nyata ke YouTube (butuh token + network) dan pemrosesan satu job
utuh di dalam container — keduanya tetap lewat prosedur E2E di VPS di atas.
