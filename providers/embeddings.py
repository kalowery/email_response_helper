from __future__ import annotations

import getpass
from typing import Protocol


class EmbeddingProvider(Protocol):
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        ...


class OpenAIEmbeddingProvider:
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

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        resp = self.client.embeddings.create(model=self.model, input=texts)
        vectors: list[list[float]] = []
        for item in resp.data:
            vectors.append([float(x) for x in item.embedding])
        return vectors


def build_embedding_provider(
    api_key: str | None,
    base_url: str | None,
    api_key_source: str | None,
    enabled: bool,
    model: str,
) -> EmbeddingProvider | None:
    if not enabled or not api_key:
        return None
    try:
        return OpenAIEmbeddingProvider(
            api_key=api_key,
            model=model,
            base_url=base_url,
            api_key_source=api_key_source,
        )
    except Exception:
        return None
