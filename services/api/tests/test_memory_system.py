"""Acceptance coverage for the review-gated project memory system."""

from __future__ import annotations

import json
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from app.database import (
    ArtifactVersionRecord,
    MemoryCardRecord,
    MemoryGraphSyncRecord,
    MemoryProposalRecord,
    PlanRecord,
    RunRecord,
    SessionLocal,
    engine,
)
from app.main import app
from app.memory_graph import process_memory_graph_syncs
from app.memory_index import process_memory_index_syncs
from app.memory_system import graph_projection


def _project(client: TestClient, name: str) -> str:
    response = client.post("/api/projects", json={"name": name})
    assert response.status_code == 201
    return str(response.json()["id"])


def _completed_run(client: TestClient, project_id: str) -> str:
    dataset = client.post(
        f"/api/projects/{project_id}/datasets/csv",
        json={"name": "memory-cohort.csv", "content": "id,age,outcome\n1,44,0\n2,61,1\n"},
    ).json()
    plan = client.post(
        f"/api/projects/{project_id}/plans",
        json={"research_question": "年龄与住院结局的关联", "dataset_id": dataset["id"], "config": {}},
    ).json()
    with SessionLocal.begin() as session:
        row = RunRecord(
            id="memory-run-" + plan["id"][:20], plan_id=plan["id"], job_type="execute",
            status="completed", message="已完成", results_json=json.dumps({"summary": {"sample_size": 2}}),
            artifacts_json="[]",
        )
        session.add(row)
    return row.id


def _proposal_payload(run_id: str) -> dict[str, object]:
    return {
        "run_id": run_id,
        "title": "年龄与住院结局分析的可复用经验",
        "summary": "在完成数据盘点、审阅方案与哈希确认后，使用调整年龄的关联分析并保留审计产物。",
        "statements": [
            {"text": "先完成数据盘点和方案审阅，再解释已完成的关联分析结果。", "kind": "workflow_lesson", "confidence": 0.9},
            {"text": "结果解释必须以已完成运行的结果包和审计产物为依据。", "kind": "safety_constraint", "confidence": 1.0},
        ],
        "entities": [
            {"key": "participant_profile:adult_inpatient", "label": "成人住院患者", "kind": "profile"},
            {"key": "method:adjusted_association", "label": "调整关联分析", "kind": "method"},
            {"key": "event:analysis_completed", "label": "分析完成", "kind": "event", "occurred_at": "2026-08-23T10:00:00Z"},
        ],
        "event_at": "2026-08-23T10:00:00Z",
    }


def test_memory_schema_and_review_gate_are_project_scoped() -> None:
    client = TestClient(app)
    project_id = _project(client, "Memory source project")
    other_project_id = _project(client, "Other memory project")
    run_id = _completed_run(client, project_id)

    draft = client.post(
        f"/api/projects/{project_id}/memory/proposals", json=_proposal_payload(run_id),
    )
    assert draft.status_code == 201
    proposal = draft.json()["proposal"]
    assert proposal["status"] == "draft"
    assert proposal["source"]["artifact_id"] == run_id
    assert proposal["review_required"] is True
    assert proposal["deduplication"]["canonical_duplicate_of"] is None

    foreign = client.post(
        f"/api/projects/{other_project_id}/memory/proposals", json=_proposal_payload(run_id),
    )
    assert foreign.status_code == 404

    approved = client.post(
        f"/api/projects/{project_id}/memory/proposals/{proposal['id']}/approve",
        json={"reviewed_by": "本地研究者", "comment": "核对来源后批准"},
    )
    assert approved.status_code == 200
    memory = approved.json()["memory"]
    assert memory["status"] == "approved"
    assert memory["source_refs"][0]["artifact_id"] == run_id
    assert memory["content"]["summary"] == _proposal_payload(run_id)["summary"]

    # Approval is deliberate and one-time; an Agent cannot call any execution
    # path through this draft endpoint.
    assert client.post(
        f"/api/projects/{project_id}/memory/proposals/{proposal['id']}/approve",
        json={"reviewed_by": "本地研究者"},
    ).status_code == 409

    cards = client.get(f"/api/projects/{project_id}/memories").json()["memories"]
    assert [item["id"] for item in cards] == [memory["id"]]
    assert client.get(f"/api/projects/{other_project_id}/memories/{memory['id']}").status_code == 404

    search = client.post(
        f"/api/projects/{project_id}/memories/search", json={"query": "调整关联分析的审阅经验"},
    )
    assert search.status_code == 200
    assert search.json()["memories"][0]["id"] == memory["id"]
    assert "patient_rows" not in json.dumps(search.json(), ensure_ascii=False)

    revoked = client.post(
        f"/api/projects/{project_id}/memories/{memory['id']}/revoke",
        json={"reviewed_by": "本地研究者", "reason": "该经验不再适用"},
    )
    assert revoked.status_code == 200
    assert revoked.json()["memory"]["status"] == "revoked"
    assert client.post(
        f"/api/projects/{project_id}/memories/search", json={"query": "调整关联分析"},
    ).json()["memories"] == []

    with SessionLocal() as session:
        assert session.get(MemoryProposalRecord, proposal["id"])
        assert session.get(MemoryCardRecord, memory["id"])
        assert session.scalar(select(MemoryGraphSyncRecord).where(MemoryGraphSyncRecord.memory_id == memory["id"]))
        versions = session.scalars(select(ArtifactVersionRecord).where(
            ArtifactVersionRecord.project_id == project_id,
            ArtifactVersionRecord.artifact_type == "memory_card",
            ArtifactVersionRecord.artifact_id == memory["id"],
        )).all()
        assert len(versions) >= 2  # approval + revocation are immutable revisions

    tables = set(inspect(engine).get_table_names())
    assert {"memory_proposals", "memory_cards", "memory_sources", "memory_graph_syncs", "memory_retrieval_audits"}.issubset(tables)


