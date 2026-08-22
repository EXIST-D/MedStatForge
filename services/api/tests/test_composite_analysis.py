"""Acceptance coverage for generic, dependency-aware composite analysis plans."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def _project(client: TestClient) -> str:
    return client.post("/api/projects", json={"name": "Generic composite study"}).json()["id"]


def _dataset(client: TestClient, project_id: str, name: str, content: str) -> str:
    response = client.post(f"/api/projects/{project_id}/datasets/csv", json={"name": name, "content": content})
    assert response.status_code == 201
    return response.json()["id"]


def _confirmed_descriptive_plan(client: TestClient, project_id: str, dataset_id: str, question: str) -> str:
    plan = client.post(f"/api/projects/{project_id}/plans", json={"research_question": question, "dataset_id": dataset_id})
    assert plan.status_code == 201
    plan_id = plan.json()["id"]
    saved = client.put(
        f"/api/projects/{project_id}/plans/{plan_id}/module-form",
        json={
            "research": {"primary_question": question},
            "variables": {"id": "participant_id", "categorical": ["group"]},
            "data_handling": {"missing_strategy": "report_only"},
            "selected_modules": ["descriptive"],
            "module_parameters": {"descriptive": {"continuous": ["age"], "categorical": ["group"]}},
        },
    )
    assert saved.status_code == 200
    packet = client.get(f"/api/projects/{project_id}/plans/{plan_id}/review-packet")
    confirmation = client.post(
        f"/api/projects/{project_id}/plans/{plan_id}/confirmations",
        json={
            "reviewed_by": "researcher", "review_packet_hash": packet.json()["review_packet_hash"],
            "acknowledged_sections": ["data_scope", "methods", "risks"],
        },
    )
    assert confirmation.status_code == 200
    return plan_id


def test_composite_plan_locks_reviewed_bundle_and_queues_reference_only_subruns() -> None:
    client = TestClient(app)
    project_id = _project(client)
    baseline = _dataset(client, project_id, "baseline.csv", "participant_id,age,group\np1,50,A\np2,61,B\n")
    followup = _dataset(client, project_id, "followup.csv", "participant_id,age,group\np1,51,A\np2,62,B\n")
    created = client.post(
        f"/api/projects/{project_id}/data-bundles",
        json={
            "name": "Two time-point research package",
            "members": [
                {"dataset_id": baseline, "role": "primary_analysis"},
                {"dataset_id": followup, "role": "follow_up"},
            ],
            "links": [{"left_dataset_id": baseline, "right_dataset_id": followup, "left_key": "participant_id", "right_key": "participant_id", "cardinality": "one_to_one", "join_type": "inner"}],
        },
    )
    assert created.status_code == 201
    bundle_id = created.json()["data_bundle"]["data_bundle_id"]
    validated = client.post(f"/api/projects/{project_id}/data-bundles/{bundle_id}/validate")
    report_id = validated.json()["validation_report"]["report_id"]
    reviewed = client.post(
        f"/api/projects/{project_id}/data-bundles/{bundle_id}/confirmations",
        json={"reviewed_by": "researcher", "validation_report_id": report_id, "acknowledged_sections": ["members", "links", "mappings", "risks"]},
    )
    assert reviewed.status_code == 200

    baseline_plan = _confirmed_descriptive_plan(client, project_id, baseline, "Describe baseline participants")
    followup_plan = _confirmed_descriptive_plan(client, project_id, followup, "Describe follow-up participants")
    response = client.post(
        f"/api/projects/{project_id}/composite-plans",
        json={
            "data_bundle_id": bundle_id,
            "research_question": "Describe two reviewed time points without implicit merging.",
            "items": [
                {"analysis_plan_id": baseline_plan, "input_mode": "single_dataset", "label": "Baseline description"},
                {"analysis_plan_id": followup_plan, "input_mode": "parallel_bundle", "label": "Follow-up description"},
            ],
        },
    )
    assert response.status_code == 201
    composite = response.json()["composite_plan"]
    assert composite["status"] == "needs_human_review"
    assert len(composite["items"]) == 2

    confirmed = client.post(
        f"/api/projects/{project_id}/composite-plans/{composite['composite_plan_id']}/confirmations",
        json={
            "reviewed_by": "researcher", "composite_plan_hash": composite["content_sha256"],
            "acknowledged_sections": ["data_bundle", "child_plans", "dependencies", "risks"],
        },
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["composite_plan"]["status"] == "confirmed"

    queued = client.post(f"/api/projects/{project_id}/composite-plans/{composite['composite_plan_id']}/runs")
    assert queued.status_code == 202
    assert queued.json()["status"] == "queued"
    assert all("participant_id" not in str(item) for item in queued.json()["items"])

    state = client.get(f"/api/projects/{project_id}/state").json()["state"]
    assert composite["composite_plan_id"] in state["composite_analysis_plan_ids"]
    assert queued.json()["composite_run_id"] in state["composite_run_ids"]
