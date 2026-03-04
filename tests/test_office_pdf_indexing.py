from __future__ import annotations

import json
import sys
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

repo_parent = Path(__file__).resolve().parents[2]
if str(repo_parent) not in sys.path:
    sys.path.insert(0, str(repo_parent))
package_name = Path(__file__).resolve().parents[1].name
KnowledgeBase = import_module(f"{package_name}.retrieval").KnowledgeBase


class OfficeAndPdfIndexingTest(unittest.TestCase):
    def test_docx_pptx_pdf_are_loaded_and_searchable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = root / "docs"
            docs.mkdir(parents=True, exist_ok=True)

            (docs / "baseline.md").write_text("general support runbook", encoding="utf-8")
            (docs / "launch_plan.docx").write_bytes(b"not-a-real-docx")
            (docs / "qbr_deck.pptx").write_bytes(b"not-a-real-pptx")
            (docs / "policy.pdf").write_bytes(b"not-a-real-pdf")

            urls = root / "urls.json"
            urls.write_text(json.dumps([]), encoding="utf-8")

            db_path = root / "bot.sqlite3"

            with patch.object(KnowledgeBase, "_extract_docx_text", return_value="customer launch readiness brief"), \
                patch.object(KnowledgeBase, "_extract_pptx_text", return_value="qbr deck escalation timeline"), \
                patch.object(KnowledgeBase, "_extract_pdf_text", return_value="security policy retention controls"):
                kb = KnowledgeBase(docs_root=docs, url_catalog_path=urls, sqlite_path=db_path)
                kb.refresh()

            launch_results = kb.search("launch readiness", top_k=5)
            self.assertTrue(
                any(item.reference.endswith("launch_plan.docx") for item in launch_results),
                f"Expected .docx source in results, got {[r.reference for r in launch_results]}",
            )

            qbr_results = kb.search("escalation timeline", top_k=5)
            self.assertTrue(
                any(item.reference.endswith("qbr_deck.pptx") for item in qbr_results),
                f"Expected .pptx source in results, got {[r.reference for r in qbr_results]}",
            )

            policy_results = kb.search("retention controls", top_k=5)
            self.assertTrue(
                any(item.reference.endswith("policy.pdf") for item in policy_results),
                f"Expected .pdf source in results, got {[r.reference for r in policy_results]}",
            )


if __name__ == "__main__":
    unittest.main()
