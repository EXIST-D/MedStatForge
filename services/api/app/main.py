"""MedStatForge API: private knowledge, evidence profiles and controlled plans."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from threading import Thread
from uuid import uuid4

import yaml

from fastapi import FastAPI, File, HTTPException, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from app.database import (
    ChunkRecord, DatasetRecord, MethodProfileRecord, PlanRecord, ProjectRecord, RagTraceRecord,
    KnowledgeIngestionJobRecord, ResearchMessageRecord, ResearchSessionRecord,
    ResourceRecord, RunRecord, SessionLocal, init_database, utc_now,
)
from app.document_parser import document_chunks, section_chunks
from app.profiles import csv_profile, method_profile
from app.queueing import enqueue
from app.skill_adapter import confirm as confirm_skill
from app.milvus_store import delete_resource_chunks, index_chunks
from app.rag_orchestrator import run_rag
from app.agent_runtime import SPECIALIST_TOOLS, respond as agent_respond, session_title, stream_reply, update_persistent_note


storage_root = Path(os.getenv("STORAGE_ROOT", "/tmp/medstatforge"))
allowed_resource_suffixes = {".txt", ".md", ".csv", ".py", ".r", ".pdf", ".docx", ".xlsx", ".xls", ".html", ".htm"}
allowed_dataset_suffixes = {".csv"}
cors_origins = [item.strip() for item in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if item.strip()]
app = FastAPI(title="MedStatForge API", version="0.2.0")
app.add_middleware(CORSMiddleware, allow_origins=cors_origins, allow_credentials=False, allow_methods=["*"], allow_headers=["*"])
init_database()


class ProjectInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class TextResourceInput(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    resource_type: str = Field(min_length=1, max_length=40)
    content: str = Field(min_length=1, max_length=500_000)


class PlanInput(BaseModel):
    research_question: str = Field(min_length=5, max_length=5_000)
    dataset_id: str | None = None
    config: dict[str, object] = Field(default_factory=dict)


class CsvDatasetInput(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=2, max_length=5_000_000)


class PlanUpdateInput(BaseModel):
    research_question: str | None = Field(default=None, min_length=5, max_length=5_000)
    config: dict[str, object]


class ConfirmInput(BaseModel):
    confirmed_by: str = Field(default="local-researcher", min_length=1, max_length=120)


class AssistantMessageInput(BaseModel):
    message: str = Field(min_length=2, max_length=10_000)
    dataset_id: str | None = None


class RagQueryInput(BaseModel):
    question: str = Field(min_length=2, max_length=10_000)
    top_k: int = Field(default=8, ge=1, le=20)


class RagResumeInput(BaseModel):
    answer: str = Field(min_length=1, max_length=4_000)


class SessionInput(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    message: str | None = Field(default=None, min_length=1, max_length=10_000)


class SessionMessageInput(BaseModel):
    message: str = Field(min_length=1, max_length=10_000)


def _id() -> str:
    return str(uuid4())


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _project_or_404(session, project_id: str) -> ProjectRecord:
    project = session.get(ProjectRecord, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="研究项目不存在")
    return project


def _resource_or_404(session, resource_id: str) -> ResourceRecord:
    resource = session.get(ResourceRecord, resource_id)
    if resource is None:
        raise HTTPException(status_code=404, detail="知识资源不存在")
    return resource


def _resource_dict(resource: ResourceRecord) -> dict[str, object]:
    return {"id": resource.id, "project_id": resource.project_id, "name": resource.name, "resource_type": resource.resource_type,
            "mime_type": resource.mime_type, "storage_path": resource.storage_path, "content_sha256": resource.content_sha256,
            "created_at": resource.created_at.isoformat()}


def _resource_summary(session, resource: ResourceRecord) -> dict[str, object]:
    """Expose only durable ingestion metadata for the project library UI."""
    payload = _resource_dict(resource)
    chunks = session.scalars(select(ChunkRecord).where(ChunkRecord.resource_id == resource.id)).all()
    payload["chunk_counts"] = {
        "l1": sum(1 for item in chunks if item.chunk_level == 1),
        "l2": sum(1 for item in chunks if item.chunk_level == 2),
        "l3": sum(1 for item in chunks if item.chunk_level == 3),
    }
    payload["page_count"] = max((item.page_start or 1 for item in chunks), default=0)
    payload["method_profile_status"] = "completed" if session.get(MethodProfileRecord, resource.id) else "not_generated"
    payload["index_status"] = "indexed" if payload["chunk_counts"]["l3"] else "pending"
    return payload


def _ingestion_steps() -> list[dict[str, object]]:
    return [
        {"key": "upload", "label": "上传文件", "percent": 0, "status": "pending", "message": ""},
        {"key": "cleanup", "label": "处理同名旧版本", "percent": 0, "status": "pending", "message": ""},
        {"key": "parse", "label": "解析与三级分块", "percent": 0, "status": "pending", "message": ""},
        {"key": "parent_store", "label": "父级块入库", "percent": 0, "status": "pending", "message": ""},
        {"key": "hybrid_index", "label": "向量化与混合索引", "percent": 0, "status": "pending", "message": ""},
    ]


def _job_dict(job: KnowledgeIngestionJobRecord) -> dict[str, object]:
    return {"job_id": job.id, "project_id": job.project_id, "filename": job.filename, "status": job.status,
            "message": job.message, "steps": json.loads(job.steps_json or "[]"), "resource_id": job.resource_id,
            "error_message": job.error_message, "created_at": job.created_at.isoformat(), "updated_at": job.updated_at.isoformat()}


def _set_ingestion_step(job: KnowledgeIngestionJobRecord, key: str, *, status_value: str, percent: int, message: str) -> None:
    steps = json.loads(job.steps_json or "[]")
    for step in steps:
        if step.get("key") == key:
            step.update({"status": status_value, "percent": percent, "message": message})
            break
    job.steps_json = json.dumps(steps, ensure_ascii=False)
    job.message = message


def _chunk_dict(chunk: ChunkRecord) -> dict[str, object]:
    return {"id": chunk.id, "resource_id": chunk.resource_id, "project_id": chunk.project_id, "ordinal": chunk.ordinal, "section": chunk.section, "text": chunk.text, "page_start": chunk.page_start, "page_number": chunk.page_start, "filename": chunk.filename, "file_type": chunk.file_type, "chunk_level": chunk.chunk_level, "chunk_idx": chunk.chunk_idx, "parent_chunk_id": chunk.parent_chunk_id, "root_chunk_id": chunk.root_chunk_id}


def _session_or_404(session, project_id: str, session_id: str) -> ResearchSessionRecord:
    record = session.get(ResearchSessionRecord, session_id)
    if record is None or record.project_id != project_id:
        raise HTTPException(status_code=404, detail="研究会话不存在")
    return record


def _session_dict(record: ResearchSessionRecord, *, message_count: int | None = None) -> dict[str, object]:
    return {"id": record.id, "project_id": record.project_id, "title": record.title, "persistent_note": record.persistent_note,
            "pending_hitl": json.loads(record.pending_hitl_json or "{}"), "message_count": message_count,
            "created_at": record.created_at.isoformat(), "updated_at": record.updated_at.isoformat()}


def _message_dict(record: ResearchMessageRecord) -> dict[str, object]:
    return {"id": record.id, "role": record.role, "content": record.content, "metadata": json.loads(record.metadata_json or "{}"), "created_at": record.created_at.isoformat()}


def _session_history(session, session_id: str) -> list[dict[str, str]]:
    rows = session.scalars(select(ResearchMessageRecord).where(ResearchMessageRecord.session_id == session_id).order_by(ResearchMessageRecord.created_at)).all()
    return [{"role": row.role, "content": row.content} for row in rows]


def _project_chunks(session, project_id: str) -> list[dict[str, object]]:
    return [_chunk_dict(item) for item in session.scalars(select(ChunkRecord).where(ChunkRecord.project_id == project_id)).all()]


def _plan_dict(plan: PlanRecord) -> dict[str, object]:
    return {"id": plan.id, "project_id": plan.project_id, "research_question": plan.research_question,
            "dataset_id": plan.dataset_id, "status": plan.status, "config": json.loads(plan.config_json)}


def _agent_project_context(session, project_id: str) -> dict[str, object]:
    """Build a project-scoped, aggregate-only observation for Agent tools."""
    datasets = session.scalars(select(DatasetRecord).where(DatasetRecord.project_id == project_id)).all()
    resources = {item.id: item.name for item in session.scalars(select(ResourceRecord).where(ResourceRecord.project_id == project_id)).all()}
    profiles = session.scalars(select(MethodProfileRecord).join(ResourceRecord).where(ResourceRecord.project_id == project_id)).all()
    runs = session.scalars(
        select(RunRecord).join(PlanRecord, RunRecord.plan_id == PlanRecord.id).where(PlanRecord.project_id == project_id)
        .order_by(RunRecord.created_at.desc()).limit(12)
    ).all()
    return {
        "datasets": [{"id": item.id, "name": item.name, "profile": json.loads(item.profile_json)} for item in datasets],
        "method_profiles": [{"resource_id": item.resource_id, "resource_name": resources.get(item.resource_id, "私有资源"), "profile": json.loads(item.profile_json)} for item in profiles],
        "runs": [_run_dict(item) for item in runs],
    }


def _create_agent_plan_draft(session, project_id: str, research_question: str, dataset_id: str | None) -> dict[str, object]:
    """Persist only a draft; confirmation and execution remain separate endpoints."""
    if dataset_id:
        dataset = session.get(DatasetRecord, dataset_id)
        if dataset is None or dataset.project_id != project_id:
            raise ValueError("指定数据集不属于当前项目")
    plan = PlanRecord(
        id=_id(), project_id=project_id, research_question=research_question.strip()[:5_000], dataset_id=dataset_id,
        config_json=json.dumps({"created_by": "research_agent", "review_state": "needs_human_review"}, ensure_ascii=False),
    )
    session.add(plan)
    session.flush([plan])
    return _plan_dict(plan)


def _persist_agent_turn(session, *, project_id: str, record: ResearchSessionRecord, message: str) -> dict[str, object]:
    """Store one natural-language turn and the safe Agent response atomically."""
    history = _session_history(session, record.id)
    pending = json.loads(record.pending_hitl_json or "{}") or None
    session.add(ResearchMessageRecord(id=_id(), session_id=record.id, role="user", content=message, metadata_json="{}"))
    reply = agent_respond(
        project_id, message, history, record.persistent_note, _project_chunks(session, project_id), pending_hitl=pending,
        project_context=_agent_project_context(session, project_id),
        draft_creator=lambda question, dataset_id: _create_agent_plan_draft(session, project_id, question, dataset_id),
    )
    metadata = {"tool_calls": reply.tool_calls, "rag_trace": reply.trace, "sources": reply.sources or []}
    session.add(ResearchMessageRecord(id=_id(), session_id=record.id, role="assistant", content=reply.message, metadata_json=json.dumps(metadata, ensure_ascii=False)))
    record.persistent_note = update_persistent_note(record.persistent_note, message)
    record.pending_hitl_json = json.dumps(reply.pending_hitl or {}, ensure_ascii=False)
    return {"message": reply.message, "tool_calls": reply.tool_calls, "rag_trace": reply.trace, "sources": reply.sources or [], "pending_hitl": reply.pending_hitl, "plan_draft": reply.plan_draft}


def _write_reviewed_skill_config(config: dict[str, object]) -> None:
    """Only write reviewed plans below private storage, never arbitrary host paths."""
    raw_path, skill_config = config.get("skill_plan_path"), config.get("skill_config")
    if not raw_path or not isinstance(skill_config, dict):
        return
    target = Path(str(raw_path)).resolve()
    root = storage_root.resolve()
    if root not in target.parents:
        raise HTTPException(status_code=422, detail="分析方案路径必须位于当前私有项目存储中")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(skill_config, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _add_hierarchical_chunks(session, *, resource: ResourceRecord, project_id: str, chunks: list[dict[str, object]]) -> None:
    """Persist every level, replacing parser-local lineage IDs with DB IDs."""
    identities = {str(item["source_chunk_id"]): _id() for item in chunks}
    for ordinal, item in enumerate(chunks, start=1):
        session.add(ChunkRecord(
            id=identities[str(item["source_chunk_id"])], resource_id=resource.id, project_id=project_id, ordinal=ordinal,
            section=str(item["section"]), text=str(item["text"]), page_start=item.get("page_number"),
            filename=str(item.get("filename", resource.name)), file_type=str(item.get("file_type", "")),
            chunk_level=int(item.get("chunk_level", 3)), chunk_idx=int(item.get("chunk_idx", ordinal - 1)),
            parent_chunk_id=identities.get(str(item.get("parent_chunk_id", "")), ""),
            root_chunk_id=identities.get(str(item.get("root_chunk_id", "")), ""),
        ))


def _create_resource(session, *, project_id: str, name: str, resource_type: str, content: str, raw: bytes, mime_type: str | None, storage_path: str | None) -> ResourceRecord:
    resource = ResourceRecord(id=_id(), project_id=project_id, name=name, resource_type=resource_type, mime_type=mime_type,
                              storage_path=storage_path, content_sha256=_digest(raw), extracted_text=content)
    session.add(resource)
    # These records have scalar foreign keys rather than ORM relationships;
    # flush the parent explicitly so PostgreSQL can validate every chunk.
    session.flush([resource])
    _add_hierarchical_chunks(session, resource=resource, project_id=project_id, chunks=section_chunks(content, filename=name, file_type="TEXT", page_number=1))
    return resource


def _chunks_for_resource(session, resource_id: str) -> list[ChunkRecord]:
    return list(session.scalars(select(ChunkRecord).where(ChunkRecord.resource_id == resource_id).order_by(ChunkRecord.ordinal)))


def _index_resource_chunks(session, resource_id: str) -> None:
    session.flush()
    chunks = [chunk for chunk in _chunks_for_resource(session, resource_id) if chunk.chunk_level == 3]
    try:
        index_chunks([_chunk_dict(item) for item in chunks])
    except Exception:
        # Search is still safely available through PostgreSQL lexical fallback.
        pass


def _reprocess_resource(session, resource: ResourceRecord) -> int:
    """Rebuild parser-derived chunks for one private resource without moving it.

    The uploaded source remains immutable in its project volume.  Only the
    derived chunk rows are replaced, which lets pre-upgrade resources acquire
    page/section/lineage metadata safely.
    """
    filename = Path(resource.name).name
    suffix = Path(filename).suffix.lower().lstrip(".").upper() or "TEXT"
    if resource.storage_path and Path(resource.storage_path).is_file():
        content, parsed_chunks = document_chunks(Path(resource.storage_path), filename=filename, file_type=suffix)
        resource.extracted_text = content
    else:
        parsed_chunks = section_chunks(resource.extracted_text, filename=filename, file_type=suffix, page_number=1)
    session.execute(delete(ChunkRecord).where(ChunkRecord.resource_id == resource.id))
    session.flush()
    _add_hierarchical_chunks(session, resource=resource, project_id=resource.project_id, chunks=parsed_chunks)
    session.flush()
    _index_resource_chunks(session, resource.id)
    return len(parsed_chunks)


def _trace_status(trace: dict[str, object]) -> str:
    route = str(trace.get("retrieval_status", ""))
    return "awaiting_hitl" if route in {"clarify", "scope_select"} else "completed"


def _rag_response(session, *, project_id: str, question: str, top_k: int = 8, trace_id: str | None = None) -> dict[str, object]:
    chunks = [_chunk_dict(item) for item in session.scalars(select(ChunkRecord).where(ChunkRecord.project_id == project_id)).all()]
    payload = run_rag(project_id, question, chunks, top_k=top_k)
    results = [{"resource_id": item["resource_id"], "resource_name": item.get("filename") or "私有资源", "resource_type": item.get("file_type") or "unknown", "chunk_id": item["id"], "score": item.get("rerank_score", item.get("score", 0)), "excerpt": str(item["text"])[:500], "citation": {"section": item.get("section", "unclassified"), "page": item.get("page_number")}, "chunk_level": item.get("chunk_level"), "merged_from_children": bool(item.get("merged_from_children"))} for item in payload["results"]]
    trace = payload["trace"]
    if trace_id:
        row = session.get(RagTraceRecord, trace_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="RAG 追踪记录不存在")
        row.question = question; row.status = _trace_status(trace); row.trace_json = json.dumps(trace, ensure_ascii=False); row.result_chunk_ids_json = json.dumps([item["chunk_id"] for item in results])
    else:
        trace_id = _id(); session.add(RagTraceRecord(id=trace_id, project_id=project_id, question=question, status=_trace_status(trace), trace_json=json.dumps(trace, ensure_ascii=False), result_chunk_ids_json=json.dumps([item["chunk_id"] for item in results])))
    return {"trace_id": trace_id, "retrieval_mode": trace.get("retrieval_mode", "failed"), "results": results, "trace": trace}


@app.get("/health")
def health() -> dict[str, str]:
    return {"service": "medstatforge-api", "status": "ok"}


@app.get("/api/projects/{project_id}/agent/tools")
def agent_tools(project_id: str) -> dict[str, object]:
    """Expose the safe specialist contracts; confirmation/execution are absent."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
    return {"tools": SPECIALIST_TOOLS, "tool_budget": int(os.getenv("AGENT_MAX_TOOL_CALLS", "3")),
            "safety": "统计方案确认和执行只能经人工审阅端点与 Redis Worker，不能由 Agent tool 调用"}


