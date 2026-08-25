"""Acceptance coverage for the project-private, recoverable trash lifecycle.

The tests intentionally exercise public API behaviour rather than implementation
details: a trashed object must disappear from normal research work immediately,
be restorable with its dependencies, and require an explicit irreversible
confirmation before physical purging.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database import SessionLocal, TrashEntryRecord, TrashOperationRecord
from app.main import app
from app.trash_service import process_trash_operations


def _project(client: TestClient, name: str) -> str:
    response = client.post("/api/projects", json={"name": name})
    assert response.status_code == 201
    return str(response.json()["id"])


def _resource(client: TestClient, project_id: str) -> dict[str, object]:
    response = client.post(
        f"/api/projects/{project_id}/resources/upload?resource_type=paper",
        files={"file": ("recoverable-methods.txt", b"Methods: logistic regression adjusted for age.", "text/plain")},
    )
    assert response.status_code == 201
    return response.json()


def _dataset(client: TestClient, project_id: str, *, folder_id: str | None = None) -> dict[str, object]:
    response = client.post(
        f"/api/projects/{project_id}/datasets/csv",
        json={"name": "recoverable-cohort.csv", "content": "id,age,outcome\n1,42,0\n2,61,1\n", "folder_id": folder_id},
    )
    assert response.status_code == 201
    return response.json()


def test_resource_trash_is_immediately_hidden_from_rag_then_restored_with_safe_index_work() -> None:
    client = TestClient(app)
    project_id = _project(client, "Recoverable knowledge")
    resource = _resource(client, project_id)
    original_path = Path(str(resource["storage_path"]))
    assert original_path.is_file()

    removed = client.delete(f"/api/projects/{project_id}/resources/{resource['id']}")
    assert removed.status_code == 202
    entry = removed.json()["trash_entry"]
    assert entry["object_type"] == "knowledge_resource"
    assert entry["status"] == "trashed"
    assert not original_path.exists()

    assert client.get(f"/api/projects/{project_id}/resources").json()["resources"] == []
    assert client.get(f"/api/resources/{resource['id']}/chunks").status_code == 404
    assert client.get(f"/api/projects/{project_id}/knowledge/search", params={"q": "logistic"}).json()["results"] == []

    listed = client.get(f"/api/projects/{project_id}/trash")
    assert listed.status_code == 200
    listed_entry = listed.json()["entries"][0]
    assert listed_entry["id"] == entry["id"]
    assert listed_entry["dependencies"]["chunk_count"] >= 1
    assert "logistic regression" not in str(listed_entry)

    restored = client.post(f"/api/projects/{project_id}/trash/{entry['id']}/restore")
    assert restored.status_code == 200
    assert restored.json()["trash_entry"]["status"] == "restored"
    assert client.get(f"/api/projects/{project_id}/resources").json()["resources"][0]["id"] == resource["id"]
    assert client.get(f"/api/resources/{resource['id']}/chunks").status_code == 200

    processed = process_trash_operations(limit=12)
    assert processed["completed"] + processed["deferred"] >= 1
    with SessionLocal() as session:
        operations = list(session.scalars(select(TrashOperationRecord).where(TrashOperationRecord.trash_entry_id == entry["id"])))
        assert {item.operation for item in operations} >= {"deindex", "reindex"}


def test_dataset_folder_and_bundle_recovery_preserves_assignment_and_blocks_reuse_while_trashed() -> None:
    client = TestClient(app)
    project_id = _project(client, "Recoverable data")
    folder = client.post(f"/api/projects/{project_id}/dataset-folders", json={"name": "Baseline"}).json()["folder"]
    dataset = _dataset(client, project_id, folder_id=folder["id"])
    bundle = client.post(
        f"/api/projects/{project_id}/data-bundles",
        json={"name": "Recoverable package", "members": [{"dataset_id": dataset["id"], "role": "primary_analysis"}]},
    ).json()["data_bundle"]

    removed = client.delete(f"/api/projects/{project_id}/datasets/{dataset['id']}")
    assert removed.status_code == 202
    entry = removed.json()["trash_entry"]
    assert entry["dependencies"]["data_bundle_count"] == 1
    assert client.get(f"/api/projects/{project_id}/datasets").json()["datasets"] == []
    invalid = client.post(f"/api/projects/{project_id}/data-bundles/{bundle['data_bundle_id']}/validate")
    assert invalid.status_code == 409
    assert "回收站" in invalid.json()["detail"]

    restored = client.post(f"/api/projects/{project_id}/trash/{entry['id']}/restore")
    assert restored.status_code == 200
    restored_dataset = client.get(f"/api/projects/{project_id}/datasets").json()["datasets"][0]
    assert restored_dataset["folder_id"] == folder["id"]
    assert client.post(f"/api/projects/{project_id}/data-bundles/{bundle['data_bundle_id']}/validate").status_code == 200

    folder_removed = client.delete(f"/api/projects/{project_id}/dataset-folders/{folder['id']}")
    assert folder_removed.status_code == 202
    assert client.get(f"/api/projects/{project_id}/dataset-folders").json()["folders"] == []
    # The dataset remains active and safely renders as unclassified while its
    # organizing label is in the recycle bin; its original ID is retained for
    # a lossless restore.
    assert client.get(f"/api/projects/{project_id}/datasets").json()["datasets"][0]["folder_id"] == folder["id"]
    assert client.post(f"/api/projects/{project_id}/trash/{folder_removed.json()['trash_entry']['id']}/restore").status_code == 200


def test_purge_requires_explicit_confirmation_and_project_scope() -> None:
    client = TestClient(app)
    project_id = _project(client, "Purge confirmation")
    foreign_project = _project(client, "Foreign trash")
    resource = _resource(client, project_id)
    entry = client.delete(f"/api/projects/{project_id}/resources/{resource['id']}").json()["trash_entry"]

    assert client.post(f"/api/projects/{foreign_project}/trash/{entry['id']}/restore").status_code == 404
    assert client.post(f"/api/projects/{project_id}/trash/{entry['id']}/purge", json={}).status_code == 422
    assert client.post(
        f"/api/projects/{project_id}/trash/{entry['id']}/purge", json={"confirmation": "not-the-token"},
    ).status_code == 409

    purged = client.post(
        f"/api/projects/{project_id}/trash/{entry['id']}/purge",
        json={"confirmation": "PERMANENTLY_DELETE", "remove_downstream_artifacts": False},
    )
    assert purged.status_code == 202
    assert purged.json()["trash_entry"]["status"] == "purging"
    assert client.post(f"/api/projects/{project_id}/trash/{entry['id']}/restore").status_code == 409
    assert process_trash_operations(limit=12)["completed"] >= 1
    with SessionLocal() as session:
        row = session.get(TrashEntryRecord, entry["id"])
        assert row is not None and row.status == "purged"


def test_empty_trash_never_crosses_project_boundary_or_auto_purges_by_default() -> None:
    client = TestClient(app)
    project_id = _project(client, "Empty trash")
    foreign_project = _project(client, "Other empty trash")
    first = _resource(client, project_id)
    second = _resource(client, foreign_project)
    client.delete(f"/api/projects/{project_id}/resources/{first['id']}")
    client.delete(f"/api/projects/{foreign_project}/resources/{second['id']}")

    assert client.post(f"/api/projects/{project_id}/trash/empty", json={"confirmation": "wrong"}).status_code == 409
    emptied = client.post(
        f"/api/projects/{project_id}/trash/empty",
        json={"confirmation": "PERMANENTLY_DELETE", "remove_downstream_artifacts": False},
    )
    assert emptied.status_code == 202
    assert emptied.json()["purged_count"] == 1
    assert len(client.get(f"/api/projects/{foreign_project}/trash").json()["entries"]) == 1
