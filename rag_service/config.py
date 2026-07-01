from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


# 配置类，包含了 RAG 服务的各种配置参数。这里直接采用默认值，因为没有配置 .env 文件。
@dataclass(frozen=True)
class Settings:
    base_dir: Path = Path(__file__).resolve().parent
    data_dir: Path = Path(os.getenv("RAG_DATA_DIR", Path(__file__).resolve().parent / "data"))
    sqlite_path: Path = Path(
        os.getenv(
            "RAG_SQLITE_PATH",
            Path(__file__).resolve().parent / "data" / "rag.sqlite3",
        )
    )
    conversation_sqlite_path: Path = Path(
        os.getenv(
            "RAG_CONVERSATION_SQLITE_PATH",
            Path(__file__).resolve().parent / "data" / "conversation.sqlite3",
        )
    )
    file_storage_dir: Path = Path(
        os.getenv(
            "RAG_FILE_STORAGE_DIR",
            Path(__file__).resolve().parent / "data" / "files",
        )
    )
    public_base_url: str = os.getenv("RAG_PUBLIC_BASE_URL", "http://localhost:8001")
    lan_ip_override: str = os.getenv("RAG_LAN_IP_OVERRIDE", "").strip()
    file_download_timeout: int = _env_int("RAG_FILE_DOWNLOAD_TIMEOUT", 10)
    file_max_bytes: int = _env_int("RAG_FILE_MAX_BYTES", 20 * 1024 * 1024)
    chroma_path: Path = Path(
        os.getenv(
            "RAG_CHROMA_PATH",
            Path(__file__).resolve().parent / "data" / "chroma",
        )
    )
    local_vector_path: Path = Path(
        os.getenv(
            "RAG_LOCAL_VECTOR_PATH",
            Path(__file__).resolve().parent / "data" / "local_vectors.json",
        )
    )
    raw_pdf_dir: Path = Path(
        os.getenv(
            "RAG_RAW_PDF_DIR",
            Path(__file__).resolve().parent / "data" / "raw_pdfs",
        )
    )
    collection_name: str = os.getenv("RAG_COLLECTION_NAME", "maintenance_knowledge")
    vector_backend: str = os.getenv("RAG_VECTOR_BACKEND", "auto")
    embedding_provider: str = os.getenv("RAG_EMBEDDING_PROVIDER", "mock")
    embedding_dimension: int = _env_int("RAG_EMBEDDING_DIMENSION", 384)
    chunk_size: int = _env_int("RAG_CHUNK_SIZE", 500)
    chunk_overlap: int = _env_int("RAG_CHUNK_OVERLAP", 80)

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        self.conversation_sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        self.file_storage_dir.mkdir(parents=True, exist_ok=True)
        self.chroma_path.mkdir(parents=True, exist_ok=True)
        self.local_vector_path.parent.mkdir(parents=True, exist_ok=True)
        self.raw_pdf_dir.mkdir(parents=True, exist_ok=True)


def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings
