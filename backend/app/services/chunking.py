import re
from dataclasses import dataclass

from app.services.gemini import EMBEDDING_MAX_INPUT_BYTES
from app.services.parser import Block, ParsedDocument

# Approximate units: runs of up to four letters/digits, plus individual punctuation.
# Gemini's separate UTF-8 cap is enforced on the complete embedding input.
_TOKEN = re.compile(r"[^\W_]{1,4}|[^\w\s]|_")
_BREAKS = (re.compile(r"\n+"), re.compile(r"(?<=[.!?;])\s+"), re.compile(r"\s+"))


@dataclass(frozen=True)
class Chunk:
    text: str
    embedding_text: str
    token_count: int
    section: str | None
    clauses: tuple[str, ...]
    page_start: int | None
    page_end: int | None
    start: int
    end: int
    block_indices: tuple[int, ...]


def _clipped(text: str, max_bytes: int) -> str:
    return text.encode()[:max_bytes].decode(errors="ignore")


def _prefix(title: str, section: str | None, clauses: tuple[str, ...]) -> str:
    fields = [f"Документ: {_clipped(title, 220)}"]
    if section:
        fields.append(f"Раздел: {_clipped(section, 200)}")
    if clauses:
        fields.append(f"Пункт: {_clipped(', '.join(clauses), 100)}")
    return "\n".join(fields) + "\n\n"


def _count(text: str) -> int:
    return sum(1 for _ in _TOKEN.finditer(text))


def _make_chunk(document: ParsedDocument, title: str, start: int, end: int, indices: tuple[int, ...]) -> Chunk:
    blocks = [document.blocks[i] for i in indices]
    pages = [block.page for block in blocks if block.page is not None]
    clauses = tuple(dict.fromkeys(block.clause for block in blocks if block.clause))
    section = blocks[0].section
    text = document.text[start:end]
    return Chunk(text, _prefix(title, section, clauses) + text, _count(text), section, clauses,
                 min(pages) if pages else None, max(pages) if pages else None, start, end, indices)


def _fits(chunk: Chunk, limit: int) -> bool:
    return chunk.token_count <= limit and len(chunk.embedding_text.encode()) <= EMBEDDING_MAX_INPUT_BYTES


def _split_block(block: Block, title: str, target: int, overlap: int):
    prefix = _prefix(title, block.section, (block.clause,) if block.clause else ())
    max_bytes = EMBEDDING_MAX_INPUT_BYTES - len(prefix.encode())
    text = block.text
    start = 0
    while start < len(text):
        low, high = start + 1, min(len(text), start + max_bytes)
        while low <= high:
            middle = (low + high) // 2
            part = text[start:middle]
            if len(part.encode()) <= max_bytes and _count(part) <= target:
                low = middle + 1
            else:
                high = middle - 1
        end = high
        if end < len(text):
            window = text[start:end]
            for expression in _BREAKS:
                choices = [match.end() for match in expression.finditer(window) if match.end() >= len(window) * 0.65]
                if choices:
                    end = start + choices[-1]
                    break
        piece = text[start:end]
        if piece.strip():
            yield block.start + start, block.start + end
        if end == len(text):
            break
        tokens = list(_TOKEN.finditer(piece))
        keep = min(overlap, len(tokens) // 2)
        start = start + tokens[-keep].start() if keep else end


def chunk_document(
    document: ParsedDocument, title: str, *, target: int = 500, maximum: int = 800, overlap: int = 80,
) -> list[Chunk]:
    if not 0 <= overlap < target <= maximum <= 800 or overlap > 80:
        raise ValueError("Invalid chunking limits")
    result = []
    pending = None
    for index, block in enumerate(document.blocks):
        single = _make_chunk(document, title, block.start, block.end, (index,))
        if not _fits(single, maximum):
            if pending is not None:
                result.append(pending)
                pending = None
            for start, end in _split_block(block, title, target, overlap):
                result.append(_make_chunk(document, title, start, end, (index,)))
            continue
        if pending is not None:
            if pending.section == block.section and pending.page_end == block.page:
                combined = _make_chunk(document, title, pending.start, block.end, (*pending.block_indices, index))
                if _fits(combined, target):
                    pending = combined
                    continue
            result.append(pending)
        pending = single
    if pending is not None:
        result.append(pending)
    assert all(_fits(chunk, maximum) for chunk in result)
    return result
