from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rag_service.config import get_settings
from rag_service.service import RagService

# 从一个pdf文件中提取文本
def extract_pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("pypdf is required for PDF ingestion") from exc

    reader = PdfReader(str(path))
    pages = []
    # 把pdf的每一页都提取出来，然后拼接成一个完整的文本
    for page in reader.pages:
        pages.append(page.extract_text() or "")
    return "\n".join(pages).strip()


def ingest_pdf_dir(pdf_dir: Path | None = None) -> dict:
    settings = get_settings()
    service = RagService.create(settings)
    source_dir = pdf_dir or settings.raw_pdf_dir
    source_dir.mkdir(parents=True, exist_ok=True)

    results = []
    # 遍历source_dir目录下的所有pdf文件
    for pdf_path in sorted(source_dir.glob("*.pdf")):
        text = extract_pdf_text(pdf_path)
        if not text:
            results.append({"file": str(pdf_path), "skipped": True, "reason": "empty text"})
            continue
        document_id = pdf_path.stem
        # 一本pdf全部的文本内容打包，调用ingest_document方法，存入sqlite和向量数据库
        result = service.ingest_document(
            document_id=document_id,
            content=text,
            source=str(pdf_path),
            source_type="manual",
            metadata={"source": str(pdf_path), "source_type": "manual"},
        )
        results.append({"file": str(pdf_path), **result})
    return {"pdfDir": str(source_dir), "files": results}


def main() -> None:
    parser = argparse.ArgumentParser(description="Import PDFs into SQLite and vector store.")
    parser.add_argument("--pdf-dir", type=Path, default=None, help="Directory containing PDF files.")
    args = parser.parse_args()
    result = ingest_pdf_dir(args.pdf_dir)
    print(result)


if __name__ == "__main__":
    main()

