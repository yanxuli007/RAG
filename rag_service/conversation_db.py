from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .db import utc_now


class ConversationDatabase:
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
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS conversation_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL DEFAULT '',
                    files_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rag_files (
                    file_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    original_name TEXT NOT NULL,
                    stored_name TEXT NOT NULL,
                    stored_path TEXT NOT NULL,
                    content_type TEXT,
                    size INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            self._ensure_column(conn, "conversations", "summary", "TEXT")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_conversations_user_id ON conversations(user_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_conversation_id ON conversation_messages(conversation_id)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_files_user_id ON rag_files(user_id)")

    def _ensure_column(
        self, conn: sqlite3.Connection, table: str, column: str, definition: str
    ) -> None:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        columns = {str(row["name"]) for row in rows}
        if column not in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def list_conversations(self, user_id: str) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, user_id, title, summary, created_at, updated_at
                FROM conversations
                WHERE user_id = ?
                ORDER BY updated_at DESC
                """,
                (user_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_conversation(self, conversation_id: str, user_id: str) -> dict | None:
        with self.connect() as conn:
            conversation = conn.execute(
                """
                SELECT id, user_id, title, summary, created_at, updated_at
                FROM conversations
                WHERE id = ? AND user_id = ?
                """,
                (conversation_id, user_id),
            ).fetchone()
            if conversation is None:
                return None
            messages = conn.execute(
                """
                SELECT id, role, content, files_json, created_at
                FROM conversation_messages
                WHERE conversation_id = ?
                ORDER BY id ASC
                """,
                (conversation_id,),
            ).fetchall()
        return {
            **dict(conversation),
            "messages": [self._format_message(row) for row in messages],
        }

    def upsert_conversation(
        self,
        conversation_id: str,
        user_id: str,
        title: str,
        messages: list[dict],
        summary: str | None = None,
    ) -> dict:
        now = utc_now()
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT id, user_id FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if existing is not None and existing["user_id"] != user_id:
                raise PermissionError(f"conversation not found: {conversation_id}")
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO conversations(id, user_id, title, summary, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (conversation_id, user_id, title, summary, now, now),
                )
            else:
                conn.execute(
                    """
                    UPDATE conversations
                    SET title = ?, summary = ?, updated_at = ?
                    WHERE id = ? AND user_id = ?
                    """,
                    (title, summary, now, conversation_id, user_id),
                )
            conn.executemany(
                """
                INSERT INTO conversation_messages(conversation_id, role, content, files_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (
                        conversation_id,
                        message["role"],
                        message.get("content") or "",
                        json.dumps(message.get("files", []), ensure_ascii=False),
                        message.get("timestamp") or now,
                    )
                    for message in messages
                ],
            )
        return {"id": conversation_id, "messageCount": len(messages)}

    def delete_conversation(self, conversation_id: str, user_id: str) -> bool:
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT id, user_id FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if existing is not None and existing["user_id"] != user_id:
                raise PermissionError(f"conversation not found: {conversation_id}")
            if existing is None:
                return False
            conn.execute("DELETE FROM conversation_messages WHERE conversation_id = ?", (conversation_id,))
            conn.execute("DELETE FROM conversations WHERE id = ? AND user_id = ?", (conversation_id, user_id))
        return True

    def insert_file_record(self, record: dict) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO rag_files(
                    file_id,
                    user_id,
                    original_name,
                    stored_name,
                    stored_path,
                    content_type,
                    size,
                    sha256,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["file_id"],
                    record["user_id"],
                    record["original_name"],
                    record["stored_name"],
                    record["stored_path"],
                    record.get("content_type"),
                    int(record["size"]),
                    record["sha256"],
                    record["created_at"],
                ),
            )

    def get_file_record(self, file_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT file_id, user_id, original_name, stored_name, stored_path,
                       content_type, size, sha256, created_at
                FROM rag_files
                WHERE file_id = ?
                """,
                (file_id,),
            ).fetchone()
        if row is None:
            return None
        return dict(row)

    def _format_message(self, row: sqlite3.Row) -> dict:
        item = dict(row)
        raw_files = item.pop("files_json") or "[]"
        try:
            files = json.loads(raw_files)
        except json.JSONDecodeError:
            files = []
        return {
            "id": int(item["id"]),
            "role": item["role"],
            "content": item["content"],
            "files": files,
            "timestamp": item["created_at"],
        }
