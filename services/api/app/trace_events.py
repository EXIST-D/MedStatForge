"""Standard SSE envelope and sanitized event-timeline persistence."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select

from app.contracts import SSESequenceReport
from app.database import WorkflowEventRecord


EVENT_SCHEMA_VERSION = "sse-event/v1"
_TYPE_MAP = {
    "task_created": "task.created",
    "route_selected": "route.selected",
    "agent_started": "agent.started",
    "agent_completed": "agent.completed",
    "agent_failed": "agent.failed",
    "rag_step": "rag.progress",
    "specialist_step": "agent.progress",
    "tool_call": "agent.tool_call",
    "retrieval_started": "retrieval.started",
    "memory_retrieval": "memory.retrieval",
    "trace": "retrieval.completed",
    "sources": "retrieval.sources",
    "artifact_created": "artifact.created",
    "plan_created": "plan.created",
    "plan_validation_failed": "plan.validation_failed",
    "hitl_request": "hitl.required",
    "hitl_approved": "hitl.approved",
    "hitl_rejected": "hitl.rejected",
    "execution_queued": "execution.queued",
    "execution_started": "execution.started",
    "execution_completed": "execution.completed",
    "execution_failed": "execution.failed",
    "qa_started": "qa.started",
    "qa_passed": "qa.passed",
    "qa_failed": "qa.failed",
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
    if event_type == "task.created":
        return {"status": "accepted"}
    if event_type == "route.selected":
        route = raw.get("route") if isinstance(raw.get("route"), dict) else {}
        return {
            "intent": str(route.get("intent", raw.get("intent", "")))[:80],
            "complexity": str(route.get("complexity", raw.get("complexity", "")))[:40],
        }
    if event_type in {"agent.started", "agent.completed", "agent.failed"}:
        return {"status": str(raw.get("status", "completed"))[:40], "agent": str(raw.get("agent", "orchestrator"))[:64]}
    if event_type == "retrieval.started":
        return {"tool": str(raw.get("tool", "search_knowledge_base"))[:100]}
    if event_type == "memory.retrieval":
        return {
            "strategy": str(raw.get("strategy", "unknown"))[:80],
            "result_count": int(raw.get("result_count") or 0),
            "audit_id": str(raw.get("audit_id", ""))[:64],
        }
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


def validate_sse_sequence(
    events: list[dict[str, Any]],
    *,
    require_transient_delta: bool,
) -> SSESequenceReport:
    """Validate the versioned lifecycle for a real stream or replay timeline.

    This is deliberately a protocol validator, not a content judge.  It can
    therefore run against persisted operational events (where deltas are
    intentionally absent) as well as against the wire stream.  The report is
    safe to store because it contains event types and violations only.
    """
    normalized = [dict(item) for item in events if isinstance(item, dict)]
    first = normalized[0] if normalized else {}
    project_id = str(first.get("project_id") or "unknown")
    session_id = str(first.get("session_id")) if first.get("session_id") else None
    task_id = str(first.get("task_id")) if first.get("task_id") else None
    types = [str(item.get("event_type") or "") for item in normalized]
    violations: list[str] = []

    if not normalized:
        violations.append("SSE 序列为空")
    if normalized and types[0] != "task.created":
        violations.append("首个 SSE 事件必须是 task.created")
    if normalized and types[-1] != "response.completed":
        violations.append("最后一个 SSE 事件必须是 response.completed")
    if types.count("response.completed") != 1:
        violations.append("response.completed 必须且只能出现一次")

    seen_ids: set[str] = set()
    seen: set[str] = set()
    previous_at: datetime | None = None
    expected_sequence_no: int | None = None
    for index, event in enumerate(normalized):
        event_type = types[index]
        event_id = str(event.get("event_id") or "")
        if not event_id:
            violations.append(f"第 {index + 1} 个事件缺少 event_id")
        elif event_id in seen_ids:
            violations.append(f"第 {index + 1} 个事件 event_id 重复")
        seen_ids.add(event_id)
        if event.get("schema_version") != EVENT_SCHEMA_VERSION:
            violations.append(f"第 {index + 1} 个事件 schema_version 不兼容")
        if str(event.get("project_id") or "") != project_id:
            violations.append(f"第 {index + 1} 个事件 project_id 不一致")
        if event.get("session_id") and session_id and str(event.get("session_id")) != session_id:
            violations.append(f"第 {index + 1} 个事件 session_id 不一致")
        if event.get("task_id") and task_id and str(event.get("task_id")) != task_id:
            violations.append(f"第 {index + 1} 个事件 task_id 不一致")
        if not require_transient_delta and int(event.get("sequence_no") or 0) > 0:
            current_sequence_no = int(event["sequence_no"])
            if expected_sequence_no is not None and current_sequence_no != expected_sequence_no:
                violations.append(f"第 {index + 1} 个持久事件 sequence_no 不连续")
            expected_sequence_no = current_sequence_no + 1
        try:
            occurred_at = datetime.fromisoformat(str(event.get("occurred_at", "")).replace("Z", "+00:00"))
            if previous_at and occurred_at < previous_at:
                violations.append(f"第 {index + 1} 个事件时间倒退")
            previous_at = occurred_at
        except ValueError:
            violations.append(f"第 {index + 1} 个事件 occurred_at 无效")

        if event_type != "task.created" and "task.created" not in seen:
            violations.append(f"{event_type or 'unknown'} 出现在 task.created 之前")
        if event_type == "agent.started" and "route.selected" not in seen:
            violations.append("agent.started 必须在 route.selected 之后")
        if event_type in {"agent.tool_call", "retrieval.started", "retrieval.completed", "retrieval.sources", "memory.retrieval", "rag.progress", "agent.progress", "hitl.required", "response.delta"} and "agent.started" not in seen:
            violations.append(f"{event_type} 必须在 agent.started 之后")
        if event_type in {"retrieval.completed", "retrieval.sources"} and "retrieval.started" not in seen:
            violations.append(f"{event_type} 必须在 retrieval.started 之后")
        if event_type == "retrieval.sources" and "retrieval.completed" not in seen:
            violations.append("retrieval.sources 必须在 retrieval.completed 之后")
        if event_type == "response.completed" and "agent.completed" not in seen:
            violations.append("response.completed 必须在 agent.completed 之后")
        if "response.completed" in seen and event_type != "response.completed":
            violations.append(f"{event_type} 不能出现在 response.completed 之后")
        seen.add(event_type)

    if require_transient_delta and "response.delta" not in seen:
        violations.append("传输 SSE 必须至少包含一个 response.delta")
    if not require_transient_delta and "response.delta" in seen:
        violations.append("持久化操作时间线不得保存 response.delta")
    return SSESequenceReport(
        project_id=project_id,
        session_id=session_id,
        task_id=task_id,
        event_count=len(normalized),
        transport_mode="transport" if require_transient_delta else "persisted_operational_timeline",
        passed=not violations,
        violations=list(dict.fromkeys(violations)),
        observed_event_types=list(dict.fromkeys(item for item in types if item)),
    )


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
    # Database timestamps can share the same microsecond and SQLAlchemy may
    # batch INSERTs in an order that differs from the transport. Assigning an
    # explicit per-session sequence makes replay deterministic across SQLite
    # and PostgreSQL. Flush here because this application deliberately uses
    # autoflush=False and persists a complete stream in one transaction.
    session.flush()
    statement = select(func.max(WorkflowEventRecord.sequence_no)).where(
        WorkflowEventRecord.project_id == str(event["project_id"]),
    )
    if event.get("session_id"):
        statement = statement.where(WorkflowEventRecord.session_id == str(event["session_id"]))
    else:
        statement = statement.where(WorkflowEventRecord.session_id.is_(None))
    previous = session.scalar(statement) or 0
    record = WorkflowEventRecord(
        id=str(event["event_id"]), project_id=str(event["project_id"]),
        session_id=event.get("session_id"), workflow_id=event.get("workflow_id"),
        task_id=event.get("task_id"), agent_type=event.get("agent_type"),
        event_type=str(event["event_type"]), schema_version=str(event["schema_version"]),
        payload_json=json.dumps(event.get("payload") or {}, ensure_ascii=False), user_visible=True,
        sequence_no=int(previous) + 1,
    )
    session.add(record)
    return record


def event_dict(record: WorkflowEventRecord) -> dict[str, Any]:
    return {
        "event_id": record.id, "schema_version": record.schema_version,
        "event_type": record.event_type, "project_id": record.project_id,
        "session_id": record.session_id, "workflow_id": record.workflow_id,
        "task_id": record.task_id, "agent_type": record.agent_type,
        "sequence_no": record.sequence_no,
        "payload": json.loads(record.payload_json or "{}"), "user_visible": record.user_visible,
        "occurred_at": record.created_at.isoformat(),
    }


def list_events(
    session,
    *,
    project_id: str,
    session_id: str | None = None,
    workflow_id: str | None = None,
    task_id: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    statement = select(WorkflowEventRecord).where(WorkflowEventRecord.project_id == project_id)
    if session_id:
        statement = statement.where(WorkflowEventRecord.session_id == session_id)
    if workflow_id:
        statement = statement.where(WorkflowEventRecord.workflow_id == workflow_id)
    if task_id:
        statement = statement.where(WorkflowEventRecord.task_id == task_id)
    if session_id:
        ordering = (WorkflowEventRecord.sequence_no.asc(), WorkflowEventRecord.created_at.asc(), WorkflowEventRecord.id.asc())
    else:
        ordering = (WorkflowEventRecord.created_at.asc(), WorkflowEventRecord.id.asc())
    rows = session.scalars(statement.order_by(*ordering).limit(max(1, min(limit, 500)))).all()
    return [event_dict(item) for item in rows]
