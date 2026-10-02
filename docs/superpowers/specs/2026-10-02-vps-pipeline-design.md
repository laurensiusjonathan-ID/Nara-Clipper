# Design: Nara VPS Pipeline (Jalur 1 LITE — self-contained, bebas torch)

- **Tanggal:** 2026-10-02
- **Status:** Draft untuk review
- **Target environment:** VPS Linux 2 core / 4 GB RAM (tanpa GPU), Docker
- **Scope:** Folder `vps/` self-contained di dalam repo ini — bisa di-deploy tanpa file lain dari repo.

## 1. Latar Belakang & Tujuan

Nara Clipper saat ini berjalan di PC lokal dengan GPU (Full mode). Tujuan desain ini: menjalankan pipeline yang sama di VPS kecil dengan tiga perubahan strategis:

1. **Subtitle-first transcription** — tidak ada Whisper/torch lokal sebagai jalur utama; transkrip diambil dari track subtitle YouTube (manual → auto-subs json3), dengan fallback **faster-whisper `small` int8** (CTranslate2, tanpa torch) untuk video tanpa subtitle.
2. **Hybrid reframe MediaPipe** — mengganti YOLO + speaker diarization: per shot dihitung jumlah wajah; **1 wajah → crop mengikuti wajah**, **≥2 wajah → scale-to-fit blurred fill**. Tidak ada orang yang terpotong frame.
3. **Auto-upload draft YouTube** — hasil clip otomatis di-upload sebagai draft `private` ke akun YouTube, sehingga pengecekan hasil cukup lewat YouTube Studio (menggunakan automation agent yang sudah ada).

Semua caption, hook title, hook cover VO (edge-tts), metadata (`final_clips.json`, `captions.md`, `summary.json`), dan REST API **tetap sama**. Yang berubah hanya sumber transkrip dan logika pemilihan frame.

## 2. Keputusan Desain

| # | Keputusan | Alasan |
|---|---|---|
| D1 | Folder `vps/` self-contained: file yang di-reuse di-**copy** (vendor) ke dalam folder, bukan diimpor dari repo root | Deploy cukup naikkan 1 folder; tidak ada dependensi silang ke file lain. Trade-off: duplikasi kode dengan root (lihat §9) |
| D2 | Tanpa torch/whisper/ultralytics/speechbrain — hanya `opencv-python-headless`, `mediapipe`, `faster-whisper` | RAM peak turun dari ~3–3.5 GB ke ~2–2.5 GB; terverifikasi modul `core/` tidak mengimpor torch di level modul |
| D3 | Docker Compose sebagai cara deploy | System deps (`ffmpeg`, `libglib`) ter-bake; `mem_limit`/`cpus` wajib di VPS 4 GB; `restart: unless-stopped` untuk unattended |
| D4 | Auto-upload via **agent yang di-vendor utuh** (Jalur 2) sebagai service kedua di compose, berkomunikasi via REST API server | Kode agent sudah teruji (dedupe, daily cap, checkpoint, OAuth token per profile); memisah proses upload dari server menjaga memory server tetap rendah |
| D5 | Layout internal `vps/` meniru root (`config.py`, `core/`, `main_pipeline.py`) | Import di file vendored (`import config`, `from core.utils import ...`) tidak perlu diubah sama sekali |
| D6 | Quality gate: source **wajib ≥1080p** (`min(width, height) ≥ 1080`) — di bawah itu job ditolak; download di-cap ke varian 1080p (bukan 4K) | Kualitas output shorts mengikuti kualitas source; menolak sebelum download menghemat bandwidth; cap 1080p menjaga konsumsi bandwidth & RAM konsisten |

## 3. Struktur Folder `vps/`

