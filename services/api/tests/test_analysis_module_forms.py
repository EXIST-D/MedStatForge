"""Acceptance coverage for the Skill-driven statistical plan editor.

The catalogue is deliberately server-owned: browser clients render a public
form schema but never decide which medical-analysis Skill parameters exist.
"""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

from openpyxl import Workbook
from fastapi.testclient import TestClient

from app.main import app


def _project_with_dataset(client: TestClient, name: str = "Dynamic plan form") -> tuple[str, str]:
    project = client.post("/api/projects", json={"name": name}).json()
    dataset = client.post(
        f"/api/projects/{project['id']}/datasets/csv",
        json={
            "name": "cohort.csv",
            "content": (
                "patient_id,age,sex,treatment,outcome,time,event,marker,q1,q2,q3\n"
                "1,44,F,0,0,3,0,0.1,2,3,4\n"
                "2,58,M,1,1,7,1,0.9,3,4,5\n"
                "3,63,F,1,1,5,1,0.8,4,4,3\n"
            ),
        },
    ).json()
    return project["id"], dataset["id"]


def _plan(client: TestClient, project_id: str, dataset_id: str) -> dict[str, object]:
    response = client.post(
        f"/api/projects/{project_id}/plans",
        json={
            "research_question": "治疗与临床结局的关联及预测性能如何？",
            "dataset_id": dataset_id,
        },
    )
    assert response.status_code == 201
    return response.json()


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


def test_skill_module_catalog_exposes_all_ready_modules_and_specialized_fields() -> None:
    client = TestClient(app)
    project_id, dataset_id = _project_with_dataset(client)

    response = client.get(f"/api/projects/{project_id}/analysis-modules", params={"dataset_id": dataset_id})

    assert response.status_code == 200
    payload = response.json()
    modules = {item["id"]: item for item in payload["modules"]}
    assert payload["schema_version"] == "analysis-module-catalog/v1"
    assert len(modules) == 19
    assert set(modules) >= {
        "descriptive", "logistic-regression", "survival", "factor-analysis",
        "propensity-score", "sem", "network", "bayesian",
    }
    assert modules["logistic-regression"]["form"]["sections"]
    assert any(field["path"] == "event_level" for section in modules["logistic-regression"]["form"]["sections"] for field in section["fields"])
    assert any(field["kind"] == "scale-map" for section in modules["reliability-validity"]["form"]["sections"] for field in section["fields"])
    assert any(field["kind"] == "model-syntax" for section in modules["sem"]["form"]["sections"] for field in section["fields"])
    assert any(field["kind"] == "edge-list" for section in modules["bayesian"]["form"]["sections"] for field in section["fields"])
    assert payload["dataset"]["id"] == dataset_id
    assert {item["name"] for item in payload["dataset"]["variables"]} >= {"outcome", "treatment", "time"}


