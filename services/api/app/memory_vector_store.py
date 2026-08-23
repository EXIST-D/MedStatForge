"""Separate Milvus hybrid index for approved, project-private memory cards."""

from __future__ import annotations

import hashlib
import os
from typing import Any

from app.milvus_store import milvus_id
from app.rag_embedding import DIMENSION, embed


COLLECTION = os.getenv("MEMORY_MILVUS_COLLECTION", "medstatforge_memory_v1")


def _enabled() -> bool:
    return os.getenv("MILVUS_ENABLED", "false").lower() == "true"


def _client():
    if not _enabled():
        raise RuntimeError("Milvus is disabled for this process")
    from pymilvus import MilvusClient
    return MilvusClient(uri=os.getenv("MILVUS_URI", "http://milvus:19530"))


def memory_text(card: dict[str, Any]) -> str:
    content = dict(card.get("content") or {})
    statements = content.get("statements") or []
    entities = content.get("entities") or []
    return "\n".join([
        str(card.get("title") or ""), str(content.get("summary") or ""),
        *[str(item.get("text") or "") for item in statements if isinstance(item, dict)],
        *[str(item.get("label") or "") for item in entities if isinstance(item, dict)],
    ])[:12_000]


def index_memory_card(card: dict[str, Any]) -> None:
    """Upsert one approved memory.  It is never called for a draft/revoked card."""
    if not _enabled() or str(card.get("status")) != "approved":
        return
    from pymilvus import DataType, Function, FunctionType
    client = _client()
    if not client.has_collection(COLLECTION):
        schema = client.create_schema(auto_id=False, enable_dynamic_field=True)
        schema.add_field("id", DataType.INT64, is_primary=True)
        schema.add_field("dense_embedding", DataType.FLOAT_VECTOR, dim=DIMENSION)
        schema.add_field("sparse_embedding", DataType.SPARSE_FLOAT_VECTOR)
        schema.add_field("text", DataType.VARCHAR, max_length=16384, enable_analyzer=True, analyzer_params={"type": "chinese"}, enable_match=True)
        schema.add_field("project_id", DataType.VARCHAR, max_length=64)
        schema.add_field("memory_id", DataType.VARCHAR, max_length=64)
        schema.add_field("memory_type", DataType.VARCHAR, max_length=64)
        schema.add_function(Function(name="memory_text_bm25", function_type=FunctionType.BM25, input_field_names=["text"], output_field_names=["sparse_embedding"]))
        indexes = client.prepare_index_params()
        indexes.add_index(field_name="dense_embedding", index_type="HNSW", metric_type="IP", params={"M": 16, "efConstruction": 256})
        indexes.add_index(field_name="sparse_embedding", index_type="SPARSE_INVERTED_INDEX", metric_type="BM25", params={"drop_ratio_build": 0.2})
        client.create_collection(collection_name=COLLECTION, schema=schema, index_params=indexes)
    text = memory_text(card)
    vectors, _ = embed([text])
    memory_id = str(card["id"])
    client.upsert(collection_name=COLLECTION, data=[{
        "id": milvus_id(f"memory:{memory_id}"), "memory_id": memory_id, "project_id": str(card["project_id"]),
        "memory_type": str(card.get("memory_type") or "analysis_lesson"), "text": text, "dense_embedding": vectors[0],
    }])
    client.flush(collection_name=COLLECTION)
    client.load_collection(COLLECTION)


def delete_memory_card(memory_id: str) -> None:
    if not _enabled():
        return
    client = _client()
    if client.has_collection(COLLECTION):
        client.delete(collection_name=COLLECTION, filter=f"id in [{milvus_id(f'memory:{memory_id}')}]")


def hybrid_memory_ids(project_id: str, query: str, *, limit: int = 12) -> list[tuple[str, float]]:
    """Return candidate IDs only; PostgreSQL rechecks status/project ownership."""
    if not _enabled():
        return []
    from pymilvus import AnnSearchRequest, RRFRanker
    client = _client()
    if not client.has_collection(COLLECTION):
        return []
    vectors, _ = embed([query])
    expression = f'project_id == "{project_id}"'
    dense = AnnSearchRequest(data=[vectors[0]], anns_field="dense_embedding", param={"metric_type": "IP", "params": {"ef": 64}}, limit=limit, expr=expression)
    sparse = AnnSearchRequest(data=[query], anns_field="sparse_embedding", param={"metric_type": "BM25", "params": {"drop_ratio_search": 0.2}}, limit=limit, expr=expression)
    results = client.hybrid_search(
        collection_name=COLLECTION, reqs=[dense, sparse], ranker=RRFRanker(k=60), limit=limit, output_fields=["memory_id"],
    )[0]
    return [(str(hit.get("entity", hit).get("memory_id")), float(hit.get("distance", 0.0))) for hit in results]
