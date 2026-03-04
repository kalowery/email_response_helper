from __future__ import annotations

import os
import sys
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

repo_parent = Path(__file__).resolve().parents[2]
if str(repo_parent) not in sys.path:
    sys.path.insert(0, str(repo_parent))

package_name = Path(__file__).resolve().parents[1].name
get_settings = import_module(f"{package_name}.config").get_settings


class ConfigEnvPriorityTest(unittest.TestCase):
    def test_llm_gateway_key_preferred_over_openai_api_key(self) -> None:
        with patch.dict(
            os.environ,
            {
                "LLM_GATEWAY_KEY": "gateway-key",
                "OPENAI_API_KEY": "openai-key",
            },
            clear=False,
        ):
            settings = get_settings()

        self.assertEqual(settings.openai_api_key, "gateway-key")
        self.assertEqual(settings.openai_api_key_source, "LLM_GATEWAY_KEY")

    def test_llm_base_url_preferred_over_openai_base_url(self) -> None:
        with patch.dict(
            os.environ,
            {
                "LLM_BASE_URL": "https://gateway.example/v1",
                "OPENAI_BASE_URL": "https://api.openai.com/v1",
            },
            clear=False,
        ):
            settings = get_settings()

        self.assertEqual(settings.openai_base_url, "https://gateway.example/v1")

    def test_openai_api_key_used_when_gateway_key_missing(self) -> None:
        with patch.dict(
            os.environ,
            {
                "LLM_GATEWAY_KEY": "",
                "OPENAI_API_KEY": "openai-key",
            },
            clear=False,
        ):
            settings = get_settings()

        self.assertEqual(settings.openai_api_key, "openai-key")
        self.assertEqual(settings.openai_api_key_source, "OPENAI_API_KEY")


if __name__ == "__main__":
    unittest.main()
