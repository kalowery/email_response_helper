from __future__ import annotations

from typing import Protocol


class EmbeddingProvider(Protocol):
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        ...


class OpenAIEmbeddingProvider:
    def __init__(self, api_key: str, model: str):
        from openai import OpenAI

        self.client = OpenAI(api_key=api_key)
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
    enabled: bool,
    model: str,
) -> EmbeddingProvider | None:
    if not enabled or not api_key:
        return None
    try:
        return OpenAIEmbeddingProvider(api_key=api_key, model=model)
    except Exception:
        return None
