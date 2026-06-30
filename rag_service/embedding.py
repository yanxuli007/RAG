from __future__ import annotations

import hashlib
import math
from abc import ABC, abstractmethod

from .config import Settings


class EmbeddingProvider(ABC):
    @abstractmethod
    # 单句向量调用示例：query_embedding = self.embeddings.embed([text])[0]
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one embedding vector per input text."""

# 本地假 embedding，用于测试
class MockEmbeddingProvider(EmbeddingProvider):
    """Deterministic local embedding for development and tests."""

    def __init__(self, dimension: int = 384) -> None:
        self.dimension = dimension

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        normalized = " ".join(text.lower().split())
        if not normalized:
            return vector

        tokens = self._tokens(normalized)
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[index] += sign

        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0:
            return vector
        return [value / norm for value in vector]

    def _tokens(self, text: str) -> list[str]:
        words = [word for word in text.split(" ") if word]
        char_grams = [text[i : i + 2] for i in range(max(len(text) - 1, 0))]
        return words + char_grams

# 云端 embedding，比如通义千问/OpenAI，未实现
# 阿里千问-api密钥:sk-ws-H.RXMLMPI.gzs0.MEQCIFYttSyQnaGNDkEWe_1UWPnf5IlrbbFaPkbkjnS-LpZbAiAIpfI5MxMjqrkGYnwMDhG-ISO5oRV3rwVCDbM3_w7HFA
class CloudEmbeddingProvider(EmbeddingProvider):
    """Placeholder for Qwen, OpenAI-compatible, or other cloud embeddings."""

    def __init__(self, provider_name: str) -> None:
        self.provider_name = provider_name

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError(
            f"Cloud embedding provider '{self.provider_name}' is not configured yet. "
            "Use RAG_EMBEDDING_PROVIDER=mock for local development."
        )

# 根据配置文件选择embedding提供者，可选的有：MockEmbeddingProvider、CloudEmbeddingProvider
def get_embedding_provider(settings: Settings) -> EmbeddingProvider:
    provider = settings.embedding_provider.strip().lower()
    if provider in {"", "mock", "local"}:
        return MockEmbeddingProvider(settings.embedding_dimension)
    return CloudEmbeddingProvider(provider)

