# Nara VPS Pipeline

Pipeline clip otomatis yang **self-contained dan torch-free**, dirancang untuk VPS
2 core / 4 GB:

- **Transkrip subtitle-first** — ambil track subtitle YouTube (manual → auto-subs
  json3); fallback **faster-whisper `small` int8** (CTranslate2) hanya untuk video
  tanpa subtitle. Tanpa torch/whisper-GPU/YOLO.
- **Reframe hybrid MediaPipe** — mode `crop` + `fill` per shot → output 9:16 (1080x1920).
- **Gate 1080p wajib** — sumber di bawah short-side 1080 ditolak 422 sebelum unduhan.
- **Auto-upload draft private** — agent opt-in (`profile auto`) memantau channel
  sumber dan mengunggah clip sebagai draft private ke channel tujuan.

## Quick start

```bash
rsync -av vps/ user@vps:~/nara-vps/          # dari root repo
cp ~/nara-vps/.env.example ~/nara-vps/.env   # isi LLM_API_KEY (sebelum build! — untuk judul/caption/hashtag YouTube per clip)
cd ~/nara-vps/docker
docker compose build && docker compose up -d nara-vps
# akses browser via SSH tunnel: ssh -L 5000:127.0.0.1:5000 user@vps
# dashboard monitoring + cookies/OAuth: buka http://127.0.0.1:5000/dashboard (via tunnel yang sama)
docker compose --profile auto up -d          # opsional: agent auto-upload
```

Review hasil = YouTube Studio (draft private). Detail lengkap: panduan deployment
dan testing di bawah.

## Dokumentasi

- **Desain/arsitektur**: [`../docs/superpowers/specs/2026-10-02-vps-pipeline-design.md`](../docs/superpowers/specs/2026-10-02-vps-pipeline-design.md)
- **Deployment (VPS, cookie, agent, operasional, keamanan)**: [`DEPLOYMENT.md`](DEPLOYMENT.md)
- **Testing (unit / integration / E2E)**: [`TESTING.md`](TESTING.md)

Folder `vps/` ini **dapat di-deploy berdiri sendiri** — tidak ada yang diimpor dari
folder lain di repo; semua dependensi tercantum di `requirements.txt` dan
`agent/requirements.txt`.
