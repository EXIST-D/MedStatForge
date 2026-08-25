"""Project-private dataset folders keep classification metadata separate from files."""

from fastapi.testclient import TestClient

from app.main import app


def _project(client: TestClient, name: str) -> str:
    response = client.post("/api/projects", json={"name": name})
    assert response.status_code == 201
    return response.json()["id"]


def _dataset(client: TestClient, project_id: str, name: str) -> str:
    response = client.post(
        f"/api/projects/{project_id}/datasets/csv",
        json={"name": name, "content": "subject_id,outcome\n1,0\n2,1\n"},
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_dataset_folder_lifecycle_and_project_scoped_drag_assignment() -> None:
    client = TestClient(app)
    project_id = _project(client, "Dataset folders")
    dataset_id = _dataset(client, project_id, "baseline.csv")

    created = client.post(f"/api/projects/{project_id}/dataset-folders", json={"name": " 基线资料 "})
    assert created.status_code == 201
    folder = created.json()["folder"]
    assert folder["name"] == "基线资料"
    assert folder["dataset_count"] == 0

    moved = client.put(
        f"/api/projects/{project_id}/datasets/{dataset_id}/folder",
        json={"folder_id": folder["id"]},
    )
    assert moved.status_code == 200
    assert moved.json()["dataset"]["folder_id"] == folder["id"]

    listed = client.get(f"/api/projects/{project_id}/datasets")
    assert listed.status_code == 200
    assert listed.json()["datasets"][0]["folder_id"] == folder["id"]
    assert client.get(f"/api/projects/{project_id}/dataset-folders").json()["folders"][0]["dataset_count"] == 1

    renamed = client.patch(
        f"/api/projects/{project_id}/dataset-folders/{folder['id']}",
        json={"name": "基线与入组"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["folder"]["name"] == "基线与入组"

    unclassified = client.put(
        f"/api/projects/{project_id}/datasets/{dataset_id}/folder",
        json={"folder_id": None},
    )
    assert unclassified.status_code == 200
    assert unclassified.json()["dataset"]["folder_id"] is None

    deleted = client.delete(f"/api/projects/{project_id}/dataset-folders/{folder['id']}")
    assert deleted.status_code == 202
    assert deleted.json()["trash_entry"]["object_type"] == "dataset_folder"
    assert client.get(f"/api/projects/{project_id}/dataset-folders").json()["folders"] == []


def test_dataset_folder_assignment_rejects_foreign_folder() -> None:
    client = TestClient(app)
    project_id = _project(client, "Owned dataset")
    foreign_project_id = _project(client, "Foreign folder")
    dataset_id = _dataset(client, project_id, "cohort.csv")
    foreign_folder = client.post(
        f"/api/projects/{foreign_project_id}/dataset-folders", json={"name": "Other"}
    ).json()["folder"]

    response = client.put(
        f"/api/projects/{project_id}/datasets/{dataset_id}/folder",
        json={"folder_id": foreign_folder["id"]},
    )
    assert response.status_code == 404
    assert "文件夹" in response.json()["detail"]
