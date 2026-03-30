import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from google.auth.exceptions import RefreshError

repo_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo_root))
sys.path.insert(0, str(repo_root / "automation" / "nara-youtube-agent"))

from src.youtube_uploader import YouTubeUploader


class YouTubeUploaderAuthStatusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.tokens_dir = Path(self.tmp.name) / "tokens"
        self.root_dir = Path(self.tmp.name)
        self.tokens_dir.mkdir(parents=True, exist_ok=True)
        self.uploader = YouTubeUploader(tokens_dir=self.tokens_dir, root_dir=self.root_dir)
        self.upload_profile = {
            "profile_id": "main-upload",
            "client_secret_file": "tokens/client_secret_main.json",
            "label": "Main Upload Channel",
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_get_auth_status_returns_missing_when_token_file_not_found(self):
        status = self.uploader.get_auth_status(self.upload_profile)

        self.assertEqual(status["token_status"], "missing")
        self.assertIsNone(status.get("youtube_channel_name"))

    @patch("src.youtube_uploader.Credentials.from_authorized_user_file")
    def test_get_auth_status_returns_invalid_when_scopes_do_not_match(self, mock_from_file):
        token_file = self.tokens_dir / "token_main-upload.json"
        token_file.write_text("{}", encoding="utf-8")

        fake_creds = Mock()
        fake_creds.scopes = ["https://www.googleapis.com/auth/youtube.readonly"]
        fake_creds.expired = False
        fake_creds.valid = True
        fake_creds.refresh_token = "refresh-token"
        mock_from_file.return_value = fake_creds

        status = self.uploader.get_auth_status(self.upload_profile)

        self.assertEqual(status["token_status"], "invalid")

    @patch("src.youtube_uploader.InstalledAppFlow.from_client_secrets_file")
    @patch("src.youtube_uploader.Credentials.from_authorized_user_file")
    def test_load_credentials_falls_back_to_oauth_when_refresh_token_revoked(self, mock_from_file, mock_from_secrets):
        token_file = self.tokens_dir / "token_main-upload.json"
        token_file.write_text("{}", encoding="utf-8")

        revoked_creds = Mock()
        revoked_creds.scopes = [
            "https://www.googleapis.com/auth/youtube.upload",
            "https://www.googleapis.com/auth/youtube.readonly",
        ]
        revoked_creds.expired = True
        revoked_creds.valid = False
        revoked_creds.refresh_token = "refresh-token"
        revoked_creds.refresh.side_effect = RefreshError("invalid_grant: token revoked")

        new_creds = Mock()
        new_creds.to_json.return_value = '{"token":"new"}'

        flow = Mock()
        flow.run_local_server.return_value = new_creds

        mock_from_file.return_value = revoked_creds
        mock_from_secrets.return_value = flow

        creds = self.uploader._load_credentials(self.upload_profile)

        self.assertIs(creds, new_creds)
        flow.run_local_server.assert_called_once()
        self.assertEqual(token_file.read_text(encoding="utf-8"), '{"token":"new"}')

    @patch("src.youtube_uploader.InstalledAppFlow.from_client_secrets_file")
    @patch("src.youtube_uploader.Credentials.from_authorized_user_file")
    def test_load_credentials_raises_for_non_invalid_grant_refresh_error(self, mock_from_file, mock_from_secrets):
        token_file = self.tokens_dir / "token_main-upload.json"
        token_file.write_text("{}", encoding="utf-8")

        failing_creds = Mock()
        failing_creds.scopes = [
            "https://www.googleapis.com/auth/youtube.upload",
            "https://www.googleapis.com/auth/youtube.readonly",
        ]
        failing_creds.expired = True
        failing_creds.valid = False
        failing_creds.refresh_token = "refresh-token"
        failing_creds.refresh.side_effect = RefreshError("temporarily_unavailable")
        mock_from_file.return_value = failing_creds

        with self.assertRaises(RefreshError):
            self.uploader._load_credentials(self.upload_profile)

        mock_from_secrets.assert_not_called()

    @patch("src.youtube_uploader.build")
    @patch("src.youtube_uploader.Credentials.from_authorized_user_file")
    def test_get_auth_status_returns_valid_with_channel_name(self, mock_from_file, mock_build):
        token_file = self.tokens_dir / "token_main-upload.json"
        token_file.write_text("{}", encoding="utf-8")

        fake_creds = Mock()
        fake_creds.scopes = [
            "https://www.googleapis.com/auth/youtube.upload",
            "https://www.googleapis.com/auth/youtube.readonly",
        ]
        fake_creds.expired = False
        fake_creds.valid = True
        fake_creds.refresh_token = "refresh-token"
        mock_from_file.return_value = fake_creds

        channels_api = Mock()
        channels_api.list.return_value.execute.return_value = {
            "items": [{"snippet": {"title": "My YouTube Channel"}, "id": "abc123"}]
        }
        service = Mock()
        service.channels.return_value = channels_api
        mock_build.return_value = service

        status = self.uploader.get_auth_status(self.upload_profile)

        self.assertEqual(status["token_status"], "valid")
        self.assertEqual(status["youtube_channel_name"], "My YouTube Channel")


if __name__ == "__main__":
    unittest.main()