def test_memory_deduplicates_before_review_and_project_state_keeps_references_only() -> None:
    client = TestClient(app)
    project_id = _project(client, "Memory dedup project")
    run_id = _completed_run(client, project_id)
    first = client.post(f"/api/projects/{project_id}/memory/proposals", json=_proposal_payload(run_id))
    assert first.status_code == 201
    duplicate = client.post(f"/api/projects/{project_id}/memory/proposals", json=_proposal_payload(run_id))
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "已存在内容相同的待审阅记忆草稿"

    proposal_id = first.json()["proposal"]["id"]
    approved = client.post(
        f"/api/projects/{project_id}/memory/proposals/{proposal_id}/approve", json={"reviewed_by": "研究者"},
    )
    assert approved.status_code == 200
    state = client.get(f"/api/projects/{project_id}/state").json()["state"]
    assert approved.json()["memory"]["id"] in state["long_term_memory_ids"]
    serialized = json.dumps(state, ensure_ascii=False)
    assert "可复用经验" not in serialized
    assert "完成数据盘点" not in serialized


def test_graph_projection_has_four_layers_and_timeline_without_source_text() -> None:
    projection = graph_projection({
        "id": "memory-1", "project_id": "project-1", "title": "研究经验", "status": "approved",
        "content": {
            "summary": "可审阅的经验摘要",
            "statements": [{"id": "statement-1", "text": "先审阅再解释", "kind": "workflow_lesson", "confidence": 0.8}],
            "entities": [
                {"key": "profile:adult", "label": "成人患者", "kind": "profile"},
                {"key": "event:follow_up", "label": "随访完成", "kind": "event", "occurred_at": "2026-08-23T10:00:00Z"},
            ],
        },
        "source_refs": [{"artifact_type": "analysis_run", "artifact_id": "run-1", "artifact_version": "1"}],
    })
    assert {node["label"] for node in projection["nodes"]} >= {"Source", "Fragment", "Statement", "Entity", "Event"}
    assert any(edge["type"] == "SUPPORTED_BY" for edge in projection["edges"])
    assert projection["timeline"][0]["entity_key"] == "event:follow_up"
    assert next(node for node in projection["nodes"] if node["label"] == "Event")["memory_id"] == "memory-1"
    assert "可审阅的经验摘要" not in json.dumps(projection, ensure_ascii=False)