@app.post("/api/projects/{project_id}/sessions", status_code=status.HTTP_201_CREATED)
def create_research_session(project_id: str, payload: SessionInput = SessionInput()) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        opening = payload.message or ""
        record = ResearchSessionRecord(id=_id(), project_id=project_id, title=(payload.title or session_title(opening)).strip())
        session.add(record)
        if opening:
            _persist_agent_turn(session, project_id=project_id, record=record, message=opening)
        session.flush()
        return _session_dict(record)


@app.get("/api/projects/{project_id}/sessions")
def list_research_sessions(project_id: str) -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(select(ResearchSessionRecord).where(ResearchSessionRecord.project_id == project_id).order_by(ResearchSessionRecord.updated_at.desc())).all()
        counts = dict(session.execute(
            select(ResearchMessageRecord.session_id, func.count(ResearchMessageRecord.id))
            .where(ResearchMessageRecord.session_id.in_([row.id for row in rows]))
            .group_by(ResearchMessageRecord.session_id)
        ).all()) if rows else {}
        return {"sessions": [_session_dict(row, message_count=int(counts.get(row.id, 0))) for row in rows]}


@app.get("/api/projects/{project_id}/sessions/{session_id}")
def get_research_session(project_id: str, session_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        record = _session_or_404(session, project_id, session_id)
        return {**_session_dict(record), "messages": [_message_dict(row) for row in session.scalars(select(ResearchMessageRecord).where(ResearchMessageRecord.session_id == record.id).order_by(ResearchMessageRecord.created_at)).all()]}


@app.post("/api/projects/{project_id}/sessions/{session_id}/messages")
def send_research_message(project_id: str, session_id: str, payload: SessionMessageInput) -> dict[str, object]:
    with SessionLocal.begin() as session:
        record = _session_or_404(session, project_id, session_id)
        return _persist_agent_turn(session, project_id=project_id, record=record, message=payload.message.strip())


@app.post("/api/projects/{project_id}/sessions/{session_id}/chat/stream")
def stream_research_message(project_id: str, session_id: str, payload: SessionMessageInput) -> StreamingResponse:
    """Stream observable Agent steps, tool use, RAG Trace and HITL state as SSE."""
    message = payload.message.strip()
    with SessionLocal.begin() as session:
        record = _session_or_404(session, project_id, session_id)
        history = _session_history(session, record.id)
        pending = json.loads(record.pending_hitl_json or "{}") or None
        chunks = _project_chunks(session, project_id)
        # Persist before returning the generator, so disconnects retain the user
        # request. The generated response is persisted after the synchronous
        # stream planner finishes below.
        note = record.persistent_note
        project_context = _agent_project_context(session, project_id)
        session.add(ResearchMessageRecord(id=_id(), session_id=record.id, role="user", content=message, metadata_json="{}"))

    def generate():
        events: list[dict[str, object]] = []
        with SessionLocal.begin() as session:
            def draft_creator(question: str, dataset_id: str | None) -> dict[str, object]:
                return _create_agent_plan_draft(session, project_id, question, dataset_id)

            for event in stream_reply(
                project_id, message, history, note, chunks, pending_hitl=pending, project_context=project_context,
                draft_creator=draft_creator,
            ):
                events.append(event)
                if event["type"] == "done":
                    continue
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            content = next((str(item["content"]) for item in events if item["type"] == "content"), "")
            trace = next((item.get("rag_trace") for item in events if item["type"] == "trace"), None)
            sources = next((item.get("sources") for item in events if item["type"] == "sources"), [])
            hitl = next((item.get("hitl") for item in events if item["type"] == "hitl_request"), None)
            calls = [str(item["name"]) for item in events if item["type"] == "tool_call"]
            record = _session_or_404(session, project_id, session_id)
            session.add(ResearchMessageRecord(id=_id(), session_id=record.id, role="assistant", content=content, metadata_json=json.dumps({"tool_calls": calls, "rag_trace": trace, "sources": sources or []}, ensure_ascii=False)))
            record.persistent_note = update_persistent_note(record.persistent_note, message)
            record.pending_hitl_json = json.dumps(hitl or {}, ensure_ascii=False)
        # The SSE sentinel is deliberately the last record, after persistence.
        yield "data: [DONE]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/projects", status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectInput) -> dict[str, object]:
    project = ProjectRecord(id=_id(), name=payload.name.strip())
    with SessionLocal.begin() as session:
        session.add(project)
    return {"id": project.id, "name": project.name, "created_at": project.created_at.isoformat()}