```
vps/
├── config.py                  # ADAPTASI config.py root — flag VPS/LITE aktif, resource-aware
├── app_vps.py                 # BARU — entrypoint Flask (:5000), API contract identik dengan main.py
├── main_pipeline.py           # ADAPTASI (subset) main.py — routes + process_video, torch-free
├── core/                      # COPY (hampir tanpa edit) dari root core/:
│   │                            downloader, validators, job_manager, clip_extractor,
│   │                            clip_composer, caption_generator, hook_cover_generator,
│   │                            ffmpeg_utils, utils, settings_manager, batch_manager,
│   │                            caption_manager, pipeline_helpers, history_scanner
├── transcript/
│   ├── provider.py            # BARU — interface TranscriptProvider + fallback chain
│   ├── youtube_subs.py        # BARU — yt-dlp --write-auto-subs (json3) → word timestamps
│   └── whisper_cpu.py         # BARU — faster-whisper small int8 (fallback)
├── reframe/
│   └── hybrid_reframer.py     # BARU — MediaPipe face detection sampling → keputusan crop/fill
├── agent/                     # COPY utuh dari automation/nara-youtube-agent
│                                (run_once.py, run_upload_only.py, src/, config/channels.example.json)
├── docker/
│   ├── Dockerfile             # python:3.11-slim + ffmpeg + libgl1 + libglib2.0 (wajib untuk mediapipe)
│   ├── docker-compose.yml     # services: nara-vps, agent (profile: auto)
│   └── entrypoint.sh
├── requirements.txt           # stack VPS (tanpa torch — lihat §8)
├── tests/                     # unit + integration (lihat §8)
├── DEPLOYMENT.md              # panduan deploy VPS
├── TESTING.md                 # panduan testing 3 lapis
└── README.md                  # ringkasan + quick start
```

Catatan: `full/` (whisper, YOLO, diarization, lip-sync) **tidak di-copy** — itulah inti penghematan resource.

## 4. Transkrip: Subtitle-First

`TranscriptProvider.produce(video_path_or_url) -> transcript_data` (format identik dengan transkrip Whisper saat ini — schema dipatok dari file transkrip job riil saat implementasi):

1. **Subtitle manual YouTube** (jika ada) — timing per-line → caption per-segment (non-karaoke).
2. **Auto-subs json3** (`yt-dlp --write-auto-subs --sub-langs "id,en.*" --sub-format json3`) — `events[].segs[].utf8` + `tOffsetMs` dipetakan ke word-level timestamps → caption karaoke tetap jalan.
3. **Fallback faster-whisper `small` int8** — hanya untuk video tanpa kedua jenis subtitle.

Kontrol via env: `VPS_TRANSCRIPT_MODE=auto|force_subs|force_whisper`. Stage `TRANSCRIBING` di progress API tetap dilaporkan (isinya fetch subtitle, hitungan detik). Cookie yt-dlp opsional, di-mount ke container.

## 5. Reframe: Hybrid MediaPipe

Per clip, alur `process_clip_with_dynamic_crop` yang ada dimodifikasi:

1. PySceneDetect membagi clip per shot (sudah ada di stack).
2. MediaPipe FaceDetection (CPU) di-sample per shot dengan `VPS_FACE_SAMPLE_FPS` (default 2) → jumlah wajah dominan per shot.
3. Keputusan per shot: **1 wajah → crop window mengikuti wajah** (smooth interpolasi antar sample); **≥2 wajah → scale-to-fit blurred fill** (frame 16:9 utuh di atas background blur FFmpeg `boxblur`).
4. Caption burn-in, hook cover, `crop_x` metadata mengikuti format yang sudah ada.

Tanpa speaker diarization: pada shot dua orang, blurred fill dipilih otomatis — tidak ada tebakan "siapa yang bicara", tidak ada orang terpotong. Kualitas speaker-aware penuh tetap milik Full mode di PC.

## 6. Validasi Input: Source Wajib ≥1080p

Gate dua lapis, mengikuti pola `validators.py` yang sudah ada:

1. **Pra-download** — sebelum download, ambil metadata via yt-dlp (`--dump-json`, beberapa KB). Jika resolusi maksimal yang tersedia < 1080p, job langsung ditolak → bandwidth tidak terbuang untuk source yang akan ditolak.
2. **Pasca-download** — `ffprobe` cek ulang file yang terdownload (mencegah kasus format 1080p ternyata tidak tersedia dan yt-dlp fallback ke resolusi lebih rendah). Gagal check → job rejected dengan alasan eksplisit di status API; agent menandai source itu gagal dan lanjut.

Aturan resolusi: `min(width, height) ≥ 1080` (landscape 1080p = tinggi ≥ 1080; otomatis menolak 720p/480p). Kombinasi dengan cap 1080p: **download varian tepat 1080p** — bukan 4K, bukan di bawahnya. Threshold configurable via config (`VPS_MIN_SOURCE_SHORT_SIDE`, default 1080).

## 7. Auto-Upload Draft YouTube

Flow end-to-end di VPS:

```
agent (scan channel) → POST /api/download-video (server) → job pipeline VPS
  → COMPLETED (output/job_<id>/...) → agent pick hasil + metadata youtube
  → upload draft private ke YouTube (OAuth token per profile)
  → pengecekan hasil cukup via YouTube Studio
```

