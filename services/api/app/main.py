"""MVP API: controlled project, RAG evidence, plan confirmation and run lifecycle."""

from __future__ import annotations

import csv
import os
from dataclasses import asdict, dataclass, field
from io import StringIO
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field


@dataclass
class Project:
    id: str
    name: str


@dataclass
class Resource:
    id: str
    project_id: str
    name: str
    resource_type: str
    content: str


@dataclass
class Plan:
    id: str
    project_id: str
    research_question: str
    status: str = "draft"


@dataclass
class Run:
    id: str
    plan_id: str
    status: str = "queued"
    message: str = "等待受控 Worker 执行"


@dataclass
class MemoryStore:
    """Temporary MVP repository. Replace with SQLAlchemy repositories without changing routes."""

    projects: dict[str, Project] = field(default_factory=dict)
    resources: dict[str, Resource] = field(default_factory=dict)
    plans: dict[str, Plan] = field(default_factory=dict)
    runs: dict[str, Run] = field(default_factory=dict)
    lock: Lock = field(default_factory=Lock)


store = MemoryStore()
storage_root = Path(os.getenv("STORAGE_ROOT", "/tmp/medstatforge"))
app = FastAPI(title="MedStatForge API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ProjectInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class TextResourceInput(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    resource_type: Literal["paper", "guideline", "protocol", "code", "questionnaire", "data_dictionary", "sop", "other"]
    content: str = Field(min_length=1, max_length=200_000)


class PlanInput(BaseModel):
    research_question: str = Field(min_length=5, max_length=5_000)


class CsvDatasetInput(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=2, max_length=5_000_000)


def project_or_404(project_id: str) -> Project:
    project = store.projects.get(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="研究项目不存在")
    return project


@app.get("/health")
def health() -> dict[str, str]:
    return {"service": "medstatforge-api", "status": "ok"}


@app.post("/api/projects", status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectInput) -> dict[str, str]:
    project = Project(id=str(uuid4()), name=payload.name.strip())
    with store.lock:
        store.projects[project.id] = project
    return asdict(project)


@app.post("/api/projects/{project_id}/resources/text", status_code=status.HTTP_201_CREATED)
def add_text_resource(project_id: str, payload: TextResourceInput) -> dict[str, str]:
    project_or_404(project_id)
    resource = Resource(
        id=str(uuid4()),
        project_id=project_id,
        name=payload.name.strip(),
        resource_type=payload.resource_type,
        content=payload.content.strip(),
    )
    with store.lock:
        store.resources[resource.id] = resource
    return {"id": resource.id, "name": resource.name, "resource_type": resource.resource_type}


@app.post("/api/projects/{project_id}/resources/upload", status_code=status.HTTP_201_CREATED)
async def upload_resource(project_id: str, resource_type: str, file: UploadFile = File(...)) -> dict[str, str]:
    """Persist only allowed text-like knowledge assets within their owning project directory."""
    project_or_404(project_id)
    filename = Path(file.filename or "resource.txt").name
    if Path(filename).suffix.lower() not in {".txt", ".md", ".csv", ".py", ".r"}:
        raise HTTPException(status_code=415, detail="MVP 仅支持 txt/md/csv/py/r 资源")
    content = (await file.read()).decode("utf-8", errors="replace")
    target = storage_root / "projects" / project_id / "resources" / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    resource = Resource(id=str(uuid4()), project_id=project_id, name=filename, resource_type=resource_type, content=content)
    with store.lock:
        store.resources[resource.id] = resource
    return {"id": resource.id, "name": filename, "resource_type": resource_type, "storage_path": str(target)}


@app.get("/api/projects/{project_id}/knowledge/search")
def search_knowledge(project_id: str, q: str = "") -> dict[str, list[dict[str, object]]]:
    project_or_404(project_id)
    terms = {term.lower() for term in q.split() if term.strip()}
    if not terms:
        raise HTTPException(status_code=422, detail="检索词不能为空")
    results: list[dict[str, object]] = []
    for resource in store.resources.values():
        if resource.project_id != project_id:
            continue
        text = resource.content.lower()
        score = sum(term in text for term in terms)
        if score:
            results.append(
                {
                    "resource_id": resource.id,
                    "resource_name": resource.name,
                    "resource_type": resource.resource_type,
                    "score": score / len(terms),
                    "excerpt": resource.content[:500],
                    "citation": {"section": "MVP text resource", "page": None},
                }
            )
    results.sort(key=lambda item: (item["score"], item["resource_name"]), reverse=True)
    return {"results": results}


@app.post("/api/resources/{resource_id}/method-profile")
def build_method_profile(resource_id: str) -> dict[str, object]:
    """Deterministic MVP extractor; later the Method Agent enriches the same evidence contract."""
    resource = store.resources.get(resource_id)
    if resource is None:
        raise HTTPException(status_code=404, detail="知识资源不存在")
    keywords = ("regression", "cox", "survival", "imputation", "missing", "mixed", "anova", "logistic")
    methods = []
    for sentence in resource.content.replace("\n", " ").split("."):
        if any(keyword in sentence.lower() for keyword in keywords):
            methods.append({"label": "statistical_method", "excerpt": sentence.strip() + ".", "citation": {"resource_id": resource.id, "section": "extracted"}})
    return {"resource_id": resource.id, "methods": methods, "status": "completed"}


@app.post("/api/projects/{project_id}/datasets/csv", status_code=status.HTTP_201_CREATED)
def inspect_csv_dataset(project_id: str, payload: CsvDatasetInput) -> dict[str, object]:
    """Return aggregated metadata only; raw patient-level rows never enter the profile."""
    project_or_404(project_id)
    reader = csv.DictReader(StringIO(payload.content))
    if not reader.fieldnames:
        raise HTTPException(status_code=422, detail="CSV 必须包含表头")
    rows = list(reader)
    variables = []
    for name in reader.fieldnames:
        missing_n = sum(not (row.get(name) or "").strip() for row in rows)
        variables.append({"name": name, "missing_n": missing_n, "missing_pct": round(missing_n / len(rows) * 100, 2) if rows else 0})
    return {"name": payload.name, "profile": {"rows": len(rows), "columns": len(reader.fieldnames), "variables": variables}}


@app.post("/api/projects/{project_id}/plans", status_code=status.HTTP_201_CREATED)
def create_plan(project_id: str, payload: PlanInput) -> dict[str, str]:
    project_or_404(project_id)
    plan = Plan(id=str(uuid4()), project_id=project_id, research_question=payload.research_question.strip())
    with store.lock:
        store.plans[plan.id] = plan
    return asdict(plan)


@app.post("/api/plans/{plan_id}/confirm")
def confirm_plan(plan_id: str) -> dict[str, str]:
    plan = store.plans.get(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="分析方案不存在")
    plan.status = "confirmed"
    return asdict(plan)


@app.post("/api/plans/{plan_id}/runs", status_code=status.HTTP_202_ACCEPTED)
def create_run(plan_id: str) -> dict[str, str]:
    plan = store.plans.get(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="分析方案不存在")
    if plan.status != "confirmed":
        raise HTTPException(status_code=409, detail="只有已确认的方案才可执行")
    run = Run(id=str(uuid4()), plan_id=plan.id)
    with store.lock:
        store.runs[run.id] = run
    return asdict(run)
