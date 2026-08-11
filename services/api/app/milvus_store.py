"""Project-scoped dense retrieval in Milvus with lexical BM25 fusion.

The deterministic embedding keeps the local MVP self-contained.  Replace
`embedding` with a versioned medical embedding provider without changing the
metadata or retrieval contract.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from typing import Any

DIMENSION = 128
COLLECTION = "medstatforge_chunks"


def tokens(text: str) -> list[str]:
    return re.findall(r"[\w\u4e00-\u9fff]+", text.lower())


def embedding(text: str) -> list[float]:
    values = [0.0] * DIMENSION
    for token in tokens(text):
        slot = int(hashlib.sha256(token.encode("utf-8")).hexdigest(), 16) % DIMENSION
        values[slot] += 1.0
    norm = math.sqrt(sum(value * value for value in values)) or 1.0
    return [value / norm for value in values]


def _client():
    if os.getenv("MILVUS_ENABLED", "false").lower() != "true":
        raise RuntimeError("Milvus is disabled for this process")
    from pymilvus import MilvusClient
    return MilvusClient(uri=os.getenv("MILVUS_URI", "http://milvus:19530"))


def milvus_id(chunk_id: str) -> int:
    """Convert our UUID identity to Milvus's default signed int64 primary key.

    The original UUID remains in the dynamic ``chunk_id`` field and is the only
    identifier used by the application.  The numeric key is deterministic so a
    re-index is an upsert rather than a duplicate insert.
    """
    return int.from_bytes(hashlib.sha256(chunk_id.encode("utf-8")).digest()[:8], byteorder="big") & ((1 << 63) - 1)


def index_chunks(chunks: list[dict[str, object]]) -> None:
    if not chunks:
        return
    client = _client()
    if not client.has_collection(COLLECTION):
        client.create_collection(collection_name=COLLECTION, dimension=DIMENSION, metric_type="COSINE", auto_id=False, enable_dynamic_field=True)
    data = [{"id": milvus_id(str(item["id"])), "chunk_id": str(item["id"]), "vector": embedding(str(item["text"])), "project_id": item["project_id"], "resource_id": item["resource_id"],
             "section": item["section"], "text": item["text"]} for item in chunks]
    client.upsert(collection_name=COLLECTION, data=data)


def hybrid_search(project_id: str, query: str, chunks: list[dict[str, object]], limit: int = 12) -> list[dict[str, object]]:
    """Fuse Milvus dense and project-local BM25 ranks with reciprocal rank fusion."""
    client = _client()
    dense = client.search(collection_name=COLLECTION, data=[embedding(query)], limit=limit, output_fields=["chunk_id", "resource_id", "section", "text"], filter=f'project_id == "{project_id}"')[0]
    from rank_bm25 import BM25Okapi
    lexical = BM25Okapi([tokens(str(item["text"])) for item in chunks]).get_scores(tokens(query)) if chunks else []
    fused: dict[str, float] = {}
    for rank, hit in enumerate(dense, start=1):
        entity = hit.get("entity", hit)
        key = str(entity.get("chunk_id", hit.get("chunk_id", "")))
        if key:
            fused[key] = fused.get(key, 0.0) + 1 / (60 + rank)
    for rank, index in enumerate(sorted(range(len(chunks)), key=lambda item: lexical[item], reverse=True), start=1):
        if lexical[index] > 0:
            key = str(chunks[index]["id"])
            fused[key] = fused.get(key, 0.0) + 1 / (60 + rank)
    source = {str(item["id"]): item for item in chunks}
    return [{**source[key], "score": score} for key, score in sorted(fused.items(), key=lambda item: item[1], reverse=True)[:limit] if key in source]
