from __future__ import annotations

import hashlib
import ipaddress
import mimetypes
import socket
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from .config import Settings, get_settings
from .conversation_db import ConversationDatabase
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


@dataclass
class RagService:
    settings: Settings
    db: RagDatabase
    conversation_db: ConversationDatabase
    embeddings: EmbeddingProvider
    vector_store: VectorStore

    @classmethod
    def create(cls, settings: Settings | None = None) -> "RagService":
        resolved = settings or get_settings()
        resolved.ensure_dirs()
        db = RagDatabase(resolved.sqlite_path)
        conversation_db = ConversationDatabase(resolved.conversation_sqlite_path)
        embeddings = get_embedding_provider(resolved)
        vector_store = get_vector_store(resolved)
        return cls(resolved, db, conversation_db, embeddings, vector_store)

    def retrieve(
        self,
        message: str,
        top_k: int = 5,
        conversation_id: str | None = None,
        user_id: str | None = None,
        files: list[Any] | None = None,
    ) -> dict:
        if top_k <= 0:
            raise ValidationError("topK must be greater than 0")
        query_text = self._build_multimodal_query(message, files or [])
        if not query_text.strip():
            raise ValidationError("message or files must not be empty")

        query_embedding = self.embeddings.embed([query_text])[0]
        chunks = self.vector_store.query(query_embedding, top_k)
        return {
            "conversationId": conversation_id,
            "userId": user_id,
            "chunks": [self._format_chunk(chunk) for chunk in chunks],
        }

    def store_file(
        self,
        user_id: str,
        file_name: str | None,
        content_type: str | None,
        content: bytes,
    ) -> dict:
        clean_user_id = self._require_text(user_id, "userId")
        if not content:
            raise ValidationError("file content must not be empty")

        original_name = Path(file_name or "upload.bin").name or "upload.bin"
        suffix = Path(original_name).suffix.lower()
        if len(suffix) > 32:
            suffix = ""
        file_id = f"file_{uuid4().hex}"
        stored_name = f"{file_id}{suffix}"
        stored_path = self.settings.file_storage_dir / stored_name
        digest = hashlib.sha256(content).hexdigest()
        now = utc_now()
        record = {
            "file_id": file_id,
            "user_id": clean_user_id,
            "original_name": original_name,
            "stored_name": stored_name,
            "stored_path": str(stored_path.resolve()),
            "content_type": content_type or "application/octet-stream",
            "size": len(content),
            "sha256": digest,
            "created_at": now,
        }

        self.settings.file_storage_dir.mkdir(parents=True, exist_ok=True)
        stored_path.write_bytes(content)
        try:
            self.conversation_db.insert_file_record(record)
        except Exception:
            stored_path.unlink(missing_ok=True)
            raise
        return self._format_file_record(record)

    def get_file_record(self, file_id: str) -> dict:
        clean_id = self._require_text(file_id, "fileId")
        record = self.conversation_db.get_file_record(clean_id)
        if record is None:
            raise NotFoundError(f"file not found: {clean_id}")
        stored_path = self._resolve_stored_file(record.get("stored_path"))
        if not stored_path.exists() or not stored_path.is_file():
            raise NotFoundError(f"file content not found: {clean_id}")
        return {
            **record,
            "stored_path": str(stored_path),
            "fileUrl": self._file_url(clean_id),
        }

    def list_conversations(self, user_id: str) -> dict:
        clean_user_id = self._require_text(user_id, "userId")
        records = self.conversation_db.list_conversations(clean_user_id)
        return {
            "conversations": [
                {
                    "id": record["id"],
                    "userId": record["user_id"],
                    "title": record["title"],
                    "summary": record.get("summary"),
                    "createdAt": record["created_at"],
                    "updatedAt": record["updated_at"],
                }
                for record in records
            ]
        }

    def get_conversation(self, conversation_id: str, user_id: str) -> dict:
        clean_id = self._require_text(conversation_id, "conversation id")
        clean_user_id = self._require_text(user_id, "userId")
        record = self.conversation_db.get_conversation(clean_id, clean_user_id)
        if record is None:
            raise NotFoundError(f"conversation not found: {clean_id}")
        return {
            "id": record["id"],
            "userId": record["user_id"],
            "title": record["title"],
            "summary": record.get("summary"),
            "createdAt": record["created_at"],
            "updatedAt": record["updated_at"],
            "messages": self._messages_with_response_file_urls(record["messages"]),
        }

    def upsert_conversation(
        self,
        conversation_id: str | None,
        user_id: str,
        title: str | None,
        messages: list[Any],
        summary: str | None = None,
    ) -> dict:
        clean_user_id = self._require_text(user_id, "userId")
        clean_id = conversation_id.strip() if conversation_id and conversation_id.strip() else None
        if clean_id is None:
            clean_id = f"conv_{uuid4().hex}"

        clean_messages = [
            # 通过message中的files字段的url下载文件本体
            self._normalize_message(
                message,
                file_owner_id=clean_user_id,
                persist_external_files=True,
            )
            for message in messages
        ]
        if not clean_messages:
            raise ValidationError("messages must not be empty")
        if not any((message.get("content") or "").strip() or message.get("files") for message in clean_messages):
            raise ValidationError("messages must contain content or files")

        clean_summary = summary.strip() if summary and summary.strip() else None
        clean_title = (title or "").strip() or clean_summary or self._derive_conversation_title(clean_messages)
        # 提交持久化层
        try:
            return self.conversation_db.upsert_conversation(
                conversation_id=clean_id,
                user_id=clean_user_id,
                title=clean_title,
                messages=clean_messages,
                summary=clean_summary,
            )
        except PermissionError as error:
            raise NotFoundError(str(error)) from error

    def delete_conversation(self, conversation_id: str, user_id: str) -> dict:
        clean_id = self._require_text(conversation_id, "conversation id")
        clean_user_id = self._require_text(user_id, "userId")
        try:
            deleted = self.conversation_db.delete_conversation(clean_id, clean_user_id)
        except PermissionError as error:
            raise NotFoundError(str(error)) from error
        if not deleted:
            raise NotFoundError(f"conversation not found: {clean_id}")
        return {"id": clean_id, "deleted": True}

    def list_pending_records(self) -> dict:
        records = self.db.list_pending_records()
        return {"records": [self._format_pending_summary(record) for record in records]}

    def get_pending_record(self, record_id: int) -> dict:
        clean_id = self._validate_id(record_id)
        record = self.db.get_pending_record_by_id(clean_id)
        if record is None:
            raise NotFoundError(f"pending record not found: {clean_id}")
        return self._format_pending_detail(record)

    def add_pending_record(
        self,
        dialogue: str | list[Any],
        source: str | None = "backend",
        summary: str | None = None,
        source_user_id: str | None = None,
    ) -> dict:
        clean_source_user_id = source_user_id.strip() if source_user_id and source_user_id.strip() else None
        clean_dialogue = self._normalize_dialogue(
            dialogue,
            file_owner_id=clean_source_user_id or "pending",
            persist_external_files=True,
        )
        clean_summary = summary.strip() if summary and summary.strip() else None
        if not clean_summary and not any(
            (message.get("content") or "").strip() or message.get("files")
            for message in clean_dialogue
        ):
            raise ValidationError("dialogue must contain content or files")
        record_id = self.db.add_pending_record(
            summary=clean_summary,
            source_user_id=clean_source_user_id,
            dialogue=clean_dialogue,
            source=source,
        )
        return {"id": record_id, "status": "pending"}

    def approve_pending_record(self, record_id: int) -> dict:
        clean_id = self._validate_id(record_id)
        record = self.db.get_pending_record_by_id(clean_id)
        if record is None:
            raise NotFoundError(f"pending record not found: {clean_id}")
        return self._approve_records([record])

    def approve_pending_records(self, ids: list[int]) -> dict:
        clean_ids = self._validate_ids(ids)
        records = self.db.get_pending_records_by_ids(clean_ids)
        found_ids = {int(record["id"]) for record in records}
        missing_ids = [item_id for item_id in clean_ids if item_id not in found_ids]
        if missing_ids:
            raise NotFoundError(f"pending record ids not found: {missing_ids}")
        return self._approve_records(records)

    def reject_pending_record(self, record_id: int) -> dict:
        clean_id = self._validate_id(record_id)
        deleted_id = self.db.delete_pending_record(clean_id)
        if deleted_id is None:
            raise NotFoundError(f"pending record not found: {clean_id}")
        return {"rejectedIds": [deleted_id], "deleted": True}

    def reject_pending_records(self, ids: list[int]) -> dict:
        clean_ids = self._validate_ids(ids)
        deleted_ids = self.db.delete_pending_records(clean_ids)
        missing_ids = [item_id for item_id in clean_ids if item_id not in set(deleted_ids)]
        if missing_ids:
            raise NotFoundError(f"pending record ids not found: {missing_ids}")
        return {"rejectedIds": deleted_ids}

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
        chunks = self._chunks_from_document(document_id, text, source, source_type, metadata)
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
        except Exception:
            self.vector_store.delete(chunk_ids)
            raise
        return {"documentId": document_id, "chunkCount": len(chunks), "chunkIds": chunk_ids}

    def _approve_records(self, records: list[dict]) -> dict:
        chunks = []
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
        approved_ids = [int(record["id"]) for record in records]

        self.vector_store.upsert(vector_records)
        try:
            self.db.insert_knowledge_chunks(chunks)
            deleted_ids = self.db.delete_pending_records(approved_ids)
        except Exception:
            self.vector_store.delete(chunk_ids)
            raise

        return {
            "approvedIds": deleted_ids,
            "chunkCount": len(chunks),
            "chunkIds": chunk_ids,
            "indexed": True,
        }

    def _chunks_from_pending(self, record: dict) -> list[dict]:
        document_id = f"pending_{record['id']}"
        index_text = self._pending_text_for_index(record)
        if not index_text.strip():
            return []
        metadata = {
            "document_id": document_id,
            "source_type": "conversation_review",
            "source": record.get("source") or "backend",
            "pending_id": int(record["id"]),
            "source_user_id": record.get("source_user_id") or "",
            "has_multimodal": self._dialogue_has_files(record.get("dialogue_items", [])),
        }
        return self._chunks_from_document(
            document_id=document_id,
            content=index_text,
            source=record.get("source"),
            source_type="conversation_review",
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
        return chunks

    def _build_multimodal_query(self, message: str, files: list[Any]) -> str:
        pieces = [message.strip()] if message and message.strip() else []
        for file_ref in files:
            file_item = self._normalize_file(file_ref)
            pieces.extend(
                value
                for value in [
                    file_item.get("fileId"),
                    file_item.get("fileName"),
                    file_item.get("fileType"),
                    file_item.get("fileUrl"),
                ]
                if value
            )
        return "\n".join(pieces)

    def _pending_text_for_index(self, record: dict) -> str:
        pieces = []
        summary = str(record.get("summary") or "").strip()
        if summary:
            pieces.append(summary)
        for message in record.get("dialogue_items", []):
            content = str(message.get("content") or "").strip()
            if content and content not in pieces:
                pieces.append(content)
        return "\n".join(pieces)

    def _normalize_dialogue(
        self,
        dialogue: str | list[Any],
        file_owner_id: str | None = None,
        persist_external_files: bool = False,
    ) -> list[dict]:
        if isinstance(dialogue, str):
            text = dialogue.strip()
            return [{"role": "user", "content": text, "files": []}] if text else []
        return [
            self._normalize_message(
                message,
                file_owner_id=file_owner_id,
                persist_external_files=persist_external_files,
            )
            for message in dialogue
        ]

    def _normalize_message(
        self,
        message: Any,
        file_owner_id: str | None = None,
        persist_external_files: bool = False,
    ) -> dict:
        item = self._to_dict(message)
        role = str(item.get("role") or "").strip()
        if not role:
            raise ValidationError("message role must not be empty")
        files = [
            self._normalize_file(
                file_ref,
                file_owner_id=file_owner_id,
                persist_external_files=persist_external_files,
            )
            for file_ref in item.get("files") or []
        ]
        return {
            "role": role,
            "content": str(item.get("content") or ""),
            "files": files,
            "timestamp": item.get("timestamp"),
        }

    def _normalize_file(
        self,
        file_ref: Any,
        file_owner_id: str | None = None,
        persist_external_files: bool = False,
    ) -> dict:
        item = self._to_dict(file_ref)
        file_id = str(item.get("fileId") or "").strip()
        if file_id:
            record = self.conversation_db.get_file_record(file_id)
            if record is None:
                raise NotFoundError(f"file not found: {file_id}")
            return self._format_file_record(record)

        file_url = str(item.get("fileUrl") or "").strip()
        if not file_url:
            raise ValidationError("fileId or fileUrl must not be empty")

        rag_file_id = self._file_id_from_url(file_url)
        if rag_file_id:
            record = self.conversation_db.get_file_record(rag_file_id)
            if record is None:
                raise NotFoundError(f"file not found: {rag_file_id}")
            return self._format_file_record(record)

        if persist_external_files:
            owner_id = self._require_text(file_owner_id, "file owner userId")
            return self._store_external_file(
                user_id=owner_id,
                file_url=file_url,
                file_name=item.get("fileName"),
                content_type=item.get("fileType"),
            )

        return {
            "fileId": item.get("fileId"),
            "fileName": item.get("fileName"),
            "fileUrl": file_url,
            "fileType": item.get("fileType"),
            "size": item.get("size"),
        }

    def _store_external_file(
        self,
        user_id: str,
        file_url: str,
        file_name: str | None,
        content_type: str | None,
    ) -> dict:
        content, resolved_name, resolved_type = self._download_external_file(
            file_url=file_url,
            file_name=file_name,
            content_type=content_type,
        )
        return self.store_file(
            user_id=user_id,
            file_name=resolved_name,
            content_type=resolved_type,
            content=content,
        )

    def _download_external_file(
        self,
        file_url: str,
        file_name: str | None,
        content_type: str | None,
    ) -> tuple[bytes, str, str]:
        parsed = urllib.parse.urlparse(file_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValidationError("external fileUrl must be an absolute http or https URL")

        request = urllib.request.Request(
            file_url,
            headers={"User-Agent": "maintenance-rag-service/1.0"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.settings.file_download_timeout) as response:
                response_type = response.headers.get_content_type() if response.headers else None
                response_length = response.headers.get("Content-Length") if response.headers else None
                if response_length:
                    try:
                        if int(response_length) > self.settings.file_max_bytes:
                            raise ValidationError("external file is larger than RAG_FILE_MAX_BYTES")
                    except ValueError:
                        pass

                blocks = []
                total = 0
                while True:
                    block = response.read(64 * 1024)
                    if not block:
                        break
                    total += len(block)
                    if total > self.settings.file_max_bytes:
                        raise ValidationError("external file is larger than RAG_FILE_MAX_BYTES")
                    blocks.append(block)
        except urllib.error.HTTPError as error:
            raise ValidationError(f"download fileUrl failed with HTTP {error.code}") from error
        except urllib.error.URLError as error:
            reason = getattr(error, "reason", error)
            raise ValidationError(f"download fileUrl failed: {reason}") from error
        except TimeoutError as error:
            raise ValidationError("download fileUrl timed out") from error

        content = b"".join(blocks)
        if not content:
            raise ValidationError("downloaded file content must not be empty")

        resolved_name = self._resolve_external_file_name(file_name, parsed)
        guessed_type = mimetypes.guess_type(resolved_name)[0]
        resolved_type = (
            str(content_type or "").strip()
            or response_type
            or guessed_type
            or "application/octet-stream"
        )
        return content, resolved_name, resolved_type

    def _resolve_external_file_name(self, file_name: str | None, parsed_url: urllib.parse.ParseResult) -> str:
        clean_name = Path(str(file_name or "")).name
        if clean_name:
            return clean_name
        path_name = Path(urllib.parse.unquote(parsed_url.path or "")).name
        return path_name or "download.bin"

    def _file_id_from_url(self, file_url: str) -> str | None:
        parsed = urllib.parse.urlparse(file_url)
        path = urllib.parse.unquote(parsed.path or "")
        prefix = "/internal/rag/files/"
        if not path.startswith(prefix):
            return None
        candidate = path[len(prefix) :].strip("/")
        if not candidate or "/" in candidate:
            return None
        return candidate

    def _to_dict(self, value: Any) -> dict:
        if isinstance(value, dict):
            return value
        if hasattr(value, "model_dump"):
            return value.model_dump()
        if hasattr(value, "dict"):
            return value.dict()
        raise ValidationError("request item must be an object")

    def _derive_conversation_title(self, messages: list[dict]) -> str:
        for message in messages:
            content = (message.get("content") or "").strip()
            if content:
                return content[:30]
            files = message.get("files") or []
            if files:
                name = files[0].get("fileName") or files[0].get("fileUrl") or "多模态会话"
                return str(name)[:30]
        return "新会话"

    def _dialogue_has_files(self, dialogue: list[dict]) -> bool:
        return any(bool(message.get("files")) for message in dialogue)

    def _messages_with_response_file_urls(self, messages: list[dict]) -> list[dict]:
        rewritten_messages = []
        for message in messages:
            item = dict(message)
            item["files"] = [
                self._file_with_response_url(file_ref)
                for file_ref in item.get("files") or []
            ]
            rewritten_messages.append(item)
        return rewritten_messages

    def _file_with_response_url(self, file_ref: Any) -> dict:
        item = self._to_dict(file_ref).copy()
        file_id = str(item.get("fileId") or "").strip()
        if file_id:
            record = self.conversation_db.get_file_record(file_id)
            if record is not None:
                return self._format_file_record(record)
            item["fileUrl"] = self._file_url(file_id)
            return item

        file_url = str(item.get("fileUrl") or "").strip()
        if file_url:
            item["fileUrl"] = self._rewrite_localhost_url(file_url)
        return item

    def _public_base_url(self) -> str:
        return self._rewrite_localhost_url(self.settings.public_base_url)

    def _rewrite_localhost_url(self, raw_url: str) -> str:
        parsed = urllib.parse.urlparse(raw_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return raw_url
        if not self._is_loopback_host(parsed.hostname):
            return raw_url
        lan_ip = self._current_lan_ip()
        if not lan_ip:
            return raw_url
        return self._replace_url_host(parsed, lan_ip)

    def _current_lan_ip(self) -> str | None:
        override = self.settings.lan_ip_override.strip()
        if override:
            return override
        return self._detect_lan_ip()

    def _detect_lan_ip(self) -> str | None:
        for detector in (
            self._detect_default_route_ip,
            self._detect_ipconfig_gateway_ip,
            self._detect_udp_route_ip,
        ):
            ip = detector()
            if ip and self._is_usable_ipv4(ip):
                return ip

        candidates = []

        def add_candidate(raw_ip: str | None) -> None:
            if not raw_ip or raw_ip in candidates:
                return
            candidates.append(raw_ip)

        try:
            host_name = socket.gethostname()
            for ip in socket.gethostbyname_ex(host_name)[2]:
                add_candidate(ip)
        except OSError:
            pass

        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET, socket.SOCK_DGRAM):
                add_candidate(info[4][0])
        except OSError:
            pass

        for ip in candidates:
            if self._is_preferred_lan_ipv4(ip):
                return ip
        for ip in candidates:
            if self._is_usable_ipv4(ip):
                return ip
        return None

    def _detect_default_route_ip(self) -> str | None:
        try:
            result = subprocess.run(
                ["route", "print", "-4"],
                capture_output=True,
                text=True,
                errors="ignore",
                timeout=2,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return self._select_default_route_ip_from_text(result.stdout or "")

    def _select_default_route_ip_from_text(self, route_text: str) -> str | None:
        default_routes = []
        for line in route_text.splitlines():
            parts = line.split()
            if len(parts) < 5 or parts[0] != "0.0.0.0" or parts[1] != "0.0.0.0":
                continue
            gateway = parts[2]
            interface_ip = parts[3]
            if gateway.lower() == "on-link" or not self._is_usable_ipv4(interface_ip):
                continue
            try:
                metric = int(parts[4])
            except ValueError:
                metric = 9999
            default_routes.append((metric, interface_ip))
        if not default_routes:
            return None
        default_routes.sort(key=lambda item: item[0])
        return default_routes[0][1]

    def _detect_ipconfig_gateway_ip(self) -> str | None:
        try:
            result = subprocess.run(
                ["ipconfig"],
                capture_output=True,
                text=True,
                errors="ignore",
                timeout=2,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return self._select_gateway_adapter_ip_from_ipconfig(result.stdout or "")

    def _select_gateway_adapter_ip_from_ipconfig(self, ipconfig_text: str) -> str | None:
        adapters = []
        current = None
        waiting_for_gateway_continuation = False

        def finish_current() -> None:
            if current is not None:
                adapters.append(current)

        for raw_line in ipconfig_text.splitlines():
            line = raw_line.rstrip()
            stripped = line.strip()
            if not stripped:
                waiting_for_gateway_continuation = False
                continue

            if not raw_line[:1].isspace() and stripped.endswith(":"):
                finish_current()
                current = {"name": stripped[:-1], "ips": [], "has_gateway": False}
                waiting_for_gateway_continuation = False
                continue

            if current is None:
                continue

            if waiting_for_gateway_continuation and ":" not in line and stripped:
                current["has_gateway"] = True
                waiting_for_gateway_continuation = False

            if "IPv4" in line and ":" in line:
                value = line.split(":", 1)[1].strip()
                if self._is_usable_ipv4(value):
                    current["ips"].append(value)
                continue

            if "Default Gateway" in line or "默认网关" in line:
                value = line.split(":", 1)[1].strip() if ":" in line else ""
                if value:
                    current["has_gateway"] = True
                    waiting_for_gateway_continuation = False
                else:
                    waiting_for_gateway_continuation = True

        finish_current()

        for adapter in adapters:
            if adapter["has_gateway"]:
                for ip in adapter["ips"]:
                    if self._is_preferred_lan_ipv4(ip):
                        return ip
                for ip in adapter["ips"]:
                    if self._is_usable_ipv4(ip):
                        return ip
        return None

    def _detect_udp_route_ip(self) -> str | None:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect(("8.8.8.8", 80))
                ip = sock.getsockname()[0]
                return ip if self._is_usable_ipv4(ip) else None
        except OSError:
            return None

    def _is_loopback_host(self, host: str | None) -> bool:
        if not host:
            return False
        clean_host = host.lower()
        if clean_host == "localhost":
            return True
        try:
            return ipaddress.ip_address(clean_host).is_loopback
        except ValueError:
            return False

    def _is_preferred_lan_ipv4(self, raw_ip: str) -> bool:
        try:
            ip = ipaddress.ip_address(raw_ip)
        except ValueError:
            return False
        if ip.version != 4:
            return False
        private_ranges = (
            ipaddress.ip_network("10.0.0.0/8"),
            ipaddress.ip_network("172.16.0.0/12"),
            ipaddress.ip_network("192.168.0.0/16"),
        )
        return any(ip in network for network in private_ranges)

    def _is_usable_ipv4(self, raw_ip: str) -> bool:
        try:
            ip = ipaddress.ip_address(raw_ip)
        except ValueError:
            return False
        return ip.version == 4 and not (
            ip.is_loopback
            or ip.is_unspecified
            or ip.is_multicast
            or ip.is_link_local
        )

    def _replace_url_host(self, parsed: urllib.parse.ParseResult, host: str) -> str:
        clean_host = host.strip("[]")
        netloc = f"[{clean_host}]" if ":" in clean_host else clean_host
        if parsed.port is not None:
            netloc = f"{netloc}:{parsed.port}"
        return urllib.parse.urlunparse(
            (parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment)
        )

    def _file_url(self, file_id: str) -> str:
        base = self._public_base_url().rstrip("/")
        return f"{base}/internal/rag/files/{file_id}"

    def _format_file_record(self, record: dict) -> dict:
        return {
            "fileId": record["file_id"],
            "fileName": record["original_name"],
            "fileUrl": self._file_url(record["file_id"]),
            "fileType": record.get("content_type") or "application/octet-stream",
            "size": int(record.get("size") or 0),
            "sha256": record.get("sha256"),
            "createdAt": record.get("created_at"),
        }

    def _resolve_stored_file(self, raw_path: str | None) -> Path:
        if not raw_path:
            raise NotFoundError("file path is empty")
        root = self.settings.file_storage_dir.resolve()
        stored_path = Path(raw_path).resolve()
        try:
            stored_path.relative_to(root)
        except ValueError as error:
            raise NotFoundError("file path is outside RAG storage") from error
        return stored_path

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

    def _format_pending_summary(self, record: dict) -> dict:
        return {
            "id": int(record["id"]),
            "summary": record.get("summary") or self._preview(record.get("dialogue") or ""),
            "sourceUserId": record.get("source_user_id"),
            "source": record.get("source"),
            "createdAt": record["created_at"],
            "status": record["status"],
            "hasMultimodal": self._dialogue_has_files(record.get("dialogue_items", [])),
        }

    def _format_pending_detail(self, record: dict) -> dict:
        return {
            **self._format_pending_summary(record),
            "dialogue": self._messages_with_response_file_urls(record.get("dialogue_items", [])),
        }

    def _preview(self, text: str, length: int = 60) -> str:
        clean = " ".join(text.split())
        return clean[:length]

    def _require_text(self, value: str | None, name: str) -> str:
        text = value.strip() if value else ""
        if not text:
            raise ValidationError(f"{name} must not be empty")
        return text

    def _validate_id(self, item_id: int) -> int:
        clean_id = int(item_id)
        if clean_id <= 0:
            raise ValidationError("id must be a positive integer")
        return clean_id

    def _validate_ids(self, ids: list[int]) -> list[int]:
        if not ids:
            raise ValidationError("ids must not be empty")
        clean_ids = sorted({int(item_id) for item_id in ids})
        if any(item_id <= 0 for item_id in clean_ids):
            raise ValidationError("ids must contain positive integers")
        return clean_ids


_SERVICE: RagService | None = None


def get_service() -> RagService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = RagService.create()
    return _SERVICE
