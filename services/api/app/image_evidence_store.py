"""Hybrid index projection for eligible, sanitised visual evidence.

The collection stores captions/OCR/tag text and technical references only. It
never stores the original image file, document body, patient rows or privacy
blocked assets.  Textual multimodal evidence remains searchable even when a
local caption model is unavailable because the processor emits controlled
structural tags.
"""

from __future__ import annotations

import hashlib
import os
from typing import Any

from app.rag_embedding import DIMENSION, embed


COLLECTION = os.getenv("MILVUS_IMAGE_EVIDENCE_COLLECTION", "medstatforge_image_evidence_v1")


def _client():
    if os.getenv("MILVUS_ENABLED", "false").lower() != "true":
        raise RuntimeError("Milvus is disabled for this process")
    from pymilvus import MilvusClient
    return MilvusClient(uri=os.getenv("MILVUS_URI", "http://milvus:19530"))


def milvus_id(evidence_id: str) -> int:
    return int.from_bytes(hashlib.sha256(evidence_id.encode("utf-8")).digest()[:8], byteorder="big") & ((1 << 63) - 1)


def _ensure_collection(client) -> None:
    if client.has_collection(COLLECTION):
        return
    from pymilvus import DataType, Function, FunctionType
    schema = client.create_schema(auto_id=False, enable_dynamic_field=True)
    schema.add_field("id", DataType.INT64, is_primary=True)
    schema.add_field("dense_embedding", DataType.FLOAT_VECTOR, dim=DIMENSION)
    schema.add_field("sparse_embedding", DataType.SPARSE_FLOAT_VECTOR)
    schema.add_field("text", DataType.VARCHAR, max_length=8192, enable_analyzer=True, analyzer_params={"type": "chinese"}, enable_match=True)
    schema.add_field("project_id", DataType.VARCHAR, max_length=64)
    schema.add_field("evidence_id", DataType.VARCHAR, max_length=64)
    schema.add_field("image_asset_id", DataType.VARCHAR, max_length=64)
    schema.add_field("resource_id", DataType.VARCHAR, max_length=64)
    schema.add_field("evidence_kind", DataType.VARCHAR, max_length=32)
    schema.add_field("page_number", DataType.INT64)
    schema.add_function(Function(name="text_bm25", function_type=FunctionType.BM25, input_field_names=["text"], output_field_names=["sparse_embedding"]))
    indexes = client.prepare_index_params()
    indexes.add_index(field_name="dense_embedding", index_type="HNSW", metric_type="IP", params={"M": 16, "efConstruction": 128})
    indexes.add_index(field_name="sparse_embedding", index_type="SPARSE_INVERTED_INDEX", metric_type="BM25", params={"drop_ratio_build": 0.2})
    client.create_collection(collection_name=COLLECTION, schema=schema, index_params=indexes)


def index_evidence(evidence: dict[str, object]) -> None:
    client = _client(); _ensure_collection(client)
    text = str(evidence["text"])
    vectors, _ = embed([text])
    client.upsert(collection_name=COLLECTION, data=[{
        "id": milvus_id(str(evidence["id"])), "evidence_id": str(evidence["id"]), "dense_embedding": vectors[0],
        "project_id": str(evidence["project_id"]), "image_asset_id": str(evidence["image_asset_id"]),
        "resource_id": str(evidence["resource_id"]), "evidence_kind": str(evidence["evidence_kind"]),
        "page_number": int(evidence.get("page_number") or 0), "text": text,
    }])
    client.flush(collection_name=COLLECTION); client.load_collection(collection_name=COLLECTION)


def delete_evidence(evidence_id: str) -> None:
    if os.getenv("MILVUS_ENABLED", "false").lower() != "true":
        return
    try:
        client = _client()
        if client.has_collection(COLLECTION):
            client.delete(collection_name=COLLECTION, filter=f"id in [{milvus_id(evidence_id)}]")
    except Exception:
        return


def hybrid_search(project_id: str, query: str, *, limit: int = 12) -> list[dict[str, Any]]:
    from pymilvus import AnnSearchRequest, RRFRanker
    client = _client()
    if not client.has_collection(COLLECTION):
        return []
    vectors, _ = embed([query])
    fields = ["evidence_id", "image_asset_id", "resource_id", "evidence_kind", "page_number", "text"]
    expr = f'project_id == "{project_id}"'
    dense = AnnSearchRequest(data=[vectors[0]], anns_field="dense_embedding", param={"metric_type": "IP", "params": {"ef": 64}}, limit=limit, expr=expr)
    sparse = AnnSearchRequest(data=[query], anns_field="sparse_embedding", param={"metric_type": "BM25", "params": {}}, limit=limit, expr=expr)
    hits = client.hybrid_search(collection_name=COLLECTION, reqs=[dense, sparse], ranker=RRFRanker(k=60), limit=limit, output_fields=fields)[0]
    return [{**dict(hit.get("entity", hit)), "score": float(hit.get("distance", 0))} for hit in hits]
