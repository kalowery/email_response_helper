from __future__ import annotations

import sys
import unittest
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

repo_parent = Path(__file__).resolve().parents[2]
if str(repo_parent) not in sys.path:
    sys.path.insert(0, str(repo_parent))
package_name = Path(__file__).resolve().parents[1].name
OpenAILLM = import_module(f"{package_name}.providers.llm").OpenAILLM


class _CreateRecorder:
    def __init__(self, *, fail_on_temperature: bool = False, error_text: str = ""):
        self.fail_on_temperature = fail_on_temperature
        self.error_text = error_text
        self.calls: list[dict] = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail_on_temperature and "temperature" in kwargs:
            raise RuntimeError(self.error_text or "Unsupported parameter: 'temperature'")
        return {"ok": True}


def _build_llm_for_test(responses_create, chat_create) -> OpenAILLM:
    llm = OpenAILLM.__new__(OpenAILLM)
    llm.model = "gpt-test"
    llm.client = SimpleNamespace(
        responses=SimpleNamespace(create=responses_create),
        chat=SimpleNamespace(completions=SimpleNamespace(create=chat_create)),
    )
    llm.temperature_disabled = False
    llm.temperature_disabled_reason = ""
    return llm


class TemperatureLockoutTest(unittest.TestCase):
    def test_disables_temperature_after_first_unsupported_error(self) -> None:
        responses_create = _CreateRecorder(
            fail_on_temperature=True,
            error_text="Unsupported parameter: 'temperature' is not supported with this model.",
        )
        chat_create = _CreateRecorder()
        llm = _build_llm_for_test(responses_create, chat_create)

        result = llm._responses_create_with_compat(system="sys", user="usr", temperature=0.3)
        self.assertEqual(result, {"ok": True})

        self.assertTrue(llm.temperature_disabled)
        self.assertIn("temperature", llm.temperature_disabled_reason.lower())
        self.assertEqual(len(responses_create.calls), 2)
        self.assertIn("temperature", responses_create.calls[0])
        self.assertNotIn("temperature", responses_create.calls[1])

        llm._chat_create_with_compat(system="sys", user="usr", temperature=0.1)
        self.assertEqual(len(chat_create.calls), 1)
        self.assertNotIn("temperature", chat_create.calls[0])

    def test_non_temperature_error_does_not_disable_temperature(self) -> None:
        responses_create = _CreateRecorder(
            fail_on_temperature=True,
            error_text="Network timeout while contacting upstream.",
        )
        chat_create = _CreateRecorder()
        llm = _build_llm_for_test(responses_create, chat_create)

        with self.assertRaises(RuntimeError):
            llm._responses_create_with_compat(system="sys", user="usr", temperature=0.3)

        self.assertFalse(llm.temperature_disabled)
        self.assertEqual(llm.temperature_disabled_reason, "")
        self.assertEqual(len(responses_create.calls), 1)


if __name__ == "__main__":
    unittest.main()
