"""Active document lineage and required embedding guarantees."""
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.rag_embedding import embed
from app.rag_retrieval import retrieve


def test_dependency_dotenv_loading_is_disabled_even_without_native_launcher(tmp_path):
    # Simulate a dependency calling load_dotenv() as PyMilvus does at import.
    # Only use a synthetic file in a fresh process, never the checkout's .env.
    (tmp_path / ".env").write_text("MSF_DEPENDENCY_SETTING=unexpected\n", encoding="utf-8")
    subprocess.run(
        [sys.executable, "-c", """
import os
import app
from dotenv import load_dotenv

load_dotenv(".env")
assert "MSF_DEPENDENCY_SETTING" not in os.environ
"""],
        cwd=tmp_path,
        env={"PYTHONPATH": str(Path(__file__).resolve().parents[1]), "PYTHONDONTWRITEBYTECODE": "1"},
        check=True,
    )


def test_hybrid_hits_only_supply_scores_for_current_leaves():
    current = {"id": "active", "text": "current", "page_number": 7, "chunk_level": 3}
    parent = {"id": "parent", "text": "chapter", "chunk_level": 2}
    hits = [
        {"id": "removed", "text": "stale", "score": 1.0},
        {"id": "parent", "text": "chapter", "score": 0.9},
        {"id": "active", "text": "wrong", "page_number": 2, "score": 0.8},
    ]
    with (
        patch("app.rag_retrieval.cache_get", return_value=None),
        patch("app.rag_retrieval.cache_set") as save,
        patch("app.rag_retrieval.embed", return_value=([[1.0]], {})),
        patch("app.milvus_store.native_hybrid_search", return_value=hits),
    ):
        docs, trace = retrieve("project", "current", [current, parent])
    assert docs == [{**current, "score": 0.8}]
    assert trace["recall_count"] == 1
    assert [doc["id"] for doc in save.call_args.args[1]] == ["active"]


def test_required_service_rejects_hash_index_and_search_recovers(monkeypatch):
    monkeypatch.setenv("EMBEDDING_ENABLED", "true")
    monkeypatch.setenv("EMBEDDING_SERVICE_REQUIRED", "true")
    monkeypatch.setenv("EMBEDDING_SERVICE_URL", "http://embedding:8080")
    with (
        patch("app.rag_embedding.httpx.post", side_effect=TimeoutError),
        patch("app.rag_retrieval.cache_get", return_value=None),
        patch("app.rag_retrieval.cache_set") as save,
    ):
        with pytest.raises(RuntimeError, match="embedding"):
            embed(["current"])
        docs, trace = retrieve("project", "current", [{"id": "one", "text": "current"}])
    assert docs[0]["id"] == "one"
    assert trace["retrieval_mode"] == "lexical_fallback"
    save.assert_not_called()


def test_project_reprocessing_ignores_trashed_resources():
    client = TestClient(app)
    project = client.post("/api/projects", json={"name": "Reprocessing"}).json()
    base = f"/api/projects/{project['id']}"
    resource = client.post(f"{base}/resources/text", json={
        "name": "archived.txt", "resource_type": "paper", "content": "Methods: linear model.",
    }).json()
    client.delete(f"{base}/resources/{resource['id']}").raise_for_status()
    result = client.post(f"{base}/knowledge/reprocess").raise_for_status().json()
    assert result["resources_reprocessed"] == 0
    assert result["failures"] == []