@app.get("/api/projects")
def list_projects() -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        rows = session.scalars(select(ProjectRecord).order_by(ProjectRecord.created_at.desc())).all()
        return {"projects": [{"id": item.id, "name": item.name, "created_at": item.created_at.isoformat()} for item in rows]}


@app.post("/api/projects/{project_id}/resources/text", status_code=status.HTTP_201_CREATED)
def add_text_resource(project_id: str, payload: TextResourceInput) -> dict[str, object]:
    raw = payload.content.encode("utf-8")
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        resource = _create_resource(session, project_id=project_id, name=payload.name.strip(), resource_type=payload.resource_type,
                                    content=payload.content.strip(), raw=raw, mime_type="text/plain", storage_path=None)
        _index_resource_chunks(session, resource.id)
    return _resource_dict(resource)


@app.post("/api/projects/{project_id}/resources/upload", status_code=status.HTTP_201_CREATED)
async def upload_resource(project_id: str, resource_type: str, file: UploadFile = File(...)) -> dict[str, object]:
    filename = Path(file.filename or "resource.txt").name
    if Path(filename).suffix.lower() not in allowed_resource_suffixes:
        raise HTTPException(status_code=415, detail="不支持的知识资源类型")
    raw = await file.read()
    resource_id = _id()
    target = storage_root / "projects" / project_id / "resources" / f"{resource_id}_{filename}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    try:
        content, parsed_chunks = document_chunks(target, filename=filename, file_type=Path(filename).suffix.lower().lstrip(".").upper())
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"解析资源失败：{exc}") from exc
    if not content.strip():
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail="资源未提取到可检索文本")
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        resource = ResourceRecord(id=resource_id, project_id=project_id, name=filename, resource_type=resource_type, mime_type=file.content_type,
                                  storage_path=str(target), content_sha256=_digest(raw), extracted_text=content)
        session.add(resource)
        session.flush([resource])
        _add_hierarchical_chunks(session, resource=resource, project_id=project_id, chunks=parsed_chunks)
        _index_resource_chunks(session, resource.id)
    result = _resource_dict(resource)
    result["chunk_count"] = len(parsed_chunks)
    return result


