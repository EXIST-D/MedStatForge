"""Acceptance coverage for positive evidence and counter-search verdicts."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_assertion_verifier_links_positive_evidence_and_marks_negative_claims_as_contradicted() -> None:
    client = TestClient(app)
    project_id = client.post("/api/projects", json={"name": "Assertion study"}).json()["id"]
    resource = client.post(
        f"/api/projects/{project_id}/resources/text",
        json={
            "name": "paper.txt", "resource_type": "paper",
            "content": "Methods\nWe used logistic regression adjusted for age.\n\nResults\nThe primary outcome was mortality.",
        },
    ).json()
    built = client.post(f"/api/resources/{resource['id']}/method-profile")
    assert built.status_code == 200
    assertions = client.get(
        f"/api/projects/{project_id}/evidence-assertions", params={"resource_id": resource["id"]}
    ).json()["assertions"]
    logistic = next(item for item in assertions if item["subject_field"] == "statistical_methods")
    assert logistic["status"] == "supported"
    assert logistic["evidence_links"][0]["stance"] == "supports"

    outcomes = next(item for item in assertions if item["subject_field"] == "outcomes")
    assert outcomes["assertion_type"] == "negative"
    assert outcomes["status"] == "contradicted"
    assert outcomes["evidence_links"][0]["stance"] == "contradicts"
    detail = client.get(f"/api/projects/{project_id}/evidence-assertions/{outcomes['assertion_id']}")
    assert detail.status_code == 200
    assert "primary outcome" in detail.json()["evidence"][0]["excerpt"]

    versions = client.get(
        f"/api/projects/{project_id}/artifacts/evidence_assertion/{outcomes['assertion_id']}/versions"
    )
    assert versions.status_code == 200
    assert "primary outcome" not in str(versions.json())
