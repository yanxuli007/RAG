from __future__ import annotations

import inspect

try:
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.responses import FileResponse
except ImportError as exc:  # pragma: no cover
    raise RuntimeError(
        "FastAPI is required to run the RAG HTTP service. "
        "Install dependencies with: pip install -r rag_service/requirements.txt"
    ) from exc

from .schemas import (
    ApiResponse,
    BatchIdsRequest,
    ConversationUpsertRequest,
    PendingCreateRequest,
    RetrieveRequest,
)
from .service import NotFoundError, RagServiceError, ValidationError, get_service


app = FastAPI(title="Maintenance RAG Service", version="0.3.0")


def ok(message: str, data: dict | None = None) -> ApiResponse:
    return ApiResponse(success=True, message=message, data=data or {})


def handle_error(error: Exception) -> HTTPException:
    if isinstance(error, ValidationError):
        return HTTPException(status_code=400, detail=str(error))
    if isinstance(error, NotFoundError):
        return HTTPException(status_code=404, detail=str(error))
    if isinstance(error, RagServiceError):
        return HTTPException(status_code=500, detail=str(error))
    return HTTPException(status_code=500, detail="internal RAG service error")


async def _read_upload(upload: object) -> bytes:
    raw = upload.read()
    if inspect.isawaitable(raw):
        return await raw
    return raw


async def _close_upload(upload: object) -> None:
    close = getattr(upload, "close", None)
    if close is None:
        return
    result = close()
    if inspect.isawaitable(result):
        await result


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/internal/rag/files", response_model=ApiResponse)
async def internal_upload_files(request: Request) -> ApiResponse:
    try:
        try:
            form = await request.form()
        except RuntimeError as error:
            raise ValidationError(
                "multipart form parsing failed; install python-multipart and send multipart/form-data"
            ) from error

        user_id = str(form.get("userId") or "")
        uploads = []
        for field_name in ("files", "file"):
            uploads.extend(
                item
                for item in form.getlist(field_name)
                if hasattr(item, "filename") and hasattr(item, "read")
            )
        if not uploads:
            raise ValidationError("files must not be empty")

        stored_files = []
        for upload in uploads:
            try:
                content = await _read_upload(upload)
                stored_files.append(
                    get_service().store_file(
                        user_id=user_id,
                        file_name=getattr(upload, "filename", None),
                        content_type=getattr(upload, "content_type", None),
                        content=content,
                    )
                )
            finally:
                await _close_upload(upload)
        return ok("upload files success", {"files": stored_files})
    except Exception as error:
        raise handle_error(error) from error


@app.get("/internal/rag/files/{file_id}")
def internal_get_file(file_id: str) -> FileResponse:
    try:
        record = get_service().get_file_record(file_id)
        return FileResponse(
            path=record["stored_path"],
            media_type=record.get("content_type") or "application/octet-stream",
            filename=record.get("original_name") or file_id,
        )
    except Exception as error:
        raise handle_error(error) from error


@app.post("/internal/rag/retrieve", response_model=ApiResponse)
def internal_retrieve(request: RetrieveRequest) -> ApiResponse:
    try:
        data = get_service().retrieve(
            message=request.message,
            top_k=request.topK or 5,
            conversation_id=request.conversationId,
            user_id=request.userId,
            files=request.files,
        )
        return ok("retrieve success", data)
    except Exception as error:
        raise handle_error(error) from error


@app.get("/internal/rag/conversations", response_model=ApiResponse)
def internal_list_conversations(userId: str) -> ApiResponse:
    try:
        return ok("list conversations success", get_service().list_conversations(userId))
    except Exception as error:
        raise handle_error(error) from error


@app.get("/internal/rag/conversations/{conversation_id}", response_model=ApiResponse)
def internal_get_conversation(conversation_id: str, userId: str) -> ApiResponse:
    try:
        data = get_service().get_conversation(conversation_id, userId)
        return ok("get conversation success", data)
    except Exception as error:
        raise handle_error(error) from error


@app.post("/internal/rag/conversations", response_model=ApiResponse)
def internal_upsert_conversation(request: ConversationUpsertRequest) -> ApiResponse:
    try:
        data = get_service().upsert_conversation(
            conversation_id=request.id,
            user_id=request.userId,
            title=request.title,
            messages=request.messages,
            summary=request.summary,
        )
        return ok("upsert conversation success", data)
    except Exception as error:
        raise handle_error(error) from error


@app.delete("/internal/rag/conversations/{conversation_id}", response_model=ApiResponse)
def internal_delete_conversation(conversation_id: str, userId: str) -> ApiResponse:
    try:
        data = get_service().delete_conversation(conversation_id, userId)
        return ok("delete conversation success", data)
    except Exception as error:
        raise handle_error(error) from error


@app.post("/internal/rag/pending-records", response_model=ApiResponse)
def internal_add_pending_record(request: PendingCreateRequest) -> ApiResponse:
    try:
        data = get_service().add_pending_record(
            dialogue=request.dialogue,
            source=request.source,
            summary=request.summary,
            source_user_id=request.sourceUserId,
        )
        return ok("add pending record success", data)
    except Exception as error:
        raise handle_error(error) from error


@app.get("/internal/rag/pending-records", response_model=ApiResponse)
def internal_list_pending_records() -> ApiResponse:
    try:
        return ok("list pending records success", get_service().list_pending_records())
    except Exception as error:
        raise handle_error(error) from error


@app.get("/internal/rag/pending-records/{record_id}", response_model=ApiResponse)
def internal_get_pending_record(record_id: int) -> ApiResponse:
    try:
        return ok("get pending record success", get_service().get_pending_record(record_id))
    except Exception as error:
        raise handle_error(error) from error


@app.delete("/internal/rag/pending-records/{record_id}", response_model=ApiResponse)
def internal_reject_pending_record(record_id: int) -> ApiResponse:
    try:
        return ok("reject pending record success", get_service().reject_pending_record(record_id))
    except Exception as error:
        raise handle_error(error) from error


@app.post("/internal/rag/pending-records/{record_id}/approve", response_model=ApiResponse)
def internal_approve_pending_record(record_id: int) -> ApiResponse:
    try:
        return ok("approve pending record success", get_service().approve_pending_record(record_id))
    except Exception as error:
        raise handle_error(error) from error


# Legacy aliases kept for earlier local tests and temporary backend calls.
@app.post("/api/rag/retrieve", response_model=ApiResponse)
def legacy_retrieve(request: RetrieveRequest) -> ApiResponse:
    return internal_retrieve(request)


@app.get("/api/rag/pending-records", response_model=ApiResponse)
def legacy_list_pending_records() -> ApiResponse:
    return internal_list_pending_records()


@app.post("/api/rag/pending-records", response_model=ApiResponse)
def legacy_add_pending_record(request: PendingCreateRequest) -> ApiResponse:
    return internal_add_pending_record(request)


@app.post("/api/rag/pending-records/approve", response_model=ApiResponse)
def legacy_approve_pending_records(request: BatchIdsRequest) -> ApiResponse:
    try:
        data = get_service().approve_pending_records(request.ids)
        return ok("approve pending records success", data)
    except Exception as error:
        raise handle_error(error) from error


@app.post("/api/rag/pending-records/reject", response_model=ApiResponse)
def legacy_reject_pending_records(request: BatchIdsRequest) -> ApiResponse:
    try:
        data = get_service().reject_pending_records(request.ids)
        return ok("reject pending records success", data)
    except Exception as error:
        raise handle_error(error) from error
