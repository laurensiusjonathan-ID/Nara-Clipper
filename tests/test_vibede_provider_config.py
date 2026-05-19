import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config


class VibedeProviderConfigTests(unittest.TestCase):
    def test_vibede_provider_points_to_zumy_with_gpt54(self):
        vibede = config.LLM_API_PROVIDERS["vibede"]

        self.assertEqual(vibede["url"], "https://codex.zumy.dev/v1/chat/completions")
        self.assertEqual(vibede["default_model"], "gpt-5.4")

    @patch.dict(os.environ, {"LLM_API_KEY": "public-test-key"}, clear=False)
    def test_llm_api_key_is_loaded_from_environment(self):
        self.assertEqual(config.get_llm_api_key(), "public-test-key")


if __name__ == "__main__":
    unittest.main()
