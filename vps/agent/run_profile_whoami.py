from __future__ import annotations

import argparse
import sys

from src.settings import build_paths, load_channels_config, load_env
from src.upload_only_runner import _resolve_upload_profile
from src.uploader_base import ClipUploadError, UploaderError, build_uploader


def main() -> None:
    parser = argparse.ArgumentParser(description="Show authenticated YouTube channel for a profile")
    parser.add_argument("--upload-profile-id", required=True, help="upload profile_id from channels.json")
    args = parser.parse_args()

    paths = build_paths()
    load_env(paths.root)
    cfg = load_channels_config(paths.config_dir)

    profile = _resolve_upload_profile(cfg, upload_profile_id=args.upload_profile_id)

    # Backend selection is a fatal configuration error when inconsistent
    # (e.g. UPLOAD_BACKEND=tebar without TEBAR_API_KEY) — readable message,
    # non-zero exit, no raw traceback.
    try:
        uploader = build_uploader(paths, cfg)
    except RuntimeError as exc:
        print(f"Upload backend configuration error: {exc}")
        sys.exit(1)

    print(f"Upload backend: {uploader.backend}")

    if uploader.backend == "youtube":
        try:
            info = uploader.get_authenticated_channel_info(profile)
        except Exception as exc:  # noqa: BLE001 - CLI boundary: OAuth errors are varied
            print(f"YouTube OAuth check failed: {exc}")
            sys.exit(1)
        print("Authenticated channel:")
        print(f"- upload_profile_id: {args.upload_profile_id}")
        print(f"- channel_id: {info.get('channel_id')}")
        print(f"- title: {info.get('title')}")
        print(f"- custom_url: {info.get('custom_url')}")
        return

    # Backend tebar: show the resolved account binding + YouTube upload quota
    # (read-only; no token flow involved). Binding/transport failures are
    # reported as a readable message (no raw traceback) and exit non-zero —
    # the UploaderError message itself carries the active-account list so the
    # operator can copy the right UUID.
    try:
        account = uploader.resolve_account(profile)
        quota = uploader.youtube_upload_quota()
    except (UploaderError, ClipUploadError) as exc:
        print(f"Tebar check failed: {exc}")
        sys.exit(1)

    print("Tebar binding:")
    print(f"- upload_profile_id: {args.upload_profile_id}")
    print(f"- tebar_account_id: {account.get('id')}")
    print(f"- username: {account.get('username')}")
    print(f"- display_name: {account.get('display_name')}")
    print(f"- status: {account.get('status')}")
    if account.get("plan_suspended"):
        print("- plan_suspended: True")

    print("Tebar YouTube upload quota:")
    print(f"- user_used/user_limit: {quota.get('user_used')}/{quota.get('user_limit')}")
    print(f"- used/limit (global): {quota.get('used')}/{quota.get('limit')}")
    print(f"- resets_at: {quota.get('resets_at')}")
    print(f"- paused: {quota.get('paused')}")


if __name__ == "__main__":
    main()
