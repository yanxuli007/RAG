from __future__ import annotations
# 向外暴露端口服务
try:
    from fastapi import FastAPI, HTTPException
except ImportError as exc:  # pragma: no cover
    raise RuntimeError(
        "FastAPI is required to run the RAG HTTP service. "
        "Install dependencies with: pip install -r rag_service/requirements.txt"
    ) from exc

from .schemas import ApiResponse, BatchIdsRequest, PendingCreateRequest, RetrieveRequest
from .service import NotFoundError, RagServiceError, ValidationError, get_service

# 创建后端服务器对象
app = FastAPI(title="Maintenance RAG Service", version="0.1.0")


def ok(message: str, data: dict) -> ApiResponse:
    return ApiResponse(success=True, message=message, data=data)


def handle_error(error: Exception) -> HTTPException:
    if isinstance(error, ValidationError):
        return HTTPException(status_code=400, detail=str(error))
    if isinstance(error, NotFoundError):
        return HTTPException(status_code=404, detail=str(error))
    if isinstance(error, RagServiceError):
        return HTTPException(status_code=500, detail=str(error))
    return HTTPException(status_code=500, detail="internal RAG service error")

# 检查服务是否正常
@app.get("/health")
def health() -> dict:
    return {"status": "ok"}

# 检索知识库
@app.post("/api/rag/retrieve", response_model=ApiResponse)
def retrieve(request: RetrieveRequest) -> ApiResponse:
    try:
        # 调用 RAG 服务，传入用户问题，然后获取检索结果。
        data = get_service().retrieve(
            message=request.message,
            top_k=request.topK or 5,
            conversation_id=request.conversationId,
        )
        return ok("retrieve success", data)
    except Exception as error:
        raise handle_error(error) from error

# 从服务层拿到所有待处理记录
@app.get("/api/rag/pending-records", response_model=ApiResponse)
def list_pending_records() -> ApiResponse:
    try:#
        return ok("list pending records success", get_service().list_pending_records())
    except Exception as error:
        raise handle_error(error) from error

# 新增一条待处理记录
@app.post("/api/rag/pending-records", response_model=ApiResponse)
def add_pending_record(request: PendingCreateRequest) -> ApiResponse:
    try:
        data = get_service().add_pending_record(request.dialogue, request.source)
        return ok("add pending record success", data)
    except Exception as error:
        raise handle_error(error) from error

# 批量批准待处理记录
@app.post("/api/rag/pending-records/approve", response_model=ApiResponse)
def approve_pending_records(request: BatchIdsRequest) -> ApiResponse:
    try:
        data = get_service().approve_pending_records(request.ids)
        return ok("approve pending records success", data)
    except Exception as error:
        raise handle_error(error) from error

# 批量拒绝待处理记录
@app.post("/api/rag/pending-records/reject", response_model=ApiResponse)
def reject_pending_records(request: BatchIdsRequest) -> ApiResponse:
    try:
        data = get_service().reject_pending_records(request.ids)
        return ok("reject pending records success", data)
    except Exception as error:
        raise handle_error(error) from error

