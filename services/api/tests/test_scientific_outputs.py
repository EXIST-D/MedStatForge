"""Phase 5 regression tests for results, evidence maps and writing artifacts."""

import json

from fastapi.testclient import TestClient

from app.database import PlanRecord, RunRecord, SessionLocal, utc_now
from app.main import app


def _typed_plan(project_id: str, dataset_id: str) -> dict:
    return {
        "analysis_plan": {
            "plan_id": "client-draft",
            "project_id": project_id,
            "research_question": "年龄与二分类结局的关联是什么？",
            "dataset_id": dataset_id,
            "study_design": "横断面研究",
            "primary_outcomes": ["outcome"],
            "exposures": ["age"],
            "analysis_steps": [{
                "step_id": "main",
                "method": "logistic-regression",
                "outcome": ["outcome"],
                "predictors": ["age"],
            }],
            "missing_data_strategy": "complete-case analysis",
        }
    }


def _confirm_after_review(client: TestClient, project_id: str, plan_id: str):
    packet = client.get(f"/api/projects/{project_id}/plans/{plan_id}/review-packet")
    assert packet.status_code == 200
    return client.post(
        f"/api/projects/{project_id}/plans/{plan_id}/confirmations",
        json={
            "reviewed_by": "local-researcher",
            "review_packet_hash": packet.json()["review_packet_hash"],
            "acknowledged_sections": ["data_scope", "methods", "risks"],
        },
    )


def _project_and_completed_run(client: TestClient) -> tuple[str, str]:
    project_id = client.post("/api/projects", json={"name": "Scientific output project"}).json()["id"]
    dataset_id = client.post(
        f"/api/projects/{project_id}/datasets/csv",
        json={"name": "cohort.csv", "content": "id,age,outcome\n1,40,0\n2,55,1\n3,65,1\n"},
    ).json()["id"]
    plan = client.post(
        f"/api/projects/{project_id}/plans",
        json={"research_question": "年龄与二分类结局的关联是什么？", "dataset_id": dataset_id, "config": _typed_plan(project_id, dataset_id)},
    ).json()
    assert _confirm_after_review(client, project_id, plan["id"]).status_code == 200
    run = client.post(f"/api/plans/{plan['id']}/runs").json()
    with SessionLocal.begin() as session:
        row = session.get(RunRecord, run["id"])
        row.status = "completed"
        row.message = "已从隔离统计运行导入结果"
        row.finished_at = utc_now()
        row.results_json = json.dumps({
            "sample_summary": {"n": 120, "events": 48},
            "model_results": [{"model_id": "main", "method": "logistic regression"}],
            "effect_estimates": [{
                "model_id": "main", "term": "age", "estimate": 1.08,
                "ci_low": 1.02, "ci_high": 1.15, "p_value": 0.01, "effect_type": "OR",
            }],
            "diagnostics": [{"name": "convergence", "status": "passed"}],
            "sensitivity_results": [{"name": "complete-case", "status": "consistent"}],
            "tables": ["table-1"], "figures": ["figure-1"], "runtime_manifest": "runtime.json",
        }, ensure_ascii=False)
        row.artifacts_json = json.dumps(["table-1", "figure-1", "runtime.json"])
    return project_id, run["id"]


def test_completed_run_can_be_exposed_as_a_validated_result_bundle() -> None:
    client = TestClient(app)
    project_id, run_id = _project_and_completed_run(client)

    response = client.get(f"/api/projects/{project_id}/runs/{run_id}/result-bundle")

    assert response.status_code == 200
    payload = response.json()
    assert payload["result_bundle"]["run_id"] == run_id
    assert payload["result_bundle"]["status"] == "completed"
    assert payload["quality"]["passed"]
    assert payload["result_bundle"]["effect_estimates"][0]["term"] == "age"


def test_unfinished_or_cross_project_runs_never_expose_a_result_bundle() -> None:
    client = TestClient(app)
    project_id, run_id = _project_and_completed_run(client)
    other_project_id = client.post("/api/projects", json={"name": "Other scientific project"}).json()["id"]
    assert client.get(f"/api/projects/{other_project_id}/runs/{run_id}/result-bundle").status_code == 404

    with SessionLocal.begin() as session:
        session.get(RunRecord, run_id).status = "queued"
    response = client.get(f"/api/projects/{project_id}/runs/{run_id}/result-bundle")
    assert response.status_code == 409


def test_result_interpretation_persists_only_for_completed_approved_run() -> None:
    client = TestClient(app)
    project_id, run_id = _project_and_completed_run(client)

    response = client.post(f"/api/projects/{project_id}/runs/{run_id}/interpretation")

    assert response.status_code == 201
    body = response.json()
    assert body["quality"]["passed"]
    assert body["interpretation"]["run_id"] == run_id
    assert body["interpretation"]["prohibited_inferences"]
    retrieved = client.get(f"/api/projects/{project_id}/runs/{run_id}/interpretation")
    assert retrieved.status_code == 200
    assert retrieved.json()["interpretation"]["run_id"] == run_id


def test_evidence_mapped_writing_draft_is_cited_and_has_no_execution_capability() -> None:
    client = TestClient(app)
    project_id, run_id = _project_and_completed_run(client)
    assert client.post(f"/api/projects/{project_id}/runs/{run_id}/interpretation").status_code == 201

    response = client.post(
        f"/api/projects/{project_id}/writing/drafts",
        json={"run_id": run_id, "requirements": {"sections": ["methods", "results", "discussion"]}},
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["quality"]["passed"]
    assert payload["evidence_map"]["run_id"] == run_id
    assert all(claim["evidence"] for claim in payload["evidence_map"]["claims"])
    assert "[" in payload["draft"]["sections"]["results"]
    tools = client.get(f"/api/projects/{project_id}/agent/tools").json()["tools"]
    names = {tool["name"] for tool in tools}
    assert "confirm_plan" not in names
    assert "execute_analysis" not in names


def test_result_bundle_rejects_stale_approval_hash() -> None:
    client = TestClient(app)
    project_id, run_id = _project_and_completed_run(client)
    with SessionLocal.begin() as session:
        run = session.get(RunRecord, run_id)
        session.get(PlanRecord, run.plan_id).approved_hash = "stale"

    response = client.get(f"/api/projects/{project_id}/runs/{run_id}/result-bundle")
    assert response.status_code == 409
