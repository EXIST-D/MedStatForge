"""Standard SSE envelope and sanitized event-timeline persistence."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from app.database import WorkflowEventRecord


EVENT_SCHEMA_VERSION = "sse-event/v1"
_TYPE_MAP = {
    "rag_step": "rag.progress",
    "specialist_step": "agent.progress",
    "tool_call": "agent.tool_call",
    "trace": "retrieval.completed",
    "sources": "retrieval.sources",
    "hitl_request": "hitl.required",
    "content": "response.delta",
    "done": "response.completed",
    "error": "response.error",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_payload(raw: dict[str, Any], event_type: str) -> dict[str, Any]:
    """Keep lifecycle metadata, never SSE text/tokens or document excerpts."""
    if event_type == "response.delta":
        return {"character_count": len(str(raw.get("content", "")))}
    if event_type == "rag.progress":
        step = raw.get("step") if isinstance(raw.get("step"), dict) else {}
        return {"label": str(step.get("label", ""))[:160], "detail": str(step.get("detail", ""))[:240], "elapsed_ms": step.get("elapsed_ms")}
    if event_type == "agent.tool_call":
        return {"name": str(raw.get("name", ""))[:100], "status": str(raw.get("status", ""))[:40]}
    if event_type == "agent.progress":
        return {"label": str(raw.get("label", ""))[:160]}
    if event_type == "hitl.required":
        hitl = raw.get("hitl") if isinstance(raw.get("hitl"), dict) else {}
        return {"route": str(hitl.get("route", "pending"))[:80], "option_count": len(hitl.get("options", []) or [])}
    if event_type == "retrieval.completed":
        trace = raw.get("rag_trace") if isinstance(raw.get("rag_trace"), dict) else {}
        return {"retrieval_status": str(trace.get("retrieval_status", ""))[:40], "recall_count": trace.get("recall_count")}
    if event_type == "retrieval.sources":
        sources = raw.get("sources") if isinstance(raw.get("sources"), list) else []
        return {"source_count": len(sources)}
    return {"status": str(raw.get("status", "completed"))[:40]}


def normalize_event(
    raw: dict[str, Any],
    *,
    project_id: str,
    session_id: str | None = None,
    workflow_id: str | None = None,
    task_id: str | None = None,
    agent_type: str | None = None,
) -> dict[str, Any]:
    """Add stable envelope fields while preserving legacy UI event keys."""
    legacy_type = str(raw.get("type") or raw.get("event") or "unknown")
    event_type = _TYPE_MAP.get(legacy_type, f"runtime.{legacy_type}")
    event = {
        **raw,
        "type": legacy_type,
        "event_id": str(uuid4()),
        "schema_version": EVENT_SCHEMA_VERSION,
        "event_type": event_type,
        "occurred_at": _now(),
        "project_id": project_id,
        "session_id": session_id,
        "workflow_id": workflow_id,
        "task_id": task_id or raw.get("task_id"),
        "agent_type": agent_type or raw.get("agent"),
        "payload": _safe_payload(raw, event_type),
        "transient": event_type == "response.delta",
    }
    return event


def persist_event(session, event: dict[str, Any]) -> WorkflowEventRecord | None:
    """Persist operational events only; token deltas are transport-only."""
    if event.get("transient"):
        return None
    record = WorkflowEventRecord(
        id=str(event["event_id"]), project_id=str(event["project_id"]),
        session_id=event.get("session_id"), workflow_id=event.get("workflow_id"),
        task_id=event.get("task_id"), agent_type=event.get("agent_type"),
        event_type=str(event["event_type"]), schema_version=str(event["schema_version"]),
        payload_json=json.dumps(event.get("payload") or {}, ensure_ascii=False), user_visible=True,
    )
    session.add(record)
    return record


def event_dict(record: WorkflowEventRecord) -> dict[str, Any]:
    return {
        "event_id": record.id, "schema_version": record.schema_version,
        "event_type": record.event_type, "project_id": record.project_id,
        "session_id": record.session_id, "workflow_id": record.workflow_id,
        "task_id": record.task_id, "agent_type": record.agent_type,
        "payload": json.loads(record.payload_json or "{}"), "user_visible": record.user_visible,
        "occurred_at": record.created_at.isoformat(),
    }


def list_events(session, *, project_id: str, session_id: str | None = None, workflow_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    statement = select(WorkflowEventRecord).where(WorkflowEventRecord.project_id == project_id)
    if session_id:
        statement = statement.where(WorkflowEventRecord.session_id == session_id)
    if workflow_id:
        statement = statement.where(WorkflowEventRecord.workflow_id == workflow_id)
    rows = session.scalars(statement.order_by(WorkflowEventRecord.created_at.desc()).limit(max(1, min(limit, 500)))).all()
    return [event_dict(item) for item in rows]