- Agent di-vendor utuh: dedupe (`source_video_id:job_id:final_clip_id`), daily cap (default 3/hari), checkpoint scan, upload-only mode untuk output yang sudah selesai.
- **OAuth bootstrap (sekali):** jalankan flow auth di PC lokal, salin `tokens/token_<profile>.json` ke volume `agent-data/` di VPS. Tidak perlu browser di VPS.
- Compose service `agent` menjalankan loop scheduler (download-only + upload-only, mode paralel dua checkpoint yang sudah didukung).

## 8. Stack & Budget Resource

`vps/requirements.txt` (tanpa torch): `flask`, `flask-cors`, `python-dotenv`, `ffmpeg-python`, `yt-dlp`, `opencv-python-headless`, `mediapipe`, `scenedetect`, `faster-whisper`, `edge-tts`, `requests`, `Pillow`, `numpy`.

| Proses | RAM peak |
|---|---|
| Flask + job manager | ~200 MB |
| FFmpeg compose | ~400–600 MB |
| MediaPipe sampling | ~300–400 MB |
| faster-whisper small int8 (fallback saja) | ~1–1.2 GB |

Peak realistis **~2–2.5 GB** dari 4 GB (+ swap 2 GB). Throughput: 1 jam source ≈ 20–40 menit. Compose limit: `mem_limit: 3g`, `cpus: 1.8`, worker serial 1 job (pola `batch_manager` yang sudah ada).

## 9. Panduan (isi DEPLOYMENT.md & TESTING.md)

**DEPLOYMENT.md:** persiapan VPS (swap 2 GB, ufw, install Docker+Compose), setup `.env` (API key LLM, cookie yt-dlp), build & run compose, OAuth bootstrap agent (auth di PC → salin token ke volume), log rotation & update flow (`git pull` → rebuild → `up -d`), keamanan (bind `127.0.0.1` + reverse proxy auth, atau akses publik dengan guard same-origin yang sudah ada), pengambilan hasil (YouTube draft / rsync).

**TESTING.md, tiga lapis:**
1. **Unit** — mapping json3 → word timestamps; keputusan hybrid reframe (fixture frame 1-wajah & 2-wajah); fallback policy transkrip.
2. **Integration (lokal, Docker Desktop)** — video fixture pendek *dengan* subtitle & *tanpa* subtitle; LLM di-mock; verifikasi clip + caption keluar sesuai format `final_clips.json`.
3. **E2E (di VPS)** — 1 video real end-to-end sampai draft private muncul di YouTube Studio; `docker stats` monitor RAM peak < 2.5 GB; benchmark throughput; skenario gagal (tanpa subs → fallback whisper; LLM error; disk penuh).

## 10. Trade-offs & Risiko

- **Duplikasi kode**: fix bug di `core/` root harus di-sync manual ke `vps/core/`. Mitigasi (opsional, pasca-v1): script `scripts/sync_vps.py`.
- **Kualitas auto-subs** YouTube (id) di bawah Whisper `medium` — tanda baca/nama kadang berantakan; LLM scoring umumnya toleran.
- **Word timing json3**: schema `transcript_data` dipatok dari job riil saat implementasi; subtitle manual line-level → caption non-karaoke (degrade terkontrol).
- **Cookie yt-dlp** bisa expired — item operasional di DEPLOYMENT.md.
- **Quality gate 1080p bersifat memutus**: source yang cuma tersedia di bawah 1080p memang tidak akan pernah diproses (by design, atas permintaan user) — daftar rejection terlihat di status job/log agent.
- **Subtitle tidak selalu ada** → fallback faster-whisper menambah ~1 GB RAM sementara; diterima karena jarang.

## 11. Kriteria Selesai (Acceptance)

1. Folder `vps/` berdiri sendiri: di-copy ke VPS kosong, `docker compose up` jalan tanpa file dari repo root.
2. Video dengan auto-subs: transkrip < 10 detik, caption karaoke tampil, tanpa torch ter-install di image.
3. Source <1080p ditolak di gate pra-download (sebelum bandwidth terpakai); file yang ternyata fallback ke <1080p ditolak di check pasca-download.
4. Clip output: shot 1-wajah ter-crop mengikuti wajah, shot multi-wajah blurred fill tanpa orang terpotong.
5. Video tanpa subtitle: fallback faster-whisper jalan, job tetap selesai.
6. Agent meng-upload draft private; hasil terlihat di YouTube Studio; dedupe & daily cap aktif.
7. `docker stats`: peak RAM < 2.5 GB selama job 1 jam; throughput 1 jam source ≤ 40 menit.
8. TESTING.md lapis 1–3 lulus di urutannya.
