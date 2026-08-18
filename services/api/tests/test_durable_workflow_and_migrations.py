"""Regression coverage for durable HITL checkpoints and schema migrations."""

from sqlalchemy import inspect, select
from fastapi.testclient import TestClient

from app.database import ArtifactVersionRecord, SessionLocal, engine
from app.main import app


def _project_with_research_inputs(client: TestClient) -> tuple[str, str, str]:
    project_id = client.post("/api/projects", json={"name": "Durable workflow study"}).json()["id"]
    dataset_id = client.post(
        f"/api/projects/{project_id}/datasets/csv",
        json={"name": "cohort.csv", "content": "id,age,outcome\n1,40,0\n2,55,1\n3,65,1\n"},
    ).json()["id"]
    resource_id = client.post(
        f"/api/projects/{project_id}/resources/text",
        json={"name": "methods.txt", "resource_type": "paper", "content": "Methods: multivariable logistic regression adjusted for age."},
    ).json()["id"]
    return project_id, dataset_id, resource_id


def test_workflow_interrupts_then_resumes_without_persisting_raw_chunks() -> None:
    client = TestClient(app)
    project_id, dataset_id, resource_id = _project_with_research_inputs(client)
    started = client.post(
        f"/api/projects/{project_id}/workflows/research",
        json={"message": "参考文献和数据制定统计方案", "dataset_id": dataset_id, "resource_ids": [resource_id]},
    )

    assert started.status_code == 201
    assert started.json()["status"] == "awaiting_confirmation"
    workflow_id = started.json()["workflow_id"]
    detail = client.get(f"/api/projects/{project_id}/workflows/{workflow_id}").json()
    assert "chunks" not in detail["state"]
    assert "project_context" not in detail["state"]

    resumed = client.post(
        f"/api/projects/{project_id}/workflows/{workflow_id}/resume",
        json={"decision": "approve", "comment": "方案已审阅，进入正式确认步骤"},
    )
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "ready_for_plan_confirmation"
    assert resumed.json()["plan_id"] == started.json()["plan_id"]


def test_resume_is_project_scoped_and_only_accepts_pending_workflow() -> None:
    client = TestClient(app)
    project_id, dataset_id, resource_id = _project_with_research_inputs(client)
    workflow_id = client.post(
        f"/api/projects/{project_id}/workflows/research",
        json={"message": "参考文献和数据制定统计方案", "dataset_id": dataset_id, "resource_ids": [resource_id]},
    ).json()["workflow_id"]
    other_project = client.post("/api/projects", json={"name": "Other durable workflow study"}).json()["id"]

    assert client.post(
        f"/api/projects/{other_project}/workflows/{workflow_id}/resume",
        json={"decision": "approve"},
    ).status_code == 404
    assert client.post(
        f"/api/projects/{project_id}/workflows/{workflow_id}/resume",
        json={"decision": "approve"},
    ).status_code == 200
    assert client.post(
        f"/api/projects/{project_id}/workflows/{workflow_id}/resume",
        json={"decision": "approve"},
    ).status_code == 409


def test_alembic_manages_schema_and_plan_artifacts_are_versioned() -> None:
    assert "alembic_version" in inspect(engine).get_table_names()
    assert "artifact_versions" in inspect(engine).get_table_names()
    client = TestClient(app)
    project_id, dataset_id, _ = _project_with_research_inputs(client)
    plan = client.post(
        f"/api/projects/{project_id}/plans",
        json={"research_question": "年龄与结局的关联是什么？", "dataset_id": dataset_id, "config": {}},
    ).json()
    versions = client.get(f"/api/projects/{project_id}/artifacts/analysis_plan/{plan['id']}/versions")

    assert versions.status_code == 200
    assert versions.json()["versions"][0]["version"] == 1
    with SessionLocal() as session:
        assert session.scalar(select(ArtifactVersionRecord).where(ArtifactVersionRecord.artifact_id == plan["id"])) is not None
