"""Split the policy into section-tagged chunks. No external imports, so it is easy to test."""

import re
from dataclasses import dataclass

MAX_CHARS = 800
OVERLAP_CHARS = 100


@dataclass(frozen=True)
class Chunk:
    section: str
    title: str
    text: str


def _pack_paragraphs(body: str, max_chars: int, overlap: int) -> list[str]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    chunks: list[str] = []
    current = ""
    for para in paragraphs:
        # Hard-split any paragraph longer than the limit
        pieces = [para[i:i + max_chars] for i in range(0, len(para), max_chars)] if len(para) > max_chars else [para]
        for piece in pieces:
            candidate = f"{current}\n\n{piece}".strip() if current else piece
            if len(candidate) <= max_chars:
                current = candidate
            else:
                chunks.append(current)
                tail = current[-overlap:] if overlap and len(current) > overlap else ""
                with_tail = f"{tail}\n\n{piece}".strip() if tail else piece
                # Keep the overlap only if the chunk still fits the size limit
                current = with_tail if len(with_tail) <= max_chars else piece
    if current:
        chunks.append(current)
    return chunks


def chunk_policy(markdown: str, max_chars: int = MAX_CHARS, overlap: int = OVERLAP_CHARS) -> list[Chunk]:
    """Chunk by numbered '## N. Title' sections. Sections are never merged."""
    chunks: list[Chunk] = []
    for block in re.split(r"^## ", markdown, flags=re.M)[1:]:
        header, _, body = block.partition("\n")
        match = re.match(r"(\d+)\.\s*(.+)", header.strip())
        if not match:
            continue
        section, title = match.group(1), match.group(2).strip()
        for text in _pack_paragraphs(body, max_chars, overlap):
            chunks.append(Chunk(section=section, title=title, text=text))
    return chunks