def test_session_recalls_only_approved_project_memory_and_emits_a_safe_sse_event() -> None:
    client = TestClient(app)
    project_id = _project(client, "Memory session project")
    run_id = _completed_run(client, project_id)
    proposal = client.post(f"/api/projects/{project_id}/memory/proposals", json=_proposal_payload(run_id)).json()["proposal"]
    card = client.post(
        f"/api/projects/{project_id}/memory/proposals/{proposal['id']}/approve", json={"reviewed_by": "研究者"},
    ).json()["memory"]
    session = client.post(f"/api/projects/{project_id}/sessions", json={"title": "含长期记忆的会话"}).json()

    with client.stream(
        "POST", f"/api/projects/{project_id}/sessions/{session['id']}/chat/stream",
        json={"message": "请提醒我调整关联分析需要怎样审阅"},
    ) as response:
        body = "".join(response.iter_text())
    assert response.status_code == 200
    events = [json.loads(line.removeprefix("data: ")) for line in body.splitlines() if line.startswith("data: {")]
    memory_events = [item for item in events if item.get("event_type") == "memory.retrieval"]
    assert len(memory_events) == 1
    assert memory_events[0]["payload"]["result_count"] >= 1
    assert "summary" not in json.dumps(memory_events[0], ensure_ascii=False)

    state = client.get(f"/api/projects/{project_id}/sessions/{session['id']}/state").json()["state"]
    assert state["selected_memory_ids"] == [card["id"]]
    tools = client.get(f"/api/projects/{project_id}/agent/tools").json()["tools"]
    assert "propose_long_term_memory" in {item["name"] for item in tools}
    assert not {"approve_long_term_memory", "confirm_plan", "execute_analysis"} & {item["name"] for item in tools}


def test_approved_memory_projects_to_neo4j_and_revocation_removes_card_nodes() -> None:
    """Real service integration; opt in only when the disposable graph is up."""
    if os.getenv("MEMORY_GRAPH_ENABLED", "false").lower() != "true":
        pytest.skip("Neo4j integration is disabled for isolated unit tests")
    from neo4j import GraphDatabase

    client = TestClient(app)
    project_id = _project(client, "Neo4j memory projection")
    run_id = _completed_run(client, project_id)
    proposal = client.post(f"/api/projects/{project_id}/memory/proposals", json=_proposal_payload(run_id)).json()["proposal"]
    card = client.post(
        f"/api/projects/{project_id}/memory/proposals/{proposal['id']}/approve", json={"reviewed_by": "研究者"},
    ).json()["memory"]
    assert process_memory_graph_syncs()["completed"] >= 1

    driver = GraphDatabase.driver(
        os.environ["NEO4J_URI"],
        auth=(os.getenv("NEO4J_USERNAME", "neo4j"), os.environ["NEO4J_PASSWORD"]),
    )
    try:
        with driver.session() as graph:
            assert graph.run(
                "MATCH (n:MemoryNode {project_id: $project_id, memory_id: $memory_id}) RETURN count(n) AS count",
                project_id=project_id, memory_id=card["id"],
            ).single()["count"] >= 4
        revoked = client.post(
            f"/api/projects/{project_id}/memories/{card['id']}/revoke",
            json={"reviewed_by": "研究者", "reason": "验证撤回清理"},
        )
        assert revoked.status_code == 200
        assert process_memory_graph_syncs()["completed"] >= 1
        with driver.session() as graph:
            assert graph.run(
                "MATCH (n:MemoryNode {project_id: $project_id, memory_id: $memory_id}) RETURN count(n) AS count",
                project_id=project_id, memory_id=card["id"],
            ).single()["count"] == 0
    finally:
        driver.close()


def test_approved_memory_is_hybrid_indexed_and_revocation_removes_vector_card() -> None:
    """Real Milvus integration; relational review state remains the gate."""
    if os.getenv("MILVUS_ENABLED", "false").lower() != "true":
        pytest.skip("Milvus integration is disabled for isolated unit tests")
    from app.memory_vector_store import hybrid_memory_ids

    client = TestClient(app)
    project_id = _project(client, "Milvus memory projection")
    run_id = _completed_run(client, project_id)
    proposal = client.post(f"/api/projects/{project_id}/memory/proposals", json=_proposal_payload(run_id)).json()["proposal"]
    card = client.post(
        f"/api/projects/{project_id}/memory/proposals/{proposal['id']}/approve", json={"reviewed_by": "研究者"},
    ).json()["memory"]
    assert process_memory_index_syncs()["completed"] >= 1
    assert card["id"] in {memory_id for memory_id, _score in hybrid_memory_ids(project_id, "调整关联分析审阅经验")}

    assert client.post(
        f"/api/projects/{project_id}/memories/{card['id']}/revoke",
        json={"reviewed_by": "研究者", "reason": "验证索引撤回"},
    ).status_code == 200
    assert process_memory_index_syncs()["completed"] >= 1
    assert card["id"] not in {memory_id for memory_id, _score in hybrid_memory_ids(project_id, "调整关联分析审阅经验")}
