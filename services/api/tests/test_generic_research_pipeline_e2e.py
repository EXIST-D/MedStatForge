"""One generic A–H acceptance path with no disease or method-specific branching.

The test covers a multi-file package, literature evidence, conservative
reproduction mapping, hash-gated composite orchestration, a partial Worker
result and a real SSE conversation. It deliberately asserts that a sentinel
row value never crosses durable summaries, artifacts or SSE transport.
"""

from __future__ import annotations

import json
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database import RunRecord, SessionLocal, utc_now
from app.main import app
from app.trace_events import validate_sse_sequence
from app.worker import process_composite_run


SENTINEL = "SENSITIVE_ROW_NEVER_EXPORT"


def _project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"name": "Generic reviewed research pipeline"})
    assert response.status_code == 201
    return response.json()["id"]


def _dataset(client: TestClient, project_id: str, name: str, content: str) -> str:
    response = client.post(f"/api/projects/{project_id}/datasets/csv", json={"name": name, "content": content})
    assert response.status_code == 201
    return response.json()["id"]


def _confirmed_descriptive_plan(client: TestClient, project_id: str, dataset_id: str, question: str) -> str:
    created = client.post(f"/api/projects/{project_id}/plans", json={"research_question": question, "dataset_id": dataset_id})
    assert created.status_code == 201
    plan_id = created.json()["id"]
    saved = client.put(
        f"/api/projects/{project_id}/plans/{plan_id}/module-form",
        json={
            "research": {"primary_question": question},
            "variables": {"id": "record_key", "categorical": ["group"]},
            "data_handling": {"missing_strategy": "report_only"},
            "selected_modules": ["descriptive"],
            "module_parameters": {"descriptive": {"continuous": ["age"], "categorical": ["group"]}},
        },
    )
    assert saved.status_code == 200
    packet = client.get(f"/api/projects/{project_id}/plans/{plan_id}/review-packet")
    assert packet.status_code == 200
    confirmed = client.post(
        f"/api/projects/{project_id}/plans/{plan_id}/confirmations",
        json={
            "reviewed_by": "local researcher", "review_packet_hash": packet.json()["review_packet_hash"],
            "acknowledged_sections": ["data_scope", "methods", "risks"],
        },
    )
    assert confirmed.status_code == 200
    return plan_id


def _sse_events(body: str) -> list[dict[str, object]]:
    return [json.loads(line.removeprefix("data: ")) for line in body.splitlines() if line.startswith("data: {")]


