from __future__ import annotations

import re
from typing import List, Tuple

from pypdf import PdfReader


def extract_text_from_pdf(file_path: str) -> str:
    """Extract raw text from every page of a PDF."""
    reader = PdfReader(file_path)
    pages: List[str] = []
    for page in reader.pages:
        text = page.extract_text() or ""
        pages.append(text)
    return "\n".join(pages)


def clean_text(raw: str) -> str:
    """
    Light-touch cleaning:
    - Collapse runs of whitespace/blank lines
    - Strip leading/trailing space per line
    - Remove lines that are purely numeric (page numbers)
    """
    lines = []
    for line in raw.splitlines():
        line = line.strip()
        # Drop blank lines and bare page-number lines
        if not line or re.fullmatch(r"\d+", line):
            continue
        lines.append(line)

    # Re-join and collapse 3+ consecutive newlines to 2
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def chunk_text(text: str, max_chars: int = 1000) -> List[str]:
    """
    Split cleaned text into chunks no larger than *max_chars*.
    Prefer paragraph boundaries; fall back to sentence boundaries when a
    single paragraph exceeds the limit.
    """
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks: List[str] = []
    current_parts: List[str] = []
    current_len = 0

    for para in paragraphs:
        # If a single paragraph is larger than the limit, split by sentences.
        if len(para) > max_chars:
            sentences = re.split(r"(?<=[.!?])\s+", para)
            for sentence in sentences:
                if current_len + len(sentence) + 1 > max_chars and current_parts:
                    chunks.append(" ".join(current_parts))
                    current_parts = [sentence]
                    current_len = len(sentence)
                else:
                    current_parts.append(sentence)
                    current_len += len(sentence) + 1
        else:
            if current_len + len(para) + 2 > max_chars and current_parts:
                chunks.append("\n\n".join(current_parts))
                current_parts = [para]
                current_len = len(para)
            else:
                current_parts.append(para)
                current_len += len(para) + 2

    if current_parts:
        chunks.append("\n\n".join(current_parts))

    return [c for c in chunks if c.strip()]


def extract_and_chunk_pdf(
    file_path: str, max_chars: int = 1000
) -> Tuple[str, List[str]]:
    """Full pipeline: extract → clean → chunk. Returns (cleaned_text, chunks)."""
    raw = extract_text_from_pdf(file_path)
    cleaned = clean_text(raw)
    chunks = chunk_text(cleaned, max_chars=max_chars)
    return cleaned, chunks

