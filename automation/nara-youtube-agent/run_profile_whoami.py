from __future__ import annotations

import argparse

from src.settings import build_paths, load_channels_config, load_env
from src.upload_only_runner import _resolve_upload_profile
from src.youtube_uploader import YouTubeUploader


def main() -> None:
    parser = argparse.ArgumentParser(description="Show authenticated YouTube channel for a profile")
    parser.add_argument("--upload-profile-id", required=True, help="upload profile_id from channels.json")
    args = parser.parse_args()

    paths = build_paths()
    load_env(paths.root)
    cfg = load_channels_config(paths.config_dir)

    profile = _resolve_upload_profile(cfg, upload_profile_id=args.upload_profile_id)
    uploader = YouTubeUploader(tokens_dir=paths.tokens_dir, root_dir=paths.root)
    info = uploader.get_authenticated_channel_info(profile)

    print("Authenticated channel:")
    print(f"- upload_profile_id: {args.upload_profile_id}")
    print(f"- channel_id: {info.get('channel_id')}")
    print(f"- title: {info.get('title')}")
    print(f"- custom_url: {info.get('custom_url')}")


if __name__ == "__main__":
    main()
