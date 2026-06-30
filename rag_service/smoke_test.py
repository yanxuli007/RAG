from __future__ import annotations

import tempfile
from pathlib import Path

from rag_service.config import Settings
from rag_service.service import NotFoundError, RagService


def build_temp_settings(tmp_dir: Path) -> Settings:
    return Settings(
        data_dir=tmp_dir,
        sqlite_path=tmp_dir / "rag.sqlite3",
        chroma_path=tmp_dir / "chroma",
        local_vector_path=tmp_dir / "local_vectors.json",
        raw_pdf_dir=tmp_dir / "raw_pdfs",
        vector_backend="local",
        embedding_provider="mock",
        embedding_dimension=64,
        chunk_size=80,
        chunk_overlap=10,
    )


def main() -> None:
    with tempfile.TemporaryDirectory() as raw_tmp:
        settings = build_temp_settings(Path(raw_tmp))
        service = RagService.create(settings)

        service.ingest_document(
            document_id="manual_001",
            content="Motor bearing wear can cause periodic abnormal noise and high temperature.",
            source="sample",
        )
        retrieved = service.retrieve("abnormal motor noise", top_k=3)
        assert retrieved["chunks"], "retrieve should return at least one chunk"

        pending = service.add_pending_record(
            "A motor had periodic abnormal noise. Replacing the worn bearing solved the issue.",
            "smoke-test",
        )
        pending_id = pending["id"]
        listed = service.list_pending_records()
        assert any(item["id"] == pending_id for item in listed["records"])

        approved = service.approve_pending_records([pending_id])
        assert approved["indexed"] is True
        assert approved["chunkCount"] > 0
        assert not service.list_pending_records()["records"]

        rejected = service.add_pending_record("Bad summary", "smoke-test")
        rejected_id = rejected["id"]
        reject_result = service.reject_pending_records([rejected_id])
        assert reject_result["rejectedIds"] == [rejected_id]

        try:
            service.reject_pending_records([999999])
        except NotFoundError:
            pass
        else:
            raise AssertionError("rejecting missing ids should raise NotFoundError")

    print("RAG smoke test passed")


if __name__ == "__main__":
    main()