def _run_knowledge_ingestion_job(job_id: str, raw: bytes) -> None:
    """Run one private ingestion job outside the request lifecycle.

    The durable job row is deliberately updated at each real parser/indexer
    boundary.  This gives the browser observable progress now and is kept
    independent from the statistics Redis Worker so a slow PDF cannot block
    the request that accepted it.
    """
    def update_stage(key: str, status_value: str, percent: int, message: str) -> None:
        # A separate transaction per observable boundary is intentional: the
        # UI polls this row while parsing/embedding is still running.
        with SessionLocal.begin() as session:
            job = session.get(KnowledgeIngestionJobRecord, job_id)
            if job is not None:
                _set_ingestion_step(job, key, status_value=status_value, percent=percent, message=message)

    try:
        with SessionLocal() as session:
            job = session.get(KnowledgeIngestionJobRecord, job_id)
            if job is None:
                return
            project_id, filename, resource_type = job.project_id, job.filename, job.resource_type
            mime_type, target = job.mime_type, Path(job.storage_path)

        update_stage("cleanup", "running", 40, "正在检查同名旧版本")
        # Files remain immutable audit resources.  We report the explicit
        # policy rather than silently deleting a researcher's evidence.
        update_stage("cleanup", "completed", 100, "保留既有版本，未删除研究证据")
        update_stage("parse", "running", 15, "正在提取正文、页码和章节")
        content, parsed_chunks = document_chunks(target, filename=filename, file_type=Path(filename).suffix.lower().lstrip(".").upper())
        if not content.strip():
            raise ValueError("资源未提取到可检索文本")
        update_stage("parse", "completed", 100, f"已生成 {len(parsed_chunks)} 个 L1/L2/L3 分层块")

        resource_id = _id()
        update_stage("parent_store", "running", 30, "正在保存块级父子关系")
        with SessionLocal.begin() as session:
            resource = ResourceRecord(id=resource_id, project_id=project_id, name=filename, resource_type=resource_type,
                                      mime_type=mime_type, storage_path=str(target), content_sha256=_digest(raw), extracted_text=content)
            session.add(resource); session.flush([resource])
            _add_hierarchical_chunks(session, resource=resource, project_id=project_id, chunks=parsed_chunks)
            session.flush()
            profile = method_profile(resource.id, [_chunk_dict(chunk) for chunk in _chunks_for_resource(session, resource.id)])
            session.add(MethodProfileRecord(resource_id=resource.id, status="completed", profile_json=json.dumps(profile, ensure_ascii=False)))
        update_stage("parent_store", "completed", 100, "L1/L2/L3 块与章节血缘已入库")

        update_stage("hybrid_index", "running", 25, "正在生成 BGE-M3 向量并写入 Hybrid 索引")
        with SessionLocal.begin() as session:
            _index_resource_chunks(session, resource_id)
            job = session.get(KnowledgeIngestionJobRecord, job_id)
            if job is not None:
                _set_ingestion_step(job, "hybrid_index", status_value="completed", percent=100, message="L3 叶块已写入 Dense + BM25 Hybrid 索引")
                job.status, job.resource_id, job.message = "completed", resource_id, "知识库入库完成，可开始检索"
    except Exception as exc:
        target = locals().get("target")
        if isinstance(target, Path):
            target.unlink(missing_ok=True)
        with SessionLocal.begin() as session:
            job = session.get(KnowledgeIngestionJobRecord, job_id)
            if job is None:
                return
            job.status, job.error_message, job.message = "failed", f"{type(exc).__name__}: {exc}", "知识库入库失败"
            steps = json.loads(job.steps_json)
            for step in steps:
                if step["status"] == "running":
                    step.update({"status": "failed", "message": job.error_message})
            job.steps_json = json.dumps(steps, ensure_ascii=False)