def test_module_form_builds_a_safe_executable_skill_config_and_typed_plan() -> None:
    client = TestClient(app)
    project_id, dataset_id = _project_with_dataset(client)
    plan = _plan(client, project_id, dataset_id)

    response = client.put(
        f"/api/projects/{project_id}/plans/{plan['id']}/module-form",
        json={
            "research": {
                "title": "治疗与结局研究",
                "primary_question": "治疗是否与临床结局有关？",
                "design": "retrospective cohort",
                "primary_objective": "估计治疗与结局的调整后关联",
                "estimand_or_target": "adjusted odds ratio",
            },
            "variables": {
                "id": "patient_id",
                "primary_outcome": "outcome",
                "secondary_outcomes": [],
                "exposures": ["treatment"],
                "covariates": ["age", "sex"],
                "categorical": ["sex", "treatment"],
                "grouping": [],
                "time": "time",
                "event": "event",
                "reference_levels": {"treatment": "0", "sex": "F"},
            },
            "data_handling": {
                "missing_strategy": "module_complete_case",
                "multiple_testing_method": "holm",
                "family_definition": "primary analysis family",
            },
            "selected_modules": ["descriptive", "logistic-regression"],
            "module_parameters": {
                "descriptive": {"continuous": ["age"], "categorical": ["sex", "treatment", "outcome"], "stratify_by": "treatment"},
                "logistic-regression": {
                    "outcome": "outcome", "event_level": "1", "predictors": ["treatment", "age", "sex"],
                    "categorical": ["treatment", "sex"], "reference_levels": {"treatment": "0", "sex": "F"},
                    "separation_strategy": "warn", "calibration_method": "apparent", "confidence_level": 0.95,
                },
            },
        },
    )

    assert response.status_code == 200
    saved = response.json()
    config = saved["config"]
    skill = config["skill_config"]
    assert skill["analysis"]["modules"] == ["descriptive", "logistic-regression"]
    assert skill["analysis"]["parameters"]["logistic-regression"]["event_level"] == "1"
    assert skill["input"]["path"].endswith("analysis.csv")
    assert skill["runtime"]["auto_install_missing_packages"] is False
    assert config["module_form"]["schema_version"] == "analysis-module-form/v1"
    assert saved["analysis_plan"]["primary_outcomes"] == ["outcome"]
    assert [step["method"] for step in saved["analysis_plan"]["analysis_steps"]] == ["descriptive", "logistic-regression"]
    assert saved["status"] == "draft"
    assert response.json()["form_validation"]["valid"] is True

    # Saving through the visual form must produce the real Skill YAML contract,
    # not merely a UI-only JSON draft.  Confirmation remains an explicit human
    # gate and performs the upstream Skill validation without executing R.
    confirmed = _confirm_after_review(client, project_id, plan["id"])
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "confirmed"
    assert confirmed.json()["config"]["skill_config"]["approval"]["confirmed"] is True


