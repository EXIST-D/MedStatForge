"""Private retrieval cache storing only candidate identifiers and scores."""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any


def cache_key(*, project_id: str, query: str, index_collection: str | None, chunk_signature: str = "") -> str:
    normalized = re.sub(r"\s+", " ", query.strip().lower())
    config = {
        "project_id": project_id, "query": normalized,
        "index_collection": index_collection or os.getenv("MILVUS_COLLECTION", "medstatforge_chunks_v2"),
        # A changing active parse lineage must invalidate candidate references
        # even before a user starts a blue/green index rebuild.
        "chunk_signature": chunk_signature,
        "embedding_model": os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3"),
        "candidate_k": os.getenv("RETRIEVAL_CANDIDATE_K", "30"), "rerank_model": os.getenv("RERANK_MODEL", ""),
    }
    return "medstatforge:rag-cache:" + hashlib.sha256(json.dumps(config, sort_keys=True).encode("utf-8")).hexdigest()


def get(key: str) -> list[dict[str, Any]] | None:
    try:
        import redis
        value = redis.Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True).get(key)
        parsed = json.loads(value) if value else None
        return parsed if isinstance(parsed, list) else None
    except Exception:
        return None


def set(key: str, docs: list[dict[str, Any]], *, ttl_seconds: int = 600) -> None:
    """Never cache excerpts, source text or patient data; only chunk references."""
    safe = [{"id": str(item.get("id")), "score": float(item.get("score", 0))} for item in docs if item.get("id")]
    try:
        import redis
        redis.Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True).setex(
            key, ttl_seconds, json.dumps(safe, ensure_ascii=False),
        )
    except Exception:
        return
