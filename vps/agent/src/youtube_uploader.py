from __future__ import annotations

from pathlib import Path
from typing import Dict, Any

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


class YouTubeUploader:
    def __init__(self, tokens_dir: Path, root_dir: Path):
        self.tokens_dir = tokens_dir
        self.tokens_dir.mkdir(parents=True, exist_ok=True)
        self.root_dir = root_dir

    def _resolve_token_file(self, upload_profile: Dict) -> Path:
        profile_id = upload_profile["profile_id"]
        return self.tokens_dir / f"token_{profile_id}.json"

    def _load_raw_credentials(self, upload_profile: Dict) -> Credentials | None:
        token_file = self._resolve_token_file(upload_profile)
        if not token_file.exists():
            return None
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)
        existing_scopes = set(creds.scopes or [])
        required_scopes = set(SCOPES)
        if not required_scopes.issubset(existing_scopes):
            return None
        return creds

    def _load_credentials(self, upload_profile: Dict) -> Credentials:
        client_secret_file = Path(upload_profile["client_secret_file"]).expanduser()
        if not client_secret_file.is_absolute():
            client_secret_file = (self.root_dir / client_secret_file).resolve()
        token_file = self._resolve_token_file(upload_profile)

        creds = self._load_raw_credentials(upload_profile)

        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                token_file.write_text(creds.to_json(), encoding="utf-8")
                return creds
            except RefreshError as exc:
                if "invalid_grant" in str(exc):
                    creds = None
                else:
                    raise

        if creds and creds.valid:
            return creds

        flow = InstalledAppFlow.from_client_secrets_file(str(client_secret_file), SCOPES)
        creds = flow.run_local_server(port=0)
        token_file.write_text(creds.to_json(), encoding="utf-8")
        return creds

    def _build_service(self, upload_profile: Dict):
        creds = self._load_credentials(upload_profile)
        return build("youtube", "v3", credentials=creds)

    def upload_video(
        self,
        upload_profile: Dict,
        file_path: Path,
        title: str,
        description: str,
        privacy_status: str = "private",
        publish_at: str | None = None,
    ) -> str:
        service = self._build_service(upload_profile)

        status = {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        }
        if publish_at:
            status["privacyStatus"] = "private"
            status["publishAt"] = publish_at

        body = {
            "snippet": {
                "title": title[:100],
                "description": description[:5000],
                "categoryId": "22",
            },
            "status": status,
        }

        request = service.videos().insert(
            part="snippet,status",
            body=body,
            media_body=MediaFileUpload(str(file_path), chunksize=-1, resumable=True),
        )

        response = None
        while response is None:
            _, response = request.next_chunk()

        video_id = response.get("id")
        if not video_id:
            raise RuntimeError(f"Upload finished without video id: {response}")
        return video_id

    def get_authenticated_channel_info(self, upload_profile: Dict) -> Dict:
        service = self._build_service(upload_profile)
        resp = service.channels().list(part="id,snippet", mine=True).execute()
        items = resp.get("items", [])
        if not items:
            raise RuntimeError("No authenticated YouTube channel found for this profile")
        item = items[0]
        snippet = item.get("snippet", {})
        return {
            "channel_id": item.get("id"),
            "title": snippet.get("title"),
            "custom_url": snippet.get("customUrl"),
        }

    def get_auth_status(self, upload_profile: Dict) -> Dict[str, Any]:
        def status_payload(token_status: str, channel_name: str | None = None) -> Dict[str, Any]:
            return {
                "token_status": token_status,
                "youtube_channel_name": channel_name,
            }

        token_file = self._resolve_token_file(upload_profile)
        if not token_file.exists():
            return status_payload("missing")

        creds = self._load_raw_credentials(upload_profile)
        if not creds:
            return status_payload("invalid")

        if creds.expired:
            if not creds.refresh_token:
                return status_payload("expired")
            try:
                creds.refresh(Request())
                token_file.write_text(creds.to_json(), encoding="utf-8")
            except Exception:
                return status_payload("expired")

        if not creds.valid:
            return status_payload("invalid")

        try:
            service = build("youtube", "v3", credentials=creds)
            resp = service.channels().list(part="snippet", mine=True).execute()
            items = resp.get("items", [])
            if not items:
                return status_payload("invalid")

            channel_name = (items[0].get("snippet") or {}).get("title")
            return status_payload("valid", channel_name)
        except Exception:
            return status_payload("invalid")
