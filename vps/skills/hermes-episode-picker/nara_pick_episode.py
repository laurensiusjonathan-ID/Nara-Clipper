#!/usr/bin/env python3
"""Nara Clipper - pick ONE source episode on a posting day (Hermes cron, no agent).

06:00 WIB: submits the not yet clipped episode with the most views per day.
08:00 WIB: same command; reports what that job rendered and resubmits it once
if it failed. stdout goes to Telegram verbatim. Standard library only.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

CHANNEL = os.getenv("NARA_CHANNEL", "https://www.youtube.com/channel/UCG1nz4KZccV2vfxgg-gfSEg/videos")
STATE = os.getenv("NARA_STATE", "/var/lib/nara-vps/data/agent/clipper-state.json")
API = "http://127.0.0.1:5000"
MAX_AGE_DAYS = 14   # the scheduler does not post clips of older episodes
MAX_ATTEMPTS = 2
WIB = timezone(timedelta(hours=7))


def ytdlp(*args):
    cmd = ["docker", "exec", "nara-vps", "yt-dlp", "--no-warnings", "--cookies", "/app/cookies/cookies.txt", *args]
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if "not a bot" in done.stderr:
        raise RuntimeError("COOKIES EXPIRED - re-export cookies.txt")
    return [line for line in done.stdout.splitlines() if line.strip()], done.stderr


def number(value):
    try:
        return float(value)
    except ValueError:
        return 0.0


def candidates(state, now):
    """Unprocessed episodes of the last MAX_AGE_DAYS, most views per day first."""
    lines, err = ytdlp("--flat-playlist", "--playlist-end", "12", "--print", "%(id)s", CHANNEL)
    if not lines:
        raise RuntimeError(f"channel listing is empty: {err[-200:]}")
    rows = []
    for video_id in lines:
        if video_id in state["submitted"] or video_id in state["skipped"]:
            continue
        info, _ = ytdlp("--skip-download", "--ignore-no-formats-error", "--print",
                        "%(timestamp)s|%(view_count)s|%(title)s", f"https://www.youtube.com/watch?v={video_id}")
        if not info:
            continue  # members-only, private or not started yet
        stamp, views, title = info[0].split("|", 2)
        age = (now - number(stamp)) / 86400
        if number(stamp) and 0 <= age <= MAX_AGE_DAYS:
            # below one day old counts as one day: the first hours say little
            rows.append({"id": video_id, "title": title, "views": int(number(views)), "age": age,
                         "per_day": number(views) / max(age, 1.0)})
    return sorted(rows, key=lambda row: -row["per_day"])


def call(path, body=None):
    request = urllib.request.Request(API + path, data=json.dumps(body).encode() if body else None,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=150) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.load(exc)
        except ValueError:
            return exc.code, {}


def save(state):
    folder = os.path.dirname(STATE)
    fd, tmp = tempfile.mkstemp(dir=folder)
    with os.fdopen(fd, "w") as handle:
        json.dump(state, handle, ensure_ascii=False)
    os.replace(tmp, STATE)


def submit(state, video_id, title, today, attempts):
    """True = accepted, False = this video is refused for good."""
    status, answer = call("/api/download-video", {"url": f"https://youtu.be/{video_id}"})
    if status == 422:
        state["skipped"][video_id] = {"reason": str(answer.get("error")), "date": today}
        save(state)
        print(f"- Dilewati: {title} ({answer.get('error')})")
        return False
    if not answer.get("job_id"):
        raise RuntimeError(f"pipeline refused {video_id}: HTTP {status} {answer.get('error', '')}")
    state["submitted"][video_id] = {"job_id": answer["job_id"], "date": today, "title": title, "attempts": attempts}
    save(state)
    return True


def main():
    now = time.time()
    today = datetime.fromtimestamp(now, WIB).strftime("%Y-%m-%d")
    print(f"Nara Clipper {today}")
    if call("/api/health")[0] != 200:
        raise RuntimeError("PIPELINE DOWN")
    with open(STATE) as handle:
        state = json.load(handle)
    state.setdefault("submitted", {})
    state.setdefault("skipped", {})

    for video_id, entry in state["submitted"].items():
        if entry.get("date") != today or not entry.get("attempts"):
            continue  # not submitted by this script today
        _, job = call(f"/api/jobs/{entry['job_id']}")
        error = call(f"/api/status/{entry['job_id']}")[1].get("error") if job.get("state") == "FAILED" else None
        if job.get("state") == "FAILED" and entry["attempts"] < MAX_ATTEMPTS:
            print(f"- Gagal ({error}), dicoba sekali lagi: {entry['title']}")
            submit(state, video_id, entry["title"], today, entry["attempts"] + 1)
        elif job.get("state") == "FAILED":
            raise RuntimeError(f"{entry['title']}: gagal {entry['attempts']}x ({error})")
        else:
            print(f"- {entry['title']}: {job.get('state')}, {len(job.get('clips') or [])} clip jadi")
        return

    for row in candidates(state, now):
        if submit(state, row["id"], row["title"], today, 1):
            print(f"- Diproses: {row['title']}\n  {row['views']:,} view, umur {row['age']:.1f} hari, "
                  f"{row['per_day']:,.0f} view/hari")
            return
    print("- Tidak ada episode baru; jadwal memakai stok clip yang ada")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # the cron alert needs one readable line, not a traceback
        print(f"- ERROR: {exc}")
        sys.exit(1)
