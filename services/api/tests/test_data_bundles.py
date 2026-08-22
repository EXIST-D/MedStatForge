"""Acceptance coverage for generic, privacy-safe multi-file research bundles.

The fixtures deliberately use generic baseline/follow-up tables.  They must not
encode any disease, questionnaire or statistical-method specific behaviour.
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.main import app


def _project(client: TestClient, name: str = "Multi-file cohort") -> str:
    response = client.post("/api/projects", json={"name": name})
    assert response.status_code == 201
    return response.json()["id"]


def _dataset(client: TestClient, project_id: str, name: str, content: str) -> str:
    response = client.post(
        f"/api/projects/{project_id}/datasets/csv",
        json={"name": name, "content": content},
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_data_bundle_requires_explicit_members_links_and_a_privacy_safe_validation_report() -> None:
    client = TestClient(app)
    project_id = _project(client)
    baseline_id = _dataset(
        client, project_id, "baseline.csv",
        "subject_id,age,exposure\n001,SENSITIVE_VALUE_ALPHA,1\n002,55,0\n003,61,1\n",
    )
    followup_id = _dataset(
        client, project_id, "followup.csv",
        "subject_id,visit_month,event\n001,12,0\n002,8,1\n004,4,0\n",
    )

    created = client.post(
        f"/api/projects/{project_id}/data-bundles",
        json={
            "name": "Cohort baseline and follow-up package",
            "research_question": "Evaluate an exposure and a time-to-event outcome.",
            "members": [
                {"dataset_id": baseline_id, "role": "primary_analysis", "label": "Baseline"},
                {"dataset_id": followup_id, "role": "follow_up", "label": "Follow-up"},
            ],
            "links": [
                {
                    "left_dataset_id": baseline_id,
                    "right_dataset_id": followup_id,
                    "left_key": "subject_id",
                    "right_key": "subject_id",
                    "cardinality": "one_to_one",
                    "join_type": "inner",
                }
            ],
            "variable_concepts": [
                {"name": "participant", "bindings": [{"dataset_id": baseline_id, "column": "subject_id"}, {"dataset_id": followup_id, "column": "subject_id"}]},
                {"name": "primary exposure", "bindings": [{"dataset_id": baseline_id, "column": "exposure"}]},
                {"name": "event", "bindings": [{"dataset_id": followup_id, "column": "event"}]},
            ],
        },
    )

    assert created.status_code == 201
    bundle = created.json()["data_bundle"]
    assert bundle["status"] == "needs_validation"
    assert [item["dataset_id"] for item in bundle["members"]] == [baseline_id, followup_id]

    validated = client.post(f"/api/projects/{project_id}/data-bundles/{bundle['data_bundle_id']}/validate")
    assert validated.status_code == 200
    report = validated.json()["validation_report"]
    assert report["status"] == "needs_human_review"
    assert report["links"][0]["left_rows"] == 3
    assert report["links"][0]["right_rows"] == 3
    assert report["links"][0]["matched_rows"] == 2
    assert report["links"][0]["left_coverage_rate"] == round(2 / 3, 4)
    # Neither identifiers nor data values may cross the validation boundary.
    # JSON string delimiters distinguish the fixture's complete `"001"`
    # value from an unrelated, randomly generated UUID substring.
    serialized_report = json.dumps(report, ensure_ascii=False)
    assert '"001"' not in serialized_report
    assert "SENSITIVE_VALUE_ALPHA" not in serialized_report

    detail = client.get(f"/api/projects/{project_id}/data-bundles/{bundle['data_bundle_id']}")
    assert detail.status_code == 200
    assert detail.json()["data_bundle"]["status"] == "needs_human_review"

    versions = client.get(
        f"/api/projects/{project_id}/artifacts/data_bundle/{bundle['data_bundle_id']}/versions"
    )
    assert versions.status_code == 200
    assert [item["version"] for item in versions.json()["versions"]] == [1, 2]

    state = client.get(f"/api/projects/{project_id}/state").json()["state"]
    assert bundle["data_bundle_id"] in state["data_bundle_ids"]
    assert state["research_context"]["data_bundle_count"] == 1


def test_data_bundle_rejects_foreign_members_unknown_columns_and_unreviewed_execution() -> None:
    client = TestClient(app)
    project_id = _project(client, "Owned project")
    foreign_project = _project(client, "Foreign project")
    owned = _dataset(client, project_id, "owned.csv", "id,outcome\n1,0\n2,1\n")
    foreign = _dataset(client, foreign_project, "foreign.csv", "id,exposure\n1,1\n2,0\n")

    foreign_response = client.post(
        f"/api/projects/{project_id}/data-bundles",
        json={"name": "Unsafe", "members": [{"dataset_id": owned, "role": "primary_analysis"}, {"dataset_id": foreign, "role": "covariates"}]},
    )
    assert foreign_response.status_code == 422

    invalid_column = client.post(
        f"/api/projects/{project_id}/data-bundles",
        json={
            "name": "Unknown column", "members": [{"dataset_id": owned, "role": "primary_analysis"}],
            "variable_concepts": [{"name": "bad", "bindings": [{"dataset_id": owned, "column": "not_a_column"}]}],
        },
    )
    assert invalid_column.status_code == 422

    valid = client.post(
        f"/api/projects/{project_id}/data-bundles",
        json={"name": "Review required", "members": [{"dataset_id": owned, "role": "primary_analysis"}]},
    )
    assert valid.status_code == 201
    bundle_id = valid.json()["data_bundle"]["data_bundle_id"]
    execution = client.post(
        f"/api/projects/{project_id}/data-bundles/{bundle_id}/confirmations",
        json={"reviewed_by": "researcher", "validation_report_id": "missing"},
    )
    assert execution.status_code == 409
