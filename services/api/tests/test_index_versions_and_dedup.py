"""Coverage for immutable resource deduplication and blue/green index states."""

from __future__ import annotations

from fastapi.testclient import TestClient
from unittest.mock import Mock, patch

from app.main import app
from app.milvus_store import delete_resource_chunks


def test_duplicate_resource_is_not_silently_reingested_and_failed_candidate_index_is_not_activated() -> None:
    client = TestClient(app)
    project_id = client.post("/api/projects", json={"name": "Index version study"}).json()["id"]
    payload = {"name": "paper.txt", "resource_type": "paper", "content": "Methods\nLogistic regression."}
    first = client.post(f"/api/projects/{project_id}/resources/text", json=payload)
    assert first.status_code == 201
    duplicate = client.post(f"/api/projects/{project_id}/resources/text", json=payload)
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["resource_id"] == first.json()["id"]

    # Test environment deliberately disables Milvus. The candidate remains
    # explicit failed state rather than becoming a half-built active index.
    rebuild = client.post(f"/api/projects/{project_id}/knowledge/reindex")
    assert rebuild.status_code == 200
    assert rebuild.json()["status"] == "failed"
    versions = client.get(f"/api/projects/{project_id}/knowledge/index-versions").json()["index_versions"]
    assert versions[0]["status"] == "failed"
    assert versions[0]["activated_at"] is None


@patch("app.milvus_store._client")
def test_deleting_a_resource_removes_its_vector_copies_from_all_retained_index_versions(client_factory: Mock) -> None:
    """Deleting source content must not leave a private vector/text copy behind."""
    client = Mock()
    client.has_collection.side_effect = lambda name: name != "retired_missing"
    client_factory.return_value = client

    with patch.dict("os.environ", {"MILVUS_ENABLED": "true"}, clear=False):
        delete_resource_chunks(["chunk-a", "chunk-b"], collection_names=["active", "retired", "retired_missing"])

    assert client.delete.call_count == 2
    assert {call.kwargs["collection_name"] for call in client.delete.call_args_list} == {"active", "retired"}
