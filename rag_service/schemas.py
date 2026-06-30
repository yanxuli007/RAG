from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

# 创建五个数据模型
class ApiResponse(BaseModel):
    success: bool
    message: str
    data: dict[str, Any] = Field(default_factory=dict)


class RetrieveRequest(BaseModel):
    conversationId: str | None = None
    message: str
    topK: int | None = 5
    # fordata:图片数据，音频等非文本数据


class PendingCreateRequest(BaseModel):
    dialogue: str
    source: str | None = "backend"

# 例如，ids = [1, 2, 3]
class BatchIdsRequest(BaseModel):
    ids: list[int]

# 知识库检索出来的一条文本片段结果
class ChunkResult(BaseModel):
    chunkId: str
    content: str
    score: float
    source: str | None = None
    documentId: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

