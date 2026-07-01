from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ApiResponse(BaseModel):
    success: bool
    message: str
    data: dict[str, Any] = Field(default_factory=dict)


class FileRef(BaseModel):
    fileId: str | None = None
    fileName: str | None = None
    fileUrl: str | None = None
    fileType: str | None = None
    size: int | None = None


class ConversationMessage(BaseModel):
    role: str
    content: str = ""
    files: list[FileRef] = Field(default_factory=list)
    timestamp: str | None = None


class ConversationUpsertRequest(BaseModel):
    id: str | None = None
    userId: str
    title: str | None = None
    summary: str | None = None
    messages: list[ConversationMessage]


class RetrieveRequest(BaseModel):
    conversationId: str | None = None
    userId: str | None = None
    message: str = ""
    topK: int | None = 5
    files: list[FileRef] = Field(default_factory=list)


class PendingCreateRequest(BaseModel):
    summary: str | None = None
    sourceUserId: str | None = None
    dialogue: str | list[ConversationMessage]
    source: str | None = "backend"


# 兼容旧批量接口，例如 ids = [1, 2, 3]。
class BatchIdsRequest(BaseModel):
    ids: list[int]


class ChunkResult(BaseModel):
    chunkId: str
    content: str
    score: float
    source: str | None = None
    documentId: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
