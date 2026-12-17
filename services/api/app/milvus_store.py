"""Project-scoped Milvus native dense+sparse Hybrid Search collection."""

from __future__ import annotations

import hashlib
import json
from app.knowledge_privacy import safe_chunk
import os
from typing import Callable

from app.rag_embedding import DIMENSION, embed

# v2 avoids silently querying the legacy 128-dimension/hash-only collection.
COLLECTION = os.getenv("MILVUS_COLLECTION", "medstatforge_chunks_v2")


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


def verify_indexed_chunks(client, collection: str, chunks: list[dict[str, object]]) -> None:
    """Verify actual identities after upsert, including reuse of a shared collection."""
    for start in range(0, len(chunks), 512):
        batch = chunks[start:start + 512]
        fields = ("chunk_id", "project_id", "resource_id", "chunk_level")
        expected = {(str(c["id"]), str(c["project_id"]), str(c["resource_id"]), int(c.get("chunk_level", 3)))
                    for c in batch}
        rows = client.query(
            collection_name=collection,
            filter=f"id in {json.dumps([milvus_id(str(c['id'])) for c in batch])}",
            output_fields=list(fields), consistency_level="Strong", limit=len(batch))
        actual = {tuple(row[key] for key in fields) for row in rows}
        if expected != actual or len(expected) != len(batch):
            raise RuntimeError("Milvus identity check failed")


def _varchar(value, size):
    # Milvus VARCHAR limits count UTF-8 bytes. Full labels live in the relational store.
    return str(value or "").encode("utf-8")[:size].decode("utf-8", errors="ignore")


def index_chunks(
    chunks: list[dict[str, object]],
    *,
    progress: Callable[[int, str], None] | None = None,
    collection_name: str | None = None,
) -> None:
    if not chunks:
        return
    client = _client()
    from pymilvus import DataType, Function, FunctionType
    collection = collection_name or COLLECTION
    if not client.has_collection(collection):
        if progress is not None:
            progress(5, "正在初始化 Milvus Dense + BM25 Hybrid 集合")
        schema = client.create_schema(auto_id=False, enable_dynamic_field=True)
        schema.add_field("id", DataType.INT64, is_primary=True)
        schema.add_field("dense_embedding", DataType.FLOAT_VECTOR, dim=DIMENSION)
        schema.add_field("sparse_embedding", DataType.SPARSE_FLOAT_VECTOR)
        schema.add_field("text", DataType.VARCHAR, max_length=65535, enable_analyzer=True, analyzer_params={"type": "chinese"}, enable_match=True)
        schema.add_field("project_id", DataType.VARCHAR, max_length=64)
        schema.add_field("resource_id", DataType.VARCHAR, max_length=64)
        schema.add_field("chunk_id", DataType.VARCHAR, max_length=64)
        schema.add_field("parent_chunk_id", DataType.VARCHAR, max_length=512)
        schema.add_field("root_chunk_id", DataType.VARCHAR, max_length=512)
        schema.add_field("chunk_level", DataType.INT64)
        schema.add_field("chunk_idx", DataType.INT64)
        schema.add_field("section", DataType.VARCHAR, max_length=160)
        schema.add_field("page_number", DataType.INT64)
        schema.add_field("filename", DataType.VARCHAR, max_length=255)
        schema.add_field("file_type", DataType.VARCHAR, max_length=50)
        schema.add_function(Function(name="text_bm25", function_type=FunctionType.BM25, input_field_names=["text"], output_field_names=["sparse_embedding"]))
        indexes = client.prepare_index_params(); indexes.add_index(field_name="dense_embedding", index_type="HNSW", metric_type="IP", params={"M": 16, "efConstruction": 256}); indexes.add_index(field_name="sparse_embedding", index_type="SPARSE_INVERTED_INDEX", metric_type="BM25", params={"drop_ratio_build": 0.2})
        client.create_collection(collection_name=collection, schema=schema, index_params=indexes)
    batch_size = 24
    total = len(chunks)
    for start in range(0, total, batch_size):
        batch = [safe_chunk(row) for row in chunks[start:start + batch_size]]
        if progress is not None:
            progress(10 + round(start / total * 72), f"正在为第 {start + 1}–{min(start + len(batch), total)} / {total} 个叶块生成 BGE-M3 向量")
        vectors, _ = embed([str(item["text"]) for item in batch])
        if len(vectors) != len(batch):
            raise ValueError("embedding count mismatch")
        data = [{"id": milvus_id(str(item["id"])), "chunk_id": str(item["id"]), "dense_embedding": vector, "project_id": str(item["project_id"]), "resource_id": str(item["resource_id"]), "section": _varchar(item.get("section", "unclassified"), 160), "page_number": int(item.get("page_number") or 0), "text": str(item["text"]), "parent_chunk_id": str(item.get("parent_chunk_id", "")), "root_chunk_id": str(item.get("root_chunk_id", "")), "chunk_level": int(item.get("chunk_level", 3)), "chunk_idx": int(item.get("chunk_idx", 0)), "filename": _varchar(item.get("filename", ""), 255), "file_type": str(item.get("file_type", ""))} for item, vector in zip(batch, vectors)]
        client.upsert(collection_name=collection, data=data)
        if progress is not None:
            progress(10 + round(min(start + len(batch), total) / total * 72), f"已写入 {min(start + len(batch), total)} / {total} 个叶块的 Dense + BM25 索引")
    if progress is not None:
        progress(90, "正在刷新 Milvus 倒排索引与向量索引")
    client.flush(collection_name=collection)
    client.load_collection(collection_name=collection)
    verify_indexed_chunks(client, collection, chunks)
    if progress is not None:
        progress(100, "Milvus Hybrid 索引已就绪")


