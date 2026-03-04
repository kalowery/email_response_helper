from __future__ import annotations

import json
import re
import getpass
from typing import Protocol

from ..models import InboundEmail, KnowledgeSource, RecipientRecommendation, ReferenceLine


SENTENCE_RE = re.compile(r"\s+")


def _normalize_sentence(text: str) -> str:
    text = SENTENCE_RE.sub(" ", text.strip())
    if not text.endswith("."):
        text += "."
    return text


def _parse_json_list(raw: str) -> list[dict]:
    """
    Parse list-shaped JSON from model output. Accepts either pure JSON output
    or extra wrapper text/code fences by extracting the first JSON array span.
    """
    text = raw.strip()
    if not text:
        raise ValueError("empty model output")

    # Fast path: pure JSON list.
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            return parsed
        if isinstance(parsed, dict):
            for value in parsed.values():
                if isinstance(value, list):
                    return value
    except Exception:
        pass

    # Tolerate wrappers / markdown fences.
    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("no JSON array found in model output")

    candidate = text[start : end + 1]
    parsed = json.loads(candidate)
    if not isinstance(parsed, list):
        raise ValueError("parsed JSON value is not a list")
    return parsed


def _parse_json_object(raw: str) -> dict:
    text = raw.strip()
    if not text:
        raise ValueError("empty model output")

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("no JSON object found in model output")

    candidate = text[start : end + 1]
    parsed = json.loads(candidate)
    if not isinstance(parsed, dict):
        raise ValueError("parsed JSON value is not an object")
    return parsed


class LLMProvider(Protocol):
    def extract_query(self, email: InboundEmail) -> str:
        ...

    def generate_reference_lines(
        self,
        email: InboundEmail,
        sources: list[KnowledgeSource],
    ) -> list[ReferenceLine]:
        ...

    def generate_recipient_recommendations(
        self,
        email: InboundEmail,
        recipients: list[str],
        references: list[ReferenceLine],
    ) -> list[RecipientRecommendation]:
        ...

    def generate_email_draft(
        self,
        email: InboundEmail,
        recipients: list[str],
        recommendations: list[RecipientRecommendation],
        references: list[ReferenceLine],
    ) -> tuple[str, str]:
        ...


class HeuristicLLM:
    def extract_query(self, email: InboundEmail) -> str:
        return f"{email.subject}\n{email.body}"

    def generate_reference_lines(
        self,
        email: InboundEmail,
        sources: list[KnowledgeSource],
    ) -> list[ReferenceLine]:
        lines: list[ReferenceLine] = []
        for src in sources:
            snippet = (src.content or "").strip().splitlines()[0] if src.content else ""
            phrase = snippet[:140] if snippet else (src.title or src.reference)
            relevance = _normalize_sentence(
                f"Relevant because it addresses '{email.subject}' and includes: {phrase}"
            )
            lines.append(
                ReferenceLine(
                    reference=src.reference,
                    reference_type=src.reference_type,
                    relevance=relevance,
                )
            )
        return lines

    def generate_recipient_recommendations(
        self,
        email: InboundEmail,
        recipients: list[str],
        references: list[ReferenceLine],
    ) -> list[RecipientRecommendation]:
        primary = references[0].reference if references else "available references"
        out: list[RecipientRecommendation] = []
        for rcpt in recipients:
            msg = _normalize_sentence(
                f"Send {rcpt} a concise response addressing '{email.subject}', and include {primary} as supporting reference"
            )
            out.append(RecipientRecommendation(recipient=rcpt, recommended_response=msg))
        return out

    def generate_email_draft(
        self,
        email: InboundEmail,
        recipients: list[str],
        recommendations: list[RecipientRecommendation],
        references: list[ReferenceLine],
    ) -> tuple[str, str]:
        subject = email.subject.strip()
        if not subject.lower().startswith("re:"):
            subject = f"Re: {subject}"

        greeting = "Hi team,"
        if len(recipients) == 1:
            greeting = f"Hi {recipients[0]},"
        elif 1 < len(recipients) <= 4:
            greeting = "Hi " + ", ".join(recipients) + ","

        lines = [
            greeting,
            "",
            "Thanks for the thread. Below is the recommended response:",
            "",
        ]
        if recommendations:
            for rec in recommendations:
                lines.append(f"- {rec.recipient}: {rec.recommended_response}")
        else:
            lines.append("- I reviewed the request and gathered the most relevant references below.")

        if references:
            lines.extend(["", "References:"])
            for ref in references:
                lines.append(f"- {ref.reference} — {ref.relevance}")

        lines.extend(["", "Best,", "Email Assistant Bot"])
        return subject, "\n".join(lines).strip()


