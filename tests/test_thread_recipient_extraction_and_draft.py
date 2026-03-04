from __future__ import annotations

import json
import sys
import tempfile
import unittest
from importlib import import_module
from pathlib import Path

repo_parent = Path(__file__).resolve().parents[2]
if str(repo_parent) not in sys.path:
    sys.path.insert(0, str(repo_parent))
package_name = Path(__file__).resolve().parents[1].name
Settings = import_module(f"{package_name}.config").Settings
extract_thread_recipients = import_module(f"{package_name}.forwarded_parser").extract_thread_recipients
InboundEmail = import_module(f"{package_name}.models").InboundEmail
ConsoleDigestEmailProvider = import_module(
    f"{package_name}.providers.digest_email"
).ConsoleDigestEmailProvider
HeuristicLLM = import_module(f"{package_name}.providers.llm").HeuristicLLM
ConsoleMessagingProvider = import_module(f"{package_name}.providers.messaging").ConsoleMessagingProvider
KnowledgeBase = import_module(f"{package_name}.retrieval").KnowledgeBase
EmailAnalysisService = import_module(f"{package_name}.service").EmailAnalysisService
Storage = import_module(f"{package_name}.storage").Storage


class ThreadRecipientAndDraftTest(unittest.TestCase):
    def test_extract_thread_recipients_reads_headers_not_body_mentions(self) -> None:
        body = (
            "Quick note before forwarding the thread. Mention legal@example.com in policy docs.\n\n"
            "From: Alice Sender <alice@example.com>\n"
            "Sent: Tuesday, March 3, 2026 4:15 PM\n"
            "To: Bob Ops <bob@example.com>; Carol Finance <carol@example.com>\n"
            "Cc: bot@example.com; Dan Support <dan@example.com>\n"
            "Subject: Launch references\n\n"
            "Body mentions random@example.com but that should not be treated as recipient metadata.\n"
        )

        recipients = extract_thread_recipients(body, bot_email="bot@example.com")

        self.assertEqual(
            recipients,
            ["bob@example.com", "carol@example.com", "dan@example.com"],
        )

    def test_service_returns_email_ready_draft(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = root / "docs"
            docs.mkdir(parents=True, exist_ok=True)
            (docs / "rollout.md").write_text(
                "Confirm API rate limits and payment retries before launch.",
                encoding="utf-8",
            )

            urls = root / "urls.json"
            urls.write_text(
                json.dumps(
                    [
                        {
                            "url": "https://example.com/vendor-api-rate-limits",
                            "title": "Vendor API Limits",
                            "content": "Rate caps and retry guidance.",
                        }
                    ]
                ),
                encoding="utf-8",
            )

            settings = Settings(
                bot_email="bot@example.com",
                docs_root=docs,
                url_catalog_path=urls,
                sqlite_path=root / "bot.sqlite3",
                top_k=5,
                openai_model="gpt-5-mini",
                openai_api_key=None,
                openai_api_key_source=None,
                openai_base_url=None,
                embedding_model="text-embedding-3-small",
                embeddings_enabled=False,
                hybrid_lexical_weight=0.55,
                hybrid_embedding_weight=0.45,
                twilio_account_sid=None,
                twilio_auth_token=None,
                twilio_from_number=None,
                smtp_host=None,
                smtp_port=587,
                smtp_username=None,
                smtp_password=None,
                smtp_from_email=None,
            )

            storage = Storage(settings.sqlite_path)
            kb = KnowledgeBase(
                docs_root=settings.docs_root,
                url_catalog_path=settings.url_catalog_path,
                sqlite_path=settings.sqlite_path,
                embedding_provider=None,
            )
            kb.refresh()

            service = EmailAnalysisService(
                settings=settings,
                storage=storage,
                knowledge_base=kb,
                llm=HeuristicLLM(),
                messaging=ConsoleMessagingProvider(),
                digest_email=ConsoleDigestEmailProvider(),
            )

            email = InboundEmail(
                subject="Need launch references",
                body=(
                    "Please review.\n\n"
                    "From: Manager <manager@example.com>\n"
                    "To: ops@example.com; finance@example.com\n"
                    "Cc: bot@example.com\n"
                    "Subject: Need launch references\n\n"
                    "Need API limits and billing retries."
                ),
                sender="forwarder@example.com",
                to=[],
                cc=[],
            )

            resp = service.process_email(email, dry_run=True)

            self.assertEqual(resp.recipients, ["finance@example.com", "ops@example.com"])
            self.assertIsNotNone(resp.email_draft)
            self.assertTrue(resp.email_draft.subject.lower().startswith("re:"))
            self.assertIn("References:", resp.email_draft.body)


if __name__ == "__main__":
    unittest.main()
