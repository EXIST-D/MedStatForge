"""Private CPU embedding service for MedStatForge's BAAI/bge-m3 vectors."""
from __future__ import annotations

import os
from functools import lru_cache

from fastapi import FastAPI
from pydantic import BaseModel, Field
from sentence_transformers import SentenceTransformer


MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3")
DIMENSION = int(os.getenv("DENSE_EMBEDDING_DIM", "1024"))


class EmbedInput(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=256)


@lru_cache(maxsize=1)
def model() -> SentenceTransformer:
    return SentenceTransformer(MODEL, device=os.getenv("EMBEDDING_DEVICE", "cpu"))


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
