from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class RagDatabase:
    def __init__(self, sqlite_path: Path) -> None:
        self.sqlite_path = sqlite_path
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.sqlite_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS knowledge_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chunk_id TEXT NOT NULL UNIQUE,
                    document_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    source_type TEXT NOT NULL DEFAULT 'manual',
                    source TEXT,
                    device_id TEXT,
                    device_type TEXT,
                    fault_type TEXT,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pending_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dialogue TEXT NOT NULL,
                    source TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_knowledge_document_id ON knowledge_chunks(document_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_pending_status ON pending_records(status)"
            )

    def add_pending_record(self, dialogue: str, source: str | None = None) -> int:
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO pending_records(dialogue, source, status, created_at)
                VALUES (?, ?, 'pending', ?)
                """,
                (dialogue, source, utc_now()),
            )
            return int(cursor.lastrowid)

    def list_pending_records(self) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, dialogue, source, status, created_at
                FROM pending_records
                WHERE status = 'pending'
                ORDER BY id DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def get_pending_records_by_ids(self, ids: list[int]) -> list[dict]:
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT id, dialogue, source, status, created_at
                FROM pending_records
                WHERE status = 'pending' AND id IN ({placeholders})
                ORDER BY id ASC
                """,
                ids,
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_pending_records(self, ids: list[int]) -> list[int]:
        if not ids:
            return []
        records = self.get_pending_records_by_ids(ids)
        found_ids = [int(record["id"]) for record in records]
        if not found_ids:
            return []
        placeholders = ",".join("?" for _ in found_ids)
        with self.connect() as conn:
            conn.execute(f"DELETE FROM pending_records WHERE id IN ({placeholders})", found_ids)
        return found_ids

    def insert_knowledge_chunks(self, chunks: list[dict]) -> None:
        if not chunks:
            return
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO knowledge_chunks(
                    chunk_id,
                    document_id,
                    content,
                    source_type,
                    source,
                    device_id,
                    device_type,
                    fault_type,
                    metadata_json,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        chunk["chunk_id"],
                        chunk["document_id"],
                        chunk["content"],
                        chunk.get("source_type", "manual"),
                        chunk.get("source"),
                        chunk.get("device_id"),
                        chunk.get("device_type"),
                        chunk.get("fault_type"),
                        json.dumps(chunk.get("metadata", {}), ensure_ascii=False),
                        chunk.get("created_at", utc_now()),
                    )
                    for chunk in chunks
                ],
            )

    def count_knowledge_chunks(self) -> int:
        with self.connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS total FROM knowledge_chunks").fetchone()
        return int(row["total"])

