from __future__ import annotations

import tempfile
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from rag_service.config import Settings
from rag_service.service import NotFoundError, RagService


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return


@contextmanager
def serve_directory(directory: Path):
    handler = partial(QuietHandler, directory=str(directory))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def build_temp_settings(tmp_dir: Path) -> Settings:
    return Settings(
        data_dir=tmp_dir,
        sqlite_path=tmp_dir / "rag.sqlite3",
        conversation_sqlite_path=tmp_dir / "conversation.sqlite3",
        file_storage_dir=tmp_dir / "files",
        public_base_url="http://localhost:8001",
        lan_ip_override="192.168.1.88",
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

        route_text = """
Active Routes:
Network Destination        Netmask          Gateway       Interface  Metric
          0.0.0.0          0.0.0.0   192.168.253.72   192.168.253.34     40
    192.168.236.0    255.255.255.0         On-link     192.168.236.1    291
"""
        assert service._select_default_route_ip_from_text(route_text) == "192.168.253.34"

        ipconfig_text = """
Ethernet adapter VMware Network Adapter VMnet8:
   IPv4 Address. . . . . . . . . . . : 192.168.236.1
   Default Gateway . . . . . . . . . :

Wireless LAN adapter WLAN:
   IPv4 Address. . . . . . . . . . . : 192.168.253.34
   Default Gateway . . . . . . . . . : fe80::b834:7fff:fe9a:a4de%16
                                       192.168.253.72
"""
        assert service._select_gateway_adapter_ip_from_ipconfig(ipconfig_text) == "192.168.253.34"

        stored_file = service.store_file(
            user_id="u_001",
            file_name="noise.png",
            content_type="image/png",
            content=b"fake image bytes",
        )
        assert stored_file["fileId"].startswith("file_")
        assert stored_file["fileUrl"].startswith("http://192.168.1.88:8001/internal/rag/files/")
        assert stored_file["fileType"] == "image/png"
        assert stored_file["size"] == len(b"fake image bytes")
        file_record = service.get_file_record(stored_file["fileId"])
        assert Path(file_record["stored_path"]).read_bytes() == b"fake image bytes"

        service.conversation_db.upsert_conversation(
            conversation_id="conv_legacy_url",
            user_id="u_001",
            title="历史 localhost URL",
            summary=None,
            messages=[
                {
                    "role": "user",
                    "content": "历史会话里保存的是后端临时 localhost URL。",
                    "files": [
                        {
                            "fileId": None,
                            "fileName": "mn.jpg",
                            "fileUrl": "http://localhost:8000/uploads/mn.jpg?token=abc",
                            "fileType": "image/jpeg",
                            "size": None,
                        },
                        {
                            "fileId": None,
                            "fileName": "remote.jpg",
                            "fileUrl": "http://example.com/uploads/remote.jpg",
                            "fileType": "image/jpeg",
                            "size": None,
                        },
                    ],
                }
            ],
        )
        legacy_detail = service.get_conversation("conv_legacy_url", "u_001")
        legacy_files = legacy_detail["messages"][0]["files"]
        assert legacy_files[0]["fileUrl"] == "http://192.168.1.88:8000/uploads/mn.jpg?token=abc"
        assert legacy_files[1]["fileUrl"] == "http://example.com/uploads/remote.jpg"

        legacy_pending_id = service.db.add_pending_record(
            summary="历史待审 localhost URL",
            source_user_id="u_001",
            dialogue=[
                {
                    "role": "user",
                    "content": "历史待审记录里保存的是 localhost URL。",
                    "files": [
                        {
                            "fileId": None,
                            "fileName": "pending.jpg",
                            "fileUrl": "http://127.0.0.1:8000/uploads/pending.jpg",
                            "fileType": "image/jpeg",
                            "size": None,
                        }
                    ],
                }
            ],
            source="legacy",
        )
        legacy_pending_detail = service.get_pending_record(legacy_pending_id)
        assert (
            legacy_pending_detail["dialogue"][0]["files"][0]["fileUrl"]
            == "http://192.168.1.88:8000/uploads/pending.jpg"
        )
        service.reject_pending_record(legacy_pending_id)

        backend_tmp_dir = settings.data_dir / "backend_temp"
        backend_tmp_dir.mkdir(parents=True, exist_ok=True)
        external_bytes = b"temporary backend image bytes"
        (backend_tmp_dir / "backend-noise.png").write_bytes(external_bytes)
        with serve_directory(backend_tmp_dir) as backend_base_url:
            external_file = {
                "fileName": "backend-noise.png",
                "fileUrl": f"{backend_base_url}/backend-noise.png",
                "fileType": "image/png",
            }
            external_created = service.upsert_conversation(
                conversation_id=None,
                user_id="u_001",
                title="后端临时文件接管",
                summary="RAG 自动保存后端临时图片",
                messages=[{"role": "user", "content": "这张图里有异常噪声波形", "files": [external_file]}],
            )
            external_detail = service.get_conversation(external_created["id"], "u_001")
            adopted_file = external_detail["messages"][0]["files"][0]
            assert external_detail["summary"] == "RAG 自动保存后端临时图片"
            assert adopted_file["fileId"].startswith("file_")
            assert adopted_file["fileUrl"].startswith("http://192.168.1.88:8001/internal/rag/files/")
            assert adopted_file["fileUrl"] != external_file["fileUrl"]
            assert adopted_file["fileName"] == "backend-noise.png"
            assert Path(service.get_file_record(adopted_file["fileId"])["stored_path"]).read_bytes() == external_bytes

            external_pending = service.add_pending_record(
                dialogue=[{"role": "user", "content": "上传了临时图片作为案例证据", "files": [external_file]}],
                source="smoke-test",
                summary="临时图片待审案例",
                source_user_id="u_001",
            )
            external_pending_detail = service.get_pending_record(external_pending["id"])
            adopted_pending_file = external_pending_detail["dialogue"][0]["files"][0]
            assert adopted_pending_file["fileUrl"].startswith("http://192.168.1.88:8001/internal/rag/files/")
            assert adopted_pending_file["fileUrl"] != external_file["fileUrl"]
            service.reject_pending_record(external_pending["id"])

        retrieved = service.retrieve(
            "abnormal motor noise",
            top_k=3,
            user_id="u_001",
            files=[stored_file],
        )
        assert retrieved["chunks"], "retrieve should return at least one chunk"

        created = service.upsert_conversation(
            conversation_id=None,
            user_id="u_001",
            title="发动机异响咨询",
            messages=[
                {
                    "role": "user",
                    "content": "发动机运行时有周期性异响",
                    "files": [stored_file],
                },
                {"role": "assistant", "content": "建议先检查轴承磨损和固定螺栓。"},
            ],
        )
        conversation_id = created["id"]
        assert conversation_id.startswith("conv_")

        conversation_list = service.list_conversations("u_001")
        assert any(item["id"] == conversation_id for item in conversation_list["conversations"])
        assert all("messages" not in item for item in conversation_list["conversations"])

        detail = service.get_conversation(conversation_id, "u_001")
        assert len(detail["messages"]) == 2
        assert detail["messages"][0]["files"][0]["fileId"] == stored_file["fileId"]
        assert detail["messages"][0]["files"][0]["fileUrl"] == stored_file["fileUrl"]

        service.upsert_conversation(
            conversation_id=conversation_id,
            user_id="u_001",
            title="发动机异响复查",
            messages=[{"role": "user", "content": "复查后确认轴承温度偏高。"}],
        )
        assert len(service.get_conversation(conversation_id, "u_001")["messages"]) == 3

        service.delete_conversation(conversation_id, "u_001")
        try:
            service.get_conversation(conversation_id, "u_001")
        except NotFoundError:
            pass
        else:
            raise AssertionError("deleted conversation should not be found")
        assert Path(service.get_file_record(stored_file["fileId"])["stored_path"]).exists()

        pending = service.add_pending_record(
            dialogue=[
                {
                    "role": "user",
                    "content": "摩托车发动机启动困难，并伴随异常响声。",
                    "files": [stored_file],
                },
                {"role": "assistant", "content": "检查发现火花塞积碳，清理后启动恢复正常。"},
            ],
            source="smoke-test",
            summary="发动机启动困难案例",
            source_user_id="u_001",
        )
        pending_id = pending["id"]
        listed = service.list_pending_records()
        assert any(item["id"] == pending_id for item in listed["records"])
        assert "dialogue" not in listed["records"][0]

        pending_detail = service.get_pending_record(pending_id)
        assert pending_detail["dialogue"][0]["files"][0]["fileId"] == stored_file["fileId"]
        assert pending_detail["dialogue"][0]["files"][0]["fileUrl"] == stored_file["fileUrl"]

        approved = service.approve_pending_record(pending_id)
        assert approved["indexed"] is True
        assert approved["chunkCount"] > 0
        assert not service.list_pending_records()["records"]

        indexed_chunks = service.db.get_knowledge_chunks_by_document_id(f"pending_{pending_id}")
        assert indexed_chunks, "approved pending record should create knowledge chunks"
        indexed_text = "\n".join(chunk["content"] for chunk in indexed_chunks)
        assert "发动机启动困难" in indexed_text
        assert stored_file["fileUrl"] not in indexed_text
        assert stored_file["fileId"] not in indexed_text

        rejected = service.add_pending_record("Bad summary", "smoke-test")
        rejected_id = rejected["id"]
        reject_result = service.reject_pending_record(rejected_id)
        assert reject_result["rejectedIds"] == [rejected_id]
        assert Path(service.get_file_record(stored_file["fileId"])["stored_path"]).exists()

        try:
            service.reject_pending_records([999999])
        except NotFoundError:
            pass
        else:
            raise AssertionError("rejecting missing ids should raise NotFoundError")

    print("RAG smoke test passed")


if __name__ == "__main__":
    main()
