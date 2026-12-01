"""Deterministic page chunking with stable character offsets."""
from __future__ import annotations


def chunk_pages(pages: list[tuple[int, str]], size: int = 1200, overlap: int = 150) -> list[dict]:
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("Invalid chunk size or overlap")
    chunks = []
    for page_number, text in pages:
        start = 0
        while start < len(text):
            end = min(start + size, len(text))
            if end < len(text):
                boundary = text.rfind(" ", start + size // 2, end)
                if boundary > start:
                    end = boundary + 1
            snippet = text[start:end]
            if snippet.strip():
                chunks.append({"page_number": page_number, "char_start": start, "char_end": end, "text": snippet, "extraction_confidence": 1.0})
            if end == len(text):
                break
            start = max(start + 1, end - overlap)
    return chunks
