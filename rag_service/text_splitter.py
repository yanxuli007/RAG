from __future__ import annotations

import re

# 滑动窗口切分
def split_text(text: str, chunk_size: int = 500, overlap: int = 80) -> list[str]:
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean:
        return []
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than 0")
    if overlap < 0:
        raise ValueError("overlap must be greater than or equal to 0")
    if overlap >= chunk_size:
        raise ValueError("overlap must be smaller than chunk_size")

    chunks: list[str] = []
    start = 0
    length = len(clean)
    while start < length:
        end = min(start + chunk_size, length)
        chunks.append(clean[start:end])
        if end == length:
            break
        start = end - overlap
    return chunks


def make_chunk_id(document_id: str, index: int) -> str:
    return f"{document_id}_chunk_{index + 1:04d}"