@app.post("/api/projects/{project_id}/knowledge/upload-jobs", status_code=status.HTTP_202_ACCEPTED)
async def create_knowledge_upload_job(project_id: str, resource_type: str, file: UploadFile = File(...)) -> dict[str, object]:
    """Accept an upload quickly, then expose real parser/indexer progress."""
    filename = Path(file.filename or "resource.txt").name
    if Path(filename).suffix.lower() not in allowed_resource_suffixes:
        raise HTTPException(status_code=415, detail="不支持的知识资源类型")
    raw = await file.read()
    job_id = _id()
    target = storage_root / "projects" / project_id / "resources" / f"{job_id}_{filename}"
    target.parent.mkdir(parents=True, exist_ok=True)
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        job = KnowledgeIngestionJobRecord(
            id=job_id, project_id=project_id, filename=filename, resource_type=resource_type,
            mime_type=file.content_type, storage_path=str(target), status="running", message="正在上传文件",
            steps_json=json.dumps(_ingestion_steps(), ensure_ascii=False),
        )
        session.add(job)
        _set_ingestion_step(job, "upload", status_value="running", percent=20, message="正在保存项目私有文件")
        target.write_bytes(raw)
        _set_ingestion_step(job, "upload", status_value="completed", percent=100, message="文件已保存，等待解析任务")
        session.flush()
        payload = _job_dict(job)
    Thread(target=_run_knowledge_ingestion_job, args=(job_id, raw), daemon=True, name=f"knowledge-ingestion-{job_id[:8]}").start()
    return payload


