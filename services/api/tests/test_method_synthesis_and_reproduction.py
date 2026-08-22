"""Acceptance coverage for multi-paper method synthesis and reproduction mapping."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.contracts import DatasetProfile, MethodProfile, StatisticalMethod, VariableProfile
from app.database import MethodSynthesisRecord, ReproductionPlanRecord, SessionLocal
from app.main import app
from app.method_reproduction import build_reproduction_plan, synthesize_method_profiles


def _project(client: TestClient, name: str = "Multi-paper method study") -> str:
    response = client.post("/api/projects", json={"name": name})
    assert response.status_code == 201
    return response.json()["id"]


def _resource(client: TestClient, project_id: str, name: str, text: str) -> dict[str, object]:
    response = client.post(
        f"/api/projects/{project_id}/resources/text",
        json={"name": name, "resource_type": "paper", "content": text},
    )
    assert response.status_code == 201
    return response.json()


def test_project_can_parallel_synthesize_private_papers_and_persist_an_auditable_artifact() -> None:
    client = TestClient(app)
    project_id = _project(client)
    paper_a = _resource(
        client,
        project_id,
        "paper-a.txt",
        "Methods. We used logistic regression adjusted for age and sex. Missing data were imputed.",
    )
    paper_b = _resource(
        client,
        project_id,
        "paper-b.txt",
        "Methods. Logistic regression was adjusted for age. Cox regression was used for survival outcomes.",
    )

    response = client.post(
        f"/api/projects/{project_id}/method-syntheses",
        json={
            "resource_ids": [paper_a["id"], paper_b["id"]],
            "research_question": "比较两篇论文的统计方法，并形成复现候选清单",
        },
    )
    assert response.status_code == 201
    payload = response.json()
    synthesis = payload["method_synthesis"]
    assert synthesis["project_id"] == project_id
    assert synthesis["resource_ids"] == [paper_a["id"], paper_b["id"]]
    assert "logistic-regression" in synthesis["common_methods"]
    assert payload["methodology_runs"]
    assert all(item["status"] in {"success", "partial"} for item in payload["methodology_runs"])

    versions = client.get(
        f"/api/projects/{project_id}/artifacts/method_synthesis/{synthesis['synthesis_id']}/versions"
    )
    assert versions.status_code == 200
    assert versions.json()["versions"][0]["version"] == 1

    state = client.get(f"/api/projects/{project_id}/state").json()["state"]
    assert synthesis["synthesis_id"] in state["method_synthesis_ids"]
    with SessionLocal() as session:
        assert session.scalar(
            select(MethodSynthesisRecord).where(MethodSynthesisRecord.id == synthesis["synthesis_id"])
        )


def test_reproduction_mapping_is_conservative_about_method_and_variable_compatibility() -> None:
    profiles = [
        MethodProfile(
            profile_id="paper-a", document_id="paper-a",
            statistical_methods=[
                StatisticalMethod(
                    method="logistic_regression", purpose="binary outcome association",
                    outcome=["outcome"], predictors=["exposure"], covariates=["age"],
                    evidence_refs=["chunk-a"], evidence_type="extracted",
                ),
                StatisticalMethod(
                    method="cox_regression", purpose="time-to-event analysis",
                    outcome=["event"], predictors=["exposure"], covariates=["time"],
                    evidence_refs=["chunk-b"], evidence_type="extracted",
                ),
            ],
        ),
    ]
    synthesis = synthesize_method_profiles(
        project_id="project-a", resource_ids=["paper-a"], profiles=profiles,
        research_question="复现参考方法",
    )
    dataset = DatasetProfile(
        dataset_id="dataset-a", sha256="dataset-sha", rows=120, columns=3,
        variables=[VariableProfile(name=name) for name in ("outcome", "exposure", "age")],
        candidate_outcomes=["outcome"], candidate_exposures=["exposure"], candidate_covariates=["age"],
    )

    plan = build_reproduction_plan(
        project_id="project-a", research_question="复现参考方法", dataset=dataset,
        method_synthesis=synthesis, profiles=profiles,
    )
    direct = next(item for item in plan.mappings if item.source_method == "logistic_regression")
    blocked = next(item for item in plan.mappings if item.source_method == "cox_regression")
    assert direct.reproducible is True
    assert direct.adaptation_required is False
    assert direct.target_runtime_module == "logistic-regression"
    assert blocked.reproducible is False
    assert "event" in plan.missing_information
    assert "logistic_regression" in plan.directly_reproducible
    assert "cox_regression" in plan.non_reproducible_methods


def test_reproduction_plan_api_enforces_project_scope_and_records_versions() -> None:
    client = TestClient(app)
    project_id = _project(client, "Reproduction API project")
    first = _resource(client, project_id, "first.txt", "Methods. Logistic regression was used.")
    # Identical private content is deliberately rejected by the resource
    # deduplication boundary; retain a genuinely distinct second paper here.
    second = _resource(client, project_id, "second.txt", "Methods. Logistic regression adjusted for age was used.")
    synthesis = client.post(
        f"/api/projects/{project_id}/method-syntheses",
        json={"resource_ids": [first["id"], second["id"]], "research_question": "参考两篇论文复现分析"},
    ).json()["method_synthesis"]
    dataset = client.post(
        f"/api/projects/{project_id}/datasets/csv",
        json={"name": "cohort.csv", "content": "id,age,exposure,outcome\n1,45,1,0\n2,57,0,1\n"},
    ).json()

    response = client.post(
        f"/api/projects/{project_id}/reproduction-plans",
        json={
            "method_synthesis_id": synthesis["synthesis_id"],
            "dataset_id": dataset["id"],
            "research_question": "参考两篇论文复现分析",
        },
    )
    assert response.status_code == 201
    plan = response.json()["reproduction_plan"]
    assert plan["dataset_id"] == dataset["id"]
    assert plan["mappings"]
    assert "仅提供复现映射" in plan["warnings"]

    versions = client.get(
        f"/api/projects/{project_id}/artifacts/reproduction_plan/{plan['reproduction_plan_id']}/versions"
    )
    assert versions.status_code == 200
    assert versions.json()["versions"][0]["version"] == 1
    state = client.get(f"/api/projects/{project_id}/state").json()["state"]
    assert plan["reproduction_plan_id"] in state["reproduction_plan_ids"]
    with SessionLocal() as session:
        assert session.scalar(
            select(ReproductionPlanRecord).where(ReproductionPlanRecord.id == plan["reproduction_plan_id"])
        )

    other_project = _project(client, "Foreign reproduction project")
    assert client.get(
        f"/api/projects/{other_project}/method-syntheses/{synthesis['synthesis_id']}"
    ).status_code == 404
    assert client.post(
        f"/api/projects/{other_project}/reproduction-plans",
        json={
            "method_synthesis_id": synthesis["synthesis_id"],
            "dataset_id": dataset["id"],
            "research_question": "越权复现",
        },
    ).status_code == 404


def test_parent_workflow_keeps_method_evidence_out_of_durable_graph_state() -> None:
    """LangGraph checkpoints may retain contracts and IDs, never source excerpts."""
    client = TestClient(app)
    project_id = _project(client, "Workflow privacy boundary")
    first = _resource(client, project_id, "first.txt", "Methods. Logistic regression was used.")
    second = _resource(client, project_id, "second.txt", "Methods. Logistic regression adjusted for age was used.")
    dataset = client.post(
        f"/api/projects/{project_id}/datasets/csv",
        json={"name": "cohort.csv", "content": "id,age,exposure,outcome\n1,45,1,0\n2,57,0,1\n"},
    ).json()
    response = client.post(
        f"/api/projects/{project_id}/workflows/research",
        json={
            "message": "参考这两篇论文复现统计分析", "dataset_id": dataset["id"],
            "resource_ids": [first["id"], second["id"]],
        },
    )
    assert response.status_code == 201
    workflow = client.get(f"/api/projects/{project_id}/workflows/{response.json()['workflow_id']}").json()
    serialized = str(workflow["state"])
    assert "evidence_text" not in serialized
    assert "Methods. Logistic regression" not in serialized
    assert "project_context" not in serialized
