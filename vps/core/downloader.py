"""
Video Downloader Service
Downloads videos from various platforms using yt-dlp
"""

import yt_dlp
from typing import Optional
import os
import config
from core.utils import logger

class VideoDownloader:
    """Service for downloading videos from URLs using yt-dlp"""

    def __init__(self):
        """Initialize video downloader service"""
        self.cookies_browser = getattr(config, 'COOKIES_BROWSER', None)
        self.cookies_file = getattr(config, 'COOKIES_FILE', None)

        if self.cookies_file and os.path.exists(self.cookies_file):
            logger.info(f"VideoDownloader initialized with cookies.txt")
        elif self.cookies_browser:
            logger.info(f"VideoDownloader initialized with cookies from {self.cookies_browser}")
        else:
            logger.info("VideoDownloader initialized (no cookies)")

    def _get_cookie_opts(self) -> dict:
        """Get cookie options for yt-dlp"""
        # Prefer cookies.txt file over browser
        if self.cookies_file and os.path.exists(self.cookies_file):
            return {'cookiefile': self.cookies_file}
        if self.cookies_browser:
            return {'cookiesfrombrowser': (self.cookies_browser, None, None, None)}
        return {}

    def _get_youtube_opts(self) -> dict:
        """Get YouTube-specific yt-dlp options.

        Read at call time so env/config changes and tests apply without
        re-instantiating the downloader (provider.py pattern). Default: no
        override — yt-dlp's own client set. Previously forced
        player_client=android_vr ("HD formats without PO Token"), but
        yt-dlp >= 2026.08 skips android_vr formats unless a GVS PO Token is
        provided, collapsing selection to format 18 (360p) which then fails
        with HTTP 403 (observed live 2026-10-05).
        """
        clients = [c.strip() for c in
                   (getattr(config, 'YTDLP_PLAYER_CLIENT', '') or '').split(',')
                   if c.strip()]
        if not clients:
            return {}
        return {'extractor_args': {'youtube': {'player_client': clients}}}

    def download(
        self,
        url: str,
        output_dir: Optional[str] = None,
        filename: Optional[str] = None
    ) -> str:
        """
        Download video from URL

        Args:
            url: Video URL (YouTube, Spotify, TikTok, etc.)
            output_dir: Output directory (defaults to config.DOWNLOAD_DIR)
            filename: Custom filename without extension (auto-generated if None)

        Returns:
            Path to downloaded video file

        Raises:
            Exception: If download fails
        """
        output_dir = output_dir or config.DOWNLOAD_DIR
        os.makedirs(output_dir, exist_ok=True)

        logger.info(f"Downloading video from: {url}")

        # Setup output template
        if filename:
            output_template = os.path.join(output_dir, f"{filename}.%(ext)s")
        else:
            output_template = os.path.join(output_dir, "%(title)s.%(ext)s")

        # yt-dlp options - the 1080p hard cap is the VPS quality gate: landscape
        # videos hit the height cap, portrait videos the width cap. The trailing
        # /best exists only so the selector can't hard-fail; the post-download
        # quality gate stays authoritative.
        ydl_opts = {
            'format': 'bestvideo[height<=1080]+bestaudio/bestvideo[width<=1080]+bestaudio/best[height<=1080]/best',
            'outtmpl': output_template,
            'quiet': False,
            'no_warnings': False,
            'progress_hooks': [self._progress_hook],
            'merge_output_format': 'mp4',
            **self._get_cookie_opts(),
            **self._get_youtube_opts(),
        }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                # Extract info
                info = ydl.extract_info(url, download=True)

                # Get downloaded filename
                if filename:
                    downloaded_file = os.path.join(output_dir, f"{filename}.mp4")
                else:
                    downloaded_file = ydl.prepare_filename(info)

                # Log resolution info
                width = info.get('width') or 0
                height = info.get('height') or 0
                format_id = info.get('format_id', 'unknown')

                if height < 720:
                    logger.warning(f"LOW RESOLUTION: {width}x{height} (format: {format_id})")
                    logger.warning("Face detection may fail. Consider using cookies or PO token.")
                else:
                    logger.info(f"Resolution: {width}x{height} (format: {format_id})")

                logger.info(f"Download complete: {downloaded_file}")
                return downloaded_file

        except Exception as e:
            logger.error(f"Download failed: {str(e)}")
            raise

    def _progress_hook(self, d: dict) -> None:
        """
        Progress hook for yt-dlp

        Args:
            d: Progress dictionary from yt-dlp
        """
        if d['status'] == 'downloading':
            # Calculate progress
            if 'total_bytes' in d:
                total = d['total_bytes']
                downloaded = d['downloaded_bytes']
                percent = (downloaded / total) * 100
                logger.info(f"Downloading: {percent:.1f}% ({downloaded}/{total} bytes)")
            elif '_percent_str' in d:
                logger.info(f"Downloading: {d['_percent_str']}")

        elif d['status'] == 'finished':
            logger.info("Download finished, processing...")

    def get_video_info(self, url: str) -> dict:
        """
        Get video information without downloading

        Args:
            url: Video URL

        Returns:
            Dictionary with video information (title, duration, etc.)
        """
        logger.info(f"Fetching video info: {url}")

        ydl_opts = {
            'quiet': True,
            'no_warnings': True,
            'skip_download': True,
            **self._get_cookie_opts(),
            **self._get_youtube_opts(),
        }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)

                video_info = {
                    'title': info.get('title', 'Unknown'),
                    'duration': info.get('duration', 0),
                    'uploader': info.get('uploader', 'Unknown'),
                    'thumbnail': info.get('thumbnail', ''),
                    'description': info.get('description', ''),
                }

                logger.info(f"Video info retrieved: {video_info['title']}")
                return video_info

        except Exception as e:
            logger.error(f"Failed to get video info: {str(e)}")
            raise

    def get_raw_info(self, url: str) -> dict:
        """
        Get the raw yt-dlp info dict (includes formats) for resolution gating

        Args:
            url: Video URL

        Returns:
            Raw info dictionary from yt-dlp
        """
        logger.info(f"Fetching raw video info: {url}")

        ydl_opts = {
            'quiet': True,
            'no_warnings': True,
            'skip_download': True,
            'noplaylist': True,
            **self._get_cookie_opts(),
            **self._get_youtube_opts(),
        }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
                logger.info(f"Raw video info retrieved: {info.get('title', 'Unknown')}")
                return info

        except Exception as e:
            logger.error(f"Failed to get raw video info: {str(e)}")
            raise

    def download_thumbnail(self, thumbnail_url: str, output_path: str) -> Optional[str]:
        """
        Download thumbnail image from URL.

        Args:
            thumbnail_url: URL to thumbnail image
            output_path: Path to save thumbnail (without extension)

        Returns:
            Path to downloaded thumbnail, or None if failed
        """
        if not thumbnail_url:
            return None

        import requests

        try:
            response = requests.get(thumbnail_url, timeout=10)
            response.raise_for_status()

            # Determine extension from content type
            content_type = response.headers.get('content-type', '')
            if 'png' in content_type:
                ext = '.png'
            else:
                ext = '.jpg'

            filepath = f"{output_path}{ext}"
            with open(filepath, 'wb') as f:
                f.write(response.content)

            logger.info(f"Thumbnail downloaded: {filepath}")
            return filepath

        except Exception as e:
            logger.warning(f"Failed to download thumbnail: {e}")
            return None
