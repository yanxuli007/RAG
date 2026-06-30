from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from .config import Settings


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right:
        return 0.0
    total = min(len(left), len(right))
    dot = sum(left[i] * right[i] for i in range(total))
    left_norm = math.sqrt(sum(value * value for value in left[:total]))
    right_norm = math.sqrt(sum(value * value for value in right[:total]))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)

# 调用示例：chunks = self.vector_store.query(query_embedding, top_k)# 根据向量获得相关度最高的top_k条知识片段
class VectorStore:
    def upsert(self, records: list[dict]) -> None:
        raise NotImplementedError

    def query(self, embedding: list[float], top_k: int) -> list[dict]:
        raise NotImplementedError

    def delete(self, ids: list[str]) -> None:
        raise NotImplementedError


class LocalVectorStore(VectorStore):
    """JSON-backed vector store used when Chroma is not installed."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write({})

    def upsert(self, records: list[dict]) -> None:
        data = self._read()
        for record in records:
            data[record["id"]] = record
        self._write(data)

    def query(self, embedding: list[float], top_k: int) -> list[dict]:
        data = self._read()
        scored: list[dict] = []
        for record in data.values():
            score = _cosine_similarity(embedding, record.get("embedding", []))
            scored.append(
                {
                    "chunk_id": record["id"],
                    "content": record.get("document", ""),
                    "score": score,
                    "metadata": record.get("metadata", {}),
                }
            )
        scored.sort(key=lambda item: item["score"], reverse=True)
        return scored[:top_k]

    def delete(self, ids: list[str]) -> None:
        data = self._read()
        for item_id in ids:
            data.pop(item_id, None)
        self._write(data)

    def _read(self) -> dict[str, Any]:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _write(self, data: dict[str, Any]) -> None:
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


class ChromaVectorStore(VectorStore):
    def __init__(self, settings: Settings) -> None:
        import chromadb

        self.client = chromadb.PersistentClient(path=str(settings.chroma_path))
        self.collection = self.client.get_or_create_collection(
            name=settings.collection_name,
            metadata={"hnsw:space": "cosine"},# 余弦相似度作为向量检索的距离度量
        )

    def upsert(self, records: list[dict]) -> None:
        if not records:
            return
        self.collection.upsert(
            ids=[record["id"] for record in records],
            embeddings=[record["embedding"] for record in records],
            documents=[record["document"] for record in records],
            metadatas=[self._sanitize_metadata(record.get("metadata", {})) for record in records],
        )

    def query(self, embedding: list[float], top_k: int) -> list[dict]:
        result = self.collection.query(
            query_embeddings=[embedding],
            n_results=top_k,
            include=["documents", "metadatas", "distances"],
        )
        ids = result.get("ids", [[]])[0]
        documents = result.get("documents", [[]])[0]
        metadatas = result.get("metadatas", [[]])[0]
        distances = result.get("distances", [[]])[0]
        chunks: list[dict] = []
        for index, chunk_id in enumerate(ids):
            distance = float(distances[index]) if index < len(distances) else 1.0
            chunks.append(
                {
                    "chunk_id": chunk_id,
                    "content": documents[index] if index < len(documents) else "",
                    "score": max(0.0, 1.0 - distance),
                    "metadata": metadatas[index] if index < len(metadatas) else {},
                }
            )
        return chunks

    def delete(self, ids: list[str]) -> None:
        if ids:
            self.collection.delete(ids=ids)

    def _sanitize_metadata(self, metadata: dict[str, Any]) -> dict[str, str | int | float | bool]:
        clean: dict[str, str | int | float | bool] = {}
        for key, value in metadata.items():
            if value is None:
                continue
            if isinstance(value, (str, int, float, bool)):
                clean[key] = value
            else:
                clean[key] = json.dumps(value, ensure_ascii=False)
        return clean


def get_vector_store(settings: Settings) -> VectorStore:
    # 查找配置类settings中的vector_backend属性，选择向量存储后端
    backend = settings.vector_backend.strip().lower()
    if backend in {"chroma", "auto"}:
        try:
            return ChromaVectorStore(settings)
        except ImportError:
            if backend == "chroma":
                raise
    return LocalVectorStore(settings.local_vector_path)