class OpenAILLM:
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str | None = None,
        api_key_source: str | None = None,
    ):
        from openai import OpenAI

        if api_key_source == "LLM_GATEWAY_KEY":
            self.client = OpenAI(
                api_key="dummy",
                base_url=base_url,
                default_headers={
                    "Ocp-Apim-Subscription-Key": api_key,
                    "user": getpass.getuser(),
                },
            )
        else:
            self.client = OpenAI(api_key=api_key, base_url=base_url)
        self.model = model
        self.fallback = HeuristicLLM()
        self.last_mode = "openai"
        self.last_error = ""
        self.last_step_errors: dict[str, str] = {}
        self.last_step_modes: dict[str, str] = {}
        self.last_api_path = "responses"
        self.temperature_disabled = False
        self.temperature_disabled_reason = ""

    def _create_text(
        self,
        *,
        system: str,
        user: str,
        temperature: float,
    ) -> str:
        responses_error: Exception | None = None
        try:
            resp = self._responses_create_with_compat(
                system=system,
                user=user,
                temperature=temperature,
            )
            self.last_api_path = "responses"
            return (resp.output_text or "").strip()
        except Exception as exc:
            responses_error = exc

        try:
            chat = self._chat_create_with_compat(
                system=system,
                user=user,
                temperature=temperature,
            )
            self.last_api_path = "chat_completions"
            content = chat.choices[0].message.content if chat.choices else ""
            return (content or "").strip()
        except Exception as chat_exc:
            self.last_api_path = "none"
            raise RuntimeError(
                f"responses_error={responses_error}; chat_completions_error={chat_exc}"
            ) from chat_exc

    def _responses_create_with_compat(self, *, system: str, user: str, temperature: float):
        payload = {
            "model": self.model,
            "input": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        return self._create_with_temperature_fallback(
            create_fn=self.client.responses.create,
            payload=payload,
            temperature=temperature,
        )

    def _chat_create_with_compat(self, *, system: str, user: str, temperature: float):
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        return self._create_with_temperature_fallback(
            create_fn=self.client.chat.completions.create,
            payload=payload,
            temperature=temperature,
        )

    @staticmethod
    def _is_temperature_unsupported(exc: Exception) -> bool:
        text = str(exc).lower()
        return "temperature" in text and (
            "unsupported" in text
            or "default (1)" in text
            or "only the default" in text
        )

    def _create_with_temperature_fallback(self, *, create_fn, payload: dict, temperature: float):
        if self.temperature_disabled:
            return create_fn(**payload)

        payload_with_temperature = dict(payload)
        payload_with_temperature["temperature"] = temperature
        try:
            return create_fn(**payload_with_temperature)
        except Exception as exc:
            if not self._is_temperature_unsupported(exc):
                raise
            self.temperature_disabled = True
            self.temperature_disabled_reason = str(exc)
            return create_fn(**payload)

    def extract_query(self, email: InboundEmail) -> str:
        prompt = (
            "Extract concise search intent for retrieval from this email. "
            "Return plain text only with key entities, products, constraints, and asks."
        )
        try:
            text = self._create_text(
                system=prompt,
                user=f"Subject: {email.subject}\n\nBody:\n{email.body}",
                temperature=0,
            )
            self.last_mode = "openai"
            self.last_error = ""
            self.last_step_errors["extract_query"] = ""
            self.last_step_modes["extract_query"] = f"openai:{self.last_api_path}"
            return text or self.fallback.extract_query(email)
        except Exception as exc:
            self.last_mode = "fallback"
            self.last_error = f"extract_query: {exc}"
            self.last_step_errors["extract_query"] = str(exc)
            self.last_step_modes["extract_query"] = "fallback"
            return self.fallback.extract_query(email)

    def generate_reference_lines(
        self,
        email: InboundEmail,
        sources: list[KnowledgeSource],
    ) -> list[ReferenceLine]:
        if not sources:
            return []

        payload = [
            {
                "reference": s.reference,
                "reference_type": s.reference_type,
                "title": s.title,
                "content": s.content[:2000],
            }
            for s in sources
        ]

        system = (
            "You are generating outbound references for a multi-recipient SMS/email bot. "
            "Output JSON only as a list of objects with keys: reference, reference_type, relevance. "
            "Each relevance value must be exactly one sentence and explain relevance to the inbound email. "
            "Only use references provided in the sources list."
        )

        user = (
            f"Inbound subject: {email.subject}\n"
            f"Inbound body: {email.body}\n\n"
            f"Sources JSON:\n{json.dumps(payload, ensure_ascii=True)}"
        )

        try:
            raw = self._create_text(system=system, user=user, temperature=0.1)
            parsed = _parse_json_list(raw)
            out: list[ReferenceLine] = []
            for item in parsed:
                ref_type = str(item.get("reference_type", "")).strip().lower()
                if ref_type not in {"url", "document"}:
                    ref_type = "document"
                out.append(
                    ReferenceLine(
                        reference=str(item.get("reference", "")).strip(),
                        reference_type=ref_type,
                        relevance=_normalize_sentence(str(item.get("relevance", "")).strip()),
                    )
                )
            out = [line for line in out if line.reference and line.relevance.strip(".")]
            if not out:
                raise ValueError("empty/invalid reference list from model")
            self.last_mode = "openai"
            self.last_error = ""
            self.last_step_errors["generate_reference_lines"] = ""
            self.last_step_modes["generate_reference_lines"] = f"openai:{self.last_api_path}"
            return out
        except Exception as exc:
            self.last_mode = "fallback"
            self.last_error = f"generate_reference_lines: {exc}"
            self.last_step_errors["generate_reference_lines"] = str(exc)
            self.last_step_modes["generate_reference_lines"] = "fallback"
            return self.fallback.generate_reference_lines(email, sources)

    def generate_recipient_recommendations(
        self,
        email: InboundEmail,
        recipients: list[str],
        references: list[ReferenceLine],
    ) -> list[RecipientRecommendation]:
        if not recipients:
            return []

        refs_payload = [r.model_dump() for r in references]
        system = (
            "Generate recipient-specific response recommendations for a forwarded email triage bot. "
            "Return JSON only as a list of objects with keys: recipient, recommended_response. "
            "The recommended_response must be one sentence."
        )
        user = (
            f"Inbound subject: {email.subject}\n"
            f"Inbound body: {email.body}\n"
            f"Recipients: {json.dumps(recipients)}\n"
            f"References: {json.dumps(refs_payload, ensure_ascii=True)}"
        )

        try:
            raw = self._create_text(system=system, user=user, temperature=0.2)
            parsed = _parse_json_list(raw)
            out: list[RecipientRecommendation] = []
            for item in parsed:
                recipient = str(item.get("recipient", "")).strip()
                recommended_response = item.get("recommended_response")
                if recommended_response is None:
                    recommended_response = item.get("response")
                out.append(
                    RecipientRecommendation(
                        recipient=recipient,
                        recommended_response=_normalize_sentence(str(recommended_response or "").strip()),
                    )
                )
            out = [rec for rec in out if rec.recipient and rec.recommended_response.strip(".")]
            if not out:
                raise ValueError("empty/invalid recommendation list from model")
            self.last_mode = "openai"
            self.last_error = ""
            self.last_step_errors["generate_recipient_recommendations"] = ""
            self.last_step_modes["generate_recipient_recommendations"] = (
                f"openai:{self.last_api_path}"
            )
            return out
        except Exception as exc:
            self.last_mode = "fallback"
            self.last_error = f"generate_recipient_recommendations: {exc}"
            self.last_step_errors["generate_recipient_recommendations"] = str(exc)
            self.last_step_modes["generate_recipient_recommendations"] = "fallback"
            return self.fallback.generate_recipient_recommendations(email, recipients, references)

    def generate_email_draft(
        self,
        email: InboundEmail,
        recipients: list[str],
        recommendations: list[RecipientRecommendation],
        references: list[ReferenceLine],
    ) -> tuple[str, str]:
        rec_payload = [r.model_dump() for r in recommendations]
        ref_payload = [r.model_dump() for r in references]
        system = (
            "Draft a fully-formed business email response. "
            "Output plain text only. "
            "First line must be 'Subject: ...', followed by a blank line, then the email body. "
            "Write naturally in a professional business tone and avoid template language."
        )
        user = (
            f"Inbound subject: {email.subject}\n"
            f"Inbound body: {email.body}\n"
            f"Recipients: {json.dumps(recipients)}\n"
            f"Recommendations: {json.dumps(rec_payload, ensure_ascii=True)}\n"
            f"References: {json.dumps(ref_payload, ensure_ascii=True)}"
        )
        try:
            raw = self._create_text(system=system, user=user, temperature=0.35)
            if not raw:
                raise ValueError("empty draft output")

            subject = ""
            body = raw
            lines = raw.splitlines()
            if lines and lines[0].strip().lower().startswith("subject:"):
                subject = lines[0].split(":", 1)[1].strip()
                body = "\n".join(lines[1:]).strip()

            if not subject:
                subject = email.subject.strip()
                if not subject.lower().startswith("re:"):
                    subject = f"Re: {subject}"
            if not body:
                raise ValueError("empty draft body")

            self.last_mode = "openai"
            self.last_error = ""
            self.last_step_errors["generate_email_draft"] = ""
            self.last_step_modes["generate_email_draft"] = f"openai:{self.last_api_path}"
            return subject, body
        except Exception as exc:
            self.last_mode = "fallback"
            self.last_error = f"generate_email_draft: {exc}"
            self.last_step_errors["generate_email_draft"] = str(exc)
            self.last_step_modes["generate_email_draft"] = "fallback"
            pass
        return self.fallback.generate_email_draft(email, recipients, recommendations, references)


def build_llm(
    api_key: str | None,
    model: str,
    base_url: str | None = None,
    api_key_source: str | None = None,
) -> LLMProvider:
    if api_key:
        try:
            return OpenAILLM(
                api_key=api_key,
                model=model,
                base_url=base_url,
                api_key_source=api_key_source,
            )
        except Exception as exc:
            print(f"[llm] failed to initialize OpenAI client; falling back to heuristic: {exc}", flush=True)
            pass
    return HeuristicLLM()
