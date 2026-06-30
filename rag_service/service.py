from __future__ import annotations

from dataclasses import dataclass

from .config import Settings, get_settings
from .db import RagDatabase, utc_now
from .embedding import EmbeddingProvider, get_embedding_provider
from .text_splitter import make_chunk_id, split_text
from .vector_store import VectorStore, get_vector_store


class RagServiceError(Exception):
    pass


class ValidationError(RagServiceError):
    pass


class NotFoundError(RagServiceError):
    pass

# 该RagService对象提供所有的服务，如
# get_service().retrieve(...)
# get_service().list_pending_records()
# get_service().add_pending_record(...)
# get_service().approve_pending_records(...)
# get_service().reject_pending_records(...)
@dataclass
class RagService:
    settings: Settings
    db: RagDatabase
    embeddings: EmbeddingProvider
    vector_store: VectorStore

    @classmethod
    def create(cls, settings: Settings | None = None) -> "RagService":
        resolved = settings or get_settings()
        resolved.ensure_dirs()
        db = RagDatabase(resolved.sqlite_path)
        embeddings = get_embedding_provider(resolved)
        vector_store = get_vector_store(resolved)
        return cls(resolved, db, embeddings, vector_store)

    # 检索相关条目
    def retrieve(self, message: str, top_k: int = 5, conversation_id: str | None = None) -> dict:
        text = message.strip()
        if not text:
            raise ValidationError("message must not be empty")
        if top_k <= 0:
            raise ValidationError("topK must be greater than 0")
        query_embedding = self.embeddings.embed([text])[0] # 调取embedding模型获得向量
        chunks = self.vector_store.query(query_embedding, top_k)# 根据向量获得相关度最高的top_k条知识片段
        return {
            "conversationId": conversation_id,
            "chunks": [self._format_chunk(chunk) for chunk in chunks],
        }

    def list_pending_records(self) -> dict:
        records = self.db.list_pending_records()
        return {"records": [self._format_pending(record) for record in records]}

    def add_pending_record(self, dialogue: str, source: str | None = "backend") -> dict:
        text = dialogue.strip()
        if not text:
            raise ValidationError("dialogue must not be empty")
        record_id = self.db.add_pending_record(text, source)
        return {"id": record_id}

    # 审批入库
    def approve_pending_records(self, ids: list[int]) -> dict:
        clean_ids = self._validate_ids(ids)
        records = self.db.get_pending_records_by_ids(clean_ids)
        found_ids = {int(record["id"]) for record in records}
        missing_ids = [item_id for item_id in clean_ids if item_id not in found_ids]
        if missing_ids:
            raise NotFoundError(f"pending record ids not found: {missing_ids}")

        chunks = []
        # 切片_chunks_from_pending
        for record in records:
            chunks.extend(self._chunks_from_pending(record))
        if not chunks:
            raise ValidationError("selected records do not contain indexable text")

        embeddings = self.embeddings.embed([chunk["content"] for chunk in chunks])
        vector_records = [
            {
                "id": chunk["chunk_id"],
                "embedding": embeddings[index],
                "document": chunk["content"],
                "metadata": chunk["metadata"],
            }
            for index, chunk in enumerate(chunks)
        ]
        chunk_ids = [chunk["chunk_id"] for chunk in chunks]

        self.vector_store.upsert(vector_records)
        try:
            self.db.insert_knowledge_chunks(chunks)
            approved_ids = self.db.delete_pending_records(clean_ids)
        except Exception:
            self.vector_store.delete(chunk_ids)
            raise

        return {
            "approvedIds": approved_ids,
            "chunkCount": len(chunks),
            "chunkIds": chunk_ids,
            "indexed": True,
        }

    def reject_pending_records(self, ids: list[int]) -> dict:
        clean_ids = self._validate_ids(ids)
        deleted_ids = self.db.delete_pending_records(clean_ids)
        missing_ids = [item_id for item_id in clean_ids if item_id not in set(deleted_ids)]
        if missing_ids:
            raise NotFoundError(f"pending record ids not found: {missing_ids}")
        return {"rejectedIds": deleted_ids}

    # 直接入库
    def ingest_document(
        self,
        document_id: str,
        content: str,
        source: str | None = None,
        source_type: str = "manual",
        metadata: dict | None = None,
    ) -> dict:
        text = content.strip()
        if not text:
            raise ValidationError("content must not be empty")
        metadata = metadata or {}
        # 切片
        chunks = self._chunks_from_document(document_id, text, source, source_type, metadata)
        # 批量获取embedding向量
        embeddings = self.embeddings.embed([chunk["content"] for chunk in chunks])
        # 向量条目
        vector_records = [
            {
                "id": chunk["chunk_id"],
                "embedding": embeddings[index],
                "document": chunk["content"],
                "metadata": chunk["metadata"],
            }
            for index, chunk in enumerate(chunks)
        ]
        chunk_ids = [chunk["chunk_id"] for chunk in chunks]
        # 塞入向量数据库
        self.vector_store.upsert(vector_records)
        try:
            self.db.insert_knowledge_chunks(chunks)
        except Exception:
            self.vector_store.delete(chunk_ids)
            raise
        return {"documentId": document_id, "chunkCount": len(chunks), "chunkIds": chunk_ids}

    # 借助text_splitter.py的split_text方法切片
    def _chunks_from_pending(self, record: dict) -> list[dict]:
        document_id = f"pending_{record['id']}"
        metadata = {
            "document_id": document_id,
            "source_type": "conversation_summary",
            "source": record.get("source") or "backend",
            "pending_id": int(record["id"]),
        }
        return self._chunks_from_document(
            document_id=document_id,
            content=record["dialogue"],
            source=record.get("source"),
            source_type="conversation_summary",
            metadata=metadata,
        )

    def _chunks_from_document(
        self,
        document_id: str,
        content: str,
        source: str | None,
        source_type: str,
        metadata: dict,
    ) -> list[dict]:
        # 切片
        pieces = split_text(content, self.settings.chunk_size, self.settings.chunk_overlap)
        now = utc_now()
        chunks = []
        for index, piece in enumerate(pieces):
            chunk_id = make_chunk_id(document_id, index)
            merged_metadata = {
                **metadata,
                "document_id": document_id,
                "chunk_id": chunk_id,
                "source_type": source_type,
                "source": source or metadata.get("source") or "",
            }
            chunks.append(
                {
                    "chunk_id": chunk_id,
                    "document_id": document_id,
                    "content": piece,
                    "source_type": source_type,
                    "source": source or metadata.get("source"),
                    "device_id": metadata.get("device_id"),
                    "device_type": metadata.get("device_type"),
                    "fault_type": metadata.get("fault_type"),
                    "metadata": merged_metadata,
                    "created_at": now,
                }
            )
        # 返回小片
        return chunks

    def _format_chunk(self, chunk: dict) -> dict:
        metadata = chunk.get("metadata", {}) or {}
        return {
            "chunkId": chunk.get("chunk_id"),
            "content": chunk.get("content", ""),
            "score": round(float(chunk.get("score", 0.0)), 6),
            "source": metadata.get("source") or metadata.get("source_type"),
            "documentId": metadata.get("document_id"),
            "metadata": metadata,
        }

    def _format_pending(self, record: dict) -> dict:
        return {
            "id": int(record["id"]),
            "dialogue": record["dialogue"],
            "source": record.get("source"),
            "createdAt": record["created_at"],
            "status": record["status"],
        }

    def _validate_ids(self, ids: list[int]) -> list[int]:
        if not ids:
            raise ValidationError("ids must not be empty")
        clean_ids = sorted({int(item_id) for item_id in ids})
        if any(item_id <= 0 for item_id in clean_ids):
            raise ValidationError("ids must contain positive integers")
        return clean_ids


_SERVICE: RagService | None = None

# 调用get_service()获得一个RagService对象
def get_service() -> RagService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = RagService.create()
    return _SERVICE

