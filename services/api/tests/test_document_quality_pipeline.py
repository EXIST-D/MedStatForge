"""Acceptance coverage for versioned document quality and method-region evidence."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def _project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"name": "Document quality study"})
    assert response.status_code == 201
    return response.json()["id"]


def test_text_resource_receives_a_versioned_parse_quality_profile_and_method_regions() -> None:
    client = TestClient(app)
    project_id = _project(client)
    resource = client.post(
        f"/api/projects/{project_id}/resources/text",
        json={
            "name": "paper.txt", "resource_type": "paper",
            "content": "Introduction\nBackground.\n\nMethods\nWe used logistic regression adjusted for age.\n\nResults\nThe model converged.",
        },
    )
    assert resource.status_code == 201

    quality = client.get(f"/api/projects/{project_id}/resources/{resource.json()['id']}/parse-versions")
    assert quality.status_code == 200
    version = quality.json()["parse_versions"][0]
    assert version["status"] == "completed"
    assert version["quality"]["page_count"] == 1
    assert version["quality"]["ocr_required_pages"] == []
    assert version["method_regions"]
    assert version["method_regions"][0]["heading"].lower() == "methods"
    assert version["method_regions"][0]["chunk_ids"]
    assert "We used logistic regression" not in str(version["quality"])

    artifacts = client.get(
        f"/api/projects/{project_id}/artifacts/resource_parse_version/{version['id']}/versions"
    )
    assert artifacts.status_code == 200
    assert artifacts.json()["versions"][0]["version"] == 1


def test_reprocess_creates_a_new_parse_version_without_destroying_the_prior_audit() -> None:
    client = TestClient(app)
    project_id = _project(client)
    resource = client.post(
        f"/api/projects/{project_id}/resources/text",
        json={"name": "methods.txt", "resource_type": "paper", "content": "Methods\nWe used Cox regression."},
    ).json()
    initial = client.get(f"/api/projects/{project_id}/resources/{resource['id']}/parse-versions").json()["parse_versions"]
    response = client.post(f"/api/projects/{project_id}/resources/{resource['id']}/reprocess")
    assert response.status_code == 200
    versions = client.get(f"/api/projects/{project_id}/resources/{resource['id']}/parse-versions").json()["parse_versions"]
    assert len(versions) == 2
    assert versions[0]["id"] != versions[1]["id"]
    assert initial[0]["id"] in {item["id"] for item in versions}
