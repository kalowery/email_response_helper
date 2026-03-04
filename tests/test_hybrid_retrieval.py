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
KnowledgeBase = import_module(f"{package_name}.retrieval").KnowledgeBase


class FakeEmbeddingProvider:
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            lower = text.lower()
            if any(term in lower for term in ["sso", "single sign-on", "identity", "auth"]):
                vectors.append([1.0, 0.0])
            else:
                vectors.append([0.0, 1.0])
        return vectors


class HybridRetrievalTest(unittest.TestCase):
    def test_embedding_semantics_can_surface_non_lexical_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = root / "docs"
            docs.mkdir(parents=True, exist_ok=True)

            (docs / "identity_guide.md").write_text(
                "Authentication and federation rollout checklist for workforce access.",
                encoding="utf-8",
            )
            (docs / "office_catering.md").write_text(
                "Lunch menu planning and catering contacts for office events.",
                encoding="utf-8",
            )

            urls = root / "urls.json"
            urls.write_text(
                json.dumps(
                    [
                        {
                            "url": "https://example.com/platform-release-notes",
                            "title": "Platform Release Notes",
                            "content": "Monthly release notes and incident status summaries.",
                        }
                    ]
                ),
                encoding="utf-8",
            )

            db_path = root / "bot.sqlite3"
            kb = KnowledgeBase(
                docs_root=docs,
                url_catalog_path=urls,
                sqlite_path=db_path,
                embedding_provider=FakeEmbeddingProvider(),
                lexical_weight=0.2,
                embedding_weight=0.8,
            )
            kb.refresh()

            results = kb.search("Need SSO rollout guidance", top_k=2)

            self.assertGreaterEqual(len(results), 1)
            self.assertTrue(
                results[0].reference.endswith("identity_guide.md"),
                f"Expected semantic identity doc first, got {[r.reference for r in results]}",
            )


if __name__ == "__main__":
    unittest.main()
