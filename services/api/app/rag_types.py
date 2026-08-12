"""Stable contracts shared by ingestion, retrieval and RAG orchestration."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class ChunkPayload:
    id: str
    resource_id: str
    project_id: str
    text: str
    section: str = "unclassified"
    page_number: int | None = None
    chunk_level: int = 3
    chunk_idx: int = 0
    parent_chunk_id: str = ""
    root_chunk_id: str = ""
    filename: str = ""
    file_type: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

