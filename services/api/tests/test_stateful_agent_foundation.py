"""Acceptance coverage for the stateful Agent foundation (Phase 7)."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from app.database import (
    ArtifactVersionRecord,
    ModelInvocationRecord,
    ProjectStateSnapshotRecord,
    PromptDefinitionRecord,
    SessionLocal,
    WorkflowEventRecord,
    engine,
)
from app.main import app
from app.model_router import model_route


def _project(client: TestClient, name: str = "Stateful research study") -> str:
    response = client.post("/api/projects", json={"name": name})
    assert response.status_code == 201
    return response.json()["id"]


def _stream_events(response_text: str) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    for line in response_text.splitlines():
        if not line.startswith("data: ") or line == "data: [DONE]":
            continue
        events.append(json.loads(line.removeprefix("data: ")))
    return events


def test_project_state_is_a_reference_only_aggregate_and_snapshots_artifacts() -> None:
    client = TestClient(app)
    project_id = _project(client)
    resource = client.post(
        f"/api/projects/{project_id}/resources/text",
        json={"name": "methods.txt", "resource_type": "paper", "content": "Methods: logistic regression adjusted for age."},
    ).json()
    assert client.post(f"/api/resources/{resource['id']}/method-profile").status_code == 200
    dataset = client.post(
        f"/api/projects/{project_id}/datasets/csv",
        json={"name": "cohort.csv", "content": "id,age,outcome\n1,44,0\n2,58,1\n"},
    ).json()
    plan = client.post(
        f"/api/projects/{project_id}/plans",
        json={"research_question": "年龄和结局是否相关？", "dataset_id": dataset["id"], "config": {}},
    ).json()

    state_response = client.get(f"/api/projects/{project_id}/state")
    assert state_response.status_code == 200
    state = state_response.json()["state"]
    assert state["schema_version"] == "project-state/v1"
    assert resource["id"] in state["document_ids"]
    assert dataset["id"] in state["dataset_ids"]
    assert resource["id"] in state["method_profile_ids"]
    assert dataset["id"] in state["dataset_profile_ids"]
    assert plan["id"] in state["analysis_plan_ids"]
    serialized = json.dumps(state, ensure_ascii=False)
    assert "extracted_text" not in serialized
    assert "logistic regression adjusted" not in serialized

    history = client.get(f"/api/projects/{project_id}/state/snapshots")
    assert history.status_code == 200
    assert history.json()["snapshots"]
    assert history.json()["snapshots"][0]["revision"] >= 1

    for artifact_type, artifact_id in (
        ("knowledge_resource", resource["id"]),
        ("method_profile", resource["id"]),
        ("dataset", dataset["id"]),
        ("dataset_profile", dataset["id"]),
        ("analysis_plan", plan["id"]),
    ):
        versions = client.get(f"/api/projects/{project_id}/artifacts/{artifact_type}/{artifact_id}/versions")
        assert versions.status_code == 200
        assert versions.json()["versions"][0]["version"] == 1

    with SessionLocal() as session:
        assert session.scalar(select(ProjectStateSnapshotRecord).where(ProjectStateSnapshotRecord.project_id == project_id))
        assert session.scalar(select(ArtifactVersionRecord).where(ArtifactVersionRecord.project_id == project_id))


def test_session_state_is_persisted_project_scoped_and_selection_validated() -> None:
    client = TestClient(app)
    project_id = _project(client)
    resource = client.post(
        f"/api/projects/{project_id}/resources/text",
        json={"name": "scope.txt", "resource_type": "paper", "content": "Methods: Cox regression."},
    ).json()
    dataset = client.post(
        f"/api/projects/{project_id}/datasets/csv",
        json={"name": "scope.csv", "content": "id,time,event\n1,3,0\n2,7,1\n"},
    ).json()
    plan = client.post(
        f"/api/projects/{project_id}/plans",
        json={"research_question": "时间与事件是否有关？", "dataset_id": dataset["id"], "config": {}},
    ).json()
    record = client.post(f"/api/projects/{project_id}/sessions", json={"title": "完整会话状态"}).json()

    updated = client.patch(
        f"/api/projects/{project_id}/sessions/{record['id']}/state",
        json={"selected_resource_ids": [resource["id"]], "selected_dataset_id": dataset["id"], "selected_plan_id": plan["id"]},
    )
    assert updated.status_code == 200
    state = updated.json()["state"]
    assert state["schema_version"] == "session-state/v1"
    assert state["selected_resource_ids"] == [resource["id"]]
    assert state["selected_dataset_id"] == dataset["id"]
    assert state["selected_plan_id"] == plan["id"]

    other_id = _project(client, "Other state project")
    assert client.patch(
        f"/api/projects/{other_id}/sessions/{record['id']}/state",
        json={"selected_resource_ids": [resource["id"]]},
    ).status_code == 404
    foreign_resource = client.post(
        f"/api/projects/{other_id}/resources/text",
        json={"name": "foreign.txt", "resource_type": "paper", "content": "Methods: Poisson regression."},
    ).json()
    assert client.patch(
        f"/api/projects/{project_id}/sessions/{record['id']}/state",
        json={"selected_resource_ids": [foreign_resource["id"]]},
    ).status_code == 422


def test_session_state_tracks_the_current_intent_without_copying_message_content() -> None:
    client = TestClient(app)
    project_id = _project(client, "Intent-bearing session")
    record = client.post(f"/api/projects/{project_id}/sessions", json={"title": "Intent state"}).json()

    reply = client.post(
        f"/api/projects/{project_id}/sessions/{record['id']}/messages",
        json={"message": "请说明我还需要提供哪些研究信息"},
    )
    assert reply.status_code == 200

    state = client.get(f"/api/projects/{project_id}/sessions/{record['id']}/state").json()["state"]
    assert state["current_intent"] == "direct_chat"
    assert state["schema_version"] == "session-state/v1"


def test_sse_is_a_versioned_envelope_and_persists_only_operational_events() -> None:
    client = TestClient(app)
    project_id = _project(client)
    session = client.post(f"/api/projects/{project_id}/sessions", json={"title": "SSE state"}).json()
    with client.stream(
        "POST",
        f"/api/projects/{project_id}/sessions/{session['id']}/chat/stream",
        json={"message": "请说明下一步需要哪些研究信息"},
    ) as response:
        body = "".join(response.iter_text())

    assert response.status_code == 200
    events = _stream_events(body)
    assert events
    assert events[0]["schema_version"] == "sse-event/v1"
    assert events[0]["project_id"] == project_id
    assert events[0]["session_id"] == session["id"]
    assert all(event.get("event_id") and event.get("event_type") and event.get("occurred_at") for event in events)
    assert any(event["event_type"] == "response.completed" for event in events)

    timeline = client.get(f"/api/projects/{project_id}/sessions/{session['id']}/events")
    assert timeline.status_code == 200
    persisted = timeline.json()["events"]
    assert persisted
    assert all(event["event_type"] != "response.delta" for event in persisted)
    assert all("content" not in json.dumps(event["payload"], ensure_ascii=False) for event in persisted)
    with SessionLocal() as session_db:
        assert session_db.scalar(select(WorkflowEventRecord).where(WorkflowEventRecord.project_id == project_id))


def test_prompt_registry_and_model_routes_are_auditable_without_exposing_secrets() -> None:
    client = TestClient(app)
    project_id = _project(client)
    response = client.get(f"/api/projects/{project_id}/agent/configuration")

    assert response.status_code == 200
    configuration = response.json()
    assert {item["key"] for item in configuration["prompts"]} >= {"orchestrator", "rag_fast", "rag_grade"}
    assert {item["role"] for item in configuration["model_routes"]} >= {"orchestrator", "fast_rag", "grade_rag"}
    assert "api_key" not in json.dumps(configuration).lower()
    assert all("version" in item and "sha256" in item for item in configuration["prompts"])

    tables = set(inspect(engine).get_table_names())
    assert {"project_state_snapshots", "workflow_events", "prompt_definitions", "model_invocations"}.issubset(tables)
    with SessionLocal() as session:
        assert session.scalar(select(PromptDefinitionRecord).where(PromptDefinitionRecord.prompt_key == "orchestrator"))
        assert session.execute(select(ModelInvocationRecord).limit(1)) is not None


def test_model_route_configuration_supports_per_role_policy_without_secret_fields(monkeypatch) -> None:
    monkeypatch.setenv(
        "MODEL_ROUTE_CONFIG_JSON",
        json.dumps({
            "methodology": {
                "model": "deepseek-v4-pro",
                "fallback_model": "deepseek-v4-flash",
                "timeout_seconds": 42,
                "max_retries": 1,
                "max_output_tokens": 1800,
            },
        }),
    )
    route = model_route("methodology")
    assert route.model == "deepseek-v4-pro"
    assert route.fallback_model == "deepseek-v4-flash"
    assert route.timeout_seconds == 42
    assert route.max_retries == 1
    assert route.max_output_tokens == 1800
    assert "api_key" not in json.dumps(route.public_dict()).lower()


def test_model_json_parser_accepts_a_fenced_openai_compatible_response() -> None:
    """Providers occasionally wrap JSON despite response_format=json_object."""
    from app.model_router import _parse_json_object

    assert _parse_json_object('```json\n{"title": "安全草稿", "sections": {}}\n```') == {
        "title": "安全草稿", "sections": {},
    }


def test_structured_scientific_writing_disables_deepseek_thinking_by_default(monkeypatch) -> None:
    """Paper drafting needs final JSON, not a hidden reasoning-only response."""
    monkeypatch.setenv("GRADE_MODEL", "deepseek-v4-pro")

    route = model_route("scientific_writing")

    assert route.thinking_mode == "disabled"
    assert route.public_dict()["thinking_mode"] == "disabled"
