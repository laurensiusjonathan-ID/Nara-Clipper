# Nara YouTube Agent

Agent terpisah untuk flow otomatis:
- cek upload video baru dari source channel YouTube
- trigger pipeline Nara Clipper via API
- ambil hasil clip + metadata
- upload ke YouTube sebagai draft (`private`)
- dedupe biar source/clip yang sama tidak ke-upload lagi

## Fitur utama

- Multi source channel (config array)
- Multi upload profile (siap routing per source)
- Incremental scan berdasarkan checkpoint `last_scan_completed_at`
- Daily cap upload global (default 3 per hari)
- Upload manifest per source video (`spool/pending/*_upload_manifest.json`)
- Upload log + state persistence (`data/*.json`)

## Struktur

- `config/channels.json` config source/upload/routing/policy (local, ignored)
- `config/channels.example.json` public template
- `data/state.json` checkpoint + source video processed
- `data/upload_log.json` log upload clip (dedupe)
- `data/daily_uploads.json` counter upload harian
- `tokens/client_secret_*.json` OAuth client secret
- `tokens/token_<profile_id>.json` refresh/access token hasil auth

## Setup cepat

1. Install dependencies

```bash
pip install -r automation/nara-youtube-agent/requirements.txt
```

2. Copy env file

```bash
copy automation\nara-youtube-agent\.env.example automation\nara-youtube-agent\.env
```

3. Edit config

- Copy `automation/nara-youtube-agent/config/channels.example.json` to `automation/nara-youtube-agent/config/channels.json`
- Edit `automation/nara-youtube-agent/config/channels.json`
- Ganti `UC_REPLACE_WITH_SOURCE_CHANNEL_ID`
- Pastikan `routes` source -> `upload_profile_id`

4. Siapkan OAuth client secret

- Download OAuth client secrets dari Google Cloud Console (YouTube Data API v3 enabled)
- Simpan ke `automation/nara-youtube-agent/tokens/client_secret_main.json`

Jika kamu punya **2 channel dalam 1 akun Google**, cara pilih channel upload paling aman adalah pakai **upload profile terpisah** (token terpisah):

- Tambah profile baru di `config/channels.json` (mis. `main-upload-2`)
- Pakai file client secret yang sama boleh, tapi token akan disimpan terpisah (`token_main-upload-2.json`)
- Saat login OAuth, pilih channel/brand account yang benar
- Verifikasi channel yang terikat ke token dengan:

```bash
python automation/nara-youtube-agent/run_profile_whoami.py --upload-profile-id main-upload-2
```

5. Pastikan Nara server jalan

```bash
python app_full.py
```

atau server mode yang biasa kamu pakai.

## Run

Dry run (tidak upload, tidak update checkpoint/processed):

```bash
python automation/nara-youtube-agent/run_once.py --dry-run
```

Run real:

```bash
python automation/nara-youtube-agent/run_once.py
```

Pipeline-only (download agent, no upload):

```bash
python automation/nara-youtube-agent/run_once.py --download-only --max-source-videos-per-run 1
```

Single orchestrator (phase 1 download, phase 2 upload-only):

```bash
python automation/nara-youtube-agent/run_orchestrator.py --upload-profile-id <profile_id> --source-label "<source_label>" --max-source-videos-per-run 1 --max-candidates-per-run 3 --since-hours 24
```

Catatan orchestration:

- Orchestrator default berjalan **sequential** (download dulu, lalu upload).
- Upload-only bisa dijalankan kapan saja dan **tidak perlu menunggu download**.
- Upload scan pakai checkpoint terpisah (`data/upload_state.json`) jadi aman untuk run paralel dengan download.
- Untuk mode paralel praktis, jalankan `run_once.py --download-only` (scheduler A) dan `run_upload_only.py` (scheduler B) secara terpisah.

Upload-only mode (tanpa trigger pipeline Nara, scan folder `output/` yang sudah selesai):

```bash
python automation/nara-youtube-agent/run_upload_only.py --dry-run --backfill-on-first-run --max-candidates-per-run 10 --source-label "<source_label>"
```

Run real upload-only:

```bash
python automation/nara-youtube-agent/run_upload_only.py --backfill-on-first-run --max-candidates-per-run 10 --source-label "<source_label>"
```

Force upload ke profile tertentu (kalau punya beberapa channel upload):

```bash
python automation/nara-youtube-agent/run_upload_only.py --since-hours 24 --max-candidates-per-run 3 --source-label "<source_label>" --upload-profile-id <profile_id>
```

Opsional ubah polling status job:

```bash
python automation/nara-youtube-agent/run_once.py --poll-seconds 15
```

## E2E test flow (1 source -> 1 upload channel)

1. Set 1 source channel di `config/channels.json`
2. Jalankan `--dry-run` untuk validasi scan + trigger pipeline
3. Jalankan run normal
4. Cek output:
   - manifest di `spool/pending/`
   - archive clip uploaded di `spool/uploaded/YYYY-MM-DD/`
   - log upload di `data/upload_log.json`
   - video masuk channel target sebagai `private`

## Catatan penting

- Metadata title/caption/hashtags diambil dari `final_clips.json` (`youtube` field) dari pipeline.
- Agent ini tidak memindahkan file output utama Nara; archive dibuat di folder agent sendiri.
- Dedupe key: `source_video_id:job_id:final_clip_id`
- Jika daily cap sudah habis, source video berikutnya di-skip sampai hari berikutnya.
- Upload-only mode pakai dedupe key `output:<source_video_id>:<job_id>:<clip_number>` dan baca metadata dari `captions.md` + `summary.json` + `metadata.json` dalam folder output job.

## Kenapa tidak upload file lama semua?

Upload-only mode filter dengan kombinasi ini:

1. **Checkpoint waktu** (`last_upload_scan_completed_at`)
   - hanya folder output yang berubah/baru sejak run terakhir yang discan (default)
   - first run bisa bootstrap tanpa backfill, atau pakai `--backfill-on-first-run`
2. **Dedupe log** (`data/upload_log.json`)
   - kalau clip sudah pernah diupload, skip walau file masih ada
3. **Daily cap**
   - maksimal 3 upload/hari (default)
4. **Filter source label (opsional tapi disarankan)**
   - pakai `--source-label "<source_label>"` supaya hanya output channel itu yang diupload

Kalau kamu mau scan backlog lama sekali (manual), pakai `--backfill-on-first-run`.