def test_generic_multi_file_literature_to_partial_composite_and_sse_path_is_private_and_auditable() -> None:
    client = TestClient(app)
    project_id = _project(client)
    baseline = _dataset(
        client, project_id, "baseline.csv",
        f"record_key,age,group,exposure\nr1,44,A,1\nr2,61,B,0\nr3,{SENTINEL},A,1\n",
    )
    follow_up = _dataset(
        client, project_id, "follow_up.csv",
        "record_key,visit_month,outcome,age,group\nr1,12,0,45,A\nr2,8,1,62,B\nr4,4,0,58,A\n",
    )
    papers = []
    for name, content in (
        ("paper-a.txt", "Methods\nA prospective cohort used logistic regression adjusted for age. Alpha=0.05.\nResults\nReported outcomes."),
        ("paper-b.txt", "Methods\nA prospective cohort used logistic regression with multiple imputation and R software.\nResults\nReported outcomes."),
    ):
        response = client.post(f"/api/projects/{project_id}/resources/text", json={"name": name, "resource_type": "paper", "content": content})
        assert response.status_code == 201
        papers.append(response.json()["id"])
        profile = client.post(f"/api/resources/{papers[-1]}/method-profile")
        assert profile.status_code == 200
        assert profile.json()["method_profile"]["extraction_status"] == "partial"

    bundle_response = client.post(
        f"/api/projects/{project_id}/data-bundles",
        json={
            "name": "Reviewed baseline and follow-up package",
            "research_question": "Describe two declared time points without an implicit merge.",
            "members": [
                {"dataset_id": baseline, "role": "primary_analysis", "label": "baseline"},
                {"dataset_id": follow_up, "role": "follow_up", "label": "follow-up"},
            ],
            "links": [{"left_dataset_id": baseline, "right_dataset_id": follow_up, "left_key": "record_key", "right_key": "record_key", "cardinality": "one_to_one", "join_type": "inner", "time_alignment": "baseline to follow-up"}],
            "variable_concepts": [
                {"name": "participant", "bindings": [{"dataset_id": baseline, "column": "record_key"}, {"dataset_id": follow_up, "column": "record_key"}]},
                {"name": "age", "bindings": [{"dataset_id": baseline, "column": "age", "role": "covariate"}]},
                {"name": "outcome", "bindings": [{"dataset_id": follow_up, "column": "outcome", "role": "outcome"}]},
            ],
        },
    )
    assert bundle_response.status_code == 201
    bundle = bundle_response.json()["data_bundle"]
    audited = client.post(f"/api/projects/{project_id}/data-bundles/{bundle['data_bundle_id']}/validate")
    assert audited.status_code == 200
    report = audited.json()["validation_report"]
    assert report["input_sha256"] == bundle["content_sha256"], {"report": report["input_sha256"], "bundle": bundle}
    assert SENTINEL not in json.dumps(report)
    reviewed = client.post(
        f"/api/projects/{project_id}/data-bundles/{bundle['data_bundle_id']}/confirmations",
        json={"reviewed_by": "local researcher", "validation_report_id": report["report_id"], "acknowledged_sections": ["members", "links", "mappings", "risks"]},
    )
    assert reviewed.status_code == 200, reviewed.json()

    synthesis = client.post(
        f"/api/projects/{project_id}/method-syntheses",
        json={"resource_ids": papers, "research_question": "综合两篇方法并标记不可直接判断的信息。"},
    )
    assert synthesis.status_code == 201
    synthesis_id = synthesis.json()["method_synthesis"]["synthesis_id"]
    reproduction = client.post(
        f"/api/projects/{project_id}/reproduction-plans",
        json={"method_synthesis_id": synthesis_id, "data_bundle_id": bundle["data_bundle_id"], "research_question": "以审阅的数据包进行保守复现映射。"},
    )
    assert reproduction.status_code == 201
    reproduction_plan = reproduction.json()["reproduction_plan"]
    assert reproduction_plan["data_bundle_id"] == bundle["data_bundle_id"]
    assert all(item.get("adaptation_required") for item in reproduction_plan["mappings"])

    baseline_plan = _confirmed_descriptive_plan(client, project_id, baseline, "Describe baseline without joining files")
    followup_plan = _confirmed_descriptive_plan(client, project_id, follow_up, "Describe follow-up without joining files")
    composite_response = client.post(
        f"/api/projects/{project_id}/composite-plans",
        json={
            "data_bundle_id": bundle["data_bundle_id"], "research_question": "Run reviewed descriptions as two declared subruns.",
            "items": [
                {"item_id": "baseline-item", "analysis_plan_id": baseline_plan, "input_mode": "single_dataset", "label": "baseline"},
                {"item_id": "followup-item", "analysis_plan_id": followup_plan, "input_mode": "parallel_bundle", "depends_on_item_ids": ["baseline-item"], "label": "follow-up"},
            ],
        },
    )
    assert composite_response.status_code == 201
    composite = composite_response.json()["composite_plan"]
    confirmed = client.post(
        f"/api/projects/{project_id}/composite-plans/{composite['composite_plan_id']}/confirmations",
        json={"reviewed_by": "local researcher", "composite_plan_hash": composite["content_sha256"], "acknowledged_sections": ["data_bundle", "child_plans", "dependencies", "risks"]},
    )
    assert confirmed.status_code == 200
    queued = client.post(f"/api/projects/{project_id}/composite-plans/{composite['composite_plan_id']}/runs")
    assert queued.status_code == 202

    child_counter = {"count": 0}
    def controlled_child_result(run_id: str) -> None:
        child_counter["count"] += 1
        with SessionLocal.begin() as session:
            row = session.get(RunRecord, run_id)
            assert row is not None
            row.status = "completed" if child_counter["count"] == 1 else "failed"
            row.message = "synthetic child completed" if row.status == "completed" else "synthetic child failed"
            row.finished_at = utc_now()

    with patch("app.worker.process_run", side_effect=controlled_child_result):
        process_composite_run(queued.json()["composite_run_id"])
    composite_runs = client.get(f"/api/projects/{project_id}/composite-runs").json()["composite_runs"]
    parent = next(item for item in composite_runs if item["composite_run_id"] == queued.json()["composite_run_id"])
    assert parent["status"] == "partial"
    assert {item["status"] for item in parent["items"]} == {"completed", "failed"}

    # A failed candidate must remain explicit and never become an active half-index.
    index = client.post(f"/api/projects/{project_id}/knowledge/reindex")
    assert index.status_code == 200
    assert index.json()["status"] == "failed"

    session = client.post(f"/api/projects/{project_id}/sessions", json={"title": "Generic pipeline SSE"}).json()
    with client.stream("POST", f"/api/projects/{project_id}/sessions/{session['id']}/chat/stream", json={"message": "请概述当前项目的下一步审阅任务"}) as response:
        transport = "".join(response.iter_text())
    assert response.status_code == 200
    events = _sse_events(transport)
    assert validate_sse_sequence(events, require_transient_delta=True).passed
    assert SENTINEL not in transport

    state = client.get(f"/api/projects/{project_id}/state").json()["state"]
    bundle_versions = client.get(f"/api/projects/{project_id}/artifacts/data_bundle/{bundle['data_bundle_id']}/versions").json()["versions"]
    assert SENTINEL not in json.dumps({"state": state, "versions": bundle_versions})
    assert bundle["data_bundle_id"] in state["data_bundle_ids"]
    assert composite["composite_plan_id"] in state["composite_analysis_plan_ids"]
