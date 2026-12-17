"""Private CPU embedding service for MedStatForge's BAAI/bge-m3 vectors."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI
from modelscope import snapshot_download
from pydantic import BaseModel, Field
from sentence_transformers import SentenceTransformer


MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3")
DIMENSION = int(os.getenv("DENSE_EMBEDDING_DIM", "1024"))
MODELSCOPE_CACHE = Path(os.getenv("MODELSCOPE_CACHE", "/models/modelscope"))
MODEL_SOURCE = os.getenv("EMBEDDING_MODEL_SOURCE", "modelscope").lower()


class EmbedInput(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=256)


@lru_cache(maxsize=1)
def model() -> SentenceTransformer:
    if MODEL_SOURCE == "modelscope":
        # ModelScope is preferred in the local-China deployment profile. Its
        # snapshot lives on the Docker-owned named volume and is reused after
        # the first successful pull.
        model_path = snapshot_download(MODEL, cache_dir=str(MODELSCOPE_CACHE), local_files_only=True)
    else:
        model_path = MODEL
    return SentenceTransformer(model_path, device=os.getenv("EMBEDDING_DEVICE", "cpu"))


app = FastAPI(title="MedStatForge private embeddings", version="1.0.0")


@app.get("/health")
def health() -> dict[str, object]:
    return {"status": "ok", "model": MODEL, "dimension": DIMENSION}


@app.post("/embed")
def embed(payload: EmbedInput) -> dict[str, object]:
    vectors = model().encode(payload.texts, normalize_embeddings=True, show_progress_bar=False)
    values = [list(map(float, item)) for item in vectors]
    if any(len(item) != DIMENSION for item in values):
        raise ValueError(f"expected {DIMENSION} dimensions from {MODEL}")
    return {"model": MODEL, "dimension": DIMENSION, "vectors": values}


# Share the native ML runtime and keep reranking entirely on this host.
from threading import Lock

_rerank_lock = Lock()


class RankInput(BaseModel):
    model: str
    query: str = Field(min_length=1, max_length=12000)
    documents: list[str] = Field(min_length=1, max_length=64)
    top_n: int = Field(ge=1, le=64)


@lru_cache(maxsize=1)
def reranker():
    from sentence_transformers import CrossEncoder
    return CrossEncoder(os.environ["LOCAL_RERANK_PATH"], device="cpu", max_length=384,
                        local_files_only=True, trust_remote_code=False)


@app.post("/v1/rerank")
def rank(payload: RankInput) -> dict[str, object]:
    from fastapi import HTTPException
    if not os.getenv("LOCAL_RERANK_PATH") or payload.model != "BAAI/bge-reranker-v2-m3":
        raise HTTPException(503, "local reranker unavailable")
    pairs = [(payload.query[:600], t[:3000]) for t in payload.documents]
    with _rerank_lock:
        scores = reranker().predict(pairs, batch_size=4, show_progress_bar=False)
    ranked = sorted(range(len(scores)), key=lambda i: -scores[i])
    return {"results": [{"index": i, "relevance_score": float(scores[i])} for i in ranked[:payload.top_n]]}
