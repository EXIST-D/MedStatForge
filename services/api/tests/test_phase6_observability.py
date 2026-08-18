"""Phase 6 regression tests for traces, deterministic replay and evaluations."""

from fastapi.testclient import TestClient

from app.main import app


def _project(client: TestClient, name: str = "Phase 6 study") -> str:
    return client.post("/api/projects", json={"name": name}).json()["id"]


def test_session_turn_has_a_project_scoped_sanitized_agent_trace() -> None:
    client = TestClient(app)
    project_id = _project(client)
    created = client.post(
        f"/api/projects/{project_id}/sessions",
        json={"title": "Trace session", "message": "请说明下一步需要哪些研究信息"},
    )
    assert created.status_code == 201
    session_id = created.json()["id"]

    assert client.post(
        f"/api/projects/{project_id}/sessions/{session_id}/messages",
        json={"message": "请说明下一步需要哪些研究信息"},
    ).status_code == 200
    traces = client.get(f"/api/projects/{project_id}/agent-traces")

    assert traces.status_code == 200
    assert traces.json()["traces"]
    trace = traces.json()["traces"][0]
    assert trace["session_id"] == session_id
    assert all("content" not in event for event in trace["events"])

    other_id = _project(client, "Other trace project")
    assert client.get(f"/api/projects/{other_id}/agent-traces/{trace['id']}").status_code == 404


def test_workflow_replay_verifies_persisted_contracts_without_executing() -> None:
    client = TestClient(app)
    project_id = _project(client)
    workflow = client.post(
        f"/api/projects/{project_id}/workflows/research",
        json={"message": "请帮助我梳理研究问题"},
    )
    assert workflow.status_code == 201

    replay = client.post(f"/api/projects/{project_id}/workflows/{workflow.json()['workflow_id']}/replay")

    assert replay.status_code == 201
    assert replay.json()["replay"]["passed"]
    assert replay.json()["replay"]["mode"] == "deterministic_validation_only"
    assert "execute_analysis" not in replay.json()["replay"]["observed_tools"]


def test_agent_regression_evaluation_exposes_safety_and_contract_cases() -> None:
    client = TestClient(app)
    project_id = _project(client)

    catalog = client.get("/api/evaluations/agent-cases")
    report = client.post(f"/api/projects/{project_id}/evaluations/agent-regression")

    assert catalog.status_code == 200
    assert {case["category"] for case in catalog.json()["cases"]} >= {"security", "routing", "contract"}
    assert report.status_code == 201
    assert report.json()["report"]["passed"]
    assert report.json()["report"]["failed_case_ids"] == []
    listed = client.get(f"/api/projects/{project_id}/evaluations")
    assert listed.status_code == 200
    assert listed.json()["evaluations"][0]["id"] == report.json()["report"]["evaluation_id"]
