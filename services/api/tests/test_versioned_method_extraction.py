"""Acceptance coverage for section-routed method extraction and partial synthesis."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_method_profile_is_parse_version_bound_evidence_linked_and_partial_when_fields_are_missing() -> None:
    client = TestClient(app)
    project_id = client.post("/api/projects", json={"name": "Long paper extraction"}).json()["id"]
    resource = client.post(
        f"/api/projects/{project_id}/resources/text",
        json={
            "name": "network-paper.txt", "resource_type": "paper",
            "content": "Introduction\nBackground.\n\nMethods\nWe used Spearman correlation and network analysis with gamma=0.5. Bootstrap=1000. R qgraph bootnet.\n\nResults\nDone.",
        },
    ).json()

    response = client.post(f"/api/resources/{resource['id']}/method-profile")
    assert response.status_code == 200
    profile = response.json()["method_profile"]
    assert profile["parse_version_id"] == resource["active_parse_version_id"]
    assert profile["extractor_version"] == "method-extractor/v3"
    network = next(item for item in profile["statistical_methods"] if item["method"] == "network")
    assert network["evidence_refs"]
    fields = {item["field"]: item for item in profile["fields"]}
    assert fields["network.tuning"]["value"] == "0.5"
    assert fields["network.bootstrap_iterations"]["value"] == "1000"
    assert fields["outcomes"]["status"] == "unknown"
    assert profile["extraction_status"] == "partial"

    versions = client.get(
        f"/api/projects/{project_id}/artifacts/method_profile/{resource['id']}/versions"
    ).json()["versions"]
    assert "Bootstrap=1000" not in str(versions)
    assert versions[0]["schema_version"] == "method-profile/v2"

    cached = client.post(f"/api/resources/{resource['id']}/method-profile")
    assert cached.status_code == 200
    assert cached.json()["method_profile"]["cache_key"] == profile["cache_key"]
