"""Versioned local embedding provider with an explicit deterministic fallback."""
from __future__ import annotations

import hashlib
import math
import os
import re
from functools import lru_cache

import httpx

MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3")
DIMENSION = int(os.getenv("DENSE_EMBEDDING_DIM", "1024"))


def _tokens(text: str) -> list[str]:
    return re.findall(r"[\w\u4e00-\u9fff]+", text.lower())


def _hash_embedding(text: str) -> list[float]:
    values = [0.0] * DIMENSION
    for token in _tokens(text):
        values[int(hashlib.sha256(token.encode()).hexdigest(), 16) % DIMENSION] += 1.0
    norm = math.sqrt(sum(value * value for value in values)) or 1.0
    return [value / norm for value in values]


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def _service_embed(texts: list[str]) -> tuple[list[list[float]], dict[str, object]] | None:
    """Use the private embedding service and honor mandatory service mode."""
    endpoint = os.getenv("EMBEDDING_SERVICE_URL", "").strip().rstrip("/")
    required = os.getenv("EMBEDDING_SERVICE_REQUIRED", "false").lower() == "true"
    if not endpoint:
        if required:
            raise RuntimeError("required embedding service URL is missing")
        return None
    try:
        response = httpx.post(f"{endpoint}/embed", json={"texts": texts}, timeout=float(os.getenv("EMBEDDING_TIMEOUT_SECONDS", "30")))
        response.raise_for_status()
        payload = response.json()
        vectors = [[float(value) for value in vector] for vector in payload["vectors"]]
        if len(vectors) != len(texts) or any(len(vector) != DIMENSION for vector in vectors):
            raise ValueError("invalid_embedding_shape")
        return [_normalize(vector) for vector in vectors], {"embedding_mode": "bge_m3_service", "embedding_model": payload.get("model", MODEL), "embedding_dimension": DIMENSION, "embedding_service": endpoint}
    except Exception as exc:
        if required:
            raise RuntimeError("required embedding service failed") from exc
        return None


@lru_cache(maxsize=1)
def _model():
    # Lazy import/load means the API can still ingest safely before the first
    # BGE model image/cache is available. Retrieval trace exposes this state.
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(MODEL, device=os.getenv("EMBEDDING_DEVICE", "cpu"))


def embed(texts: list[str]) -> tuple[list[list[float]], dict[str, object]]:
    if not texts:
        return [], {"embedding_mode": "none", "embedding_model": MODEL}
    if os.getenv("EMBEDDING_ENABLED", "true").lower() != "true":
        if os.getenv("EMBEDDING_SERVICE_REQUIRED", "false").lower() == "true":
            raise RuntimeError("required embedding service is disabled")
        return [_hash_embedding(text) for text in texts], {"embedding_mode": "hash_fallback", "embedding_model": MODEL, "embedding_error": "disabled"}
    service_result = _service_embed(texts)
    if service_result is not None:
        return service_result
    try:
        vectors = _model().encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return [list(map(float, vector)) for vector in vectors], {"embedding_mode": "bge_m3", "embedding_model": MODEL, "embedding_dimension": len(vectors[0])}
    except Exception as exc:
        return [_hash_embedding(text) for text in texts], {"embedding_mode": "hash_fallback", "embedding_model": MODEL, "embedding_error": type(exc).__name__}
