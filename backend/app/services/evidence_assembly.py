"""Resolve a numbered subitem and its governing text against a saved revision."""

import json
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from uuid import UUID

from app.services.ingestion import _artifact_path, _point_id
from app.services.retrieval import ContextChunk

_MAX_PASSAGE = 900


@dataclass(frozen=True)
class Passage:
    chunk: ContextChunk
    start: int
    end: int

    @property
    def text(self) -> str:
        return self.chunk.source.text[self.start:self.end]


@dataclass(frozen=True)
class ListItem:
    start: int
    opening_end: int
    end: int
    introduction: Passage
    item: Passage


def _locate(start: int, end: int, selected: ContextChunk, artifact: dict) -> Passage | None:
    if not 0 < end - start <= _MAX_PASSAGE:
        return None
    origin = selected.document_start
    if origin <= start and end <= origin + len(selected.source.text):
        return Passage(selected, start - origin, end - origin)
    for index, row in enumerate(artifact["chunks"]):
        left, right = row["start"], row["end"]
        if left <= start and end <= right and artifact["canonical_text"][left:right] == row["text"]:
            chunk_id = _point_id(selected.document.id, selected.document.index_revision, index)
            source = selected.source.model_copy(update={
                "chunk_id": UUID(chunk_id), "text": row["text"], "score": None,
                "page_start": row["page_start"], "page_end": row["page_end"],
                "clause": ", ".join(row["clauses"]) or None,
            })
            return Passage(ContextChunk(source, selected.document, row["section"], left), start - left, end - left)
    return None


def assemble_list_items(root: Path, selected: list[ContextChunk]) -> dict[str, list[ListItem]]:
    indexed = {}
    artifacts = {}
    for chunk in selected:
        start = chunk.document_start
        if start is None or "/" not in (chunk.source.clause or ""):
            continue
        key = (chunk.document.id, chunk.document.index_revision)
        try:
            if key not in artifacts:
                path = _artifact_path(root, *key)
                artifacts[key] = json.loads(path.read_text(encoding="utf-8"))
            artifact = artifacts[key]
            end = start + len(chunk.source.text)
            if artifact["canonical_text"][start:end] != chunk.source.text:
                continue
            items: list[ListItem] = []
            parent = None
            for (section, clause), group in groupby(artifact["blocks"], lambda b: (b["section"], b["clause"] or "")):
                blocks = list(group)
                first, last = blocks[0]["start"], blocks[-1]["end"]
                if first >= end:
                    break
                if "/" not in clause:
                    parent = (section, clause, first, last)
                    continue
                if (blocks[0]["end"] <= start or parent is None
                        or parent[:2] != (section, clause.rsplit("/", 1)[0])):
                    continue
                introduction = _locate(parent[2], parent[3], chunk, artifact)
                item = _locate(first, last, chunk, artifact)
                if introduction and item and introduction.text.rstrip().endswith(":"):
                    items.append(ListItem(first - start, blocks[0]["end"] - start, last - start, introduction, item))
            if items:
                indexed[str(chunk.source.chunk_id)] = items
        except (OSError, ValueError, KeyError, TypeError):
            # Legacy or unavailable artifacts provide no additional evidence.
            continue
    return indexed
