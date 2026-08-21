"""Phase 3/4 workflow and approval-boundary regression tests."""

import json

from fastapi.testclient import TestClient

from app.database import PlanRecord, SessionLocal
from app.main import app
from app.request_router import route_request
from app.worker import process_run


def _typed_plan(project_id: str, dataset_id: str, question: str = "年龄与结局的关联是什么？") -> dict:
    return {
        "analysis_plan": {
            "plan_id": "client-draft", "project_id": project_id, "research_question": question,
            "dataset_id": dataset_id, "primary_outcomes": ["outcome"], "exposures": ["age"],
            "analysis_steps": [{"step_id": "main", "method": "logistic-regression", "outcome": ["outcome"], "predictors": ["age"]}],
            "missing_data_strategy": "complete-case analysis",
        }
    }


def _project_and_dataset(client: TestClient) -> tuple[str, str]:
    project_id = client.post("/api/projects", json={"name": "Workflow isolation"}).json()["id"]
    dataset_id = client.post(
        f"/api/projects/{project_id}/datasets/csv",
        json={"name": "cohort.csv", "content": "id,age,outcome\n1,40,0\n2,55,1\n3,65,1\n"},
    ).json()["id"]
    return project_id, dataset_id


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


def test_request_router_distinguishes_research_workflow() -> None:
    route = route_request("参考我上传的文献和数据，制定可复现的统计分析方案", has_dataset=True, has_documents=True)
    assert route.intent in {"analysis_planning", "method_reproduction", "full_research_workflow"}
    assert route.parallelizable


def test_validation_confirmation_and_hash_lock() -> None:
    client = TestClient(app)
    project_id, dataset_id = _project_and_dataset(client)
    plan = client.post(
        f"/api/projects/{project_id}/plans",
        json={"research_question": "年龄与结局的关联是什么？", "dataset_id": dataset_id, "config": _typed_plan(project_id, dataset_id)},
    ).json()

    validated = client.post(f"/api/plans/{plan['id']}/validate")
    assert validated.status_code == 200
    assert validated.json()["status"] == "validated"
    assert validated.json()["validation"]["valid"]
    assert validated.json()["approval"]["plan_hash"]

    confirmed = _confirm_after_review(client, project_id, plan["id"])
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "confirmed"
    assert confirmed.json()["approved_hash"] == confirmed.json()["plan_hash"]

    queued = client.post(f"/api/plans/{plan['id']}/runs")
    assert queued.status_code == 202


def test_invalid_plan_cannot_be_confirmed_or_executed() -> None:
    client = TestClient(app)
    project_id, dataset_id = _project_and_dataset(client)
    plan = client.post(
        f"/api/projects/{project_id}/plans",
        json={"research_question": "年龄与结局的关联是什么？", "dataset_id": dataset_id, "config": {"analysis_plan": {
            "plan_id": "invalid", "project_id": project_id, "research_question": "年龄与结局的关联是什么？", "dataset_id": dataset_id,
        }}},
    ).json()

    validation = client.post(f"/api/plans/{plan['id']}/validate")
    assert validation.status_code == 200
    assert not validation.json()["validation"]["valid"]
    assert _confirm_after_review(client, project_id, plan["id"]).status_code == 409
    assert client.post(f"/api/plans/{plan['id']}/runs").status_code == 409


def test_worker_rejects_a_plan_when_approved_hash_is_stale() -> None:
    client = TestClient(app)
    project_id, dataset_id = _project_and_dataset(client)
    plan = client.post(
        f"/api/projects/{project_id}/plans",
        json={"research_question": "年龄与结局的关联是什么？", "dataset_id": dataset_id, "config": _typed_plan(project_id, dataset_id)},
    ).json()
    assert _confirm_after_review(client, project_id, plan["id"]).status_code == 200
    run = client.post(f"/api/plans/{plan['id']}/runs").json()
    with SessionLocal.begin() as session:
        session.get(PlanRecord, plan["id"]).approved_hash = "stale"

    process_run(run["id"])
    result = client.get(f"/api/runs/{run['id']}").json()
    assert result["status"] == "failed"
    assert "安全门拒绝" in result["message"]


def test_worker_rejects_legacy_confirmation_without_a_formal_review_packet() -> None:
    """A queued run cannot execute just because old status/hash fields match."""
    client = TestClient(app)
    project_id, dataset_id = _project_and_dataset(client)
    plan = client.post(
        f"/api/projects/{project_id}/plans",
        json={"research_question": "年龄与结局的关联是什么？", "dataset_id": dataset_id, "config": _typed_plan(project_id, dataset_id)},
    ).json()
    assert _confirm_after_review(client, project_id, plan["id"]).status_code == 200
    run = client.post(f"/api/plans/{plan['id']}/runs").json()
    with SessionLocal.begin() as session:
        persisted = session.get(PlanRecord, plan["id"])
        assert persisted is not None
        approval = json.loads(persisted.approval_json)
        approval.pop("schema_version")
        persisted.approval_json = json.dumps(approval)

    process_run(run["id"])
    result = client.get(f"/api/runs/{run['id']}").json()
    assert result["status"] == "failed"
    assert "正式研究者审阅" in result["message"]


def test_workflow_rejects_resource_from_another_project() -> None:
    client = TestClient(app)
    project_id, dataset_id = _project_and_dataset(client)
    other_project = client.post("/api/projects", json={"name": "Other project"}).json()["id"]
    resource_id = client.post(
        f"/api/projects/{other_project}/resources/text",
        json={"name": "outside.txt", "resource_type": "paper", "content": "Methods: logistic regression."},
    ).json()["id"]

    response = client.post(
        f"/api/projects/{project_id}/workflows/research",
        json={"message": "参考这篇文献和数据制定统计方案", "dataset_id": dataset_id, "resource_ids": [resource_id]},
    )
    assert response.status_code == 422


def test_parent_graph_persists_specialist_state_without_execution_permission() -> None:
    client = TestClient(app)
    project_id, dataset_id = _project_and_dataset(client)
    resource_id = client.post(
        f"/api/projects/{project_id}/resources/text",
        json={
            "name": "methods.txt", "resource_type": "paper",
            "content": "Methods: We fitted multivariable logistic regression adjusted for age.",
        },
    ).json()["id"]

    response = client.post(
        f"/api/projects/{project_id}/workflows/research",
        json={
            "message": "参考文献和数据制定统计方案，供我审阅后再执行",
            "dataset_id": dataset_id,
            "resource_ids": [resource_id],
        },
    )
    assert response.status_code == 201
    workflow = client.get(f"/api/projects/{project_id}/workflows/{response.json()['workflow_id']}")
    assert workflow.status_code == 200
    state = workflow.json()["state"]
    assert state["route"]["complexity"] == "workflow"
    assert state["methodology_runs"]
    assert state["dataset_run"]["contract"]["dataset_id"] == dataset_id
    assert workflow.json()["status"] in {"awaiting_confirmation", "needs_revision"}
