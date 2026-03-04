from __future__ import annotations

import os
import sys
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch


class LiveOpenAISelectionTest(unittest.TestCase):
    def test_openai_selects_expected_sample_sources(self) -> None:
        api_key = os.getenv("LLM_GATEWAY_KEY") or os.getenv("OPENAI_API_KEY")
        if not api_key:
            self.skipTest("LLM_GATEWAY_KEY/OPENAI_API_KEY not set; skipping live OpenAI integration test")

        repo_parent = Path(__file__).resolve().parents[2]
        if str(repo_parent) not in sys.path:
            sys.path.insert(0, str(repo_parent))
        package_name = Path(__file__).resolve().parents[1].name

        # Import inside test so skip happens before module import side effects.
        pkg = import_module(package_name)
        InboundEmail = import_module(f"{package_name}.models").InboundEmail
        build_runtime = import_module(f"{package_name}.runtime").build_runtime

        pkg_root = Path(pkg.__file__).resolve().parent

        with tempfile.TemporaryDirectory() as tmpdir:
            sqlite_path = str(Path(tmpdir) / "live_test.sqlite3")

            with patch.dict(
                os.environ,
                {
                    "LLM_GATEWAY_KEY": api_key,
                    "OPENAI_API_KEY": "",
                    "OPENAI_MODEL": os.getenv("OPENAI_MODEL", "gpt-5-mini"),
                    "BOT_SQLITE_PATH": sqlite_path,
                    "BOT_DOCS_ROOT": str(pkg_root / "knowledge" / "docs"),
                    "BOT_URL_CATALOG": str(pkg_root / "knowledge" / "urls.json"),
                    "BOT_TOP_K": "5",
                    "BOT_EMAIL": "bot@example.com",
                },
                clear=False,
            ):
                runtime = build_runtime()

                email = InboundEmail(
                    subject="Need API limits and billing retry references",
                    body=(
                        "Please provide citations about vendor API rate limits and "
                        "payment retry guidance for launch readiness."
                    ),
                    sender="owner@example.com",
                    to=["bot@example.com", "ops@example.com"],
                    cc=["finance@example.com"],
                )

                resp = runtime.service.process_email(email=email, dry_run=True)

        refs = [r.reference for r in resp.references]

        self.assertGreater(len(refs), 0, "No references returned")
        self.assertTrue(
            any("vendor-api-rate-limits" in r for r in refs),
            f"Expected vendor API limits URL in references, got: {refs}",
        )
        self.assertTrue(
            any(r.endswith("payment_retries_runbook.md") for r in refs),
            f"Expected payment retries runbook in references, got: {refs}",
        )

        # Tightened check: ensure output did not fall back to heuristic templates.
        self.assertTrue(resp.references, "Expected reference lines in response")
        self.assertTrue(
            all(
                not r.relevance.startswith("Relevant because it addresses")
                for r in resp.references
            ),
            "Detected heuristic fallback-style relevance text; expected model-authored phrasing",
        )

        self.assertTrue(
            resp.recipient_recommendations,
            "Expected recipient recommendations in response",
        )
        self.assertTrue(
            all(
                "a concise response addressing" not in rec.recommended_response
                for rec in resp.recipient_recommendations
            ),
            "Detected heuristic fallback-style recipient recommendation text; expected model-authored phrasing",
        )


if __name__ == "__main__":
    unittest.main()