def delete_resource_chunks(chunk_ids: list[str], *, collection_names: list[str] | None = None) -> None:
    """Remove the vector copies for a resource being deleted from its project.

    Database rows remain the source of truth, but deleting the corresponding
    Milvus ids prevents stale private evidence from appearing in a later
    project-scoped hybrid search.
    """
    if not chunk_ids or os.getenv("MILVUS_ENABLED", "false").lower() != "true":
        return
    try:
        client = _client()
        # A project may retain blue/green generations. Deleting only the
        # historic global collection would leave private source text inside a
        # retired snapshot, so every known project collection is purged.
        collections = list(dict.fromkeys(collection_names or [COLLECTION]))
        ids = ",".join(str(milvus_id(chunk_id)) for chunk_id in chunk_ids)
        for collection in collections:
            if client.has_collection(collection):
                client.delete(collection_name=collection, filter=f"id in [{ids}]")
    except Exception:
        # A database delete is still authoritative. An outage must not prevent
        # source deletion, and reindexing remains available for recovery.
        return


def collection_entity_count(collection_name: str) -> int:
    """Return one candidate snapshot's count for blue/green validation."""
    client = _client()
    if not client.has_collection(collection_name):
        return 0
    stats = client.get_collection_stats(collection_name=collection_name)
    return int(stats.get("row_count", 0))

def native_hybrid_search(
    project_id: str, query: str, dense_embedding: list[float], limit: int = 30, *, collection_name: str | None = None,
    resource_ids: list[str] | None = None, leaf_ids: list[str] | None = None,
) -> list[dict[str, object]]:
    """Native Milvus sparse BM25 + dense HNSW fusion with RRF, leaf-only."""
    client = _client()
    from pymilvus import AnnSearchRequest, RRFRanker
    collection = collection_name or COLLECTION
    if resource_ids == [] or leaf_ids == []:
        return []
    expr = f"project_id == {json.dumps(project_id)} and chunk_level == 3"
    if resource_ids:
        expr += f" and resource_id in {json.dumps(resource_ids)}"
    if leaf_ids:
        expr += f" and chunk_id in {json.dumps(leaf_ids)}"
    fields = ["chunk_id", "resource_id", "section", "page_number", "text", "parent_chunk_id", "root_chunk_id", "chunk_level", "chunk_idx", "filename", "file_type"]
    dense = AnnSearchRequest(data=[dense_embedding], anns_field="dense_embedding", param={"metric_type": "IP", "params": {"ef": 64}}, limit=limit, expr=expr)
    sparse = AnnSearchRequest(data=[query], anns_field="sparse_embedding", param={"metric_type": "BM25", "params": {"drop_ratio_search": 0.2}}, limit=limit, expr=expr)
    results = client.hybrid_search(collection_name=collection, reqs=[dense, sparse], ranker=RRFRanker(k=60), limit=limit, output_fields=fields)[0]
    output: list[dict[str, object]] = []
    for hit in results:
        entity = hit.get("entity", hit)
        output.append({"id": str(entity.get("chunk_id")), "resource_id": str(entity.get("resource_id")), "project_id": project_id, "section": entity.get("section", "unclassified"), "text": entity.get("text", ""), "page_number": entity.get("page_number") or None, "parent_chunk_id": entity.get("parent_chunk_id", ""), "root_chunk_id": entity.get("root_chunk_id", ""), "chunk_level": entity.get("chunk_level", 3), "chunk_idx": entity.get("chunk_idx", 0), "filename": entity.get("filename", ""), "file_type": entity.get("file_type", ""), "score": float(hit.get("distance", 0))})
    return output


def hybrid_search(project_id: str, query: str, chunks: list[dict[str, object]], limit: int = 12) -> list[dict[str, object]]:
    """Compatibility facade retained for older callers."""
    vector, _ = embed([query])
    return native_hybrid_search(project_id, query, vector[0], limit=limit)