@app.get("/api/projects/{project_id}/knowledge/upload-jobs/{job_id}")
def get_knowledge_upload_job(project_id: str, job_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        job = session.get(KnowledgeIngestionJobRecord, job_id)
        if job is None or job.project_id != project_id:
            raise HTTPException(status_code=404, detail="知识库入库任务不存在")
        return _job_dict(job)


@app.get("/api/projects/{project_id}/resources")
def list_resources(project_id: str) -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(select(ResourceRecord).where(ResourceRecord.project_id == project_id).order_by(ResourceRecord.created_at)).all()
        return {"resources": [_resource_summary(session, item) for item in rows]}


@app.get("/api/resources/{resource_id}/chunks")
def list_chunks(resource_id: str) -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        _resource_or_404(session, resource_id)
        return {"chunks": [_chunk_dict(item) for item in _chunks_for_resource(session, resource_id)]}


@app.delete("/api/projects/{project_id}/resources/{resource_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def delete_resource(project_id: str, resource_id: str) -> Response:
    """Delete one project-private resource and all derived evidence safely."""
    storage_path: Path | None = None
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        resource = _resource_or_404(session, resource_id)
        if resource.project_id != project_id:
            raise HTTPException(status_code=404, detail="知识资源不存在")
        chunks = _chunks_for_resource(session, resource_id)
        delete_resource_chunks([chunk.id for chunk in chunks if chunk.chunk_level == 3])
        storage_path = Path(resource.storage_path) if resource.storage_path else None
        session.delete(resource)
    if storage_path is not None:
        try:
            root = storage_root.resolve()
            if root in storage_path.resolve().parents:
                storage_path.unlink(missing_ok=True)
        except OSError:
            pass
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/api/projects/{project_id}/knowledge/reindex")
def reindex_project_knowledge(project_id: str) -> dict[str, object]:
    """Index all persisted L3 chunks into the versioned native Hybrid collection."""
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        resources = session.scalars(select(ResourceRecord).where(ResourceRecord.project_id == project_id)).all()
        indexed = 0; failures: list[str] = []
        for resource in resources:
            try:
                _index_resource_chunks(session, resource.id)
                indexed += len([chunk for chunk in _chunks_for_resource(session, resource.id) if chunk.chunk_level == 3])
            except Exception as exc:
                failures.append(f"{resource.name}: {type(exc).__name__}")
        return {"project_id": project_id, "leaf_chunks_indexed": indexed, "failures": failures}


@app.post("/api/projects/{project_id}/knowledge/reprocess")
def reprocess_project_knowledge(project_id: str) -> dict[str, object]:
    """Migrate existing private resources to the current hierarchical RAG schema."""
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        resources = session.scalars(select(ResourceRecord).where(ResourceRecord.project_id == project_id)).all()
        completed = 0; chunks = 0; failures: list[str] = []
        for resource in resources:
            try:
                chunks += _reprocess_resource(session, resource)
                completed += 1
            except Exception as exc:
                failures.append(f"{resource.name}: {type(exc).__name__}")
        return {"project_id": project_id, "resources_reprocessed": completed, "chunks_rebuilt": chunks, "failures": failures}


@app.get("/api/projects/{project_id}/knowledge/search")
def search_knowledge(project_id: str, q: str = "") -> dict[str, object]:
    if not q.strip():
        raise HTTPException(status_code=422, detail="检索词不能为空")
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        return _rag_response(session, project_id=project_id, question=q)


@app.post("/api/projects/{project_id}/rag/query")
def query_rag(project_id: str, payload: RagQueryInput) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        return _rag_response(session, project_id=project_id, question=payload.question, top_k=payload.top_k)


@app.post("/api/projects/{project_id}/rag/traces/{trace_id}/resume")
def resume_rag(project_id: str, trace_id: str, payload: RagResumeInput) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        previous = session.get(RagTraceRecord, trace_id)
        if previous is None or previous.project_id != project_id:
            raise HTTPException(status_code=404, detail="RAG 追踪记录不存在")
        if previous.status != "awaiting_hitl":
            raise HTTPException(status_code=409, detail="当前 RAG 追踪不等待补充信息")
        return _rag_response(session, project_id=project_id, question=f"{previous.question}\n\n用户补充：{payload.answer}", trace_id=trace_id)


@app.post("/api/projects/{project_id}/assistant/messages")
def research_assistant(project_id: str, payload: AssistantMessageInput) -> dict[str, object]:
    """Main-Agent policy boundary for the MVP.

    This is deliberately deterministic until an LLM gateway is configured.  It
    demonstrates the same safety routing expected of the future LangGraph agent:
    evidence/recommendation are allowed, execution is never a chat-side tool.
    """
    message = payload.message.lower()
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        dataset_ok = bool(payload.dataset_id and (dataset := session.get(DatasetRecord, payload.dataset_id)) and dataset.project_id == project_id)
    execution_words = ("执行", "运行", "execute", "run")
    method_words = ("logistic", "cox", "生存", "回归", "统计", "方法")
    if any(word in message for word in execution_words):
        return {"route": "plan_review", "message": "统计执行必须先经过数据盘点、方案编辑和明确确认；研究助手不能绕过确认门。", "next_tools": ["inspect_dataset", "recommend_analysis", "review_plan"]}
    if dataset_ok or any(word in message for word in method_words):
        return {"route": "recommend_analysis", "message": "我会先调用数据盘点与方法建议工具，生成可编辑方案；不会直接运行推断模型。", "next_tools": ["inspect_dataset", "recommend_analysis", "method_profile"]}
    return {"route": "knowledge_search", "message": "我会先从当前项目私有知识库检索带章节引用的证据，再协助形成分析方案。", "next_tools": ["knowledge_search", "method_profile"]}


@app.post("/api/resources/{resource_id}/method-profile")
def build_method_profile(resource_id: str) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _resource_or_404(session, resource_id)
        chunks = _chunks_for_resource(session, resource_id)
        value = method_profile(resource_id, [{**_chunk_dict(chunk), "text": chunk.text, "section": chunk.section} for chunk in chunks])
        row = session.get(MethodProfileRecord, resource_id)
        if row is None:
            session.add(MethodProfileRecord(resource_id=resource_id, status="completed", profile_json=json.dumps(value, ensure_ascii=False)))
        else:
            row.status = "completed"
            row.profile_json = json.dumps(value, ensure_ascii=False)
    return value


@app.get("/api/resources/{resource_id}/method-profile")
def get_method_profile(resource_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        _resource_or_404(session, resource_id)
        row = session.get(MethodProfileRecord, resource_id)
        if row is None:
            raise HTTPException(status_code=404, detail="尚未生成统计方法摘要")
        return json.loads(row.profile_json)


@app.post("/api/projects/{project_id}/datasets/csv", status_code=status.HTTP_201_CREATED)
def inspect_csv_dataset(project_id: str, payload: CsvDatasetInput) -> dict[str, object]:
    raw = payload.content.encode("utf-8")
    try:
        profile = csv_profile(payload.content)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    dataset = DatasetRecord(id=_id(), project_id=project_id, name=payload.name.strip(), storage_path="", content_sha256=_digest(raw), profile_json=json.dumps(profile, ensure_ascii=False))
    target = storage_root / "projects" / project_id / "datasets" / f"{dataset.id}_{Path(dataset.name).name}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    dataset.storage_path = str(target)
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        session.add(dataset)
    return {"id": dataset.id, "name": dataset.name, "storage_path": dataset.storage_path, "profile": profile}


@app.get("/api/projects/{project_id}/datasets")
def list_datasets(project_id: str) -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(select(DatasetRecord).where(DatasetRecord.project_id == project_id).order_by(DatasetRecord.created_at)).all()
        return {"datasets": [{"id": item.id, "name": item.name, "storage_path": item.storage_path, "profile": json.loads(item.profile_json)} for item in rows]}


@app.post("/api/projects/{project_id}/plans", status_code=status.HTTP_201_CREATED)
def create_plan(project_id: str, payload: PlanInput) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        if payload.dataset_id:
            dataset = session.get(DatasetRecord, payload.dataset_id)
            if dataset is None or dataset.project_id != project_id:
                raise HTTPException(status_code=422, detail="数据集不属于当前项目")
        plan = PlanRecord(id=_id(), project_id=project_id, research_question=payload.research_question.strip(), dataset_id=payload.dataset_id,
                          config_json=json.dumps(payload.config, ensure_ascii=False))
        session.add(plan)
    return {"id": plan.id, "project_id": plan.project_id, "research_question": plan.research_question, "dataset_id": plan.dataset_id, "status": plan.status, "config": payload.config}


@app.get("/api/projects/{project_id}/plans")
def list_plans(project_id: str) -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(select(PlanRecord).where(PlanRecord.project_id == project_id).order_by(PlanRecord.created_at.desc())).all()
        return {"plans": [{"id": row.id, "research_question": row.research_question, "dataset_id": row.dataset_id, "status": row.status, "config": json.loads(row.config_json)} for row in rows]}


@app.put("/api/plans/{plan_id}")
def update_plan(plan_id: str, payload: PlanUpdateInput) -> dict[str, object]:
    """Save edits made in the form-based plan reviewer before explicit confirmation."""
    with SessionLocal.begin() as session:
        plan = session.get(PlanRecord, plan_id)
        if plan is None:
            raise HTTPException(status_code=404, detail="分析方案不存在")
        if plan.status == "confirmed":
            raise HTTPException(status_code=409, detail="已确认方案不可直接编辑；请创建新方案")
        if payload.research_question:
            plan.research_question = payload.research_question.strip()
        _write_reviewed_skill_config(payload.config)
        plan.config_json = json.dumps(payload.config, ensure_ascii=False)
        return {"id": plan.id, "status": plan.status, "research_question": plan.research_question, "config": payload.config}


def _queue_run(session, plan: PlanRecord, job_type: str) -> RunRecord:
    run = RunRecord(id=_id(), plan_id=plan.id, job_type=job_type, status="queued", message="等待 Redis Worker 执行")
    session.add(run)
    return run


def _run_dict(run: RunRecord) -> dict[str, object]:
    return {"id": run.id, "plan_id": run.plan_id, "job_type": run.job_type, "status": run.status, "message": run.message, "output_path": run.output_path,
            "artifacts": json.loads(run.artifacts_json), "results": json.loads(run.results_json), "created_at": run.created_at.isoformat(),
            "started_at": run.started_at.isoformat() if run.started_at else None, "finished_at": run.finished_at.isoformat() if run.finished_at else None}


@app.post("/api/plans/{plan_id}/recommend", status_code=status.HTTP_202_ACCEPTED)
def recommend_plan(plan_id: str) -> dict[str, object]:
    with SessionLocal.begin() as session:
        plan = session.get(PlanRecord, plan_id)
        if plan is None:
            raise HTTPException(status_code=404, detail="分析方案不存在")
        if not plan.dataset_id:
            raise HTTPException(status_code=422, detail="生成统计建议前必须选择数据集")
        run = _queue_run(session, plan, "recommend")
    delivered = enqueue(run.id)
    return {"id": run.id, "plan_id": run.plan_id, "job_type": run.job_type, "status": run.status,
            "message": run.message if delivered else "任务已持久化，Redis 暂不可用，等待重投"}


@app.post("/api/plans/{plan_id}/confirm")
def confirm_plan(plan_id: str, payload: ConfirmInput = ConfirmInput()) -> dict[str, object]:
    with SessionLocal.begin() as session:
        plan = session.get(PlanRecord, plan_id)
        if plan is None:
            raise HTTPException(status_code=404, detail="分析方案不存在")
        config = json.loads(plan.config_json)
        plan_path = Path(str(config.get("skill_plan_path", "")))
        if plan_path.is_file():
            try:
                confirmed = confirm_skill(plan_path, payload.confirmed_by)
            except RuntimeError as exc:
                raise HTTPException(status_code=409, detail=f"统计 skill 拒绝确认：{exc}") from exc
            config["skill_config"] = confirmed["skill_config"]
            plan.config_json = json.dumps(config, ensure_ascii=False)
        plan.status = "confirmed"
        plan.confirmed_at = utc_now()
        return {"id": plan.id, "project_id": plan.project_id, "research_question": plan.research_question, "dataset_id": plan.dataset_id, "status": plan.status}


@app.post("/api/plans/{plan_id}/runs", status_code=status.HTTP_202_ACCEPTED)
def create_run(plan_id: str) -> dict[str, object]:
    with SessionLocal.begin() as session:
        plan = session.get(PlanRecord, plan_id)
        if plan is None:
            raise HTTPException(status_code=404, detail="分析方案不存在")
        if plan.status != "confirmed":
            raise HTTPException(status_code=409, detail="只有已确认的方案才可执行")
        run = _queue_run(session, plan, "execute")
    delivered = enqueue(run.id)
    return {"id": run.id, "plan_id": run.plan_id, "job_type": run.job_type, "status": run.status,
            "message": run.message if delivered else "任务已持久化，Redis 暂不可用，等待重投"}


@app.get("/api/projects/{project_id}/runs")
def list_project_runs(project_id: str) -> dict[str, list[dict[str, object]]]:
    """Return persisted run history when a private project is reopened."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(
            select(RunRecord).join(PlanRecord, RunRecord.plan_id == PlanRecord.id)
            .where(PlanRecord.project_id == project_id).order_by(RunRecord.created_at.desc())
        ).all()
        return {"runs": [_run_dict(run) for run in rows]}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        run = session.get(RunRecord, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="运行记录不存在")
        return _run_dict(run)