def test_module_form_binds_the_execution_fingerprint_to_normalized_analysis_csv() -> None:
    """An uploaded workbook keeps its source hash for provenance, but the Skill
    must fingerprint the normalized CSV that it actually receives at runtime.

    This reproduces the real-worker safety gate: comparing an XLSX source digest
    with the normalized CSV causes every confirmed execution to be rejected.
    """
    client = TestClient(app)
    project = client.post("/api/projects", json={"name": "Normalized execution hash"}).json()
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["patient_id", "age", "group"])
    sheet.append(["p1", 44, "A"])
    sheet.append(["p2", 58, "B"])
    sheet.append(["p3", 63, "A"])
    stream = io.BytesIO()
    workbook.save(stream)
    uploaded = client.post(
        f"/api/projects/{project['id']}/datasets/upload",
        files={"file": ("cohort.xlsx", stream.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert uploaded.status_code == 201
    dataset = uploaded.json()
    plan = _plan(client, project["id"], dataset["id"])

    saved = client.put(
        f"/api/projects/{project['id']}/plans/{plan['id']}/module-form",
        json={
            # The Vue editor serializes its declared form-contract version.
            # The API must accept this known field while still rejecting any
            # undeclared client-supplied configuration.
            "schema_version": "analysis-module-form/v1",
            "research": {"primary_question": "描述研究队列的基线特征"},
            "variables": {"id": "patient_id", "categorical": ["group"]},
            "data_handling": {"missing_strategy": "report_only"},
            "selected_modules": ["descriptive"],
            "module_parameters": {"descriptive": {"continuous": ["age"], "categorical": ["group"]}},
        },
    )

    assert saved.status_code == 200
    skill_input = saved.json()["config"]["skill_config"]["input"]
    normalized_csv = Path(skill_input["path"])
    assert normalized_csv.name == "analysis.csv"
    assert skill_input["expected_sha256"] == hashlib.sha256(normalized_csv.read_bytes()).hexdigest()
    # The original XLSX digest remains the dataset provenance identity and must
    # not be substituted for a CSV execution precondition.
    assert skill_input["expected_sha256"] != dataset["dataset_profile"]["sha256"]


def test_module_form_rejects_unknown_variables_and_cross_project_plan_access() -> None:
    client = TestClient(app)
    project_id, dataset_id = _project_with_dataset(client)
    plan = _plan(client, project_id, dataset_id)
    invalid = client.put(
        f"/api/projects/{project_id}/plans/{plan['id']}/module-form",
        json={
            "research": {"primary_question": "年龄与结局关系"},
            "variables": {"primary_outcome": "not_in_dataset"},
            "data_handling": {"missing_strategy": "module_complete_case"},
            "selected_modules": ["linear-regression"],
            "module_parameters": {"linear-regression": {"outcome": "not_in_dataset", "predictors": ["age"]}},
        },
    )
    other_project_id, _ = _project_with_dataset(client, "Other private project")
    foreign = client.put(
        f"/api/projects/{other_project_id}/plans/{plan['id']}/module-form",
        json={"research": {"primary_question": "不应访问"}, "selected_modules": ["descriptive"], "module_parameters": {"descriptive": {}}},
    )

    assert invalid.status_code == 422
    assert "不存在" in str(invalid.json()["detail"])
    assert foreign.status_code == 404


def test_module_form_can_bind_a_dataset_to_an_existing_agent_draft() -> None:
    """A plan created by the research assistant can enter the visual studio later."""
    client = TestClient(app)
    project_id, dataset_id = _project_with_dataset(client)
    response = client.post(
        f"/api/projects/{project_id}/plans",
        json={"research_question": "描述当前队列的基线特征"},
    )
    assert response.status_code == 201
    plan = response.json()

    saved = client.put(
        f"/api/projects/{project_id}/plans/{plan['id']}/module-form",
        json={
            "dataset_id": dataset_id,
            "research": {"primary_question": "描述当前队列的基线特征"},
            "variables": {"categorical": ["sex", "treatment"]},
            "data_handling": {"missing_strategy": "report_only"},
            "selected_modules": ["descriptive"],
            "module_parameters": {"descriptive": {"continuous": ["age"], "categorical": ["sex", "treatment"]}},
        },
    )

    assert saved.status_code == 200
    assert saved.json()["dataset_id"] == dataset_id
    assert saved.json()["config"]["skill_config"]["analysis"]["modules"] == ["descriptive"]


def test_complex_module_form_preserves_structured_scales_syntax_edges_and_communities() -> None:
    client = TestClient(app)
    project_id, dataset_id = _project_with_dataset(client)
    plan = _plan(client, project_id, dataset_id)
    response = client.put(
        f"/api/projects/{project_id}/plans/{plan['id']}/module-form",
        json={
            "research": {"primary_question": "验证量表结构并探索变量网络"},
            "variables": {"primary_outcome": "outcome", "categorical": ["sex"]},
            "data_handling": {"missing_strategy": "multiple_imputation", "multiple_testing_method": "holm"},
            "selected_modules": ["reliability-validity", "factor-analysis", "sem", "network", "bayesian"],
            "module_parameters": {
                "reliability-validity": {"scales": {"Core scale": ["q1", "q2", "q3"]}, "ordinal_items": ["q1", "q2", "q3"]},
                "factor-analysis": {"items": ["q1", "q2", "q3"], "efa": {"enabled": True, "factors": 1}, "cfa": {"enabled": False}},
                "sem": {"model": "latent =~ q1 + q2 + q3\noutcome ~ latent", "ordered": ["q1", "q2", "q3"]},
                "network": {"nodes": ["q1", "q2", "q3"], "communities": {"symptom": ["q1", "q2", "q3"]}},
                "bayesian": {"nodes": ["age", "treatment", "outcome"], "whitelist": [["treatment", "outcome"]], "blacklist": [["outcome", "age"]]},
            },
        },
    )

    assert response.status_code == 200
    parameters = response.json()["config"]["skill_config"]["analysis"]["parameters"]
    assert parameters["reliability-validity"]["scales"]["Core scale"] == ["q1", "q2", "q3"]
    assert parameters["factor-analysis"]["efa"]["factors"] == 1
    assert "latent =~" in parameters["sem"]["model"]
    assert parameters["network"]["communities"]["symptom"] == ["q1", "q2", "q3"]
    assert parameters["bayesian"]["whitelist"] == [["treatment", "outcome"]]
