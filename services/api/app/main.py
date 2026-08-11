"""MedStatForge API: private knowledge, evidence profiles and controlled plans."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

import yaml

from fastapi import FastAPI, File, HTTPException, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.database import (
    ChunkRecord, DatasetRecord, MethodProfileRecord, PlanRecord, ProjectRecord,
    ResourceRecord, RunRecord, SessionLocal, init_database, utc_now,
)
from app.document_parser import extract, section_chunks
from app.profiles import csv_profile, method_profile
from app.queueing import enqueue
from app.skill_adapter import confirm as confirm_skill
from app.milvus_store import hybrid_search, index_chunks


storage_root = Path(os.getenv("STORAGE_ROOT", "/tmp/medstatforge"))
allowed_resource_suffixes = {".txt", ".md", ".csv", ".py", ".r", ".pdf", ".docx", ".xlsx"}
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


def _chunk_dict(chunk: ChunkRecord) -> dict[str, object]:
    return {"id": chunk.id, "resource_id": chunk.resource_id, "ordinal": chunk.ordinal, "section": chunk.section, "text": chunk.text, "page_start": chunk.page_start}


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


def _create_resource(session, *, project_id: str, name: str, resource_type: str, content: str, raw: bytes, mime_type: str | None, storage_path: str | None) -> ResourceRecord:
    resource = ResourceRecord(id=_id(), project_id=project_id, name=name, resource_type=resource_type, mime_type=mime_type,
                              storage_path=storage_path, content_sha256=_digest(raw), extracted_text=content)
    session.add(resource)
    # These records have scalar foreign keys rather than ORM relationships;
    # flush the parent explicitly so PostgreSQL can validate every chunk.
    session.flush([resource])
    for ordinal, item in enumerate(section_chunks(content), start=1):
        session.add(ChunkRecord(id=_id(), resource_id=resource.id, project_id=project_id, ordinal=ordinal,
                                section=item["section"], text=item["text"], page_start=None))
    return resource


def _chunks_for_resource(session, resource_id: str) -> list[ChunkRecord]:
    return list(session.scalars(select(ChunkRecord).where(ChunkRecord.resource_id == resource_id).order_by(ChunkRecord.ordinal)))


def _index_resource_chunks(session, resource_id: str) -> None:
    session.flush()
    chunks = _chunks_for_resource(session, resource_id)
    try:
        index_chunks([{"id": item.id, "resource_id": item.resource_id, "project_id": item.project_id, "section": item.section, "text": item.text} for item in chunks])
    except Exception:
        # Search is still safely available through PostgreSQL lexical fallback.
        pass


@app.get("/health")
def health() -> dict[str, str]:
    return {"service": "medstatforge-api", "status": "ok"}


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
        content = extract(target)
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
        for ordinal, item in enumerate(section_chunks(content), start=1):
            session.add(ChunkRecord(id=_id(), resource_id=resource.id, project_id=project_id, ordinal=ordinal,
                                    section=item["section"], text=item["text"], page_start=None))
        _index_resource_chunks(session, resource.id)
    result = _resource_dict(resource)
    result["chunk_count"] = len(section_chunks(content))
    return result


@app.get("/api/projects/{project_id}/resources")
def list_resources(project_id: str) -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(select(ResourceRecord).where(ResourceRecord.project_id == project_id).order_by(ResourceRecord.created_at)).all()
        return {"resources": [_resource_dict(item) for item in rows]}


@app.get("/api/resources/{resource_id}/chunks")
def list_chunks(resource_id: str) -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        _resource_or_404(session, resource_id)
        return {"chunks": [_chunk_dict(item) for item in _chunks_for_resource(session, resource_id)]}


@app.get("/api/projects/{project_id}/knowledge/search")
def search_knowledge(project_id: str, q: str = "") -> dict[str, object]:
    terms = [term.lower() for term in q.split() if term.strip()]
    if not terms:
        raise HTTPException(status_code=422, detail="检索词不能为空")
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        chunks = session.scalars(select(ChunkRecord).where(ChunkRecord.project_id == project_id)).all()
        resources = {row.id: row for row in session.scalars(select(ResourceRecord).where(ResourceRecord.project_id == project_id)).all()}
        source_chunks = [{"id": item.id, "resource_id": item.resource_id, "project_id": item.project_id, "section": item.section, "text": item.text, "page_start": item.page_start} for item in chunks]
        retrieval_mode = "hybrid"
        try:
            ranked_chunks = hybrid_search(project_id, q, source_chunks)
        except Exception:
            retrieval_mode = "lexical_fallback"
            ranked_chunks = []
        results = []
        for chunk in ranked_chunks:
            resource = resources[str(chunk["resource_id"])]
            results.append({"resource_id": resource.id, "resource_name": resource.name, "resource_type": resource.resource_type,
                            "chunk_id": chunk["id"], "score": chunk["score"], "excerpt": str(chunk["text"])[:500],
                            "citation": {"section": chunk["section"], "page": chunk["page_start"]}})
        if retrieval_mode == "lexical_fallback":
            for chunk in chunks:
                score = sum(term in chunk.text.lower() for term in terms) / len(terms)
                if score:
                    resource = resources[chunk.resource_id]
                    results.append({"resource_id": resource.id, "resource_name": resource.name, "resource_type": resource.resource_type,
                                    "chunk_id": chunk.id, "score": score, "excerpt": chunk.text[:500],
                                    "citation": {"section": chunk.section, "page": chunk.page_start}})
        results.sort(key=lambda item: (item["score"], item["resource_name"]), reverse=True)
        return {"retrieval_mode": retrieval_mode, "results": results}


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
