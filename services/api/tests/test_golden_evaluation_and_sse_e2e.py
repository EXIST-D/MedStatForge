"""Acceptance coverage for the versioned golden suite and real SSE lifecycle.

The test uses the public FastAPI routes end-to-end.  It intentionally leaves
external models disabled: a golden regression must be deterministic, safe to
run in CI, and must never send private research material to a provider.
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.main import app
from app.trace_events import validate_sse_sequence


def _events(body: str) -> list[dict[str, object]]:
    return [
        json.loads(line.removeprefix("data: "))
        for line in body.splitlines()
        if line.startswith("data: {")
    ]


def _project(client: TestClient, name: str) -> str:
    response = client.post("/api/projects", json={"name": name})
    assert response.status_code == 201
    return response.json()["id"]


def test_golden_agent_evaluation_is_versioned_scored_and_auditable() -> None:
    client = TestClient(app)
    project_id = _project(client, "Golden evaluation study")

    catalog = client.get("/api/evaluations/golden-cases")
    response = client.post(f"/api/projects/{project_id}/evaluations/golden")

    assert catalog.status_code == 200
    assert catalog.json()["suite_version"] == "research-agent-golden-v1"
    assert len(catalog.json()["suite_sha256"]) == 64
    assert {item["category"] for item in catalog.json()["cases"]} >= {
        "methodology", "data_explorer", "statistical_planner", "result_interpreter", "scientific_writing",
    }

    assert response.status_code == 201
    report = response.json()["report"]
    assert report["run_kind"] == "golden_agent_evaluation"
    assert report["passed"]
    assert len(report["suite_sha256"]) == 64
    assert report["metric_summary"]
    assert all(case["metrics"] and case["passed"] for case in report["cases"])
    assert all("raw" not in json.dumps(case, ensure_ascii=False).lower() for case in report["cases"])

    listed = client.get(f"/api/projects/{project_id}/evaluations")
    assert listed.status_code == 200
    assert listed.json()["evaluations"][0]["id"] == report["evaluation_id"]
    assert listed.json()["evaluations"][0]["suite_sha256"] == report["suite_sha256"]

    versions = client.get(
        f"/api/projects/{project_id}/artifacts/agent_evaluation/{report['evaluation_id']}/versions"
    )
    assert versions.status_code == 200
    assert versions.json()["versions"][0]["reason"] == "golden_agent_evaluated"


def test_real_sse_request_obeys_lifecycle_order_and_persists_a_replayable_timeline() -> None:
    client = TestClient(app)
    project_id = _project(client, "SSE end-to-end study")
    session = client.post(
        f"/api/projects/{project_id}/sessions", json={"title": "SSE golden path"}
    ).json()

    with client.stream(
        "POST",
        f"/api/projects/{project_id}/sessions/{session['id']}/chat/stream",
        json={"message": "请说明下一步需要哪些研究信息"},
    ) as response:
        body = "".join(response.iter_text())

    assert response.status_code == 200
    transport_events = _events(body)
    assert body.rstrip().endswith("data: [DONE]")
    assert transport_events[0]["event_type"] == "task.created"
    assert transport_events[-1]["event_type"] == "response.completed"
    transport_report = validate_sse_sequence(transport_events, require_transient_delta=True)
    assert transport_report.passed, transport_report.violations

    timeline = client.get(f"/api/projects/{project_id}/sessions/{session['id']}/events")
    assert timeline.status_code == 200
    persisted_events = timeline.json()["events"]
    assert persisted_events[0]["event_type"] == "task.created"
    assert persisted_events[-1]["event_type"] == "response.completed"
    assert validate_sse_sequence(persisted_events, require_transient_delta=False).passed

    evaluation = client.post(
        f"/api/projects/{project_id}/sessions/{session['id']}/evaluations/sse-sequence"
    )
    assert evaluation.status_code == 201
    report = evaluation.json()["report"]
    assert report["passed"]
    assert report["event_count"] == len(persisted_events)
    assert report["transport_mode"] == "persisted_operational_timeline"

    reloaded = client.get(f"/api/projects/{project_id}/sessions/{session['id']}")
    assert reloaded.status_code == 200
    assert len(reloaded.json()["messages"]) == 2

    foreign_project = _project(client, "Foreign SSE study")
    assert client.post(
        f"/api/projects/{foreign_project}/sessions/{session['id']}/evaluations/sse-sequence"
    ).status_code == 404


def test_sse_sequence_audit_scopes_the_latest_stream_in_a_multiturn_session() -> None:
    client = TestClient(app)
    project_id = _project(client, "Multi-turn SSE study")
    session = client.post(f"/api/projects/{project_id}/sessions", json={"title": "Two streams"}).json()

    for message in ("请说明下一步需要哪些研究信息", "请再次说明需要补充什么"):
        with client.stream(
            "POST",
            f"/api/projects/{project_id}/sessions/{session['id']}/chat/stream",
            json={"message": message},
        ) as response:
            assert response.status_code == 200
            assert "data: [DONE]" in "".join(response.iter_text())

    full_timeline = client.get(f"/api/projects/{project_id}/sessions/{session['id']}/events").json()["events"]
    assert sum(event["event_type"] == "response.completed" for event in full_timeline) == 2
    completed_tasks = {event["task_id"] for event in full_timeline if event["event_type"] == "response.completed"}
    assert len(completed_tasks) == 2

    audit = client.post(f"/api/projects/{project_id}/sessions/{session['id']}/evaluations/sse-sequence")
    assert audit.status_code == 201
    assert audit.json()["report"]["passed"]
    assert audit.json()["report"]["event_count"] < len(full_timeline)
