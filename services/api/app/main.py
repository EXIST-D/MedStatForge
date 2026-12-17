"""MedStatForge API: private knowledge, evidence profiles and controlled plans."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from threading import Thread, Event
from contextlib import asynccontextmanager
from typing import Literal
from uuid import uuid4

import yaml

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select

from app.database import (
    ChunkRecord, DatasetFolderRecord, DatasetRecord, MethodProfileRecord, PlanRecord, ProjectRecord, RagTraceRecord,
    KnowledgeIngestionJobRecord, ResearchMessageRecord, ResearchSessionRecord, ResearchWorkflowRecord,
    ResourceRecord, RunRecord, ResultInterpretationRecord, ResultExportRecord, EvidenceMapRecord, ScientificDraftRecord,
    AgentTraceRecord, WorkflowReplayRecord, EvaluationRunRecord, ArtifactVersionRecord,
    MethodSynthesisRecord, ReproductionPlanRecord,
    DataBundleRecord, DataBundleMemberRecord, DataBundleLinkRecord, VariableConceptRecord, BundleValidationReportRecord,
    CompositeAnalysisPlanRecord, CompositePlanItemRecord, CompositeRunRecord, CompositeRunItemRecord,
    MethodRegionRecord, ResourceParseVersionRecord, MethodExtractionCacheRecord,
    EvidenceAssertionRecord,
    ProjectIndexVersionRecord,
    ResourceRelationshipRecord,
    ProjectStateSnapshotRecord,
    MemoryCardRecord, MemoryProposalRecord,
    ImageAssetRecord, ImageEvidenceRecord, ImageEvidenceIndexSyncRecord,
    ImageProcessingOutboxRecord, ImagePrivacyReviewRecord,
    SessionLocal, init_database, utc_now,
)
from app.contracts import (
    AnalysisPlanDraft, BundleValidationReport, CompositeAnalysisPlan, CompositePlanItem, CompositeResultBundle,
    CompositeRunItem, DataBundle, DataBundleLink, DataBundleMember,
    DatasetProfile, MethodProfile, MethodSynthesis, ReproductionPlan, ScientificDraft, ScientificWritingRequirements, VariableConcept,
)
from app.contracts.adapters import dataset_profile_from_legacy, method_profile_from_legacy
from app.document_parser import section_chunks
from app.knowledge_privacy import redact
from app.document_quality import PARSER_VERSION, document_quality, method_region_candidates
from app.document_processing import parse_document_with_quality
from app.dataset_ingestion import (
    DatasetFormatError, GZIP_COMPRESSIBLE_SUFFIXES, SUPPORTED_DATASET_SUFFIXES,
    dataset_format_catalog, normalize_dataset,
)
from app.data_bundles import DataBundleError, audit_data_bundle, canonical_bundle_sha256, validate_bundle_structure
from app.composite_analysis import (
    CompositePlanError, canonical_composite_sha256, composite_contract, topological_items, validate_composite_plan,
)
from app.analysis_module_catalog import (
    ModuleFormError,
    analysis_plan_from_module_form,
    build_skill_config,
    catalog_response,
    normalise_form_submission,
)
from app.profiles import csv_profile, method_profile
from app.queueing import enqueue, enqueue_composite
from app.skill_adapter import confirm as confirm_skill
from app.knowledge_index import active_index_collection, chunk_dict, chunks_for_resource
from app.milvus_store import collection_entity_count, index_chunks
from app.agent_runtime import _tool_search, SPECIALIST_TOOLS, respond as agent_respond, session_title, stream_reply, update_persistent_note
from app.specialist_agents import SpecialistContext, list_specialists, run_specialist
from app.specialist_agents.methodology import run_many as run_methodology_many, synthesize as synthesize_methodology_profiles
from app.method_reproduction import build_bundle_reproduction_plan, build_reproduction_plan
from app.method_extraction import EXTRACTOR_VERSION, extract_method_profile, reduce_field_consensus
from app.evidence_assertions import assertion_dict, persist_assertions
from app.plan_validation import approval_payload, plan_contract_from_record, plan_hash, validate_plan
from app.research_workflow import (
    WorkflowRuntimeContext, initialize_workflow_checkpointing, resume_research_workflow,
    run_research_workflow,
)
from app.artifact_versions import artifact_version_dict, record_artifact_version
from app.model_router import public_model_routes
from app.prompt_registry import prompt_configuration, sync_prompt_definitions
from app.state_service import (
    build_project_state, build_session_state, persist_project_state, project_state_snapshot_dict,
    update_session_state,
)
from app.trace_events import list_events, normalize_event, persist_event, validate_sse_sequence
from app.scientific_outputs import (
    build_evidence_map,
    result_bundle_from_records,
    validate_evidence_map,
    validate_interpretation,
    validate_result_bundle,
    validate_scientific_draft,
    scientific_draft_markdown,
)
from app.result_delivery import (
    DeliveryError,
    build_delivery_export,
    delivery_artifact_dict,
    delivery_artifacts,
    resolve_delivery_artifact,
)
from app.agent_evaluations import (
    GOLDEN_SUITE_VERSION,
    SUITE_VERSION,
    catalog as evaluation_catalog,
    golden_catalog as golden_evaluation_catalog,
    golden_suite_sha256,
    run_agent_regression,
    run_golden_evaluation,
)
from app.rag_evaluations import (
    RAG_GOLDEN_SUITE_VERSION,
    rag_golden_catalog,
    rag_golden_suite_sha256,
    run_rag_golden_evaluation,
)
from app.workflow_replay import replay_workflow_state
from app.memory_system import (
    MemoryConflictError, MemoryDomainError, approve_memory_proposal, create_memory_proposal,
    memory_agent_context, memory_dict, project_memory_graph, proposal_dict, reject_memory_proposal, retrieve_memories, revoke_memory,
)
from app.memory_graph import graph_enabled, requeue_memory_graph
from app.memory_index import requeue_memory_index
from app.multimodal_document import (
    extract_document_image_occurrences, image_evidence_dict, list_resource_images,
    record_multimodal_parse_quality, review_image_privacy, search_image_evidence,
)
from app.trash_service import (
    PERMANENT_CONFIRMATION, TrashConflictError, active_filter,
    is_active, list_trash_entries,
    request_empty_trash, request_purge, restore_object, trash_entry_dict, trash_object,
    trash_retention_days,
)


storage_root = Path(os.getenv("STORAGE_ROOT", "/tmp/medstatforge"))
allowed_resource_suffixes = {".xml", ".nxml", ".txt", ".md", ".csv", ".py", ".r", ".pdf", ".docx", ".pptx", ".xlsx", ".xls", ".html", ".htm", ".png", ".jpg", ".jpeg", ".webp"}
allowed_dataset_suffixes = SUPPORTED_DATASET_SUFFIXES
cors_origins = [item.strip() for item in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if item.strip()]
@asynccontextmanager
async def knowledge_lifespan(application):
    stop = Event()
    def recover():
        import logging
        while not stop.is_set():
            try:
                recover_knowledge_jobs()
            except Exception as exc:
                logging.getLogger(__name__).warning("Knowledge recovery deferred (%s)", type(exc).__name__)
            stop.wait(60)
    thread = Thread(target=recover, daemon=True, name="knowledge-recovery")
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=2)


app = FastAPI(title="MedStatForge API", version="0.2.0", lifespan=knowledge_lifespan)
app.add_middleware(CORSMiddleware, allow_origins=cors_origins, allow_credentials=False, allow_methods=["*"], allow_headers=["*"])
init_database()
with SessionLocal.begin() as _startup_session:
    sync_prompt_definitions(_startup_session)
initialize_workflow_checkpointing()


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
    folder_id: str | None = Field(default=None, max_length=64)


class DatasetFolderInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class DatasetFolderMoveInput(BaseModel):
    folder_id: str | None = Field(default=None, max_length=64)


class TrashMoveInput(BaseModel):
    """Optional researcher note; deleting never accepts source content here."""

    reason: str = Field(default="", max_length=255)


class TrashPurgeInput(BaseModel):
    confirmation: str = Field(min_length=1, max_length=64)
    # Results and long-term-memory cards are derived artifacts, not raw data.
    # Keeping them is deliberate; clearing them requires an explicit choice.
    remove_downstream_artifacts: bool = False


class PlanUpdateInput(BaseModel):
    research_question: str | None = Field(default=None, min_length=5, max_length=5_000)
    config: dict[str, object]


class ModuleFormInput(BaseModel):
    """Whitelisted module-form payload; the server owns Skill YAML generation."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["analysis-module-form/v1"] = "analysis-module-form/v1"
    research: dict[str, object] = Field(default_factory=dict)
    variables: dict[str, object] = Field(default_factory=dict)
    data_handling: dict[str, object] = Field(default_factory=dict)
    dataset_id: str | None = Field(default=None, max_length=64)
    selected_modules: list[str] = Field(min_length=1, max_length=19)
    module_parameters: dict[str, object] = Field(default_factory=dict)


class ResearcherConfirmationInput(BaseModel):
    """A deliberate, hash-bound acknowledgement of one review packet."""

    reviewed_by: str = Field(min_length=1, max_length=120)
    review_packet_hash: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    acknowledged_sections: set[Literal["data_scope", "methods", "risks"]] = Field(min_length=3)
    comment: str = Field(default="", max_length=2_000)


class ExportInput(BaseModel):
    include_runtime: bool = True


class AssistantMessageInput(BaseModel):
    message: str = Field(min_length=2, max_length=10_000)
    dataset_id: str | None = None


class RagQueryInput(BaseModel):
    resource_ids: list[str] | None = Field(default=None, max_length=500)
    question: str = Field(min_length=2, max_length=10_000)
    top_k: int = Field(default=8, ge=1, le=20)


class ImageEvidenceQueryInput(BaseModel):
    query: str = Field(min_length=2, max_length=10_000)
    limit: int = Field(default=8, ge=1, le=30)


class ImagePrivacyReviewInput(BaseModel):
    reviewed_by: str = Field(min_length=1, max_length=120)
    decision: Literal["quarantine", "allow_private_processing", "approve_private_retrieval"]
    comment: str = Field(default="", max_length=2_000)


class RagResumeInput(BaseModel):
    answer: str = Field(min_length=1, max_length=4_000)


class SessionInput(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    message: str | None = Field(default=None, min_length=1, max_length=10_000)


class SessionMessageInput(BaseModel):
    message: str = Field(min_length=1, max_length=10_000)


class SessionStateUpdateInput(BaseModel):
    """Researcher-controlled active selections; workflow ownership stays server-side."""

    selected_resource_ids: list[str] | None = Field(default=None, max_length=24)
    selected_dataset_id: str | None = Field(default=None, max_length=64)
    selected_plan_id: str | None = Field(default=None, max_length=64)


class MemoryStatementInput(BaseModel):
    text: str = Field(min_length=1, max_length=800)
    kind: Literal["workflow_lesson", "method_lesson", "result_lesson", "safety_constraint", "limitation"] = "workflow_lesson"
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


class MemoryEntityInput(BaseModel):
    key: str = Field(min_length=1, max_length=180)
    label: str = Field(min_length=1, max_length=240)
    kind: Literal["profile", "event", "method", "dataset", "outcome", "constraint", "workflow"] = "workflow"
    occurred_at: str | None = Field(default=None, max_length=40)


class MemoryProposalInput(BaseModel):
    """A researcher-authored/Agent-drafted candidate from a completed run."""

    run_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=255)
    summary: str = Field(min_length=1, max_length=2_000)
    statements: list[MemoryStatementInput] = Field(min_length=1, max_length=12)
    entities: list[MemoryEntityInput] = Field(default_factory=list, max_length=24)
    event_at: str | None = Field(default=None, max_length=40)
    created_by: Literal["researcher", "agent_draft"] = "researcher"


class MemoryReviewInput(BaseModel):
    reviewed_by: str = Field(min_length=1, max_length=120)
    comment: str = Field(default="", max_length=2_000)


class MemoryRevokeInput(BaseModel):
    reviewed_by: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=2_000)


class MemorySearchInput(BaseModel):
    query: str = Field(min_length=1, max_length=4_000)
    session_id: str | None = Field(default=None, max_length=64)
    limit: int = Field(default=6, ge=1, le=12)


class WorkflowInput(BaseModel):
    resource_scope: Literal["none", "selected", "all"] | None = None
    message: str = Field(min_length=2, max_length=10_000)
    dataset_id: str | None = None
    resource_ids: list[str] = Field(default_factory=list, max_length=12)
    session_id: str | None = None


class WorkflowResumeInput(BaseModel):
    decision: str = Field(pattern="^(approve|revise|cancel)$")
    comment: str = Field(default="", max_length=2_000)


class MethodSynthesisInput(BaseModel):
    """Private resources to map and reduce; source text never enters this API body."""

    resource_ids: list[str] = Field(min_length=2, max_length=12)
    research_question: str = Field(min_length=2, max_length=5_000)


class ReproductionPlanInput(BaseModel):
    method_synthesis_id: str = Field(min_length=1, max_length=64)
    dataset_id: str | None = Field(default=None, min_length=1, max_length=64)
    data_bundle_id: str | None = Field(default=None, min_length=1, max_length=64)
    research_question: str = Field(min_length=2, max_length=5_000)


class DataBundleInput(BaseModel):
    """Private metadata only; raw data is never accepted through this payload."""

    name: str = Field(min_length=1, max_length=255)
    research_question: str = Field(default="", max_length=5_000)
    members: list[DataBundleMember] = Field(min_length=1, max_length=24)
    links: list[DataBundleLink] = Field(default_factory=list, max_length=48)
    variable_concepts: list[VariableConcept] = Field(default_factory=list, max_length=200)


class DataBundleConfirmationInput(BaseModel):
    reviewed_by: str = Field(min_length=1, max_length=120)
    validation_report_id: str = Field(min_length=1, max_length=64)
    acknowledged_sections: set[Literal["members", "links", "mappings", "risks"]] = Field(
        default_factory=lambda: {"members", "links", "mappings", "risks"}
    )
    comment: str = Field(default="", max_length=2_000)


class CompositePlanInput(BaseModel):
    """Reference-only parent plan. Each child points to an existing PlanRecord."""

    data_bundle_id: str = Field(min_length=1, max_length=64)
    research_question: str = Field(default="", max_length=5_000)
    items: list[CompositePlanItem] = Field(min_length=1, max_length=24)


class CompositePlanConfirmationInput(BaseModel):
    reviewed_by: str = Field(min_length=1, max_length=120)
    composite_plan_hash: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    acknowledged_sections: set[Literal["data_bundle", "child_plans", "dependencies", "risks"]] = Field(min_length=4)
    comment: str = Field(default="", max_length=2_000)


class ScientificWritingInput(BaseModel):
    """The writer receives a completed run, never arbitrary raw input."""

    run_id: str = Field(min_length=1, max_length=64)
    requirements: ScientificWritingRequirements = Field(default_factory=ScientificWritingRequirements)


def _id() -> str:
    return str(uuid4())


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _canonical_digest(payload: dict[str, object]) -> str:
    return _digest(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def _typed_method_profile(row: MethodProfileRecord, *, resource_id: str) -> MethodProfile:
    return method_profile_from_legacy(json.loads(row.profile_json or "{}"), resource_id=resource_id)


def _persist_typed_method_profile(session, resource: ResourceRecord, profile: MethodProfile, *, reason: str) -> MethodProfile:
    """Replace the active per-resource profile while append-versioning its contract.

    ``MethodProfileRecord`` deliberately remains one active profile per private
    resource.  Historical auditability is supplied by the append-only artifact
    index rather than by storing evidence excerpts repeatedly.
    """
    profile = profile.model_copy(update={"profile_id": resource.id, "document_id": resource.id})
    payload = profile.model_dump(mode="json")
    row = session.get(MethodProfileRecord, resource.id)
    if row is None:
        row = MethodProfileRecord(
            resource_id=resource.id, status=profile.extraction_status, profile_json=json.dumps(payload, ensure_ascii=False),
            parse_version_id=profile.parse_version_id, extractor_version=profile.extractor_version,
            prompt_version=profile.prompt_version, model_route=profile.model_route, cache_key=profile.cache_key,
        )
        session.add(row)
    else:
        row.status = profile.extraction_status
        row.profile_json = json.dumps(payload, ensure_ascii=False)
        row.parse_version_id = profile.parse_version_id
        row.extractor_version = profile.extractor_version
        row.prompt_version = profile.prompt_version
        row.model_route = profile.model_route
        row.cache_key = profile.cache_key
    session.flush()
    if profile.cache_key and profile.parse_version_id:
        cache = session.scalar(select(MethodExtractionCacheRecord).where(
            MethodExtractionCacheRecord.project_id == resource.project_id,
            MethodExtractionCacheRecord.cache_key == profile.cache_key,
        ))
        if cache is None:
            session.add(MethodExtractionCacheRecord(
                id=_id(), project_id=resource.project_id, resource_id=resource.id,
                parse_version_id=profile.parse_version_id, cache_key=profile.cache_key,
                profile_sha256=_canonical_digest(payload),
            ))
    _record_method_profile_artifact(session, resource, payload, reason=reason)
    return profile


def _persist_method_synthesis(session, synthesis: MethodSynthesis, *, status_value: str = "completed", reason: str) -> MethodSynthesisRecord:
    payload = synthesis.model_dump(mode="json")
    row = session.get(MethodSynthesisRecord, synthesis.synthesis_id)
    if row is None:
        row = MethodSynthesisRecord(
            id=synthesis.synthesis_id, project_id=synthesis.project_id, research_question=synthesis.research_question,
            resource_ids_json=json.dumps(synthesis.resource_ids, ensure_ascii=False),
            profile_ids_json=json.dumps(synthesis.profile_ids, ensure_ascii=False),
            synthesis_json=json.dumps(payload, ensure_ascii=False),
            input_sha256=_canonical_digest({"resource_ids": synthesis.resource_ids, "profile_ids": synthesis.profile_ids, "research_question": synthesis.research_question}),
            status=status_value,
        )
        session.add(row)
    else:
        if row.project_id != synthesis.project_id:
            raise ValueError("MethodSynthesis 项目范围不一致")
        row.research_question = synthesis.research_question
        row.resource_ids_json = json.dumps(synthesis.resource_ids, ensure_ascii=False)
        row.profile_ids_json = json.dumps(synthesis.profile_ids, ensure_ascii=False)
        row.synthesis_json = json.dumps(payload, ensure_ascii=False)
        row.input_sha256 = _canonical_digest({"resource_ids": synthesis.resource_ids, "profile_ids": synthesis.profile_ids, "research_question": synthesis.research_question})
        row.status = status_value
    session.flush()
    record_artifact_version(
        session, project_id=synthesis.project_id, artifact_type="method_synthesis", artifact_id=synthesis.synthesis_id,
        payload=payload, metadata={"resource_ids": synthesis.resource_ids, "profile_ids": synthesis.profile_ids, "status": status_value},
        reason=reason, schema_version="method-synthesis/v1",
    )
    return row


def _persist_reproduction_plan(session, plan: ReproductionPlan, *, reason: str) -> ReproductionPlanRecord:
    payload = plan.model_dump(mode="json")
    row = session.get(ReproductionPlanRecord, plan.reproduction_plan_id)
    if row is None:
        row = ReproductionPlanRecord(
            id=plan.reproduction_plan_id, project_id=plan.project_id, method_synthesis_id=plan.method_synthesis_id,
            dataset_id=plan.dataset_id, research_question=plan.research_question,
            profile_ids_json=json.dumps(plan.method_profiles, ensure_ascii=False), plan_json=json.dumps(payload, ensure_ascii=False),
            content_sha256=_canonical_digest(payload), status=plan.status,
        )
        session.add(row)
    else:
        if row.project_id != plan.project_id:
            raise ValueError("ReproductionPlan 项目范围不一致")
        row.method_synthesis_id = plan.method_synthesis_id
        row.dataset_id = plan.dataset_id
        row.research_question = plan.research_question
        row.profile_ids_json = json.dumps(plan.method_profiles, ensure_ascii=False)
        row.plan_json = json.dumps(payload, ensure_ascii=False)
        row.content_sha256 = _canonical_digest(payload)
        row.status = plan.status
    session.flush()
    record_artifact_version(
        session, project_id=plan.project_id, artifact_type="reproduction_plan", artifact_id=plan.reproduction_plan_id,
        payload=payload, metadata={"method_synthesis_id": plan.method_synthesis_id, "dataset_id": plan.dataset_id, "status": plan.status},
        reason=reason, schema_version="reproduction-plan/v1",
    )
    return row


def _safe_methodology_observation(run) -> dict[str, object]:
    """Return operational state without returning/persisting RAG excerpts."""
    return {
        "resource_id": getattr(run.output, "document_id", None) if run.output else None,
        "profile_id": getattr(run.output, "profile_id", None) if run.output else None,
        "synthesis_id": getattr(run.output, "synthesis_id", None) if run.output else None,
        "status": "success" if run.result.status == "success" else "partial",
        "summary": run.result.summary,
        "unresolved_questions": run.result.unresolved_questions,
        "task_id": run.task.task_id,
        "model": run.metadata.get("model"),
    }


def _method_synthesis_sources_active(session, row: MethodSynthesisRecord, project_id: str) -> bool:
    """A derived synthesis cannot outlive its project-private source set."""
    try:
        resource_ids = [str(item) for item in json.loads(row.resource_ids_json or "[]")]
    except json.JSONDecodeError:
        return False
    if not resource_ids:
        return False
    rows = list(session.scalars(select(ResourceRecord).where(ResourceRecord.id.in_(resource_ids))))
    return (
        len(rows) == len(set(resource_ids))
        and all(item.project_id == project_id and is_active(item) for item in rows)
    )


def _project_or_404(session, project_id: str) -> ProjectRecord:
    project = session.get(ProjectRecord, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="研究项目不存在")
    return project


def _resource_or_404(session, resource_id: str) -> ResourceRecord:
    resource = session.get(ResourceRecord, resource_id)
    if resource is None or not is_active(resource):
        raise HTTPException(status_code=404, detail="知识资源不存在")
    return resource


def _resource_dict(resource: ResourceRecord) -> dict[str, object]:
    return {"id": resource.id, "project_id": resource.project_id, "name": resource.name, "resource_type": resource.resource_type,
            "mime_type": resource.mime_type, "storage_path": resource.storage_path, "content_sha256": resource.content_sha256,
            "active_parse_version_id": resource.active_parse_version_id,
            "created_at": resource.created_at.isoformat()}


def _resource_summary(session, resource: ResourceRecord) -> dict[str, object]:
    """Expose only durable ingestion metadata for the project library UI."""
    payload = _resource_dict(resource)
    chunks = chunks_for_resource(session, resource.id)
    payload["chunk_counts"] = {
        "l1": sum(1 for item in chunks if item.chunk_level == 1),
        "l2": sum(1 for item in chunks if item.chunk_level == 2),
        "l3": sum(1 for item in chunks if item.chunk_level == 3),
    }
    payload["page_count"] = max((item.page_start or 1 for item in chunks), default=0)
    profile = session.get(MethodProfileRecord, resource.id)
    payload["method_profile_status"] = profile.status if profile and profile.parse_version_id == resource.active_parse_version_id else "not_generated"
    payload["index_status"] = "indexed" if payload["chunk_counts"]["l3"] else "pending"
    image_rows = session.scalars(select(ImageAssetRecord).where(ImageAssetRecord.resource_id == resource.id)).all()
    payload["image_summary"] = {
        "count": len(image_rows),
        "completed": sum(item.processing_status == "completed" for item in image_rows),
        "needs_privacy_review": sum(item.privacy_status == "requires_review" for item in image_rows),
    }
    if resource.active_parse_version_id:
        parse_version = session.get(ResourceParseVersionRecord, resource.active_parse_version_id)
        if parse_version is not None:
            quality = json.loads(parse_version.quality_json or "{}")
            payload["index_status"] = quality.get("index_status", payload["index_status"])
            payload["parse_status"] = parse_version.status
            payload["parse_quality"] = {
                "mean_quality_score": quality.get("mean_quality_score", 0),
                "ocr_status": quality.get("ocr_status", "unknown"),
                "section_link_count": len(quality.get("section_links", [])),
                "ocr_required_pages": quality.get("ocr_required_pages", []),
                "multimodal": quality.get("multimodal", {}),
            }
    return payload


def _record_resource_artifact(session, resource: ResourceRecord) -> None:
    """Version metadata/lineage only; extracted text and chunk bodies stay out."""
    levels = session.execute(
        select(ChunkRecord.chunk_level, func.count(ChunkRecord.id))
        .where(ChunkRecord.resource_id == resource.id)
        .group_by(ChunkRecord.chunk_level)
    ).all()
    record_artifact_version(
        session, project_id=resource.project_id, artifact_type="knowledge_resource", artifact_id=resource.id,
        payload={
            "resource_id": resource.id, "name": resource.name, "resource_type": resource.resource_type,
            "mime_type": resource.mime_type, "content_sha256": resource.content_sha256,
            "chunk_counts": {str(level): int(count) for level, count in levels},
        },
        metadata={"storage_managed": bool(resource.storage_path)}, reason="knowledge_ingested",
    )


def _text_similarity(left: str, right: str) -> float:
    """A bounded duplicate hint; it never makes two private papers one record."""
    def shingles(value: str) -> set[str]:
        compact = "".join(value.lower().split())[:200_000]
        return {compact[index:index + 5] for index in range(max(0, len(compact) - 4))} or ({compact} if compact else set())
    a, b = shingles(left), shingles(right)
    return round(len(a & b) / len(a | b), 4) if a and b else 0.0


def _record_resource_similarity(session, resource: ResourceRecord) -> None:
    """Flag highly similar private resources without deduplicating or merging them."""
    candidates = session.scalars(select(ResourceRecord).where(
        ResourceRecord.project_id == resource.project_id, ResourceRecord.id != resource.id,
    )).all()
    for candidate in candidates:
        score = _text_similarity(resource.extracted_text, candidate.extracted_text)
        if score < 0.92:
            continue
        exists = session.scalar(select(ResourceRelationshipRecord).where(
            ResourceRelationshipRecord.project_id == resource.project_id,
            ResourceRelationshipRecord.source_resource_id == resource.id,
            ResourceRelationshipRecord.target_resource_id == candidate.id,
            ResourceRelationshipRecord.relationship_type == "similar_text",
        ))
        if exists is None:
            session.add(ResourceRelationshipRecord(
                id=_id(), project_id=resource.project_id, source_resource_id=resource.id,
                target_resource_id=candidate.id, relationship_type="similar_text", similarity_score=score,
            ))


def _record_method_profile_artifact(session, resource: ResourceRecord, profile: dict[str, object], *, reason: str) -> None:
    """Version field facts/citations without copying source excerpts into metadata."""
    typed = method_profile_from_legacy(profile, resource_id=resource.id)
    record_artifact_version(
        session, project_id=resource.project_id, artifact_type="method_profile", artifact_id=resource.id,
        payload={
            "resource_id": resource.id, "parse_version_id": typed.parse_version_id,
            "extractor_version": typed.extractor_version, "prompt_version": typed.prompt_version,
            "model_route": typed.model_route, "cache_key": typed.cache_key,
            "extraction_status": typed.extraction_status,
            "methods": [
                {"method": item.method, "evidence_refs": item.evidence_refs, "packages": item.packages}
                for item in typed.statistical_methods
            ],
            "fields": [
                {"field": item.field, "value": item.value, "status": item.status,
                 "confidence": item.confidence, "evidence_refs": item.evidence_refs}
                for item in typed.fields
            ],
            "unavailable_information": typed.unavailable_information,
        }, metadata={"resource_name": resource.name}, reason=reason, schema_version="method-profile/v2",
    )


def _record_dataset_artifacts(session, dataset: DatasetRecord, profile: dict[str, object], *, reason: str) -> None:
    record_artifact_version(
        session, project_id=dataset.project_id, artifact_type="dataset", artifact_id=dataset.id,
        payload={"dataset_id": dataset.id, "name": dataset.name, "content_sha256": dataset.content_sha256,
                 "storage_managed": bool(dataset.storage_path), "folder_id": dataset.folder_id},
        metadata={
            "source_format": str(profile.get("source_format") or "csv"),
            "source_name": profile.get("source_name"),
            "normalized_media_type": "text/csv",
        }, reason=reason,
    )
    record_artifact_version(
        session, project_id=dataset.project_id, artifact_type="dataset_profile", artifact_id=dataset.id,
        payload={"dataset_id": dataset.id, "content_sha256": dataset.content_sha256,
                 "profile": dataset_profile_from_legacy(profile, dataset_id=dataset.id, sha256=dataset.content_sha256).model_dump(mode="json")},
        metadata={"dataset_name": dataset.name}, reason=reason, schema_version="dataset-profile/v1",
    )


def _dataset_folder_or_404(session, project_id: str, folder_id: str) -> DatasetFolderRecord:
    folder = session.get(DatasetFolderRecord, folder_id)
    if folder is None or folder.project_id != project_id or not is_active(folder):
        raise HTTPException(status_code=404, detail="数据文件夹不存在")
    return folder


def _dataset_folder_name(value: str) -> str:
    name = value.strip()
    if not name:
        raise HTTPException(status_code=422, detail="文件夹名称不能为空")
    return name


def _dataset_folder_dict(folder: DatasetFolderRecord, dataset_count: int = 0) -> dict[str, object]:
    return {
        "id": folder.id,
        "project_id": folder.project_id,
        "name": folder.name,
        "dataset_count": dataset_count,
        "created_at": folder.created_at.isoformat(),
        "updated_at": folder.updated_at.isoformat(),
    }


def _dataset_dict(item: DatasetRecord) -> dict[str, object]:
    profile = json.loads(item.profile_json)
    return {
        "id": item.id,
        "name": item.name,
        "storage_path": item.storage_path,
        "folder_id": item.folder_id,
        # Keep the established upload response contract as well as the nested
        # profile used by the workspace list. Existing clients use these two
        # values to explain how a source was normalized before inspection.
        "source_format": profile.get("source_format"),
        "source_name": profile.get("source_name"),
        "profile": profile,
        "dataset_profile": dataset_profile_from_legacy(profile, dataset_id=item.id, sha256=item.content_sha256).model_dump(mode="json"),
    }


def _record_dataset_folder_artifact(session, folder: DatasetFolderRecord, *, reason: str, state: str = "active") -> None:
    record_artifact_version(
        session,
        project_id=folder.project_id,
        artifact_type="dataset_folder",
        artifact_id=folder.id,
        payload={"folder_id": folder.id, "name": folder.name, "state": state},
        metadata={"state": state},
        reason=reason,
        schema_version="dataset-folder/v1",
    )


def _data_bundle_or_404(session, project_id: str, data_bundle_id: str) -> DataBundleRecord:
    _project_or_404(session, project_id)
    bundle = session.get(DataBundleRecord, data_bundle_id)
    if bundle is None or bundle.project_id != project_id or not is_active(bundle):
        raise HTTPException(status_code=404, detail="数据包不存在")
    return bundle


def _data_bundle_members(session, bundle_id: str) -> list[DataBundleMemberRecord]:
    return list(session.scalars(
        select(DataBundleMemberRecord).where(DataBundleMemberRecord.data_bundle_id == bundle_id)
        .order_by(DataBundleMemberRecord.ordinal, DataBundleMemberRecord.id)
    ))


def _data_bundle_links(session, bundle_id: str) -> list[DataBundleLinkRecord]:
    return list(session.scalars(
        select(DataBundleLinkRecord).where(DataBundleLinkRecord.data_bundle_id == bundle_id)
        .order_by(DataBundleLinkRecord.id)
    ))


def _data_bundle_concepts(session, bundle_id: str) -> list[VariableConceptRecord]:
    return list(session.scalars(
        select(VariableConceptRecord).where(VariableConceptRecord.data_bundle_id == bundle_id)
        .order_by(VariableConceptRecord.name)
    ))


def _bundle_contract_from_records(session, bundle: DataBundleRecord) -> DataBundle:
    members = [DataBundleMember(
        dataset_id=item.dataset_id, role=item.role, label=item.label, ordinal=item.ordinal,
    ) for item in _data_bundle_members(session, bundle.id)]
    links = [DataBundleLink(
        link_id=item.id, left_dataset_id=item.left_dataset_id, right_dataset_id=item.right_dataset_id,
        left_key=item.left_key, right_key=item.right_key, cardinality=item.cardinality,
        join_type=item.join_type, time_alignment=item.time_alignment, notes=item.notes,
    ) for item in _data_bundle_links(session, bundle.id)]
    concepts = [VariableConcept(
        concept_id=item.id, name=item.name, description=item.description,
        bindings=json.loads(item.bindings_json or "[]"),
    ) for item in _data_bundle_concepts(session, bundle.id)]
    return DataBundle(
        data_bundle_id=bundle.id, project_id=bundle.project_id, name=bundle.name,
        research_question=bundle.research_question, status=bundle.status, members=members,
        links=links, variable_concepts=concepts, validation_report_id=bundle.validation_report_id,
        confirmation=json.loads(bundle.confirmation_json or "{}"), content_sha256=bundle.content_sha256,
    )


def _bundle_report_dict(row: BundleValidationReportRecord) -> dict[str, object]:
    payload = BundleValidationReport.model_validate(json.loads(row.report_json or "{}"))
    return {
        **payload.model_dump(mode="json"), "version": row.version,
        "created_at": row.created_at.isoformat(),
    }


def _data_bundle_dict(session, bundle: DataBundleRecord) -> dict[str, object]:
    contract = _bundle_contract_from_records(session, bundle)
    payload = contract.model_dump(mode="json")
    payload["created_at"] = bundle.created_at.isoformat()
    payload["updated_at"] = bundle.updated_at.isoformat()
    if bundle.validation_report_id:
        report = session.get(BundleValidationReportRecord, bundle.validation_report_id)
        if report is not None:
            payload["validation_report"] = _bundle_report_dict(report)
    return payload


def _bundle_profiles_and_paths(session, bundle: DataBundleRecord) -> tuple[dict[str, DatasetProfile], dict[str, Path]]:
    profiles: dict[str, DatasetProfile] = {}
    paths: dict[str, Path] = {}
    for member in _data_bundle_members(session, bundle.id):
        dataset = session.get(DatasetRecord, member.dataset_id)
        if dataset is None or dataset.project_id != bundle.project_id:
            raise DataBundleError("数据包成员已被删除或不属于当前项目")
        if not is_active(dataset):
            raise DataBundleError("数据包引用的数据集已在回收站或已永久清除；请先恢复后再继续")
        profiles[dataset.id] = dataset_profile_from_legacy(
            json.loads(dataset.profile_json or "{}"), dataset_id=dataset.id, sha256=dataset.content_sha256,
        )
        paths[dataset.id] = Path(dataset.storage_path)
    return profiles, paths


def _record_data_bundle_artifact(session, bundle: DataBundleRecord, *, reason: str) -> None:
    contract = _bundle_contract_from_records(session, bundle)
    record_artifact_version(
        session, project_id=bundle.project_id, artifact_type="data_bundle", artifact_id=bundle.id,
        payload={
            "data_bundle_id": contract.data_bundle_id, "name": contract.name,
            "research_question": contract.research_question, "status": contract.status,
            "member_ids": [item.dataset_id for item in contract.members],
            "member_roles": [item.role for item in contract.members],
            "link_ids": [item.link_id for item in contract.links],
            "concept_ids": [item.concept_id for item in contract.variable_concepts],
            "validation_report_id": contract.validation_report_id,
            "content_sha256": contract.content_sha256,
        }, metadata={"member_count": len(contract.members), "link_count": len(contract.links)},
        reason=reason, schema_version="data-bundle/v1",
    )


def _normalise_data_bundle_input(payload: DataBundleInput) -> tuple[list[DataBundleMember], list[DataBundleLink], list[VariableConcept]]:
    members = [item.model_copy(update={"ordinal": index}) for index, item in enumerate(payload.members)]
    links = [item.model_copy(update={"link_id": item.link_id or _id()}) for item in payload.links]
    concepts = [item.model_copy(update={"concept_id": item.concept_id or _id(), "name": item.name.strip()}) for item in payload.variable_concepts]
    return members, links, concepts


def _validate_data_bundle_input(session, project_id: str, *, members: list[DataBundleMember], links: list[DataBundleLink], concepts: list[VariableConcept]) -> None:
    datasets = {item.id: item for item in session.scalars(select(DatasetRecord).where(DatasetRecord.id.in_([member.dataset_id for member in members])))}
    if len(datasets) != len({item.dataset_id for item in members}) or any(item.project_id != project_id for item in datasets.values()):
        raise HTTPException(status_code=422, detail="数据包成员必须全部属于当前项目")
    if any(not is_active(item) for item in datasets.values()):
        raise HTTPException(status_code=422, detail="数据包成员已在回收站；请先恢复数据集")
    profiles = {
        item.id: dataset_profile_from_legacy(json.loads(item.profile_json or "{}"), dataset_id=item.id, sha256=item.content_sha256)
        for item in datasets.values()
    }
    try:
        validate_bundle_structure(members=members, links=links, concepts=concepts, profiles=profiles)
    except DataBundleError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _replace_data_bundle_children(
    session, bundle: DataBundleRecord, *, members: list[DataBundleMember], links: list[DataBundleLink], concepts: list[VariableConcept],
) -> None:
    session.execute(delete(DataBundleMemberRecord).where(DataBundleMemberRecord.data_bundle_id == bundle.id))
    session.execute(delete(DataBundleLinkRecord).where(DataBundleLinkRecord.data_bundle_id == bundle.id))
    session.execute(delete(VariableConceptRecord).where(VariableConceptRecord.data_bundle_id == bundle.id))
    session.add_all([
        DataBundleMemberRecord(id=_id(), data_bundle_id=bundle.id, dataset_id=item.dataset_id, role=item.role, label=item.label, ordinal=item.ordinal)
        for item in members
    ])
    session.add_all([
        DataBundleLinkRecord(
            id=item.link_id, data_bundle_id=bundle.id, left_dataset_id=item.left_dataset_id, right_dataset_id=item.right_dataset_id,
            left_key=item.left_key, right_key=item.right_key, cardinality=item.cardinality, join_type=item.join_type,
            time_alignment=item.time_alignment, notes=item.notes,
        ) for item in links
    ])
    session.add_all([
        VariableConceptRecord(
            id=item.concept_id, data_bundle_id=bundle.id, name=item.name, description=item.description,
            bindings_json=json.dumps([binding.model_dump(mode="json") for binding in item.bindings], ensure_ascii=False),
        ) for item in concepts
    ])
    session.flush()


def _composite_plan_or_404(session, project_id: str, composite_plan_id: str) -> CompositeAnalysisPlanRecord:
    _project_or_404(session, project_id)
    row = session.get(CompositeAnalysisPlanRecord, composite_plan_id)
    if row is None or row.project_id != project_id or not is_active(row):
        raise HTTPException(status_code=404, detail="组合统计方案不存在")
    return row


def _composite_plan_items(session, composite_plan_id: str) -> list[CompositePlanItemRecord]:
    return list(session.scalars(
        select(CompositePlanItemRecord)
        .where(CompositePlanItemRecord.composite_plan_id == composite_plan_id)
        .order_by(CompositePlanItemRecord.ordinal, CompositePlanItemRecord.id)
    ))


def _composite_item_contracts(session, composite_plan_id: str) -> list[CompositePlanItem]:
    return [CompositePlanItem(
        item_id=row.id, analysis_plan_id=row.analysis_plan_id, input_mode=row.input_mode,
        required_roles=json.loads(row.required_roles_json or "[]"),
        depends_on_item_ids=json.loads(row.depends_on_json or "[]"), label=row.label, ordinal=row.ordinal,
    ) for row in _composite_plan_items(session, composite_plan_id)]


def _plan_module_ids(plan: PlanRecord) -> set[str]:
    """Resolve module IDs from the reviewed dynamic form, never from free text."""
    try:
        config = json.loads(plan.config_json or "{}")
    except json.JSONDecodeError:
        return set()
    form = config.get("module_form")
    selected = form.get("selected_modules") if isinstance(form, dict) else config.get("selected_modules")
    return {str(item) for item in selected or [] if isinstance(item, str) and item.strip()}


def _composite_plan_dict(session, row: CompositeAnalysisPlanRecord) -> dict[str, object]:
    contract = composite_contract(
        composite_plan_id=row.id, project_id=row.project_id, data_bundle_id=row.data_bundle_id,
        research_question=row.research_question, status=row.status,
        items=_composite_item_contracts(session, row.id), content_sha256=row.content_sha256,
        confirmation=json.loads(row.confirmation_json or "{}"),
    )
    return {
        **contract.model_dump(mode="json"),
        "created_at": row.created_at.isoformat(), "updated_at": row.updated_at.isoformat(),
    }


def _record_composite_plan_artifact(session, row: CompositeAnalysisPlanRecord, *, reason: str) -> None:
    contract = _composite_plan_dict(session, row)
    record_artifact_version(
        session, project_id=row.project_id, artifact_type="composite_analysis_plan", artifact_id=row.id,
        payload={
            "composite_plan_id": row.id, "data_bundle_id": row.data_bundle_id,
            "research_question": row.research_question, "status": row.status,
            "content_sha256": row.content_sha256,
            "items": [
                {"item_id": item["item_id"], "analysis_plan_id": item["analysis_plan_id"],
                 "input_mode": item["input_mode"], "depends_on_item_ids": item["depends_on_item_ids"]}
                for item in contract["items"]
            ],
        }, metadata={"item_count": len(contract["items"])}, reason=reason,
        schema_version="composite-analysis-plan/v1",
    )


def _composite_run_dict(session, row: CompositeRunRecord) -> dict[str, object]:
    items = list(session.scalars(
        select(CompositeRunItemRecord).where(CompositeRunItemRecord.composite_run_id == row.id)
        .order_by(CompositeRunItemRecord.created_at)
    ))
    plan_items = {item.id: item for item in _composite_plan_items(session, row.composite_plan_id)}
    contract_items = [CompositeRunItem(
        item_id=item.composite_plan_item_id,
        analysis_plan_id=plan_items[item.composite_plan_item_id].analysis_plan_id,
        analysis_run_id=item.analysis_run_id, status=item.status, message=item.message,
    ).model_dump(mode="json") for item in items if item.composite_plan_item_id in plan_items]
    bundle = CompositeResultBundle(
        composite_run_id=row.id, composite_plan_id=row.composite_plan_id, project_id=row.project_id,
        status=row.status, items=contract_items,
        comparability_limitations=json.loads(row.result_json or "{}").get("comparability_limitations", []),
        warnings=json.loads(row.result_json or "{}").get("warnings", []),
    )
    return {**bundle.model_dump(mode="json"), "message": row.message,
            "created_at": row.created_at.isoformat(),
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "finished_at": row.finished_at.isoformat() if row.finished_at else None}


def _ingestion_steps() -> list[dict[str, object]]:
    return [
        {"key": "upload", "label": "上传文件", "percent": 0, "status": "pending", "message": ""},
        {"key": "cleanup", "label": "处理同名旧版本", "percent": 0, "status": "pending", "message": ""},
        {"key": "parse", "label": "解析与三级分块", "percent": 0, "status": "pending", "message": ""},
        {"key": "parent_store", "label": "父级块入库", "percent": 0, "status": "pending", "message": ""},
        {"key": "hybrid_index", "label": "向量化与混合索引", "percent": 0, "status": "pending", "message": ""},
        {"key": "multimodal", "label": "图片证据与隐私检查", "percent": 0, "status": "pending", "message": ""},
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


def _session_or_404(session, project_id: str, session_id: str) -> ResearchSessionRecord:
    record = session.get(ResearchSessionRecord, session_id)
    if record is None or record.project_id != project_id:
        raise HTTPException(status_code=404, detail="研究会话不存在")
    return record


def _session_dict(record: ResearchSessionRecord, *, message_count: int | None = None) -> dict[str, object]:
    return {"id": record.id, "project_id": record.project_id, "title": record.title, "persistent_note": record.persistent_note,
            "current_intent": record.current_intent,
            "pending_hitl": json.loads(record.pending_hitl_json or "{}"), "message_count": message_count,
            "active_workflow_id": record.active_workflow_id, "active_task_id": record.active_task_id,
            "selected_dataset_id": record.selected_dataset_id, "selected_plan_id": record.selected_plan_id,
            "selected_resource_ids": json.loads(record.selected_resource_ids_json or "[]"),
            "selected_memory_ids": json.loads(record.selected_memory_ids_json or "[]"),
            "created_at": record.created_at.isoformat(), "updated_at": record.updated_at.isoformat()}


def _message_dict(record: ResearchMessageRecord) -> dict[str, object]:
    return {"id": record.id, "role": record.role, "content": record.content, "metadata": json.loads(record.metadata_json or "{}"), "created_at": record.created_at.isoformat()}


def _sanitize_trace_events(events: list[dict[str, object]]) -> list[dict[str, object]]:
    """Persist operational events, never model tokens, excerpts or source text."""
    safe: list[dict[str, object]] = []
    for event in events[:200]:
        kind = str(event.get("type") or event.get("event") or "unknown")
        item: dict[str, object] = {"type": kind}
        for key in ("name", "status", "agent", "task_id"):
            if event.get(key) is not None:
                item[key] = str(event[key])[:160]
        step = event.get("step")
        if isinstance(step, dict):
            item["step"] = {key: str(step[key])[:240] for key in ("label", "detail") if step.get(key) is not None}
        safe.append(item)
    return safe


def _trace_dict(record: AgentTraceRecord) -> dict[str, object]:
    return {
        "id": record.id, "project_id": record.project_id, "session_id": record.session_id,
        "workflow_id": record.workflow_id, "trace_kind": record.trace_kind, "status": record.status,
        "events": json.loads(record.events_json or "[]"), "summary": json.loads(record.summary_json or "{}"),
        "created_at": record.created_at.isoformat(),
    }


def _session_history(session, session_id: str) -> list[dict[str, str]]:
    rows = session.scalars(select(ResearchMessageRecord).where(ResearchMessageRecord.session_id == session_id).order_by(ResearchMessageRecord.created_at)).all()
    return [{"role": row.role, "content": row.content} for row in rows]


def _project_chunks(session, project_id: str, resource_ids: list[str] | None = None) -> list[dict[str, object]]:
    """Return only the active parser lineage for each private resource.

    Historical parse versions remain queryable through their audit endpoint but
    must never be mixed into a live RAG candidate set after a reprocess.
    """
    rows = session.scalars(
        select(ChunkRecord)
        .join(ResourceRecord, ResourceRecord.id == ChunkRecord.resource_id)
        .where(
            ChunkRecord.project_id == project_id,
            ResourceRecord.project_id == project_id,
            ChunkRecord.resource_id.in_(resource_ids) if resource_ids is not None else True,
            ResourceRecord.lifecycle_state == "active",
            (ResourceRecord.active_parse_version_id.is_(None))
            | (ChunkRecord.parse_version_id == ResourceRecord.active_parse_version_id),
        )
        .order_by(ChunkRecord.resource_id, ChunkRecord.ordinal)
    ).all()
    return [chunk_dict(item) for item in rows]


def _plan_dict(plan: PlanRecord) -> dict[str, object]:
    payload = {"id": plan.id, "project_id": plan.project_id, "research_question": plan.research_question,
               "dataset_id": plan.dataset_id, "status": plan.status, "config": json.loads(plan.config_json)}
    # Keep the historical response keys while exposing the Phase 1 typed
    # contract to callers that are ready to migrate.
    payload["analysis_plan"] = _plan_contract(plan).model_dump(mode="json")
    payload["validation"] = json.loads(plan.validation_json or "{}")
    payload["approval"] = json.loads(plan.approval_json or "{}")
    payload["plan_hash"] = plan.plan_hash
    payload["approved_hash"] = plan.approved_hash
    return payload


def _plan_contract(plan: PlanRecord) -> AnalysisPlanDraft:
    """Resolve v1 structured plans while preserving legacy form payloads."""
    return plan_contract_from_record(
        plan_id=plan.id,
        project_id=plan.project_id,
        research_question=plan.research_question,
        dataset_id=plan.dataset_id,
        status=plan.status,
        config_json=plan.config_json,
    )


def _validate_plan_record(session, plan: PlanRecord):
    contract = _plan_contract(plan)
    dataset = session.get(DatasetRecord, plan.dataset_id) if plan.dataset_id else None
    profile = None
    if dataset is not None and dataset.project_id == plan.project_id and is_active(dataset):
        profile = dataset_profile_from_legacy(json.loads(dataset.profile_json), dataset_id=dataset.id, sha256=dataset.content_sha256)
    return contract, validate_plan(contract, profile)


def _validated_result_bundle_or_error(session, project_id: str, run_id: str):
    """Resolve a completed project-owned run at the Phase 5 safety boundary."""
    _project_or_404(session, project_id)
    run = session.get(RunRecord, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="运行记录不存在")
    plan = session.get(PlanRecord, run.plan_id)
    # Do not disclose whether a foreign project's run exists.
    if plan is None or plan.project_id != project_id or not is_active(plan):
        raise HTTPException(status_code=404, detail="运行记录不存在")
    dataset = session.get(DatasetRecord, plan.dataset_id) if plan.dataset_id else None
    if dataset is not None and not is_active(dataset):
        raise HTTPException(status_code=404, detail="运行记录不存在")
    analysis_plan = _plan_contract(plan)
    bundle, quality = result_bundle_from_records(run, plan, dataset, analysis_plan)
    contract_quality = validate_result_bundle(bundle)
    errors = quality.errors + contract_quality.errors
    warnings = quality.warnings + contract_quality.warnings
    if errors:
        raise HTTPException(
            status_code=409,
            detail={"message": "运行未满足结果解释安全门", "errors": errors, "warnings": warnings},
        )
    return run, plan, analysis_plan, bundle, quality.model_copy(update={"warnings": warnings})


def _project_plan_or_404(session, project_id: str, plan_id: str) -> PlanRecord:
    _project_or_404(session, project_id)
    plan = session.get(PlanRecord, plan_id)
    if plan is None or plan.project_id != project_id or not is_active(plan):
        # Keep the local single-user deployment project-scoped today and avoid
        # disclosing whether a different project owns the requested plan.
        raise HTTPException(status_code=404, detail="分析方案不存在")
    return plan


def _review_packet(session, project_id: str, plan: PlanRecord) -> dict[str, object]:
    """Build the exact, reference-only payload a researcher must acknowledge."""
    contract, validation = _validate_plan_record(session, plan)
    dataset = session.get(DatasetRecord, plan.dataset_id) if plan.dataset_id else None
    profile = dataset_profile_from_legacy(
        json.loads(dataset.profile_json), dataset_id=dataset.id, sha256=dataset.content_sha256,
    ) if dataset is not None and dataset.project_id == project_id else None
    approval = approval_payload(contract, validation)
    data_scope: dict[str, object] = {
        "dataset_id": dataset.id if dataset is not None else None,
        "dataset_name": dataset.name if dataset is not None else None,
        "dataset_sha256": dataset.content_sha256 if dataset is not None else None,
        "rows": profile.rows if profile is not None else None,
        "columns": profile.columns if profile is not None else None,
        "variables": [
            {"name": item.name, "semantic_type": item.semantic_type, "missing_rate": item.missing_rate}
            for item in (profile.variables if profile is not None else [])
        ],
    }
    payload: dict[str, object] = {
        "schema_version": "researcher-review-packet/v1",
        "project_id": project_id,
        "plan_id": plan.id,
        "plan_hash": approval.plan_hash,
        "status": "ready_for_researcher_review" if validation.valid else "needs_revision",
        "research_question": plan.research_question,
        "data_scope": data_scope,
        "methods": {
            "analysis_plan": contract.model_dump(mode="json"),
            "executable_modules": approval.executable_modules,
            "summary": approval.summary,
        },
        "risks": {
            "validation_errors": validation.errors,
            "warnings": approval.warnings,
            "critical_decisions": approval.critical_decisions,
        },
        "required_acknowledgements": ["data_scope", "methods", "risks"],
    }
    return {**payload, "review_packet_hash": _canonical_digest(payload)}


def _confirm_reviewed_plan(
    session,
    project_id: str,
    plan: PlanRecord,
    payload: ResearcherConfirmationInput,
) -> dict[str, object]:
    if plan.status == "confirmed":
        raise HTTPException(status_code=409, detail="该方案已确认；如需修改请创建新版本")
    packet = _review_packet(session, project_id, plan)
    if packet["status"] != "ready_for_researcher_review":
        raise HTTPException(status_code=409, detail={"message": "方案未通过确定性校验", "review_packet": packet})
    if payload.review_packet_hash != packet["review_packet_hash"]:
        raise HTTPException(status_code=409, detail="审阅包已过期；请刷新后重新确认")
    required = set(packet["required_acknowledgements"])
    if not required.issubset(payload.acknowledged_sections):
        raise HTTPException(status_code=422, detail="必须确认数据范围、方法与风险后才能执行")
    contract, validation = _validate_plan_record(session, plan)
    approval = approval_payload(contract, validation)
    config = json.loads(plan.config_json)
    plan_path = Path(str(config.get("skill_plan_path", "")))
    if plan_path.is_file():
        allowed_root = (storage_root / "projects" / project_id).resolve()
        if allowed_root not in plan_path.resolve().parents:
            raise HTTPException(status_code=409, detail="统计 Skill 方案路径未通过项目范围校验")
        try:
            confirmed = confirm_skill(plan_path, payload.reviewed_by)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=f"统计 skill 拒绝确认：{exc}") from exc
        config["skill_config"] = confirmed["skill_config"]
        plan.config_json = json.dumps(config, ensure_ascii=False)
    plan.status = "confirmed"
    plan.confirmed_at = utc_now()
    plan.validation_json = json.dumps(validation.model_dump(mode="json"), ensure_ascii=False)
    plan.approval_json = json.dumps({
        **approval.model_dump(mode="json"),
        "schema_version": "researcher-review/v1",
        "review_packet_hash": payload.review_packet_hash,
        "acknowledged_sections": sorted(payload.acknowledged_sections),
        "reviewed_by": payload.reviewed_by,
        "comment": payload.comment,
        "confirmed_at": plan.confirmed_at.isoformat(),
    }, ensure_ascii=False)
    plan.plan_hash = approval.plan_hash
    plan.approved_hash = approval.plan_hash
    record_artifact_version(
        session, project_id=project_id, artifact_type="analysis_plan", artifact_id=plan.id,
        payload=_plan_dict(plan),
        metadata={"source": "researcher_review", "reviewed_by": payload.reviewed_by, "review_packet_hash": payload.review_packet_hash},
        reason="plan_reviewed_and_confirmed",
    )
    persist_project_state(session, project_id, reason="plan_reviewed_and_confirmed")
    return _plan_dict(plan)


def _export_dict(row: ResultExportRecord, *, artifact_version: int | None = None) -> dict[str, object]:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "run_id": row.run_id,
        "status": row.status,
        "filename": row.filename,
        "sha256": row.content_sha256,
        "manifest": json.loads(row.manifest_json or "{}"),
        "artifact_version": artifact_version,
        "created_at": row.created_at.isoformat(),
    }


def _agent_project_context(session, project_id: str) -> dict[str, object]:
    """Build a project-scoped, aggregate-only observation for Agent tools."""
    datasets = session.scalars(select(DatasetRecord).where(
        DatasetRecord.project_id == project_id, active_filter(DatasetRecord),
    )).all()
    folder_names = {
        item.id: item.name
        for item in session.scalars(select(DatasetFolderRecord).where(
            DatasetFolderRecord.project_id == project_id, active_filter(DatasetFolderRecord),
        )).all()
    }
    resources = {item.id: item.name for item in session.scalars(select(ResourceRecord).where(
        ResourceRecord.project_id == project_id, active_filter(ResourceRecord),
    )).all()}
    active_resource_ids = set(resources)
    active_dataset_ids = {item.id for item in datasets}
    profiles = session.scalars(select(MethodProfileRecord).join(ResourceRecord).where(
        ResourceRecord.project_id == project_id, active_filter(ResourceRecord),
    )).all()
    syntheses = session.scalars(
        select(MethodSynthesisRecord).where(MethodSynthesisRecord.project_id == project_id).order_by(MethodSynthesisRecord.updated_at.desc()).limit(12)
    ).all()
    reproduction_plans = session.scalars(
        select(ReproductionPlanRecord).where(ReproductionPlanRecord.project_id == project_id).order_by(ReproductionPlanRecord.updated_at.desc()).limit(12)
    ).all()
    syntheses = [item for item in syntheses if (
        (source_ids := {str(value) for value in json.loads(item.resource_ids_json or "[]")})
        and source_ids.issubset(active_resource_ids)
    )]
    active_synthesis_ids = {item.id for item in syntheses}
    reproduction_plans = [item for item in reproduction_plans if (
        item.dataset_id in active_dataset_ids and item.method_synthesis_id in active_synthesis_ids
    )]
    runs = session.scalars(
        select(RunRecord).join(PlanRecord, RunRecord.plan_id == PlanRecord.id).where(
            PlanRecord.project_id == project_id, active_filter(PlanRecord),
        )
        .order_by(RunRecord.created_at.desc()).limit(12)
    ).all()
    validated_result_bundles: list[dict[str, object]] = []
    approved_plans: dict[str, dict[str, object]] = {}
    active_runs: list[RunRecord] = []
    for run in runs:
        plan = session.get(PlanRecord, run.plan_id)
        if plan is None or not is_active(plan):
            continue
        dataset = session.get(DatasetRecord, plan.dataset_id) if plan.dataset_id else None
        if dataset is not None and not is_active(dataset):
            continue
        active_runs.append(run)
        contract = _plan_contract(plan)
        bundle, quality = result_bundle_from_records(run, plan, dataset, contract)
        if quality.passed and validate_result_bundle(bundle).passed:
            validated_result_bundles.append(bundle.model_dump(mode="json"))
            approved_plans[plan.id] = contract.model_dump(mode="json")
    return {
        "datasets": [{"id": item.id, "name": item.name, "sha256": item.content_sha256, "folder_id": item.folder_id,
                      "folder_name": folder_names.get(item.folder_id or ""), "profile": json.loads(item.profile_json),
                       "dataset_profile": dataset_profile_from_legacy(json.loads(item.profile_json), dataset_id=item.id, sha256=item.content_sha256).model_dump(mode="json")}
                     for item in datasets],
        "method_profiles": [{"resource_id": item.resource_id, "resource_name": resources.get(item.resource_id, "私有资源"),
                             "profile": json.loads(item.profile_json),
                             "method_profile": _typed_method_profile(item, resource_id=item.resource_id).model_dump(mode="json")}
                            for item in profiles],
        "method_syntheses": [MethodSynthesis.model_validate(json.loads(item.synthesis_json)).model_dump(mode="json") for item in syntheses],
        "reproduction_plans": [ReproductionPlan.model_validate(json.loads(item.plan_json)).model_dump(mode="json") for item in reproduction_plans],
        "runs": [_run_dict(item) for item in active_runs],
        "validated_result_bundles": validated_result_bundles,
        "approved_analysis_plans": approved_plans,
    }


def _create_agent_plan_draft(session, project_id: str, research_question: str, dataset_id: str | None) -> dict[str, object]:
    """Persist only a draft; confirmation and execution remain separate endpoints."""
    if dataset_id:
        dataset = session.get(DatasetRecord, dataset_id)
        if dataset is None or dataset.project_id != project_id or not is_active(dataset):
            raise ValueError("指定数据集不属于当前项目")
    plan = PlanRecord(
        id=_id(), project_id=project_id, research_question=research_question.strip()[:5_000], dataset_id=dataset_id,
        config_json=json.dumps({"created_by": "research_agent", "review_state": "needs_human_review"}, ensure_ascii=False),
    )
    session.add(plan)
    session.flush([plan])
    record_artifact_version(
        session, project_id=project_id, artifact_type="analysis_plan", artifact_id=plan.id,
        payload=_plan_dict(plan), metadata={"source": "research_agent"}, reason="agent_plan_draft",
    )
    persist_project_state(session, project_id, reason="agent_plan_draft")
    return _plan_dict(plan)


def _create_agent_method_synthesis(
    session,
    project_id: str,
    resource_ids: list[str],
    research_question: str,
) -> dict[str, object]:
    """Request-scoped Main-Agent tool implementation with server-owned scope."""
    selected = [str(item) for item in resource_ids]
    if len(selected) < 2 or len(selected) > 12 or len(set(selected)) != len(selected):
        raise ValueError("请选择同一项目内 2–12 份不重复的知识资源")
    resources = session.scalars(select(ResourceRecord).where(ResourceRecord.id.in_(selected))).all()
    resource_by_id = {item.id: item for item in resources}
    if len(resource_by_id) != len(selected) or any(item.project_id != project_id or not is_active(item) for item in resources):
        raise ValueError("所选知识资源不属于当前项目")
    profiles = [_extract_active_method_profile(session, resource_by_id[resource_id]) for resource_id in selected]
    context = SpecialistContext(project_id=project_id, question=research_question.strip()[:5_000], chunks=[], project_context={})
    synthesis_run = synthesize_methodology_profiles(context, resource_ids=selected, profiles=profiles)
    if synthesis_run.output is None:
        raise ValueError("未能生成多篇论文方法综合")
    persisted_profiles = profiles
    synthesis = synthesis_run.output.model_copy(update={"profile_ids": [item.profile_id for item in persisted_profiles]})
    _persist_method_synthesis(session, synthesis, reason="agent_method_synthesis")
    persist_project_state(session, project_id, reason="agent_method_synthesis")
    return {
        "method_synthesis": synthesis.model_dump(mode="json"),
        "methodology_runs": [
            {"resource_id": item.document_id, "profile_id": item.profile_id, "status": item.extraction_status,
             "summary": "已按解析版本的方法章节提取", "unresolved_questions": item.unavailable_information}
            for item in persisted_profiles
        ],
    }


def _create_agent_reproduction_plan(
    session,
    project_id: str,
    method_synthesis_id: str,
    dataset_id: str,
    research_question: str,
) -> dict[str, object]:
    """Request-scoped read-only mapping; it cannot create an executable plan."""
    synthesis_row = session.get(MethodSynthesisRecord, method_synthesis_id)
    if synthesis_row is None or synthesis_row.project_id != project_id or not _method_synthesis_sources_active(session, synthesis_row, project_id):
        raise ValueError("指定的多篇论文方法综合不属于当前项目")
    dataset = session.get(DatasetRecord, dataset_id)
    if dataset is None or dataset.project_id != project_id or not is_active(dataset):
        raise ValueError("指定数据集不属于当前项目")
    synthesis = MethodSynthesis.model_validate(json.loads(synthesis_row.synthesis_json))
    resource_ids = [str(item) for item in json.loads(synthesis_row.resource_ids_json or "[]")]
    profiles: list[MethodProfile] = []
    for resource_id in resource_ids:
        resource = session.get(ResourceRecord, resource_id)
        profile_row = session.get(MethodProfileRecord, resource_id)
        if resource is None or resource.project_id != project_id or not is_active(resource) or profile_row is None:
            raise ValueError("综合结果引用的 MethodProfile 已不可用")
        profiles.append(_typed_method_profile(profile_row, resource_id=resource_id))
    dataset_profile = dataset_profile_from_legacy(json.loads(dataset.profile_json), dataset_id=dataset.id, sha256=dataset.content_sha256)
    plan = build_reproduction_plan(
        project_id=project_id, research_question=research_question.strip()[:5_000], dataset=dataset_profile,
        method_synthesis=synthesis, profiles=profiles,
    )
    _persist_reproduction_plan(session, plan, reason="agent_reproduction_plan")
    persist_project_state(session, project_id, reason="agent_reproduction_plan")
    return {"reproduction_plan": plan.model_dump(mode="json")}


def _create_agent_memory_proposal(
    session,
    project_id: str,
    run_id: str,
    title: str,
    summary: str,
    statements: list[dict[str, object]],
    entities: list[dict[str, object]],
    event_at: str | None,
) -> dict[str, object]:
    """Agent write boundary: only a review draft from a completed run.

    The Agent never sees approval/revocation endpoints or any SQL model. This
    closure performs the same source, schema and duplicate gates as the web
    API before returning a displayable draft.
    """
    proposal = create_memory_proposal(
        session, project_id=project_id, run_id=run_id, title=title, summary=summary,
        statements=[dict(item) for item in statements], entities=[dict(item) for item in entities],
        event_at=event_at, created_by="agent_draft", model_metadata={"source": "orchestrator_tool"},
    )
    persist_project_state(session, project_id, reason="agent_memory_proposal")
    return proposal_dict(session, proposal)


def _session_intent(*, tool_calls: list[str], has_rag: bool, has_plan: bool = False) -> str:
    """Convert bounded Agent/Graph observations into a durable route label.

    The session model stores a compact intent rather than a copy of the user
    question or any model reasoning.  This makes session restoration useful
    without creating a competing research-memory source.
    """
    calls = set(tool_calls)
    if "create_method_reproduction_mapping" in calls:
        return "method_reproduction"
    if has_plan or {"create_analysis_plan_draft", "delegate_statistical_planning_agent"} & calls:
        return "analysis_planning"
    if "delegate_methodology_agent" in calls or "summarize_statistical_methods" in calls:
        return "method_extraction"
    if "synthesize_multi_paper_methods" in calls:
        return "method_extraction"
    if "delegate_data_explorer_agent" in calls or "inspect_dataset" in calls:
        return "data_exploration"
    if "delegate_result_interpretation_agent" in calls or "explain_analysis_results" in calls:
        return "result_interpretation"
    if has_rag or "search_knowledge_base" in calls:
        return "rag_qa"
    return "direct_chat"


def _conversation_scope(session, project_id, record):
    """Retain explicit workflow selections for subsequent chat and streaming tools."""
    ids = json.loads(record.selected_resource_ids_json or "[]")
    scoped = bool(record.active_workflow_id or record.selected_dataset_id or ids)
    context = _agent_project_context(session, project_id)
    if not scoped:
        return context, _project_chunks(session, project_id), False
    target = record.selected_dataset_id
    context["datasets"] = [item for item in context["datasets"] if item["id"] == target]
    context["method_profiles"] = [item for item in context["method_profiles"] if item["resource_id"] in ids]
    context["method_syntheses"] = [item for item in context["method_syntheses"] if item.get("resource_ids") and set(item["resource_ids"]).issubset(ids)]
    context["reproduction_plans"] = []
    context["validated_result_bundles"] = [v for v in context["validated_result_bundles"] if v.get("dataset_id") == target]
    context["approved_analysis_plans"] = {k:v for k,v in context["approved_analysis_plans"].items() if v.get("dataset_id")==target}
    context["runs"] = [r for r in context["runs"] if r.get("plan_id") in context["approved_analysis_plans"]]
    return context, _project_chunks(session, project_id, ids) if ids else [], True


def _persist_agent_turn(session, *, project_id: str, record: ResearchSessionRecord, message: str) -> dict[str, object]:
    """Store one natural-language turn and the safe Agent response atomically."""
    history = _session_history(session, record.id)
    pending = json.loads(record.pending_hitl_json or "{}") or None
    session.add(ResearchMessageRecord(id=_id(), session_id=record.id, role="user", content=message, metadata_json="{}"))
    recalled_memories, memory_trace = retrieve_memories(session, project_id=project_id, query=redact(message), session_id=record.id, limit=6)
    project_context, chunks, scoped = _conversation_scope(session, project_id, record)
    project_context["memory_context"] = memory_agent_context(recalled_memories)
    reply = agent_respond(
        project_id, message, history, record.persistent_note, chunks, pending_hitl=pending,
        project_context=project_context, session_id=record.id,
        image_searcher=lambda query, limit: search_image_evidence(
            session, project_id=project_id, query=query, limit=limit,
            resource_ids=json.loads(record.selected_resource_ids_json or "[]") if scoped else None),
        draft_creator=lambda question, dataset_id: _create_agent_plan_draft(session, project_id, question, record.selected_dataset_id if scoped else dataset_id),
        method_synthesis_creator=None if scoped else lambda resource_ids, question: _create_agent_method_synthesis(session, project_id, resource_ids, question),
        reproduction_plan_creator=None if scoped else lambda synthesis_id, dataset_id, question: _create_agent_reproduction_plan(session, project_id, synthesis_id, dataset_id, question),
        memory_proposal_creator=lambda run_id, title, summary, statements, entities, event_at: _create_agent_memory_proposal(
            session, project_id, run_id, title, summary, statements, entities, event_at,
        ),
    )
    metadata = {"tool_calls": reply.tool_calls, "rag_trace": reply.trace, "sources": reply.sources or [],
                "memory_retrieval": memory_trace, "memory_proposal_id": (reply.memory_proposal or {}).get("id")}
    session.add(ResearchMessageRecord(id=_id(), session_id=record.id, role="assistant", content=reply.message, metadata_json=json.dumps(metadata, ensure_ascii=False)))
    trace_events: list[dict[str, object]] = [
        {"type": "memory_retrieval", "status": memory_trace["strategy"], "count": memory_trace["result_count"]},
        *[{"type": "tool_call", "name": item, "status": "completed"} for item in reply.tool_calls],
    ]
    if reply.trace:
        trace_events.append({"type": "rag_trace", "status": str(reply.trace.get("retrieval_status") or "completed")})
    if reply.pending_hitl:
        trace_events.append({"type": "hitl_request", "status": str(reply.pending_hitl.get("route") or "pending")})
    agent_trace = AgentTraceRecord(
        id=_id(), project_id=project_id, session_id=record.id, trace_kind="session_turn", status="completed",
        events_json=json.dumps(_sanitize_trace_events(trace_events), ensure_ascii=False),
        summary_json=json.dumps({"tool_call_count": len(reply.tool_calls), "has_rag_trace": bool(reply.trace), "has_hitl": bool(reply.pending_hitl)}, ensure_ascii=False),
    )
    session.add(agent_trace)
    record_artifact_version(
        session, project_id=project_id, artifact_type="agent_trace", artifact_id=agent_trace.id,
        payload={"trace_id": agent_trace.id, "trace_kind": agent_trace.trace_kind, "status": agent_trace.status,
                 "summary": json.loads(agent_trace.summary_json)},
        metadata={"session_id": record.id}, reason="agent_turn_traced",
    )
    record.persistent_note = update_persistent_note(record.persistent_note, message)
    update_session_state(
        session, record, pending_hitl=reply.pending_hitl or {},
        selected_memory_ids=[item["id"] for item in recalled_memories],
        current_intent=_session_intent(
            tool_calls=reply.tool_calls, has_rag=bool(reply.trace), has_plan=bool(reply.plan_draft),
        ),
    )
    persist_project_state(session, project_id, reason="session_turn")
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


def _create_parse_version(
    session, resource: ResourceRecord, parsed_chunks: list[dict[str, object]], *, quality: dict[str, object] | None = None,
) -> ResourceParseVersionRecord:
    """Start a parser-version lineage before storing its descendant chunks."""
    row = ResourceParseVersionRecord(
        id=_id(), project_id=resource.project_id, resource_id=resource.id, status="completed",
        parser_version=PARSER_VERSION, source_sha256=resource.content_sha256,
        quality_json=json.dumps(quality or document_quality(parsed_chunks), ensure_ascii=False),
    )
    session.add(row)
    session.flush([row])
    resource.active_parse_version_id = row.id
    return row


def _persist_method_regions(session, resource: ResourceRecord, parse_version_id: str) -> None:
    """Store only page/section/chunk references for method extraction routing."""
    chunks = [chunk_dict(item) for item in chunks_for_resource(session, resource.id, parse_version_id=parse_version_id)]
    for candidate in method_region_candidates(chunks):
        session.add(MethodRegionRecord(
            id=_id(), project_id=resource.project_id, resource_id=resource.id, parse_version_id=parse_version_id,
            heading=str(candidate["heading"]), page_start=candidate["page_start"], page_end=candidate["page_end"],
            quality_score=int(candidate["quality_score"]), chunk_ids_json=json.dumps(candidate["chunk_ids"], ensure_ascii=False),
            status=str(candidate["status"]),
        ))
    session.flush()


def _active_method_regions(session, resource: ResourceRecord) -> list[dict[str, object]]:
    if not resource.active_parse_version_id:
        return []
    rows = session.scalars(
        select(MethodRegionRecord).where(MethodRegionRecord.parse_version_id == resource.active_parse_version_id)
        .order_by(MethodRegionRecord.page_start, MethodRegionRecord.heading)
    ).all()
    return [
        {"id": row.id, "heading": row.heading, "page_start": row.page_start, "page_end": row.page_end,
         "quality_score": row.quality_score, "chunk_ids": json.loads(row.chunk_ids_json or "[]"), "status": row.status}
        for row in rows
    ]


def _extract_active_method_profile(session, resource: ResourceRecord) -> MethodProfile:
    """Run/cache a version-bound extraction on high-quality MethodRegions."""
    if not resource.active_parse_version_id:
        raise HTTPException(status_code=409, detail="资源尚未完成可审阅的解析版本")
    regions = _active_method_regions(session, resource)
    chunks = [chunk_dict(chunk) for chunk in chunks_for_resource(session, resource.id)]
    profile = extract_method_profile(
        resource_id=resource.id, parse_version_id=resource.active_parse_version_id,
        chunks=chunks, method_regions=regions,
    )
    existing = session.get(MethodProfileRecord, resource.id)
    if existing is not None and existing.cache_key == profile.cache_key and existing.profile_json:
        cached = _typed_method_profile(existing, resource_id=resource.id)
        has_assertions = session.scalar(select(func.count(EvidenceAssertionRecord.id)).where(
            EvidenceAssertionRecord.resource_id == resource.id,
            EvidenceAssertionRecord.parse_version_id == cached.parse_version_id,
        ))
        if not has_assertions:
            persist_assertions(session, project_id=resource.project_id, profile=cached, chunks=chunks_for_resource(session, resource.id))
            _record_assertion_artifacts(session, resource.project_id, resource.id, cached.parse_version_id, reason="assertions_verified")
        return cached
    persisted = _persist_typed_method_profile(session, resource, profile, reason="method_profile_section_extracted")
    persist_assertions(session, project_id=resource.project_id, profile=persisted, chunks=chunks_for_resource(session, resource.id))
    _record_assertion_artifacts(session, resource.project_id, resource.id, persisted.parse_version_id, reason="assertions_verified")
    return persisted


def _method_profile_presentation(session, resource_id: str, profile: MethodProfile) -> dict[str, object]:
    """Build an on-demand evidence view; excerpts never enter artifact versions."""
    chunk_ids = {ref for method in profile.statistical_methods for ref in method.evidence_refs}
    chunk_ids.update(ref for field in profile.fields for ref in field.evidence_refs)
    chunks = {item.id: item for item in session.scalars(select(ChunkRecord).where(ChunkRecord.id.in_(chunk_ids)))} if chunk_ids else {}
    methods = []
    for method in profile.statistical_methods:
        first = next((chunks[ref] for ref in method.evidence_refs if ref in chunks), None)
        methods.append({
            "label": method.method, "excerpt": first.text[:500] if first is not None else "",
            "citation": {
                "resource_id": resource_id, "chunk_id": first.id if first is not None else None,
                "section": first.section if first is not None else None, "page": first.page_start if first is not None else None,
            },
            "evidence_refs": method.evidence_refs,
        })
    return {"methods": methods, "study_design": profile.study_design, "sample_size": profile.sample_size,
            "missing_data_strategy": profile.missing_data_strategy}


def _record_assertion_artifacts(session, project_id: str, resource_id: str, parse_version_id: str | None, *, reason: str) -> None:
    rows = session.scalars(select(EvidenceAssertionRecord).where(
        EvidenceAssertionRecord.project_id == project_id,
        EvidenceAssertionRecord.resource_id == resource_id,
        EvidenceAssertionRecord.parse_version_id == parse_version_id,
    )).all()
    for row in rows:
        value = assertion_dict(session, row)
        record_artifact_version(
            session, project_id=project_id, artifact_type="evidence_assertion", artifact_id=row.id,
            payload={
                "assertion_id": row.id, "resource_id": resource_id, "parse_version_id": parse_version_id,
                "assertion_type": value["assertion_type"], "subject_field": value["subject_field"],
                "status": value["status"], "confidence": value["confidence"],
                "evidence_links": [
                    {"chunk_id": item["chunk_id"], "stance": item["stance"], "verifier_result": item["verifier_result"]}
                    for item in value["evidence_links"]
                ],
            }, metadata={"scope": value["scope"]}, reason=reason,
            schema_version="evidence-assertion/v1",
        )


def _parse_version_dict(session, row: ResourceParseVersionRecord) -> dict[str, object]:
    regions = session.scalars(
        select(MethodRegionRecord).where(MethodRegionRecord.parse_version_id == row.id)
        .order_by(MethodRegionRecord.page_start, MethodRegionRecord.heading)
    ).all()
    return {
        "id": row.id, "resource_id": row.resource_id, "project_id": row.project_id,
        "status": row.status, "parser_version": row.parser_version, "source_sha256": row.source_sha256,
        "quality": json.loads(row.quality_json or "{}"),
        "method_regions": [
            {
                "id": item.id, "heading": item.heading, "page_start": item.page_start, "page_end": item.page_end,
                "quality_score": item.quality_score, "chunk_ids": json.loads(item.chunk_ids_json or "[]"), "status": item.status,
            } for item in regions
        ],
        "created_at": row.created_at.isoformat(),
    }


def _record_parse_version_artifact(session, resource: ResourceRecord, row: ResourceParseVersionRecord) -> None:
    quality = json.loads(row.quality_json or "{}")
    region_count = int(session.scalar(select(func.count(MethodRegionRecord.id)).where(MethodRegionRecord.parse_version_id == row.id)) or 0)
    record_artifact_version(
        session, project_id=resource.project_id, artifact_type="resource_parse_version", artifact_id=row.id,
        payload={
            "parse_version_id": row.id, "resource_id": resource.id, "status": row.status,
            "parser_version": row.parser_version, "source_sha256": row.source_sha256,
            "page_count": quality.get("page_count", 0), "mean_quality_score": quality.get("mean_quality_score", 0),
            "ocr_required_pages": quality.get("ocr_required_pages", []), "method_region_count": region_count,
        }, metadata={"resource_name": resource.name}, reason="resource_parsed", schema_version="resource-parse-version/v1",
    )


def _add_hierarchical_chunks(
    session,
    *,
    resource: ResourceRecord,
    project_id: str,
    chunks: list[dict[str, object]],
    identities: dict[str, str] | None = None,
    ordinals: dict[str, int] | None = None,
    parse_version_id: str | None = None,
) -> None:
    """Persist every level, replacing parser-local lineage IDs with DB IDs."""
    identities = identities or {str(item["source_chunk_id"]): _id() for item in chunks}
    ordinals = ordinals or {}
    for ordinal, item in enumerate(chunks, start=1):
        source_id = str(item["source_chunk_id"])
        session.add(ChunkRecord(
            id=identities[source_id], resource_id=resource.id, project_id=project_id, ordinal=ordinals.get(source_id, ordinal),
            section=str(item["section"]), text=str(item["text"]), page_start=item.get("page_number"),
            filename=str(item.get("filename", resource.name)), file_type=str(item.get("file_type", "")),
            chunk_level=int(item.get("chunk_level", 3)), chunk_idx=int(item.get("chunk_idx", ordinal - 1)),
            parent_chunk_id=identities.get(str(item.get("parent_chunk_id", "")), ""),
            root_chunk_id=identities.get(str(item.get("root_chunk_id", "")), ""),
            parse_version_id=parse_version_id,
        ))


def _create_resource(session, *, project_id: str, name: str, resource_type: str, content: str, raw: bytes, mime_type: str | None, storage_path: str | None) -> ResourceRecord:
    duplicate = session.scalar(select(ResourceRecord).where(
        ResourceRecord.project_id == project_id, ResourceRecord.content_sha256 == _digest(raw)
    ).limit(1))
    if duplicate is not None:
        raise HTTPException(status_code=409, detail={"message": "相同文件已存在，已保留原有解析与索引制品", "resource_id": duplicate.id})
    name, content = redact(name), redact(content)
    resource = ResourceRecord(id=_id(), project_id=project_id, name=name, resource_type=resource_type, mime_type=mime_type,
                              storage_path=storage_path, content_sha256=_digest(raw), extracted_text=content)
    session.add(resource)
    # These records have scalar foreign keys rather than ORM relationships;
    # flush the parent explicitly so PostgreSQL can validate every chunk.
    session.flush([resource])
    parsed_chunks = section_chunks(content, filename=name, file_type="TEXT", page_number=1)
    parse_version = _create_parse_version(session, resource, parsed_chunks)
    _add_hierarchical_chunks(session, resource=resource, project_id=project_id, chunks=parsed_chunks, parse_version_id=parse_version.id)
    session.flush()
    _persist_method_regions(session, resource, parse_version.id)
    _record_parse_version_artifact(session, resource, parse_version)
    _record_resource_artifact(session, resource)
    _record_resource_similarity(session, resource)
    persist_project_state(session, project_id, reason="knowledge_resource_created")
    return resource


def _record_index_state(session, version_id, error=None):
    row = session.get(ResourceParseVersionRecord, version_id) if version_id else None
    if not row:
        return
    quality = json.loads(row.quality_json)
    quality["index_status"] = "retrying" if error else "indexed"
    quality["index_error"] = type(error).__name__ if error else None
    quality["index_attempts"] = int(quality.get("index_attempts", 0)) + 1 if error else 0
    quality["index_retry_after"] = utc_now().timestamp() + min(3600, 30 * 2 ** min(7, quality["index_attempts"])) if error else 0
    row.quality_json = json.dumps(quality, ensure_ascii=False)


def _index_resource_chunks(session, resource_id: str, *, progress=None) -> None:
    session.flush()
    resource = session.get(ResourceRecord, resource_id)
    chunks = [chunk for chunk in chunks_for_resource(session, resource_id) if chunk.chunk_level == 3]
    if not resource or not chunks:
        return
    try:
        index_chunks([chunk_dict(item) for item in chunks], progress=progress,
                     collection_name=active_index_collection(session, resource.project_id))
    except Exception as exc:
        if os.getenv("MILVUS_ENABLED", "false").lower() == "true":
            _record_index_state(session, resource.active_parse_version_id, exc)
    else:
        _record_index_state(session, resource.active_parse_version_id)


def recover_knowledge_jobs():
    """Replay interrupted text work. A file lock serialises local API processes."""
    with SessionLocal() as session:
        jobs = session.scalars(select(KnowledgeIngestionJobRecord).where(
            KnowledgeIngestionJobRecord.status.in_(["queued", "running"]))).all()
        pending = []
        for job in jobs:
            steps = json.loads(job.steps_json)
            # Migrated jobs without a visual step predate the current recovery protocol.
            # Their old file/ownership mapping must not be assumed on a different host.
            visual = next((s for s in steps if s.get("key") == "multimodal"), None)
            if visual is None or (visual["status"] == "running" and visual["percent"] >= 20):
                continue
            pending.append(job.id)
    for job_id in pending:
        _run_knowledge_ingestion_job(job_id)
    if os.getenv("MILVUS_ENABLED", "false").lower() != "true":
        return
    with SessionLocal() as session:
        versions = session.execute(select(ResourceParseVersionRecord.id, ResourceParseVersionRecord.quality_json)
            .join(ResourceRecord, ResourceRecord.active_parse_version_id == ResourceParseVersionRecord.id)
            .where(ResourceRecord.lifecycle_state == "active",
                   ResourceParseVersionRecord.quality_json.contains('"index_status": "retrying"'))).all()
    for version_id, info in versions:
        if json.loads(info).get("index_retry_after", 0) > utc_now().timestamp():
            continue
        with SessionLocal.begin() as session:
            resource = session.scalar(select(ResourceRecord).where(
                ResourceRecord.lifecycle_state == "active", ResourceRecord.active_parse_version_id == version_id)
                .with_for_update(skip_locked=True))
            if resource:
                _index_resource_chunks(session, resource.id)


def _extract_parse_images(
    session, resource: ResourceRecord, parse_version_id: str, quality: dict[str, object],
    *, job_id: str | None = None,
) -> list[ImageAssetRecord]:
    assets = extract_document_image_occurrences(
        session, resource=resource, parse_version_id=parse_version_id, ingestion_job_id=job_id,
        render_pdf_pages=bool(quality.get("ocr_required_pages")),
    )
    record_multimodal_parse_quality(session, parse_version_id=parse_version_id, assets=assets)
    return assets


def _reprocess_resource(session, resource: ResourceRecord) -> int:
    """Create a new active parser version without deleting prior audit lineage."""
    filename = Path(resource.name).name
    suffix = Path(filename).suffix.lower().lstrip(".").upper() or "TEXT"
    if resource.storage_path and Path(resource.storage_path).is_file():
        content, parsed_chunks, quality = parse_document_with_quality(Path(resource.storage_path), filename=filename, file_type=suffix)
        resource.extracted_text = content
    else:
        parsed_chunks = section_chunks(resource.extracted_text, filename=filename, file_type=suffix, page_number=1)
        quality = document_quality(parsed_chunks)
    parse_version = _create_parse_version(session, resource, parsed_chunks, quality=quality)
    _add_hierarchical_chunks(
        session, resource=resource, project_id=resource.project_id, chunks=parsed_chunks,
        parse_version_id=parse_version.id,
    )
    session.flush()
    _persist_method_regions(session, resource, parse_version.id)
    _extract_active_method_profile(session, resource)
    _record_parse_version_artifact(session, resource, parse_version)
    _extract_parse_images(session, resource, parse_version.id, quality)
    # Historical chunks are retained in PostgreSQL for audit and the live RAG
    # query reconciles returned candidates against this active version.  The
    # deterministic chunk identity means vector upserts replace same-version
    # representations without deleting audit history.
    _index_resource_chunks(session, resource.id)
    return len(parsed_chunks)


def _trace_status(trace: dict[str, object]) -> str:
    route = str(trace.get("retrieval_status", ""))
    return "awaiting_hitl" if route in {"clarify", "scope_select"} else "completed"


def _rag_response(session, *, project_id: str, question: str, top_k: int = 8,
                  trace_id: str | None = None, resource_ids: list[str] | None = None) -> dict[str, object]:
    question = redact(question)
    if resource_ids is not None:
        resource_ids = list(dict.fromkeys(resource_ids))
        live = set(session.scalars(select(ResourceRecord.id).where(
            ResourceRecord.project_id == project_id, ResourceRecord.lifecycle_state == "active",
            ResourceRecord.id.in_(resource_ids))))
        if live != set(resource_ids):
            raise HTTPException(status_code=404, detail="所选文献已不可用，请重新选择")
    chunks = _project_chunks(session, project_id, resource_ids)
    trace, docs = _tool_search(
        project_id, question, chunks, top_k=top_k,
        image_searcher=lambda query, limit: search_image_evidence(
            session, project_id=project_id, query=query, limit=min(limit, 8), resource_ids=resource_ids))
    trace.update(resource_ids=resource_ids, top_k=top_k)
    results = []
    image_ids = []
    for item in docs:
        if item.get("file_type") == "IMAGE_EVIDENCE":
            image_ids.append(str(item["id"]).removeprefix("image-evidence:"))
        is_xml = str(item.get("file_type", "")).upper() in {"XML", "NXML"}
        results.append({
            "resource_id": item["resource_id"], "resource_name": item.get("filename") or "私有资源",
            "resource_type": item.get("file_type") or "unknown", "chunk_id": item["id"],
            "score": item.get("rerank_score", item.get("score", 0)), "excerpt": str(item["text"])[:500],
            "citation": item.get("citation") or {
                "section": item.get("section", "unclassified"), "evidence_type": "document_text",
                "page": None if is_xml else item.get("page_number"),
                "section_number": item.get("page_number") if is_xml else None,
                "parse_version_id": item.get("parse_version_id"),
            },
            "chunk_level": item.get("chunk_level"), "merged_from_children": bool(item.get("merged_from_children")),
        })
    if trace_id:
        row = session.get(RagTraceRecord, trace_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="RAG 追踪记录不存在")
        row.question = question; row.status = _trace_status(trace); row.trace_json = json.dumps(trace, ensure_ascii=False); row.result_chunk_ids_json = json.dumps([item["chunk_id"] for item in results])
    else:
        trace_id = _id(); session.add(RagTraceRecord(id=trace_id, project_id=project_id, question=question, status=_trace_status(trace), trace_json=json.dumps(trace, ensure_ascii=False), result_chunk_ids_json=json.dumps([item["chunk_id"] for item in results])))
    record_artifact_version(
        session, project_id=project_id, artifact_type="rag_trace", artifact_id=trace_id,
        payload={"trace_id": trace_id, "status": _trace_status(trace), "trace": trace,
                 "result_chunk_ids": [item["chunk_id"] for item in results], "image_evidence_ids": image_ids},
        metadata={"retrieval_mode": trace.get("retrieval_mode")}, reason="rag_query",
    )
    persist_project_state(session, project_id, reason="rag_query")
    return {"trace_id": trace_id, "retrieval_mode": trace.get("retrieval_mode", "failed"), "results": results, "trace": trace}


@app.get("/health")
def health() -> dict[str, str]:
    return {"service": "medstatforge-api", "status": "ok"}


@app.get("/api/projects/{project_id}/agent/tools")
def agent_tools(project_id: str) -> dict[str, object]:
    """Expose the safe specialist contracts; confirmation/execution are absent."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
    return {"tools": SPECIALIST_TOOLS, "specialists": list_specialists(), "tool_budget": int(os.getenv("AGENT_MAX_TOOL_CALLS", "3")),
            "safety": "统计方案确认和执行只能经人工审阅端点与 Redis Worker，不能由 Agent tool 调用"}


@app.get("/api/projects/{project_id}/agent/configuration")
def agent_configuration(project_id: str) -> dict[str, object]:
    """Expose reviewed prompt/version and safe model-route metadata, never secrets."""
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        return {
            "project_id": project_id, "prompts": prompt_configuration(session),
            "model_routes": public_model_routes(), "policy": {
                "execution": "plan confirmation and Redis Worker remain outside Agent tools",
                "telemetry": "model inputs, outputs, API keys and patient rows are not persisted in route telemetry",
            },
        }


@app.get("/api/projects/{project_id}/memory/capabilities")
def memory_capabilities(project_id: str) -> dict[str, object]:
    """Expose safety boundaries and projection health without credentials."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
    return {
        "scope": "project_private",
        "source_policy": "only completed analysis runs may create long-memory proposals",
        "review_policy": "Agent may draft a proposal; only a researcher may approve, reject or revoke it",
        "forbidden": ["patient_rows", "raw_dataset", "document_full_text", "unconfirmed_plan", "hidden_reasoning"],
        "graph_projection": {"enabled": graph_enabled(), "layers": ["Source", "Fragment", "Statement", "Entity", "Event"]},
        "retrieval": "Milvus Dense+BM25 when index is ready; otherwise a project-scoped embedding/lexical fallback",
    }


@app.post("/api/projects/{project_id}/memory/proposals", status_code=status.HTTP_201_CREATED)
def create_long_memory_proposal(project_id: str, payload: MemoryProposalInput) -> dict[str, object]:
    """Create an auditable draft; this endpoint cannot approve or execute anything."""
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        try:
            proposal = create_memory_proposal(
                session, project_id=project_id, run_id=payload.run_id, title=payload.title, summary=payload.summary,
                statements=[item.model_dump() for item in payload.statements],
                entities=[item.model_dump(exclude_none=True) for item in payload.entities], event_at=payload.event_at,
                created_by=payload.created_by,
                model_metadata={"source": "agent_tool" if payload.created_by == "agent_draft" else "researcher_ui"},
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except MemoryConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (MemoryDomainError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        persist_project_state(session, project_id, reason="memory_proposal_created")
        return {"proposal": proposal_dict(session, proposal)}


@app.get("/api/projects/{project_id}/memory/proposals")
def list_long_memory_proposals(project_id: str, status_filter: str | None = None, limit: int = 100) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        statement = select(MemoryProposalRecord).where(MemoryProposalRecord.project_id == project_id)
        if status_filter:
            statement = statement.where(MemoryProposalRecord.status == status_filter)
        rows = session.scalars(statement.order_by(MemoryProposalRecord.updated_at.desc()).limit(max(1, min(limit, 200)))).all()
        return {"proposals": [proposal_dict(session, row) for row in rows]}


@app.get("/api/projects/{project_id}/memory/proposals/{proposal_id}")
def get_long_memory_proposal(project_id: str, proposal_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        row = session.get(MemoryProposalRecord, proposal_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="记忆草稿不存在")
        return {"proposal": proposal_dict(session, row)}


@app.post("/api/projects/{project_id}/memory/proposals/{proposal_id}/approve")
def approve_long_memory_proposal(project_id: str, proposal_id: str, payload: MemoryReviewInput) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        try:
            card = approve_memory_proposal(
                session, project_id=project_id, proposal_id=proposal_id, reviewed_by=payload.reviewed_by, comment=payload.comment,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except MemoryConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (MemoryDomainError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        persist_project_state(session, project_id, reason="memory_approved")
        return {"memory": memory_dict(session, card), "next_step": "Neo4j/Milvus 投影由 Worker Outbox 异步同步；批准记忆已可由安全回退检索读取。"}


@app.post("/api/projects/{project_id}/memory/proposals/{proposal_id}/reject")
def reject_long_memory_proposal(project_id: str, proposal_id: str, payload: MemoryReviewInput) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        try:
            proposal = reject_memory_proposal(
                session, project_id=project_id, proposal_id=proposal_id, reviewed_by=payload.reviewed_by, comment=payload.comment,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except MemoryConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        persist_project_state(session, project_id, reason="memory_proposal_rejected")
        return {"proposal": proposal_dict(session, proposal)}


@app.get("/api/projects/{project_id}/memories")
def list_long_memories(project_id: str, include_revoked: bool = False, limit: int = 100) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        statement = select(MemoryCardRecord).where(MemoryCardRecord.project_id == project_id)
        if not include_revoked:
            statement = statement.where(MemoryCardRecord.status == "approved")
        rows = session.scalars(statement.order_by(MemoryCardRecord.updated_at.desc()).limit(max(1, min(limit, 200)))).all()
        return {"memories": [memory_dict(session, row) for row in rows]}


@app.get("/api/projects/{project_id}/memories/{memory_id}")
def get_long_memory(project_id: str, memory_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        row = session.get(MemoryCardRecord, memory_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="长期记忆不存在")
        return {"memory": memory_dict(session, row)}


@app.post("/api/projects/{project_id}/memories/{memory_id}/revoke")
def revoke_long_memory(project_id: str, memory_id: str, payload: MemoryRevokeInput) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        try:
            card = revoke_memory(session, project_id=project_id, memory_id=memory_id, reviewed_by=payload.reviewed_by, reason=payload.reason)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except MemoryConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        persist_project_state(session, project_id, reason="memory_revoked")
        return {"memory": memory_dict(session, card)}


@app.post("/api/projects/{project_id}/memories/search")
def search_long_memories(project_id: str, payload: MemorySearchInput) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        if payload.session_id:
            _session_or_404(session, project_id, payload.session_id)
        try:
            memories, trace = retrieve_memories(
                session, project_id=project_id, query=payload.query, session_id=payload.session_id, limit=payload.limit,
            )
        except MemoryDomainError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if payload.session_id:
            update_session_state(session, _session_or_404(session, project_id, payload.session_id), selected_memory_ids=[item["id"] for item in memories])
        return {"memories": memories, "trace": trace}


@app.get("/api/projects/{project_id}/memory/graph")
def get_long_memory_graph(project_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        return {"graph": project_memory_graph(session, project_id=project_id), "projection_enabled": graph_enabled()}


@app.post("/api/projects/{project_id}/memory/projections/retry")
def retry_long_memory_projections(project_id: str) -> dict[str, object]:
    """Requeue only failed/deferred projection jobs; no memory content is changed."""
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        graph_count = requeue_memory_graph(session, project_id=project_id)
        index_count = requeue_memory_index(session, project_id=project_id)
        return {"queued": {"graph": graph_count, "index": index_count}}


@app.get("/api/projects/{project_id}/state")
def get_project_state(project_id: str) -> dict[str, object]:
    """Read the canonical reference-only aggregate used by Agents and the workbench."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        return {"state": build_project_state(session, project_id).model_dump(mode="json")}


@app.get("/api/projects/{project_id}/state/snapshots")
def list_project_state_snapshots(project_id: str, limit: int = 50) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(
            select(ProjectStateSnapshotRecord).where(ProjectStateSnapshotRecord.project_id == project_id)
            .order_by(ProjectStateSnapshotRecord.revision.desc()).limit(max(1, min(limit, 200)))
        ).all()
        return {"snapshots": [project_state_snapshot_dict(item) for item in rows]}


@app.post("/api/projects/{project_id}/method-syntheses", status_code=status.HTTP_201_CREATED)
def create_method_synthesis(project_id: str, payload: MethodSynthesisInput) -> dict[str, object]:
    """Map private documents in parallel, then reduce their typed MethodProfiles.

    The request accepts resource references only.  Retrieval happens in a
    project-scoped runtime observation and neither chunks nor excerpts are
    persisted in the synthesis artifact or its version index.
    """
    resource_ids = list(payload.resource_ids)
    if len(set(resource_ids)) != len(resource_ids):
        raise HTTPException(status_code=422, detail="资源列表不能重复")
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        resources = session.scalars(select(ResourceRecord).where(ResourceRecord.id.in_(resource_ids))).all()
        resource_by_id = {item.id: item for item in resources}
        if len(resource_by_id) != len(resource_ids) or any(item.project_id != project_id or not is_active(item) for item in resources):
            raise HTTPException(status_code=422, detail="知识资源不属于当前项目")
        persisted_profiles = [_extract_active_method_profile(session, resource_by_id[resource_id]) for resource_id in resource_ids]
        synthesis = synthesize_methodology_profiles(
            SpecialistContext(project_id=project_id, question=payload.research_question.strip(), chunks=[], project_context={}),
            resource_ids=resource_ids, profiles=persisted_profiles,
        ).output
        if synthesis is None:
            raise HTTPException(status_code=422, detail="未能生成多篇论文方法综合")
        synthesis = synthesis.model_copy(update={"profile_ids": [item.profile_id for item in persisted_profiles]})
        _persist_method_synthesis(
            session, synthesis,
            status_value=synthesis.status,
            reason="method_synthesis_created",
        )
        persist_project_state(session, project_id, reason="method_synthesis_created")
    return {
        "method_synthesis": synthesis.model_dump(mode="json"),
        "methodology_runs": [
            {"resource_id": item.document_id, "profile_id": item.profile_id, "status": item.extraction_status,
             "summary": "已按解析版本的方法章节提取", "unresolved_questions": item.unavailable_information,
             "model": item.model_route} for item in persisted_profiles
        ],
        "synthesis_run": {"status": synthesis.status, "summary": "已完成字段级多论文综合"},
    }


@app.get("/api/projects/{project_id}/method-syntheses")
def list_method_syntheses(project_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(
            select(MethodSynthesisRecord).where(MethodSynthesisRecord.project_id == project_id).order_by(MethodSynthesisRecord.updated_at.desc())
        ).all()
        return {"method_syntheses": [
            {"method_synthesis": MethodSynthesis.model_validate(json.loads(item.synthesis_json)).model_dump(mode="json"),
             "status": item.status, "created_at": item.created_at.isoformat(), "updated_at": item.updated_at.isoformat()}
            for item in rows if _method_synthesis_sources_active(session, item, project_id)
        ]}


@app.get("/api/projects/{project_id}/method-syntheses/{synthesis_id}")
def get_method_synthesis(project_id: str, synthesis_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        row = session.get(MethodSynthesisRecord, synthesis_id)
        if row is None or row.project_id != project_id or not _method_synthesis_sources_active(session, row, project_id):
            raise HTTPException(status_code=404, detail="多篇论文方法综合不存在")
        return {
            "method_synthesis": MethodSynthesis.model_validate(json.loads(row.synthesis_json)).model_dump(mode="json"),
            "status": row.status, "created_at": row.created_at.isoformat(), "updated_at": row.updated_at.isoformat(),
        }


@app.post("/api/projects/{project_id}/reproduction-plans", status_code=status.HTTP_201_CREATED)
def create_reproduction_plan(project_id: str, payload: ReproductionPlanInput) -> dict[str, object]:
    """Create a conservative method-to-variable mapping from durable inputs only."""
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        synthesis_row = session.get(MethodSynthesisRecord, payload.method_synthesis_id)
        # Scope is checked before dataset lookup to avoid revealing a foreign
        # synthesis or its project composition.
        if synthesis_row is None or synthesis_row.project_id != project_id or not _method_synthesis_sources_active(session, synthesis_row, project_id):
            raise HTTPException(status_code=404, detail="多篇论文方法综合不存在")
        if bool(payload.dataset_id) == bool(payload.data_bundle_id):
            raise HTTPException(status_code=422, detail="复现映射必须且只能选择一个原子数据集或已审阅的数据包")
        synthesis = MethodSynthesis.model_validate(json.loads(synthesis_row.synthesis_json))
        resource_ids = [str(item) for item in json.loads(synthesis_row.resource_ids_json or "[]")]
        resources = {item.id: item for item in session.scalars(select(ResourceRecord).where(ResourceRecord.id.in_(resource_ids))).all()}
        if len(resources) != len(resource_ids) or any(item.project_id != project_id or not is_active(item) for item in resources.values()):
            raise HTTPException(status_code=409, detail="综合结果引用的知识资源已移入回收站或已不可用")
        profiles: list[MethodProfile] = []
        missing_profiles: list[str] = []
        for resource_id in resource_ids:
            row = session.get(MethodProfileRecord, resource_id)
            if row is None:
                missing_profiles.append(resource_id)
            else:
                profiles.append(_typed_method_profile(row, resource_id=resource_id))
        if missing_profiles:
            raise HTTPException(status_code=409, detail={"message": "综合结果缺少 MethodProfile", "resource_ids": missing_profiles})
        if payload.dataset_id:
            dataset = session.get(DatasetRecord, payload.dataset_id)
            if dataset is None or dataset.project_id != project_id or not is_active(dataset):
                raise HTTPException(status_code=422, detail="数据集不属于当前项目或已移入回收站")
            dataset_profile = dataset_profile_from_legacy(
                json.loads(dataset.profile_json), dataset_id=dataset.id, sha256=dataset.content_sha256,
            )
            plan = build_reproduction_plan(
                project_id=project_id, research_question=payload.research_question.strip(), dataset=dataset_profile,
                method_synthesis=synthesis, profiles=profiles,
            )
        else:
            bundle = _data_bundle_or_404(session, project_id, str(payload.data_bundle_id))
            if bundle.status not in {"reviewed", "locked"}:
                raise HTTPException(status_code=409, detail="数据包必须完成连接审计和人工审阅后才能生成复现映射")
            members = _data_bundle_members(session, bundle.id)
            primary = next((item for item in members if item.role == "primary_analysis"), None)
            if primary is None:
                raise HTTPException(status_code=409, detail="数据包缺少主分析数据集")
            dataset = session.get(DatasetRecord, primary.dataset_id)
            if dataset is None or dataset.project_id != project_id or not is_active(dataset):
                raise HTTPException(status_code=409, detail="数据包主分析数据集已移入回收站")
            # ``bindings_json`` is intentionally stored as portable JSON, so
            # reconstruct safe references from mappings rather than assuming
            # an ORM relationship or exposing source rows.
            concepts = {
                item.name: [
                    f"{str(binding.get('dataset_id') or '')}:{str(binding.get('column') or '')}"
                    for binding in json.loads(item.bindings_json or "[]")
                    if isinstance(binding, dict) and binding.get("dataset_id") and binding.get("column")
                ]
                for item in _data_bundle_concepts(session, bundle.id)
            }
            if not concepts:
                raise HTTPException(status_code=409, detail="数据包尚未定义变量概念映射")
            dataset_profile = dataset_profile_from_legacy(
                json.loads(dataset.profile_json), dataset_id=dataset.id, sha256=dataset.content_sha256,
            )
            plan = build_bundle_reproduction_plan(
                project_id=project_id, research_question=payload.research_question.strip(), data_bundle_id=bundle.id,
                primary_dataset=dataset_profile, concepts=concepts, method_synthesis=synthesis, profiles=profiles,
            )
        _persist_reproduction_plan(session, plan, reason="reproduction_plan_created")
        persist_project_state(session, project_id, reason="reproduction_plan_created")
        return {"reproduction_plan": plan.model_dump(mode="json")}


@app.get("/api/projects/{project_id}/reproduction-plans")
def list_reproduction_plans(project_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(
            select(ReproductionPlanRecord).where(ReproductionPlanRecord.project_id == project_id).order_by(ReproductionPlanRecord.updated_at.desc())
        ).all()
        return {"reproduction_plans": [
            {"reproduction_plan": ReproductionPlan.model_validate(json.loads(item.plan_json)).model_dump(mode="json"),
             "status": item.status, "created_at": item.created_at.isoformat(), "updated_at": item.updated_at.isoformat()}
            for item in rows
            if (dataset := session.get(DatasetRecord, item.dataset_id)) is not None
            and is_active(dataset)
            and (synthesis := session.get(MethodSynthesisRecord, item.method_synthesis_id)) is not None
            and _method_synthesis_sources_active(session, synthesis, project_id)
        ]}


@app.get("/api/projects/{project_id}/reproduction-plans/{reproduction_plan_id}")
def get_reproduction_plan(project_id: str, reproduction_plan_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        row = session.get(ReproductionPlanRecord, reproduction_plan_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="方法复现映射不存在")
        dataset = session.get(DatasetRecord, row.dataset_id)
        synthesis = session.get(MethodSynthesisRecord, row.method_synthesis_id)
        if dataset is None or not is_active(dataset) or synthesis is None or not _method_synthesis_sources_active(session, synthesis, project_id):
            raise HTTPException(status_code=404, detail="方法复现映射的上游来源已移入回收站")
        return {
            "reproduction_plan": ReproductionPlan.model_validate(json.loads(row.plan_json)).model_dump(mode="json"),
            "status": row.status, "created_at": row.created_at.isoformat(), "updated_at": row.updated_at.isoformat(),
        }


@app.post("/api/projects/{project_id}/workflows/research", status_code=status.HTTP_201_CREATED)
def start_research_workflow(project_id: str, payload: WorkflowInput) -> dict[str, object]:
    """Run the Parent Graph and persist only its typed, project-scoped state."""
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        if payload.session_id:
            _session_or_404(session, project_id, payload.session_id)
        if payload.dataset_id:
            dataset = session.get(DatasetRecord, payload.dataset_id)
            if dataset is None or dataset.project_id != project_id or not is_active(dataset):
                raise HTTPException(status_code=422, detail="数据集不属于当前项目")
        scope = payload.resource_scope or ("selected" if payload.resource_ids else "none")
        if (scope == "selected") != bool(payload.resource_ids) or len(set(payload.resource_ids)) != len(payload.resource_ids):
            raise HTTPException(status_code=422, detail="文献范围与勾选项不一致，请重新选择。")
        if scope == "all":
            ids = list(session.scalars(select(ResourceRecord.id).where(
                ResourceRecord.project_id == project_id, active_filter(ResourceRecord)).order_by(ResourceRecord.id)))
            if len(ids) > 12:
                raise HTTPException(status_code=422, detail="本项目超过 12 份文献，请明确选择本次参考的资料。")
            payload.resource_ids = ids
        if payload.resource_ids:
            resources = session.scalars(select(ResourceRecord).where(ResourceRecord.id.in_(payload.resource_ids))).all()
            if len(resources) != len(set(payload.resource_ids)) or any(item.project_id != project_id or not is_active(item) for item in resources):
                raise HTTPException(status_code=422, detail="知识资源不属于当前项目")
        workflow = ResearchWorkflowRecord(
            id=_id(), project_id=project_id, session_id=payload.session_id,
            request_message=payload.message.strip(), status="running",
        )
        session.add(workflow)
        session.flush([workflow])
        if payload.session_id:
            session_record = _session_or_404(session, project_id, payload.session_id)
            session_record.selected_dataset_id = payload.dataset_id
            session_record.selected_plan_id = None
            update_session_state(
                session, session_record, active_workflow_id=workflow.id,
                selected_resource_ids=payload.resource_ids or [], selected_dataset_id=payload.dataset_id,
                current_intent="full_research_workflow",
            )
        chunks = _project_chunks(session, project_id, payload.resource_ids) if payload.resource_ids else []
        project_context = {"datasets": []}
        if payload.dataset_id:
            scoped_profile = dataset_profile_from_legacy(json.loads(dataset.profile_json), dataset_id=dataset.id, sha256=dataset.content_sha256)
            project_context["datasets"].append({"id":dataset.id, "dataset_profile":scoped_profile.model_dump(mode="json")})
        workflow_id = workflow.id

    state = run_research_workflow(
        project_id, payload.message.strip(), WorkflowRuntimeContext(chunks=chunks, project_context=project_context),
        workflow_id=workflow_id, dataset_id=payload.dataset_id, resource_ids=payload.resource_ids,
    )
    with SessionLocal.begin() as session:
        workflow = session.get(ResearchWorkflowRecord, workflow_id)
        if workflow is None:
            raise HTTPException(status_code=404, detail="研究工作流不存在")
        # Persist only typed methodology contracts returned by the parent graph.
        # The graph's RAG evidence/excerpts stay ephemeral and are never copied
        # to artifact rows or the durable workflow state.
        resources = {
            item.id: item for item in session.scalars(
                select(ResourceRecord).where(ResourceRecord.project_id == project_id, active_filter(ResourceRecord))
            ).all()
        }
        for observation in state.get("methodology_runs") or []:
            contract = observation.get("contract") if isinstance(observation, dict) else None
            if not contract:
                continue
            profile = MethodProfile.model_validate(contract)
            resource = resources.get(profile.document_id)
            if resource is not None:
                if profile.parse_version_id != resource.active_parse_version_id:
                    raise HTTPException(status_code=409, detail="文献解析版本已变化，请重新启动研究流程")
                # Keep model suggestions in the workflow. Materialise the canonical resource profile separately.
                _extract_active_method_profile(session, resource)
        synthesis_contract = state.get("method_synthesis")
        if isinstance(synthesis_contract, dict):
            synthesis = MethodSynthesis.model_validate(synthesis_contract)
            if synthesis.project_id != project_id:
                raise HTTPException(status_code=422, detail="工作流方法综合项目范围不一致")
            _persist_method_synthesis(session, synthesis, reason="workflow_method_synthesis")
        reproduction_contract = state.get("reproduction_plan")
        if isinstance(reproduction_contract, dict):
            reproduction = ReproductionPlan.model_validate(reproduction_contract)
            if reproduction.project_id != project_id:
                raise HTTPException(status_code=422, detail="工作流复现映射项目范围不一致")
            _persist_reproduction_plan(session, reproduction, reason="workflow_reproduction_plan")
        plan_id = None
        if state.get("analysis_plan"):
            contract = AnalysisPlanDraft.model_validate(state["analysis_plan"])
            plan_id = contract.plan_id
            plan = PlanRecord(
                id=plan_id, project_id=project_id, research_question=contract.research_question,
                dataset_id=contract.dataset_id,
                config_json=json.dumps({"analysis_plan": contract.model_dump(mode="json"), "workflow_id": workflow_id}, ensure_ascii=False),
                validation_json=json.dumps(state.get("validation") or {}, ensure_ascii=False),
                approval_json=json.dumps(state.get("approval") or {}, ensure_ascii=False),
                plan_hash=(state.get("approval") or {}).get("plan_hash"),
            )
            session.add(plan)
            state["plan_id"] = plan_id
        workflow.route_json = json.dumps(state.get("route") or {}, ensure_ascii=False)
        workflow.state_json = json.dumps(state, ensure_ascii=False)
        workflow.status = str(state.get("status") or "completed")
        record_artifact_version(
            session, project_id=project_id, artifact_type="research_workflow", artifact_id=workflow_id,
            payload={key: value for key, value in state.items() if key not in {"rag"}},
            metadata={"status": workflow.status, "route": (state.get("route") or {}).get("intent")},
            reason="workflow_started",
        )
        if plan_id:
            record_artifact_version(
                session, project_id=project_id, artifact_type="analysis_plan", artifact_id=plan_id,
                payload=_plan_dict(plan), metadata={"source": "research_workflow", "workflow_id": workflow_id},
                reason="workflow_plan_draft",
            )
        session.add(AgentTraceRecord(
            id=_id(), project_id=project_id, workflow_id=workflow_id, trace_kind="research_workflow",
            status=workflow.status,
            events_json=json.dumps(_sanitize_trace_events([
                {"type": "workflow_route", "status": str((state.get("route") or {}).get("intent") or "unknown")},
                {"type": "workflow_completed", "status": workflow.status},
            ]), ensure_ascii=False),
            summary_json=json.dumps({"route": state.get("route") or {}, "has_plan": bool(plan_id)}, ensure_ascii=False),
        ))
        workflow_event = normalize_event(
            {"type": "workflow_completed", "status": workflow.status}, project_id=project_id,
            session_id=workflow.session_id, workflow_id=workflow_id,
        )
        persist_event(session, workflow_event)
        if workflow.session_id:
            session_record = _session_or_404(session, project_id, workflow.session_id)
            hitl = {"kind": "analysis_plan_review", "workflow_id": workflow_id, "plan_id": plan_id} if workflow.status == "awaiting_confirmation" else {}
            update_session_state(session, session_record, active_workflow_id=workflow_id, selected_plan_id=plan_id,
                                 pending_hitl=hitl,
                                 current_intent=str((state.get("route") or {}).get("intent") or "full_research_workflow"))
        persist_project_state(session, project_id, reason="workflow_started")
    return {
        "workflow_id": workflow_id,
        "status": state.get("status"),
        "route": state.get("route"),
        "response": state.get("response"),
        "plan_id": plan_id,
        "validation": state.get("validation") or {},
        "approval": state.get("approval") or {},
    }


@app.post("/api/projects/{project_id}/workflows/{workflow_id}/resume")
def resume_research_workflow_endpoint(project_id: str, workflow_id: str, payload: WorkflowResumeInput) -> dict[str, object]:
    """Resume an interrupted, project-scoped HITL graph checkpoint exactly once."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        workflow = session.get(ResearchWorkflowRecord, workflow_id)
        if workflow is None or workflow.project_id != project_id:
            raise HTTPException(status_code=404, detail="研究工作流不存在")
        if workflow.status != "awaiting_confirmation":
            raise HTTPException(status_code=409, detail="该工作流不处于可恢复的研究者审阅状态")
        runtime_context = WorkflowRuntimeContext(
            chunks=_project_chunks(session, project_id), project_context=_agent_project_context(session, project_id),
        )
        stored_state = json.loads(workflow.state_json or "{}")

    state = resume_research_workflow(
        runtime_context, workflow_id=workflow_id,
        resume_value={"decision": payload.decision, "comment": payload.comment},
    )
    if stored_state.get("plan_id"):
        state["plan_id"] = stored_state["plan_id"]
    with SessionLocal.begin() as session:
        workflow = session.get(ResearchWorkflowRecord, workflow_id)
        if workflow is None or workflow.project_id != project_id:
            raise HTTPException(status_code=404, detail="研究工作流不存在")
        # A second caller may have resumed the durable graph while this request
        # was in flight; the database status keeps the API transition idempotent.
        if workflow.status != "awaiting_confirmation":
            raise HTTPException(status_code=409, detail="该工作流已恢复或不再等待审阅")
        workflow.state_json = json.dumps(state, ensure_ascii=False)
        workflow.status = str(state.get("status") or "completed")
        record_artifact_version(
            session, project_id=project_id, artifact_type="research_workflow", artifact_id=workflow_id,
            payload={key: value for key, value in state.items() if key not in {"rag"}},
            metadata={"status": workflow.status, "resumed": True, "decision": payload.decision},
            reason="workflow_resumed",
        )
        session.add(AgentTraceRecord(
            id=_id(), project_id=project_id, workflow_id=workflow_id, trace_kind="research_workflow_resume",
            status=workflow.status,
            events_json=json.dumps(_sanitize_trace_events([{"type": "workflow_resumed", "status": workflow.status}]), ensure_ascii=False),
            summary_json=json.dumps({"decision": payload.decision, "plan_id": state.get("plan_id")}, ensure_ascii=False),
        ))
        persist_event(session, normalize_event(
            {"type": "workflow_resumed", "status": workflow.status}, project_id=project_id,
            session_id=workflow.session_id, workflow_id=workflow_id,
        ))
        if workflow.session_id:
            session_record = _session_or_404(session, project_id, workflow.session_id)
            update_session_state(session, session_record, active_workflow_id=workflow_id,
                                 selected_plan_id=state.get("plan_id"), pending_hitl={},
                                 current_intent=str((state.get("route") or {}).get("intent") or "full_research_workflow"))
        persist_project_state(session, project_id, reason="workflow_resumed")
        return {"workflow_id": workflow_id, "status": workflow.status, "plan_id": state.get("plan_id"),
                "response": state.get("response"), "approval": state.get("approval") or {}, "validation": state.get("validation") or {}}


@app.get("/api/projects/{project_id}/workflows/{workflow_id}")
def get_research_workflow(project_id: str, workflow_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        workflow = session.get(ResearchWorkflowRecord, workflow_id)
        if workflow is None or workflow.project_id != project_id:
            raise HTTPException(status_code=404, detail="研究工作流不存在")
        return {
            "id": workflow.id,
            "project_id": workflow.project_id,
            "session_id": workflow.session_id,
            "request_message": workflow.request_message,
            "route": json.loads(workflow.route_json or "{}"),
            "state": json.loads(workflow.state_json or "{}"),
            "status": workflow.status,
            "created_at": workflow.created_at.isoformat(),
            "updated_at": workflow.updated_at.isoformat(),
        }


@app.get("/api/projects/{project_id}/artifacts/{artifact_type}/{artifact_id}/versions")
def list_artifact_versions(project_id: str, artifact_type: str, artifact_id: str) -> dict[str, object]:
    """Read the append-only audit index without exposing another project's artifacts."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(
            select(ArtifactVersionRecord)
            .where(
                ArtifactVersionRecord.project_id == project_id,
                ArtifactVersionRecord.artifact_type == artifact_type,
                ArtifactVersionRecord.artifact_id == artifact_id,
            )
            .order_by(ArtifactVersionRecord.version)
        ).all()
        return {"artifact_type": artifact_type, "artifact_id": artifact_id, "versions": [artifact_version_dict(row) for row in rows]}


@app.post("/api/projects/{project_id}/workflows/{workflow_id}/replay", status_code=status.HTTP_201_CREATED)
def replay_research_workflow(project_id: str, workflow_id: str) -> dict[str, object]:
    """Validate a persisted workflow without re-running an LLM, RAG or Worker."""
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        workflow = session.get(ResearchWorkflowRecord, workflow_id)
        if workflow is None or workflow.project_id != project_id:
            raise HTTPException(status_code=404, detail="研究工作流不存在")
        state = json.loads(workflow.state_json or "{}")
        replay = replay_workflow_state(workflow.id, project_id, state)
        session.add(WorkflowReplayRecord(
            id=replay.replay_id, workflow_id=workflow.id, project_id=project_id,
            replay_json=json.dumps(replay.model_dump(mode="json"), ensure_ascii=False),
        ))
        record_artifact_version(session, project_id=project_id, artifact_type="workflow_replay", artifact_id=replay.replay_id,
                                payload=replay.model_dump(mode="json"), metadata={"workflow_id": workflow.id}, reason="workflow_replayed")
        persist_project_state(session, project_id, reason="workflow_replayed")
        return {"replay": replay.model_dump(mode="json")}


@app.post("/api/projects/{project_id}/sessions", status_code=status.HTTP_201_CREATED)
def create_research_session(project_id: str, payload: SessionInput = SessionInput()) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        opening = payload.message or ""
        record = ResearchSessionRecord(id=_id(), project_id=project_id, title=(payload.title or session_title(opening)).strip())
        session.add(record)
        # The opening turn can create an AgentTraceRecord with a foreign key to
        # this session, so persist the session row before creating its trace.
        session.flush([record])
        if opening:
            _persist_agent_turn(session, project_id=project_id, record=record, message=opening)
        else:
            update_session_state(session, record)
            persist_project_state(session, project_id, reason="session_created")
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


@app.get("/api/projects/{project_id}/sessions/{session_id}/state")
def get_research_session_state(project_id: str, session_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        record = _session_or_404(session, project_id, session_id)
        return {"state": build_session_state(session, record).model_dump(mode="json")}


@app.patch("/api/projects/{project_id}/sessions/{session_id}/state")
def update_research_session_state(project_id: str, session_id: str, payload: SessionStateUpdateInput) -> dict[str, object]:
    """Persist project-owned workbench selections without exposing mutation of workflow state."""
    with SessionLocal.begin() as session:
        record = _session_or_404(session, project_id, session_id)
        fields = payload.model_fields_set
        resource_ids = payload.selected_resource_ids if "selected_resource_ids" in fields else None
        if resource_ids is not None:
            if len(resource_ids) != len(set(resource_ids)):
                raise HTTPException(status_code=422, detail="知识资源选择不能重复")
            resources = session.scalars(select(ResourceRecord).where(ResourceRecord.id.in_(resource_ids))).all() if resource_ids else []
            if len(resources) != len(resource_ids) or any(item.project_id != project_id for item in resources):
                raise HTTPException(status_code=422, detail="选择的知识资源不属于当前项目")
        dataset_id = payload.selected_dataset_id if "selected_dataset_id" in fields else None
        if "selected_dataset_id" in fields:
            if dataset_id is not None:
                dataset = session.get(DatasetRecord, dataset_id)
                if dataset is None or dataset.project_id != project_id:
                    raise HTTPException(status_code=422, detail="选择的数据集不属于当前项目")
            else:
                record.selected_dataset_id = None
        plan_id = payload.selected_plan_id if "selected_plan_id" in fields else None
        if "selected_plan_id" in fields:
            if plan_id is not None:
                plan = session.get(PlanRecord, plan_id)
                if plan is None or plan.project_id != project_id:
                    raise HTTPException(status_code=422, detail="选择的统计方案不属于当前项目")
            else:
                record.selected_plan_id = None
        state = update_session_state(
            session, record, selected_resource_ids=resource_ids, selected_dataset_id=dataset_id,
            selected_plan_id=plan_id,
        )
        persist_project_state(session, project_id, reason="session_selection_updated")
        return {"state": state.model_dump(mode="json")}


@app.get("/api/projects/{project_id}/sessions/{session_id}/events")
def list_session_events(project_id: str, session_id: str, task_id: str | None = None, limit: int = 200) -> dict[str, object]:
    with SessionLocal() as session:
        _session_or_404(session, project_id, session_id)
        return {"events": list_events(session, project_id=project_id, session_id=session_id, task_id=task_id, limit=limit)}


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
        project_context, chunks, scoped = _conversation_scope(session, project_id, record)
        # Persist before returning the generator, so disconnects retain the user
        # request. The generated response is persisted after the synchronous
        # stream planner finishes below.
        note = record.persistent_note
        selected_data = record.selected_dataset_id
        selected_papers = json.loads(record.selected_resource_ids_json or "[]") if scoped else None
        recalled_memories, memory_trace = retrieve_memories(
            session, project_id=project_id, query=redact(message), session_id=session_id, limit=6,
        )
        project_context["memory_context"] = memory_agent_context(recalled_memories)
        session.add(ResearchMessageRecord(id=_id(), session_id=record.id, role="user", content=message, metadata_json="{}"))
        stream_task_id = _id()

    def generate():
        events: list[dict[str, object]] = []
        with SessionLocal.begin() as session:
            def draft_creator(question: str, dataset_id: str | None) -> dict[str, object]:
                return _create_agent_plan_draft(session, project_id, question, selected_data if scoped else dataset_id)

            def method_synthesis_creator(resource_ids: list[str], question: str) -> dict[str, object]:
                return _create_agent_method_synthesis(session, project_id, resource_ids, question)

            def reproduction_plan_creator(synthesis_id: str, dataset_id: str, question: str) -> dict[str, object]:
                return _create_agent_reproduction_plan(session, project_id, synthesis_id, dataset_id, question)

            def memory_proposal_creator(
                run_id: str, title: str, summary: str, statements: list[dict[str, object]],
                entities: list[dict[str, object]], event_at: str | None,
            ) -> dict[str, object]:
                return _create_agent_memory_proposal(session, project_id, run_id, title, summary, statements, entities, event_at)

            for event in stream_reply(
                project_id, message, history, note, chunks, pending_hitl=pending, project_context=project_context,
                draft_creator=draft_creator, method_synthesis_creator=None if scoped else method_synthesis_creator,
                reproduction_plan_creator=None if scoped else reproduction_plan_creator, memory_proposal_creator=memory_proposal_creator,
                memory_trace=memory_trace, session_id=session_id,
                image_searcher=lambda query, limit: search_image_evidence(
                    session, project_id=project_id, query=query, limit=limit, resource_ids=selected_papers),
            ):
                envelope = normalize_event(event, project_id=project_id, session_id=session_id, task_id=stream_task_id)
                events.append(envelope)
                yield f"id: {envelope['event_id']}\nevent: {envelope['event_type']}\ndata: {json.dumps(envelope, ensure_ascii=False)}\n\n"
            # ``content`` is deliberately token-streamed (the same contract as
            # SuperMew). Persist the assembled answer, never merely its first
            # SSE fragment.
            content = "".join(str(item.get("content", "")) for item in events if item["type"] == "content")
            trace = next((item.get("rag_trace") for item in events if item["type"] == "trace"), None)
            sources = next((item.get("sources") for item in events if item["type"] == "sources"), [])
            memory_event = next((item for item in events if item["type"] == "memory_retrieval"), None)
            hitl = next((item.get("hitl") for item in events if item["type"] == "hitl_request"), None)
            calls = [str(item["name"]) for item in events if item["type"] == "tool_call"]
            record = _session_or_404(session, project_id, session_id)
            session.add(ResearchMessageRecord(id=_id(), session_id=record.id, role="assistant", content=content, metadata_json=json.dumps({
                "tool_calls": calls, "rag_trace": trace, "sources": sources or [], "memory_retrieval": memory_event,
            }, ensure_ascii=False)))
            agent_trace = AgentTraceRecord(
                id=_id(), project_id=project_id, session_id=record.id, trace_kind="session_stream", status="completed",
                events_json=json.dumps(_sanitize_trace_events(events), ensure_ascii=False),
                summary_json=json.dumps({"tool_call_count": len(calls), "has_rag_trace": bool(trace), "has_hitl": bool(hitl)}, ensure_ascii=False),
            )
            session.add(agent_trace)
            record_artifact_version(
                session, project_id=project_id, artifact_type="agent_trace", artifact_id=agent_trace.id,
                payload={"trace_id": agent_trace.id, "trace_kind": agent_trace.trace_kind, "status": agent_trace.status,
                         "summary": json.loads(agent_trace.summary_json)},
                metadata={"session_id": record.id}, reason="agent_stream_traced",
            )
            record.persistent_note = update_persistent_note(record.persistent_note, message)
            for event in events:
                persist_event(session, event)
            update_session_state(
                session, record, pending_hitl=hitl or {},
                selected_memory_ids=[item["id"] for item in recalled_memories],
                active_task_id=stream_task_id,
                current_intent=_session_intent(
                    tool_calls=calls, has_rag=bool(trace),
                    has_plan="create_analysis_plan_draft" in calls,
                ),
            )
            persist_project_state(session, project_id, reason="session_stream")
        # The SSE sentinel is deliberately the last record, after persistence.
        yield "data: [DONE]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/projects", status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectInput) -> dict[str, object]:
    project = ProjectRecord(id=_id(), name=payload.name.strip())
    with SessionLocal.begin() as session:
        session.add(project)
        session.flush([project])
        persist_project_state(session, project.id, reason="project_created")
    return {"id": project.id, "name": project.name, "created_at": project.created_at.isoformat()}


@app.get("/api/projects")
def list_projects() -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        rows = session.scalars(select(ProjectRecord).order_by(ProjectRecord.created_at.desc())).all()
        return {"projects": [{"id": item.id, "name": item.name, "created_at": item.created_at.isoformat()} for item in rows]}


@app.get("/api/projects/{project_id}/agent-traces")
def list_agent_traces(project_id: str, session_id: str | None = None, limit: int = 50) -> dict[str, list[dict[str, object]]]:
    """Read project-scoped, sanitized operational traces for debugging and audit."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        if session_id:
            _session_or_404(session, project_id, session_id)
        statement = select(AgentTraceRecord).where(AgentTraceRecord.project_id == project_id)
        if session_id:
            statement = statement.where(AgentTraceRecord.session_id == session_id)
        rows = session.scalars(statement.order_by(AgentTraceRecord.created_at.desc()).limit(max(1, min(limit, 200)))).all()
        return {"traces": [_trace_dict(row) for row in rows]}


@app.get("/api/projects/{project_id}/agent-traces/{trace_id}")
def get_agent_trace(project_id: str, trace_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        row = session.get(AgentTraceRecord, trace_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="Agent 追踪记录不存在")
        return _trace_dict(row)


@app.get("/api/evaluations/agent-cases")
def get_agent_evaluation_cases() -> dict[str, object]:
    return {"suite_version": SUITE_VERSION, "cases": [item.model_dump(mode="json") for item in evaluation_catalog()]}


@app.get("/api/evaluations/golden-cases")
def get_golden_evaluation_cases() -> dict[str, object]:
    """Expose fixture metadata, never fixture source text or patient-level data."""
    return {
        "suite_version": GOLDEN_SUITE_VERSION,
        "suite_sha256": golden_suite_sha256(),
        "execution_mode": "deterministic",
        "cases": [item.model_dump(mode="json") for item in golden_evaluation_catalog()],
    }


@app.get("/api/evaluations/rag-golden-cases")
def get_rag_golden_evaluation_cases() -> dict[str, object]:
    """Expose only synthetic fixture metadata for generic RAG regression."""
    return {
        "suite_version": RAG_GOLDEN_SUITE_VERSION,
        "suite_sha256": rag_golden_suite_sha256(),
        "execution_mode": "deterministic",
        "cases": [item.model_dump(mode="json") for item in rag_golden_catalog()],
    }


def _persist_evaluation_report(session, project_id: str, report, *, artifact_reason: str) -> None:
    session.add(EvaluationRunRecord(
        id=report.evaluation_id,
        project_id=project_id,
        suite_version=report.suite_version,
        suite_sha256=report.suite_sha256,
        run_kind=report.run_kind,
        report_json=json.dumps(report.model_dump(mode="json"), ensure_ascii=False),
    ))
    record_artifact_version(
        session,
        project_id=project_id,
        artifact_type="agent_evaluation",
        artifact_id=report.evaluation_id,
        payload=report.model_dump(mode="json"),
        metadata={"suite_version": report.suite_version, "suite_sha256": report.suite_sha256, "run_kind": report.run_kind},
        reason=artifact_reason,
    )
    persist_project_state(session, project_id, reason=artifact_reason)


@app.post("/api/projects/{project_id}/evaluations/agent-regression", status_code=status.HTTP_201_CREATED)
def run_project_agent_regression(project_id: str) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        report = run_agent_regression(project_id)
        _persist_evaluation_report(session, project_id, report, artifact_reason="agent_evaluated")
        return {"report": report.model_dump(mode="json")}


@app.post("/api/projects/{project_id}/evaluations/golden", status_code=status.HTTP_201_CREATED)
def run_project_golden_evaluation(project_id: str) -> dict[str, object]:
    """Run the five Specialist quality fixtures without a model/provider call."""
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        report = run_golden_evaluation(project_id)
        _persist_evaluation_report(session, project_id, report, artifact_reason="golden_agent_evaluated")
        return {"report": report.model_dump(mode="json")}


@app.post("/api/projects/{project_id}/evaluations/rag-golden", status_code=status.HTTP_201_CREATED)
def run_project_rag_golden_evaluation(project_id: str) -> dict[str, object]:
    """Run ranking/grounding fixtures without calling a provider or user corpus."""
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        report = run_rag_golden_evaluation(project_id)
        _persist_evaluation_report(session, project_id, report, artifact_reason="rag_golden_evaluated")
        return {"report": report.model_dump(mode="json")}


@app.post("/api/projects/{project_id}/sessions/{session_id}/evaluations/sse-sequence", status_code=status.HTTP_201_CREATED)
def evaluate_persisted_sse_sequence(project_id: str, session_id: str, task_id: str | None = None) -> dict[str, object]:
    """Validate the durable operational timeline after a real stream completed.

    Token deltas are intentionally absent from the stored timeline, so this
    checks the same protocol in persisted-operational mode.  Wire-level delta
    ordering is covered by the API E2E regression suite.
    """
    with SessionLocal.begin() as session:
        _session_or_404(session, project_id, session_id)
        if task_id is None:
            timeline = list_events(session, project_id=project_id, session_id=session_id, limit=500)
            task_id = next((str(item["task_id"]) for item in reversed(timeline) if item.get("event_type") == "response.completed" and item.get("task_id")), None)
        scoped_events = list_events(
            session, project_id=project_id, session_id=session_id, task_id=task_id, limit=500,
        ) if task_id else []
        if not scoped_events:
            raise HTTPException(status_code=422, detail="当前会话没有可审计的已完成 SSE stream")
        sequence = validate_sse_sequence(scoped_events, require_transient_delta=False)
        evaluation_id = _id()
        suite_version = "sse-sequence-regression-v1"
        suite_sha256 = hashlib.sha256(b"sse-sequence/v1:persisted-operational-timeline").hexdigest()
        serialized = {
            "evaluation_id": evaluation_id,
            "project_id": project_id,
            "suite_version": suite_version,
            "suite_sha256": suite_sha256,
            "run_kind": "sse_sequence_regression",
            "sequence": sequence.model_dump(mode="json"),
        }
        session.add(EvaluationRunRecord(
            id=evaluation_id, project_id=project_id, suite_version=suite_version,
            suite_sha256=suite_sha256, run_kind="sse_sequence_regression",
            report_json=json.dumps(serialized, ensure_ascii=False),
        ))
        record_artifact_version(
            session, project_id=project_id, artifact_type="sse_sequence_evaluation", artifact_id=evaluation_id,
            payload=serialized, metadata={"session_id": session_id, "task_id": task_id, "suite_version": suite_version},
            reason="sse_sequence_evaluated",
        )
        persist_project_state(session, project_id, reason="sse_sequence_evaluated")
        return {"report": {"evaluation_id": evaluation_id, **sequence.model_dump(mode="json")}}


@app.get("/api/projects/{project_id}/evaluations")
def list_project_evaluations(project_id: str) -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(
            select(EvaluationRunRecord).where(EvaluationRunRecord.project_id == project_id)
            .order_by(EvaluationRunRecord.created_at.desc())
        ).all()
        return {"evaluations": [
            {
                "id": row.id,
                "suite_version": row.suite_version,
                "suite_sha256": row.suite_sha256,
                "run_kind": row.run_kind,
                **json.loads(row.report_json),
            }
            for row in rows
        ]}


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
    filename = redact(Path(file.filename or "resource.txt").name)
    if Path(filename).suffix.lower() not in allowed_resource_suffixes:
        raise HTTPException(status_code=415, detail="不支持的知识资源类型")
    raw = await file.read()
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        duplicate = session.scalar(select(ResourceRecord).where(
            ResourceRecord.project_id == project_id, ResourceRecord.content_sha256 == _digest(raw)
        ).limit(1))
        if duplicate is not None:
            raise HTTPException(status_code=409, detail={"message": "相同文件已存在，已复用已有资源", "resource_id": duplicate.id})
    resource_id = _id()
    target = storage_root / "projects" / project_id / "resources" / f"{resource_id}_{filename}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    try:
        content, parsed_chunks, quality = parse_document_with_quality(
            target, filename=filename, file_type=Path(filename).suffix.lower().lstrip(".").upper(),
        )
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"解析资源失败：{type(exc).__name__}") from exc
    if not content.strip():
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail="资源未提取到可检索文本")
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        resource = ResourceRecord(id=resource_id, project_id=project_id, name=filename, resource_type=resource_type, mime_type=file.content_type,
                                  storage_path=str(target), content_sha256=_digest(raw), extracted_text=content)
        session.add(resource)
        session.flush([resource])
        parse_version = _create_parse_version(session, resource, parsed_chunks, quality=quality)
        _add_hierarchical_chunks(
            session, resource=resource, project_id=project_id, chunks=parsed_chunks,
            parse_version_id=parse_version.id,
        )
        session.flush()
        _persist_method_regions(session, resource, parse_version.id)
        _extract_parse_images(session, resource, parse_version.id, quality)
        _record_parse_version_artifact(session, resource, parse_version)
        _index_resource_chunks(session, resource.id)
        session.flush()
        _record_resource_artifact(session, resource)
        _record_resource_similarity(session, resource)
        persist_project_state(session, project_id, reason="knowledge_resource_uploaded")
    result = _resource_dict(resource)
    result["chunk_count"] = len(parsed_chunks)
    return result


def _run_knowledge_ingestion_job(job_id: str, raw: bytes | None = None) -> None:
    import fcntl
    lock_dir = storage_root / "knowledge-locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    with (lock_dir / (job_id + ".lock")).open("a") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        with SessionLocal() as session:
            job = session.get(KnowledgeIngestionJobRecord, job_id)
            if job is None or job.status not in {"queued", "running"}:
                return
            if any(s["key"] == "multimodal" and s["status"] == "running" and s["percent"] >= 20
                   for s in json.loads(job.steps_json)):
                return
        _ingest_file(job_id)


def _ingest_file(job_id: str) -> None:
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

            resource_id = job.resource_id
            if resource_id:
                existing = _resource_or_404(session, resource_id)
                if existing.project_id != project_id or existing.storage_path != str(target):
                    raise ValueError("资源已变更")
                parse_version_id = existing.active_parse_version_id
                quality = json.loads(session.get(ResourceParseVersionRecord, parse_version_id).quality_json)
        if not resource_id:
            update_stage("cleanup", "completed", 100, "保留已有版本")
            update_stage("parse", "running", 5, "正在加载文档解析器")
            content, parsed_chunks, quality = parse_document_with_quality(
                target, filename=filename, file_type=target.suffix.lstrip(".").upper(),
                progress=lambda percent, message: update_stage("parse", "running", percent, message))
            if not content.strip():
                raise ValueError("资源未提取到可检索文本")
            update_stage("parse", "completed", 100, f"已生成 {len(parsed_chunks)} 个层级块")
            update_stage("parent_store", "running", 5, "正在原子保存版本、分块和方法证据")
            if len({c["source_chunk_id"] for c in parsed_chunks}) != len(parsed_chunks):
                raise ValueError("分块标识不唯一")
            digest = _digest(target.read_bytes())
            # One commit includes the resource checkpoint. A crash before commit leaves no partial paper.
            with SessionLocal.begin() as session:
                job = session.get(KnowledgeIngestionJobRecord, job_id)
                owner = session.scalar(select(ResourceRecord).where(
                    ResourceRecord.project_id == project_id, ResourceRecord.storage_path == str(target)))
                if owner:
                    if owner.lifecycle_state != "active" or owner.content_sha256 != digest:
                        raise ValueError("中断任务的源文件已变动，无法自动恢复")
                    # Recover legacy partial commits into a fresh lineage, leaving old chunks auditable.
                    resource, resource_id = owner, owner.id
                    resource.extracted_text = content
                else:
                    resource_id = _id()
                    resource = ResourceRecord(id=resource_id, project_id=project_id, name=redact(filename),
                        resource_type=resource_type, mime_type=mime_type, storage_path=str(target),
                        content_sha256=digest, extracted_text=content)
                    session.add(resource)
                    session.flush([resource])
                quality["index_status"] = "pending"
                version = _create_parse_version(session, resource, parsed_chunks, quality=quality)
                parse_version_id = version.id
                _add_hierarchical_chunks(session, resource=resource, project_id=project_id, chunks=parsed_chunks,
                                         parse_version_id=version.id)
                session.flush()
                _persist_method_regions(session, resource, version.id)
                _extract_active_method_profile(session, resource)
                _record_parse_version_artifact(session, resource, version)
                _record_resource_artifact(session, resource)
                _record_resource_similarity(session, resource)
                job.resource_id = resource_id
                persist_project_state(session, project_id, reason="knowledge_ingestion_completed")
        update_stage("parent_store", "completed", 100, "L1/L2/L3 块与章节血缘已入库")

        update_stage("hybrid_index", "running", 3, "正在准备 BGE-M3 向量化与 BM25 索引")
        with SessionLocal() as session:
            collection = active_index_collection(session, project_id)
            leaf_chunks = [chunk_dict(chunk) for chunk in chunks_for_resource(session, resource_id) if chunk.chunk_level == 3]
        index_error = None
        try:
            index_chunks(
                leaf_chunks, collection_name=collection,
                progress=lambda percent, message: update_stage("hybrid_index", "running", percent, message),
            )
            index_message = "L3 叶块已写入 Dense + BM25 Hybrid 索引"
        except Exception as exc:
            # Parsing and project-private PostgreSQL storage remain valid even
            # when an optional vector service is unavailable. Query handling
            # will use the existing lexical fallback until reindexing succeeds.
            if os.getenv("MILVUS_ENABLED", "false").lower() == "true":
                index_error = exc
            index_message = f"混合索引暂不可用，已保留可检索分层块并降级为词法检索：{type(exc).__name__}"
        with SessionLocal.begin() as session:
            job = session.get(KnowledgeIngestionJobRecord, job_id)
            if job is not None:
                _record_index_state(session, parse_version_id, index_error)
                _set_ingestion_step(job, "hybrid_index", status_value="completed", percent=100, message=index_message)
                job.status, job.resource_id, job.message = "running", resource_id, "文本知识库已入库，正在提取图片证据"

        update_stage("multimodal", "running", 5, "正在提取文档内图片并执行本地隐私检查")
        with SessionLocal.begin() as session:
            resource = _resource_or_404(session, resource_id)
            assets = _extract_parse_images(session, resource, parse_version_id, quality, job_id=job_id)
            job = session.get(KnowledgeIngestionJobRecord, job_id)
            if job is not None and not assets:
                _set_ingestion_step(job, "multimodal", status_value="completed", percent=100, message="未发现符合质量阈值的可处理图片")
                job.status, job.resource_id, job.message = "completed", resource_id, "知识库入库完成，可开始检索"
            elif job is not None:
                _set_ingestion_step(job, "multimodal", status_value="running", percent=20, message=f"已提取 {len(assets)} 个图片证据候选，等待本地视觉 Worker")
    except Exception as exc:
        with SessionLocal.begin() as session:
            job = session.get(KnowledgeIngestionJobRecord, job_id)
            if job is None:
                return
            # A later indexing or visual failure must not unlink a file owned
            # by a resource committed during an earlier ingestion stage.
            owner_id = session.scalar(select(ResourceRecord.id).where(
                ResourceRecord.project_id == job.project_id, ResourceRecord.storage_path == job.storage_path,
            ))
            if owner_id:
                job.resource_id = owner_id
            elif not job.resource_id:
                Path(job.storage_path).unlink(missing_ok=True)
            job.status, job.error_message, job.message = "failed", type(exc).__name__, "知识库入库失败"
            steps = json.loads(job.steps_json)
            for step in steps:
                if step["status"] == "running":
                    step.update({"status": "failed", "message": job.error_message})
            job.steps_json = json.dumps(steps, ensure_ascii=False)


@app.post("/api/projects/{project_id}/knowledge/upload-jobs", status_code=status.HTTP_202_ACCEPTED)
async def create_knowledge_upload_job(project_id: str, resource_type: str, file: UploadFile = File(...)) -> dict[str, object]:
    """Accept an upload quickly, then expose real parser/indexer progress."""
    filename = redact(Path(file.filename or "resource.txt").name)
    if Path(filename).suffix.lower() not in allowed_resource_suffixes:
        raise HTTPException(status_code=415, detail="不支持的知识资源类型")
    raw = await file.read()
    job_id = _id()
    target = storage_root / "projects" / project_id / "resources" / f"{job_id}_{filename}"
    target.parent.mkdir(parents=True, exist_ok=True)
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        duplicate = session.scalar(select(ResourceRecord).where(
            ResourceRecord.project_id == project_id, ResourceRecord.content_sha256 == _digest(raw)
        ).limit(1))
        if duplicate is not None:
            raise HTTPException(status_code=409, detail={"message": "相同文件已存在，已复用已有资源", "resource_id": duplicate.id})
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
    Thread(target=_run_knowledge_ingestion_job, args=(job_id,), daemon=True, name=f"knowledge-ingestion-{job_id[:8]}").start()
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
        rows = session.scalars(select(ResourceRecord).where(
            ResourceRecord.project_id == project_id, active_filter(ResourceRecord),
        ).order_by(ResourceRecord.created_at)).all()
        return {"resources": [_resource_summary(session, item) for item in rows]}


@app.get("/api/projects/{project_id}/resources/{resource_id}/parse-versions")
def list_resource_parse_versions(project_id: str, resource_id: str) -> dict[str, object]:
    """Expose bounded parser/OCR quality lineage without source text."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        resource = _resource_or_404(session, resource_id)
        if resource.project_id != project_id:
            raise HTTPException(status_code=404, detail="知识资源不存在")
        rows = session.scalars(
            select(ResourceParseVersionRecord)
            .where(ResourceParseVersionRecord.resource_id == resource_id)
            .order_by(ResourceParseVersionRecord.created_at.desc())
        ).all()
        return {
            "resource_id": resource_id,
            "active_parse_version_id": resource.active_parse_version_id,
            "parse_versions": [_parse_version_dict(session, row) for row in rows],
        }


@app.post("/api/projects/{project_id}/resources/{resource_id}/reprocess")
def reprocess_resource(project_id: str, resource_id: str) -> dict[str, object]:
    """Create a fresh active parse version for one resource, preserving audit history."""
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        resource = _resource_or_404(session, resource_id)
        if resource.project_id != project_id:
            raise HTTPException(status_code=404, detail="知识资源不存在")
        chunk_count = _reprocess_resource(session, resource)
        persist_project_state(session, project_id, reason="knowledge_resource_reprocessed")
        session.flush()
        return {
            "resource": _resource_summary(session, resource),
            "chunks_rebuilt": chunk_count,
            "active_parse_version_id": resource.active_parse_version_id,
        }


@app.get("/api/resources/{resource_id}/chunks")
def list_chunks(resource_id: str) -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        _resource_or_404(session, resource_id)
        return {"chunks": [chunk_dict(item) for item in chunks_for_resource(session, resource_id)]}


@app.get("/api/projects/{project_id}/resources/{resource_id}/images")
def list_resource_image_evidence(project_id: str, resource_id: str) -> dict[str, object]:
    """List quality/privacy/evidence metadata without exposing raw binaries."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        resource = _resource_or_404(session, resource_id)
        if resource.project_id != project_id:
            raise HTTPException(status_code=404, detail="知识资源不存在")
        return {"resource_id": resource_id, "images": list_resource_images(session, project_id=project_id, resource_id=resource_id)}


@app.get("/api/projects/{project_id}/images/{image_asset_id}/preview")
def preview_resource_image(project_id: str, image_asset_id: str) -> FileResponse:
    """Serve an explicit project-local preview only after privacy eligibility."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        image = session.get(ImageAssetRecord, image_asset_id)
        if image is None or image.project_id != project_id:
            raise HTTPException(status_code=404, detail="图像证据不存在")
        resource = session.get(ResourceRecord, image.resource_id)
        if resource is None or not is_active(resource):
            raise HTTPException(status_code=404, detail="图像证据不存在")
        if image.privacy_status not in {"low_risk", "approved_local"}:
            raise HTTPException(status_code=409, detail="图像尚未通过隐私审阅，不能预览")
        try:
            path = Path(image.storage_path).resolve()
            root = storage_root.resolve()
            if root not in path.parents or not path.is_file():
                raise ValueError("private image not found")
        except (OSError, ValueError):
            raise HTTPException(status_code=404, detail="项目私有图像文件不可用") from None
        return FileResponse(path, media_type=image.mime_type, filename=f"evidence-{image.id}.png")


@app.post("/api/projects/{project_id}/images/{image_asset_id}/privacy-review")
def review_resource_image_privacy(project_id: str, image_asset_id: str, payload: ImagePrivacyReviewInput) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        image = session.get(ImageAssetRecord, image_asset_id)
        if image is None or image.project_id != project_id:
            raise HTTPException(status_code=404, detail="图像证据不存在")
        try:
            result = review_image_privacy(
                session, asset=image, decision=payload.decision, reviewed_by=payload.reviewed_by, comment=payload.comment,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        persist_project_state(session, project_id, reason="image_privacy_reviewed")
        return {"image": result}


@app.post("/api/projects/{project_id}/images/search")
def search_project_image_evidence(project_id: str, payload: ImageEvidenceQueryInput) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        # PostgreSQL is the authorization source of truth. The Worker may
        # separately accelerate exactly this reviewed evidence with Milvus.
        return {"project_id": project_id, "results": search_image_evidence(session, project_id=project_id, query=payload.query.strip(), limit=payload.limit), "scope": "reviewed_project_private_image_evidence"}


@app.delete("/api/projects/{project_id}/resources/{resource_id}", status_code=status.HTTP_202_ACCEPTED)
def delete_resource(
    project_id: str, resource_id: str, payload: TrashMoveInput | None = Body(default=None),
) -> dict[str, object]:
    """Move a knowledge source to the project recycle bin.

    PostgreSQL state changes inside this request, so RAG/Agent authorization
    closes immediately.  Vector and image projections are removed by the
    durable Worker outbox rather than being mistaken for source-of-truth data.
    """
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        try:
            entry = trash_object(
                session, project_id=project_id, object_type="knowledge_resource", object_id=resource_id,
                reason=(payload.reason if payload else ""),
            )
        except LookupError:
            raise HTTPException(status_code=404, detail="知识资源不存在") from None
        except TrashConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        persist_project_state(session, project_id, reason="knowledge_resource_trashed")
        return {"trash_entry": trash_entry_dict(session, entry)}


@app.get("/api/projects/{project_id}/trash")
def list_project_trash(project_id: str, include_history: bool = False) -> dict[str, object]:
    """Return safe lifecycle metadata only; never source content or paths."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        entries = list_trash_entries(session, project_id=project_id, include_history=include_history)
        return {
            "entries": [trash_entry_dict(session, entry) for entry in entries],
            "policy": {
                "permanent_confirmation": PERMANENT_CONFIRMATION,
                "auto_purge_days": trash_retention_days(),
                "automatic_purge_enabled": trash_retention_days() > 0,
            },
        }


@app.post("/api/projects/{project_id}/trash/{trash_entry_id}/restore")
def restore_project_trash(project_id: str, trash_entry_id: str) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        try:
            entry = restore_object(session, project_id=project_id, trash_entry_id=trash_entry_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="回收站条目不存在") from None
        except TrashConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        persist_project_state(session, project_id, reason="trash_object_restored")
        return {"trash_entry": trash_entry_dict(session, entry)}


@app.post("/api/projects/{project_id}/trash/{trash_entry_id}/purge", status_code=status.HTTP_202_ACCEPTED)
def purge_project_trash(project_id: str, trash_entry_id: str, payload: TrashPurgeInput) -> dict[str, object]:
    if payload.confirmation != PERMANENT_CONFIRMATION:
        raise HTTPException(status_code=409, detail="永久清除确认文本不匹配")
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        try:
            entry = request_purge(
                session, project_id=project_id, trash_entry_id=trash_entry_id,
                remove_downstream_artifacts=payload.remove_downstream_artifacts,
            )
        except LookupError:
            raise HTTPException(status_code=404, detail="回收站条目不存在") from None
        except TrashConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        persist_project_state(session, project_id, reason="trash_object_purge_requested")
        return {"trash_entry": trash_entry_dict(session, entry)}


@app.post("/api/projects/{project_id}/trash/empty", status_code=status.HTTP_202_ACCEPTED)
def empty_project_trash(project_id: str, payload: TrashPurgeInput) -> dict[str, object]:
    if payload.confirmation != PERMANENT_CONFIRMATION:
        raise HTTPException(status_code=409, detail="永久清空确认文本不匹配")
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        try:
            entries = request_empty_trash(
                session, project_id=project_id,
                remove_downstream_artifacts=payload.remove_downstream_artifacts,
            )
        except TrashConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        persist_project_state(session, project_id, reason="trash_emptied_requested")
        return {"purged_count": len(entries), "entries": [trash_entry_dict(session, item) for item in entries]}


@app.post("/api/projects/{project_id}/knowledge/reindex")
def reindex_project_knowledge(project_id: str) -> dict[str, object]:
    """Build, validate and atomically activate one private Hybrid index version."""
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        leaves = [item for item in _project_chunks(session, project_id) if int(item.get("chunk_level") or 3) == 3]
        version_id = _id()
        collection_name = f"msf_{project_id.replace('-', '')[:12]}_{version_id.replace('-', '')[:12]}"
        row = ProjectIndexVersionRecord(
            id=version_id, project_id=project_id, collection_name=collection_name, status="building",
            config_sha256=_canonical_digest({
                "chunk_ids": [item["id"] for item in leaves], "embedding_model": os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3"),
                "collection_schema": "hybrid-bm25-dense/v3",
            }), chunk_count=len(leaves),
        )
        session.add(row)
        record_artifact_version(
            session, project_id=project_id, artifact_type="project_index_version", artifact_id=row.id,
            payload={"index_version_id": row.id, "status": row.status, "collection_name": row.collection_name,
                     "chunk_count": row.chunk_count, "config_sha256": row.config_sha256},
            metadata={}, reason="index_build_started", schema_version="project-index-version/v1",
        )
    try:
        index_chunks(leaves, collection_name=collection_name)
        actual_count = collection_entity_count(collection_name)
        if actual_count != len(leaves):
            raise RuntimeError(f"索引向量计数不足：{actual_count}/{len(leaves)}")
    except Exception as exc:
        with SessionLocal.begin() as session:
            row = session.get(ProjectIndexVersionRecord, version_id)
            if row is not None:
                row.status, row.error_message = "failed", type(exc).__name__
                row.validation_json = json.dumps({"passed": False, "error": type(exc).__name__}, ensure_ascii=False)
                record_artifact_version(
                    session, project_id=project_id, artifact_type="project_index_version", artifact_id=row.id,
                    payload={"index_version_id": row.id, "status": row.status, "chunk_count": row.chunk_count,
                             "error_type": type(exc).__name__}, metadata={}, reason="index_build_failed",
                    schema_version="project-index-version/v1",
                )
                persist_project_state(session, project_id, reason="index_build_failed")
        # Keep the historical ``leaf_chunks_indexed`` response field as the
        # candidate input count for older local clients; ``status=failed`` and
        # ``indexed_vectors=0`` make clear that no candidate was activated.
        return {
            "project_id": project_id, "index_version_id": version_id, "status": "failed",
            "error": type(exc).__name__, "leaf_chunks_indexed": len(leaves),
            "indexed_vectors": 0,
        }
    with SessionLocal.begin() as session:
        row = session.get(ProjectIndexVersionRecord, version_id)
        if row is None:
            raise HTTPException(status_code=409, detail="候选索引版本丢失")
        session.scalar(select(ProjectRecord).where(ProjectRecord.id == project_id).with_for_update())
        current = {item["id"] for item in _project_chunks(session, project_id)
                   if int(item.get("chunk_level") or 3) == 3}
        if current != {item["id"] for item in leaves}:
            row.status, row.error_message = "failed", "构建期间文献范围或解析版本已变更，请重新构建"
            row.validation_json = json.dumps({"passed": False, "error": "active_lineage_changed"})
            persist_project_state(session, project_id, reason="index_build_failed")
            return {"project_id": project_id, "index_version_id": row.id, "status": row.status,
                    "error": "active_lineage_changed", "leaf_chunks_indexed": len(leaves), "indexed_vectors": 0}
        active_rows = session.scalars(select(ProjectIndexVersionRecord).where(
            ProjectIndexVersionRecord.project_id == project_id, ProjectIndexVersionRecord.status == "active"
        )).all()
        for previous in active_rows:
            previous.status = "retired"
        row.status, row.error_message, row.activated_at = "active", None, utc_now()
        row.validation_json = json.dumps({"passed": True, "expected_leaf_chunks": len(leaves), "indexed_vectors": actual_count}, ensure_ascii=False)
        record_artifact_version(
            session, project_id=project_id, artifact_type="project_index_version", artifact_id=row.id,
            payload={"index_version_id": row.id, "status": row.status, "collection_name": row.collection_name,
                     "chunk_count": row.chunk_count, "validation": json.loads(row.validation_json)},
            metadata={"retired_version_ids": [item.id for item in active_rows]}, reason="index_activated",
            schema_version="project-index-version/v1",
        )
        persist_project_state(session, project_id, reason="index_activated")
        return {"project_id": project_id, "index_version_id": row.id, "status": row.status,
                "collection_name": row.collection_name, "leaf_chunks_indexed": len(leaves),
                "validation": json.loads(row.validation_json)}


@app.get("/api/projects/{project_id}/knowledge/index-versions")
def list_project_index_versions(project_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(
            select(ProjectIndexVersionRecord).where(ProjectIndexVersionRecord.project_id == project_id)
            .order_by(ProjectIndexVersionRecord.created_at.desc())
        ).all()
        return {"index_versions": [
            {"id": row.id, "status": row.status, "collection_name": row.collection_name, "chunk_count": row.chunk_count,
             "validation": json.loads(row.validation_json or "{}"), "error_message": row.error_message,
             "created_at": row.created_at.isoformat(), "activated_at": row.activated_at.isoformat() if row.activated_at else None}
            for row in rows
        ]}


@app.post("/api/projects/{project_id}/knowledge/reprocess")
def reprocess_project_knowledge(project_id: str) -> dict[str, object]:
    """Migrate existing private resources to the current hierarchical RAG schema."""
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        resources = session.scalars(select(ResourceRecord).where(
            ResourceRecord.project_id == project_id, active_filter(ResourceRecord),
        )).all()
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
        return _rag_response(session, project_id=project_id, question=payload.question, top_k=payload.top_k, resource_ids=payload.resource_ids)


@app.post("/api/projects/{project_id}/rag/traces/{trace_id}/resume")
def resume_rag(project_id: str, trace_id: str, payload: RagResumeInput) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        previous = session.get(RagTraceRecord, trace_id)
        if previous is None or previous.project_id != project_id:
            raise HTTPException(status_code=404, detail="RAG 追踪记录不存在")
        if previous.status != "awaiting_hitl":
            raise HTTPException(status_code=409, detail="当前 RAG 追踪不等待补充信息")
        scope = json.loads(previous.trace_json)
        return _rag_response(session, project_id=project_id, question=f"{previous.question}\n\n用户补充：{payload.answer}",
                             trace_id=trace_id, top_k=scope.get("top_k", 8), resource_ids=scope.get("resource_ids"))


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
        resource = _resource_or_404(session, resource_id)
        typed = _extract_active_method_profile(session, resource)
        persist_project_state(session, resource.project_id, reason="method_profile_refreshed")
        return {**_method_profile_presentation(session, resource_id, typed),
                "method_profile": typed.model_dump(mode="json"), "status": typed.extraction_status}


@app.get("/api/resources/{resource_id}/method-profile")
def get_method_profile(resource_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        _resource_or_404(session, resource_id)
        row = session.get(MethodProfileRecord, resource_id)
        if row is None:
            raise HTTPException(status_code=404, detail="尚未生成统计方法摘要")
        profile = _typed_method_profile(row, resource_id=resource_id)
        return {**_method_profile_presentation(session, resource_id, profile),
                "method_profile": profile.model_dump(mode="json"), "status": profile.extraction_status}


@app.get("/api/projects/{project_id}/evidence-assertions")
def list_evidence_assertions(project_id: str, resource_id: str | None = None) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        statement = select(EvidenceAssertionRecord).where(EvidenceAssertionRecord.project_id == project_id)
        if resource_id:
            resource = _resource_or_404(session, resource_id)
            if resource.project_id != project_id:
                raise HTTPException(status_code=404, detail="知识资源不存在")
            statement = statement.where(EvidenceAssertionRecord.resource_id == resource_id, EvidenceAssertionRecord.parse_version_id == resource.active_parse_version_id)
        rows = session.scalars(statement.order_by(EvidenceAssertionRecord.updated_at.desc())).all()
        return {"assertions": [assertion_dict(session, row) for row in rows]}


@app.get("/api/projects/{project_id}/evidence-assertions/{assertion_id}")
def get_evidence_assertion(project_id: str, assertion_id: str) -> dict[str, object]:
    """Return project-scoped cited excerpts only when a researcher opens an assertion."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        row = session.get(EvidenceAssertionRecord, assertion_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="证据断言不存在")
        payload = assertion_dict(session, row)
        evidence = []
        for link in payload["evidence_links"]:
            chunk = session.get(ChunkRecord, link["chunk_id"])
            if chunk is None or chunk.project_id != project_id:
                continue
            evidence.append({**link, "excerpt": redact(chunk.text)[:1200]})
        return {"assertion": payload, "evidence": evidence}


@app.post("/api/projects/{project_id}/resources/{resource_id}/evidence-assertions/verify")
def verify_resource_assertions(project_id: str, resource_id: str) -> dict[str, object]:
    """Repeat bounded positive/counterevidence checks on the active parse version."""
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        resource = _resource_or_404(session, resource_id)
        if resource.project_id != project_id:
            raise HTTPException(status_code=404, detail="知识资源不存在")
        profile = _extract_active_method_profile(session, resource)
        # Force a deliberate re-verification even if the profile cache itself
        # remains valid; counter-search results are still parse-version scoped.
        assertions = persist_assertions(
            session, project_id=project_id, profile=profile, chunks=chunks_for_resource(session, resource.id),
        )
        _record_assertion_artifacts(session, project_id, resource.id, profile.parse_version_id, reason="assertions_reverified")
        persist_project_state(session, project_id, reason="evidence_assertions_reverified")
        return {"assertions": [item.model_dump(mode="json") for item in assertions]}


@app.post("/api/projects/{project_id}/datasets/csv", status_code=status.HTTP_201_CREATED)
def inspect_csv_dataset(project_id: str, payload: CsvDatasetInput) -> dict[str, object]:
    raw = payload.content.encode("utf-8")
    try:
        profile = csv_profile(payload.content)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        if payload.folder_id:
            _dataset_folder_or_404(session, project_id, payload.folder_id)
    dataset = DatasetRecord(
        id=_id(), project_id=project_id, name=payload.name.strip(), storage_path="",
        content_sha256=_digest(raw), profile_json=json.dumps(profile, ensure_ascii=False), folder_id=payload.folder_id,
    )
    # Align the legacy text endpoint with the multi-format ingestion contract:
    # retain the private source but pass a stable normalized `analysis.csv` to
    # every Worker and module-specific form.  This prevents the chosen input
    # path from depending on a user-supplied filename.
    dataset_dir = storage_root / "projects" / project_id / "datasets" / dataset.id
    dataset_dir.mkdir(parents=True, exist_ok=True)
    (dataset_dir / "source.csv").write_bytes(raw)
    target = dataset_dir / "analysis.csv"
    target.write_text(payload.content, encoding="utf-8", newline="")
    dataset.storage_path = str(target)
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        if dataset.folder_id:
            _dataset_folder_or_404(session, project_id, dataset.folder_id)
        session.add(dataset)
        session.flush([dataset])
        _record_dataset_artifacts(session, dataset, profile, reason="dataset_inspected")
        persist_project_state(session, project_id, reason="dataset_inspected")
    return _dataset_dict(dataset)


@app.get("/api/dataset-formats")
def list_dataset_formats() -> dict[str, object]:
    """Public parser catalog for the local workbench; no project data is returned."""
    return {"formats": dataset_format_catalog(), "gzip_supported_for": sorted(GZIP_COMPRESSIBLE_SUFFIXES)}


@app.post("/api/projects/{project_id}/datasets/upload", status_code=status.HTTP_201_CREATED)
async def upload_dataset(
    project_id: str,
    file: UploadFile = File(...),
    source_name: str | None = Form(default=None),
    folder_id: str | None = Form(default=None),
) -> dict[str, object]:
    """Keep the original private source, but run every Worker path on normalized CSV."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        if folder_id:
            _dataset_folder_or_404(session, project_id, folder_id)
    filename = Path(file.filename or "dataset").name
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail="数据文件不能为空")
    if len(raw) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="数据文件超过 50MB 上限")
    try:
        normalized = normalize_dataset(raw, filename, source_name=source_name)
        profile = csv_profile(normalized.csv_content)
    except (DatasetFormatError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    source_metadata = {"source_format": normalized.source_format}
    if normalized.source_name:
        source_metadata["source_name"] = normalized.source_name
    dataset = DatasetRecord(
        id=_id(), project_id=project_id, name=filename, storage_path="", content_sha256=_digest(raw),
        profile_json=json.dumps({**profile, **source_metadata}, ensure_ascii=False), folder_id=folder_id,
    )
    dataset_dir = storage_root / "projects" / project_id / "datasets" / dataset.id
    dataset_dir.mkdir(parents=True, exist_ok=True)
    (dataset_dir / f"source{Path(filename).suffix.lower()}").write_bytes(raw)
    normalized_path = dataset_dir / "analysis.csv"
    normalized_path.write_text(normalized.csv_content, encoding="utf-8", newline="")
    dataset.storage_path = str(normalized_path)
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        if dataset.folder_id:
            _dataset_folder_or_404(session, project_id, dataset.folder_id)
        session.add(dataset)
        session.flush([dataset])
        _record_dataset_artifacts(session, dataset, {**profile, **source_metadata}, reason="dataset_normalized")
        persist_project_state(session, project_id, reason="dataset_normalized")
    return _dataset_dict(dataset)


@app.get("/api/projects/{project_id}/datasets")
def list_datasets(project_id: str) -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(select(DatasetRecord).where(
            DatasetRecord.project_id == project_id, active_filter(DatasetRecord),
        ).order_by(DatasetRecord.created_at)).all()
        return {"datasets": [_dataset_dict(item) for item in rows]}


@app.delete("/api/projects/{project_id}/datasets/{dataset_id}", status_code=status.HTTP_202_ACCEPTED)
def delete_dataset(
    project_id: str, dataset_id: str, payload: TrashMoveInput | None = Body(default=None),
) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        try:
            entry = trash_object(
                session, project_id=project_id, object_type="dataset", object_id=dataset_id,
                reason=(payload.reason if payload else ""),
            )
        except LookupError:
            raise HTTPException(status_code=404, detail="数据集不存在") from None
        except TrashConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        persist_project_state(session, project_id, reason="dataset_trashed")
        return {"trash_entry": trash_entry_dict(session, entry)}


@app.get("/api/projects/{project_id}/dataset-folders")
def list_dataset_folders(project_id: str) -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        folders = list(session.scalars(
            select(DatasetFolderRecord)
            .where(DatasetFolderRecord.project_id == project_id, active_filter(DatasetFolderRecord))
            .order_by(DatasetFolderRecord.created_at)
        ))
        counts = dict(session.execute(
            select(DatasetRecord.folder_id, func.count(DatasetRecord.id))
            .where(DatasetRecord.project_id == project_id, active_filter(DatasetRecord))
            .group_by(DatasetRecord.folder_id)
        ).all())
        return {"folders": [_dataset_folder_dict(item, int(counts.get(item.id, 0))) for item in folders]}


@app.post("/api/projects/{project_id}/dataset-folders", status_code=status.HTTP_201_CREATED)
def create_dataset_folder(project_id: str, payload: DatasetFolderInput) -> dict[str, object]:
    name = _dataset_folder_name(payload.name)
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        duplicate = session.scalar(
            select(DatasetFolderRecord).where(
                DatasetFolderRecord.project_id == project_id,
                func.lower(DatasetFolderRecord.name) == name.casefold(),
            )
        )
        if duplicate is not None:
            raise HTTPException(status_code=409, detail="已存在同名数据文件夹")
        folder = DatasetFolderRecord(id=_id(), project_id=project_id, name=name)
        session.add(folder)
        session.flush([folder])
        _record_dataset_folder_artifact(session, folder, reason="dataset_folder_created")
        persist_project_state(session, project_id, reason="dataset_folder_created")
        return {"folder": _dataset_folder_dict(folder)}


@app.patch("/api/projects/{project_id}/dataset-folders/{folder_id}")
def rename_dataset_folder(project_id: str, folder_id: str, payload: DatasetFolderInput) -> dict[str, object]:
    name = _dataset_folder_name(payload.name)
    with SessionLocal.begin() as session:
        folder = _dataset_folder_or_404(session, project_id, folder_id)
        duplicate = session.scalar(
            select(DatasetFolderRecord).where(
                DatasetFolderRecord.project_id == project_id,
                DatasetFolderRecord.id != folder.id,
                func.lower(DatasetFolderRecord.name) == name.casefold(),
            )
        )
        if duplicate is not None:
            raise HTTPException(status_code=409, detail="已存在同名数据文件夹")
        if folder.name != name:
            folder.name = name
            session.flush([folder])
            _record_dataset_folder_artifact(session, folder, reason="dataset_folder_renamed")
            persist_project_state(session, project_id, reason="dataset_folder_renamed")
        count = session.scalar(
            select(func.count(DatasetRecord.id)).where(
                DatasetRecord.project_id == project_id,
                DatasetRecord.folder_id == folder.id,
            )
        ) or 0
        return {"folder": _dataset_folder_dict(folder, int(count))}


@app.delete("/api/projects/{project_id}/dataset-folders/{folder_id}", status_code=status.HTTP_202_ACCEPTED)
def delete_dataset_folder(
    project_id: str, folder_id: str, payload: TrashMoveInput | None = Body(default=None),
) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        try:
            entry = trash_object(
                session, project_id=project_id, object_type="dataset_folder", object_id=folder_id,
                reason=(payload.reason if payload else ""),
            )
        except LookupError:
            raise HTTPException(status_code=404, detail="数据文件夹不存在") from None
        except TrashConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        persist_project_state(session, project_id, reason="dataset_folder_trashed")
        return {"trash_entry": trash_entry_dict(session, entry)}


@app.put("/api/projects/{project_id}/datasets/{dataset_id}/folder")
def assign_dataset_folder(project_id: str, dataset_id: str, payload: DatasetFolderMoveInput) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        dataset = session.get(DatasetRecord, dataset_id)
        if dataset is None or dataset.project_id != project_id or not is_active(dataset):
            raise HTTPException(status_code=404, detail="数据集不存在")
        if payload.folder_id:
            _dataset_folder_or_404(session, project_id, payload.folder_id)
        if dataset.folder_id != payload.folder_id:
            dataset.folder_id = payload.folder_id
            session.flush([dataset])
            _record_dataset_artifacts(session, dataset, json.loads(dataset.profile_json), reason="dataset_folder_assigned")
            persist_project_state(session, project_id, reason="dataset_folder_assigned")
        return {"dataset": _dataset_dict(dataset)}


@app.post("/api/projects/{project_id}/data-bundles", status_code=status.HTTP_201_CREATED)
def create_data_bundle(project_id: str, payload: DataBundleInput) -> dict[str, object]:
    """Create an explicit multi-file bundle without reading or merging source rows."""
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        members, links, concepts = _normalise_data_bundle_input(payload)
        _validate_data_bundle_input(session, project_id, members=members, links=links, concepts=concepts)
        digest = canonical_bundle_sha256(members=members, links=links, concepts=concepts)
        bundle = DataBundleRecord(
            id=_id(), project_id=project_id, name=payload.name.strip(), research_question=payload.research_question.strip(),
            status="needs_validation", content_sha256=digest,
        )
        session.add(bundle)
        session.flush([bundle])
        _replace_data_bundle_children(session, bundle, members=members, links=links, concepts=concepts)
        _record_data_bundle_artifact(session, bundle, reason="data_bundle_created")
        persist_project_state(session, project_id, reason="data_bundle_created")
        return {"data_bundle": _data_bundle_dict(session, bundle)}


@app.get("/api/projects/{project_id}/data-bundles")
def list_data_bundles(project_id: str) -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(
            select(DataBundleRecord).where(
                DataBundleRecord.project_id == project_id, active_filter(DataBundleRecord),
            ).order_by(DataBundleRecord.updated_at.desc())
        ).all()
        return {"data_bundles": [_data_bundle_dict(session, row) for row in rows]}


@app.get("/api/projects/{project_id}/data-bundles/{data_bundle_id}")
def get_data_bundle(project_id: str, data_bundle_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        bundle = _data_bundle_or_404(session, project_id, data_bundle_id)
        return {"data_bundle": _data_bundle_dict(session, bundle)}


@app.put("/api/projects/{project_id}/data-bundles/{data_bundle_id}")
def update_data_bundle(project_id: str, data_bundle_id: str, payload: DataBundleInput) -> dict[str, object]:
    """Revision an unconfirmed bundle; every edit invalidates its former audit."""
    with SessionLocal.begin() as session:
        bundle = _data_bundle_or_404(session, project_id, data_bundle_id)
        if bundle.status in {"reviewed", "locked"}:
            raise HTTPException(status_code=409, detail="已审阅的数据包不可直接编辑；请创建新的数据包版本")
        members, links, concepts = _normalise_data_bundle_input(payload)
        _validate_data_bundle_input(session, project_id, members=members, links=links, concepts=concepts)
        bundle.name = payload.name.strip()
        bundle.research_question = payload.research_question.strip()
        bundle.status = "needs_validation"
        bundle.validation_report_id = None
        bundle.confirmation_json = "{}"
        bundle.content_sha256 = canonical_bundle_sha256(members=members, links=links, concepts=concepts)
        _replace_data_bundle_children(session, bundle, members=members, links=links, concepts=concepts)
        _record_data_bundle_artifact(session, bundle, reason="data_bundle_updated")
        persist_project_state(session, project_id, reason="data_bundle_updated")
        return {"data_bundle": _data_bundle_dict(session, bundle)}


@app.delete("/api/projects/{project_id}/data-bundles/{data_bundle_id}", status_code=status.HTTP_202_ACCEPTED)
def delete_data_bundle(
    project_id: str, data_bundle_id: str, payload: TrashMoveInput | None = Body(default=None),
) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        try:
            entry = trash_object(
                session, project_id=project_id, object_type="data_bundle", object_id=data_bundle_id,
                reason=(payload.reason if payload else ""),
            )
        except LookupError:
            raise HTTPException(status_code=404, detail="数据包不存在") from None
        except TrashConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        persist_project_state(session, project_id, reason="data_bundle_trashed")
        return {"trash_entry": trash_entry_dict(session, entry)}


@app.post("/api/projects/{project_id}/data-bundles/{data_bundle_id}/validate")
def validate_data_bundle(project_id: str, data_bundle_id: str) -> dict[str, object]:
    """Perform an aggregate-only preflight.  Worker repeats it before execution."""
    with SessionLocal.begin() as session:
        bundle = _data_bundle_or_404(session, project_id, data_bundle_id)
        if bundle.status in {"reviewed", "locked"}:
            raise HTTPException(status_code=409, detail="已审阅的数据包不可重新验证；请创建新版本")
        contract = _bundle_contract_from_records(session, bundle)
        try:
            profiles, paths = _bundle_profiles_and_paths(session, bundle)
            report = audit_data_bundle(
                data_bundle_id=bundle.id, project_id=project_id, members=contract.members, links=contract.links,
                concepts=contract.variable_concepts, profiles=profiles, paths=paths,
            )
        except DataBundleError as exc:
            bundle.status = "needs_validation"
            # A referenced dataset is recoverable, not malformed input.  The
            # researcher must restore it before retrying this same bundle.
            code = 409 if "回收站" in str(exc) or "永久清除" in str(exc) else 422
            raise HTTPException(status_code=code, detail=str(exc)) from exc
        previous = session.scalar(
            select(func.max(BundleValidationReportRecord.version)).where(BundleValidationReportRecord.data_bundle_id == bundle.id)
        ) or 0
        row = BundleValidationReportRecord(
            id=report.report_id, data_bundle_id=bundle.id, project_id=project_id, version=int(previous) + 1,
            status=report.status, report_json=json.dumps(report.model_dump(mode="json"), ensure_ascii=False),
            input_sha256=report.input_sha256,
        )
        session.add(row)
        bundle.validation_report_id = row.id
        bundle.status = "needs_human_review"
        _record_data_bundle_artifact(session, bundle, reason="data_bundle_validated")
        record_artifact_version(
            session, project_id=project_id, artifact_type="bundle_validation_report", artifact_id=row.id,
            payload={
                "report_id": row.id, "data_bundle_id": bundle.id, "version": row.version,
                "status": row.status, "input_sha256": row.input_sha256,
                "link_count": len(report.links), "warnings": report.warnings, "decisions_required": report.decisions_required,
            }, metadata={"data_bundle_id": bundle.id}, reason="data_bundle_validated",
            schema_version="data-bundle-validation/v1",
        )
        persist_project_state(session, project_id, reason="data_bundle_validated")
        return {"data_bundle": _data_bundle_dict(session, bundle), "validation_report": _bundle_report_dict(row)}


@app.post("/api/projects/{project_id}/data-bundles/{data_bundle_id}/confirmations")
def confirm_data_bundle(project_id: str, data_bundle_id: str, payload: DataBundleConfirmationInput) -> dict[str, object]:
    """Record a deliberate data-scope review; this alone never starts analysis."""
    with SessionLocal.begin() as session:
        bundle = _data_bundle_or_404(session, project_id, data_bundle_id)
        if bundle.status != "needs_human_review" or not bundle.validation_report_id:
            raise HTTPException(status_code=409, detail="数据包必须先完成连接审计后才能确认")
        if payload.validation_report_id != bundle.validation_report_id:
            raise HTTPException(status_code=409, detail="数据包审计已过期；请刷新后重新确认")
        report = session.get(BundleValidationReportRecord, bundle.validation_report_id)
        if report is None or report.project_id != project_id or report.input_sha256 != bundle.content_sha256:
            raise HTTPException(status_code=409, detail="数据包内容已变化；请重新进行连接审计")
        required = {"members", "links", "mappings", "risks"}
        if not required.issubset(payload.acknowledged_sections):
            raise HTTPException(status_code=422, detail="必须确认成员、连接、变量映射和风险后才能锁定数据包")
        bundle.status = "reviewed"
        bundle.confirmation_json = json.dumps({
            "schema_version": "data-bundle-review/v1", "validation_report_id": report.id,
            "reviewed_by": payload.reviewed_by, "acknowledged_sections": sorted(payload.acknowledged_sections),
            "comment": payload.comment, "reviewed_at": utc_now().isoformat(),
        }, ensure_ascii=False)
        _record_data_bundle_artifact(session, bundle, reason="data_bundle_reviewed")
        persist_project_state(session, project_id, reason="data_bundle_reviewed")
        return {"data_bundle": _data_bundle_dict(session, bundle)}


def _validate_composite_request(
    session, *, project_id: str, bundle: DataBundleRecord, items: list[CompositePlanItem], require_confirmed: bool,
) -> tuple[list[CompositePlanItem], dict[str, str]]:
    """Validate only plan/bundle metadata; no source data is loaded here."""
    members = _data_bundle_members(session, bundle.id)
    bundle_dataset_ids = {item.dataset_id for item in members}
    plan_ids = {item.analysis_plan_id for item in items}
    plans = {item.id: item for item in session.scalars(select(PlanRecord).where(PlanRecord.id.in_(plan_ids)))}
    child_modules: dict[str, set[str]] = {}
    hashes: dict[str, str] = {}
    statuses: dict[str, str] = {}
    problems: list[str] = []
    for plan_id in plan_ids:
        plan = plans.get(plan_id)
        if plan is None or plan.project_id != project_id:
            problems.append("组合方案包含不存在或跨项目的子方案")
            continue
        if not plan.dataset_id or plan.dataset_id not in bundle_dataset_ids:
            problems.append(f"子方案 {plan.id} 的数据集不属于当前数据包")
        if not plan.plan_hash:
            problems.append(f"子方案 {plan.id} 尚未完成确定性校验，不能纳入组合方案")
        child_modules[plan.id] = _plan_module_ids(plan)
        hashes[plan.id] = plan.plan_hash or ""
        statuses[plan.id] = plan.status
    if problems:
        raise HTTPException(status_code=422, detail="；".join(dict.fromkeys(problems)))
    try:
        ordered, _ = validate_composite_plan(
            data_bundle_id=bundle.id, bundle_status=bundle.status,
            bundle_roles={item.role for item in members}, items=items,
            child_plan_modules=child_modules, child_plan_hashes=hashes,
            require_confirmed_children=require_confirmed, child_plan_statuses=statuses,
        )
    except CompositePlanError as exc:
        raise HTTPException(status_code=422 if not require_confirmed else 409, detail=str(exc)) from exc
    return ordered, hashes


@app.post("/api/projects/{project_id}/composite-plans", status_code=status.HTTP_201_CREATED)
def create_composite_plan(project_id: str, payload: CompositePlanInput) -> dict[str, object]:
    """Create a generic parent plan over reviewed file relationships."""
    with SessionLocal.begin() as session:
        bundle = _data_bundle_or_404(session, project_id, payload.data_bundle_id)
        items = [item.model_copy(update={"item_id": item.item_id or _id(), "ordinal": index}) for index, item in enumerate(payload.items)]
        ordered, hashes = _validate_composite_request(
            session, project_id=project_id, bundle=bundle, items=items, require_confirmed=False,
        )
        digest = canonical_composite_sha256(
            data_bundle_id=bundle.id, research_question=payload.research_question, items=ordered, child_plan_hashes=hashes,
        )
        row = CompositeAnalysisPlanRecord(
            id=_id(), project_id=project_id, data_bundle_id=bundle.id,
            research_question=payload.research_question.strip(), status="needs_human_review", content_sha256=digest,
        )
        session.add(row); session.flush([row])
        session.add_all([
            CompositePlanItemRecord(
                id=item.item_id, composite_plan_id=row.id, analysis_plan_id=item.analysis_plan_id,
                input_mode=item.input_mode, required_roles_json=json.dumps(item.required_roles, ensure_ascii=False),
                depends_on_json=json.dumps(item.depends_on_item_ids, ensure_ascii=False), label=item.label, ordinal=item.ordinal,
            ) for item in ordered
        ])
        session.flush()
        _record_composite_plan_artifact(session, row, reason="composite_plan_created")
        persist_project_state(session, project_id, reason="composite_plan_created")
        return {"composite_plan": _composite_plan_dict(session, row)}


@app.get("/api/projects/{project_id}/composite-plans")
def list_composite_plans(project_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(
            select(CompositeAnalysisPlanRecord).where(
                CompositeAnalysisPlanRecord.project_id == project_id, active_filter(CompositeAnalysisPlanRecord),
            )
            .order_by(CompositeAnalysisPlanRecord.updated_at.desc())
        ).all()
        return {"composite_plans": [_composite_plan_dict(session, row) for row in rows]}


@app.get("/api/projects/{project_id}/composite-plans/{composite_plan_id}")
def get_composite_plan(project_id: str, composite_plan_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        row = _composite_plan_or_404(session, project_id, composite_plan_id)
        return {"composite_plan": _composite_plan_dict(session, row)}


@app.delete("/api/projects/{project_id}/composite-plans/{composite_plan_id}", status_code=status.HTTP_202_ACCEPTED)
def delete_composite_plan(
    project_id: str, composite_plan_id: str, payload: TrashMoveInput | None = Body(default=None),
) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        try:
            entry = trash_object(
                session, project_id=project_id, object_type="composite_analysis_plan", object_id=composite_plan_id,
                reason=(payload.reason if payload else ""),
            )
        except LookupError:
            raise HTTPException(status_code=404, detail="组合统计方案不存在") from None
        except TrashConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        persist_project_state(session, project_id, reason="composite_plan_trashed")
        return {"trash_entry": trash_entry_dict(session, entry)}


@app.post("/api/projects/{project_id}/composite-plans/{composite_plan_id}/confirmations")
def confirm_composite_plan(
    project_id: str, composite_plan_id: str, payload: CompositePlanConfirmationInput,
) -> dict[str, object]:
    """Lock the reviewed bundle and all confirmed child plan hashes together."""
    with SessionLocal.begin() as session:
        row = _composite_plan_or_404(session, project_id, composite_plan_id)
        if row.status != "needs_human_review":
            raise HTTPException(status_code=409, detail="当前组合方案不等待研究者确认")
        if payload.composite_plan_hash != row.content_sha256:
            raise HTTPException(status_code=409, detail="组合方案内容或子方案哈希已变化；请刷新审阅包")
        required = {"data_bundle", "child_plans", "dependencies", "risks"}
        if not required.issubset(payload.acknowledged_sections):
            raise HTTPException(status_code=422, detail="必须确认数据包、子方案、依赖关系和风险")
        bundle = _data_bundle_or_404(session, project_id, row.data_bundle_id)
        items = _composite_item_contracts(session, row.id)
        ordered, hashes = _validate_composite_request(
            session, project_id=project_id, bundle=bundle, items=items, require_confirmed=True,
        )
        current_hash = canonical_composite_sha256(
            data_bundle_id=bundle.id, research_question=row.research_question, items=ordered, child_plan_hashes=hashes,
        )
        if current_hash != row.content_sha256:
            raise HTTPException(status_code=409, detail="一个或多个子方案已更新；请创建新的组合方案版本")
        row.status = "confirmed"
        row.confirmation_json = json.dumps({
            "schema_version": "composite-plan-review/v1", "reviewed_by": payload.reviewed_by,
            "acknowledged_sections": sorted(payload.acknowledged_sections), "comment": payload.comment,
            "confirmed_at": utc_now().isoformat(), "child_plan_hashes": hashes,
        }, ensure_ascii=False)
        bundle.status = "locked"
        _record_data_bundle_artifact(session, bundle, reason="data_bundle_locked_by_composite_plan")
        _record_composite_plan_artifact(session, row, reason="composite_plan_confirmed")
        persist_project_state(session, project_id, reason="composite_plan_confirmed")
        return {"composite_plan": _composite_plan_dict(session, row)}


@app.post("/api/projects/{project_id}/composite-plans/{composite_plan_id}/runs", status_code=status.HTTP_202_ACCEPTED)
def create_composite_run(project_id: str, composite_plan_id: str) -> dict[str, object]:
    """Queue the parent orchestrator; only the Worker can dispatch child runs."""
    with SessionLocal.begin() as session:
        row = _composite_plan_or_404(session, project_id, composite_plan_id)
        if row.status != "confirmed":
            raise HTTPException(status_code=409, detail="只有已确认的组合方案才可执行")
        bundle = _data_bundle_or_404(session, project_id, row.data_bundle_id)
        items = _composite_item_contracts(session, row.id)
        _validate_composite_request(session, project_id=project_id, bundle=bundle, items=items, require_confirmed=True)
        run = CompositeRunRecord(id=_id(), composite_plan_id=row.id, project_id=project_id, status="queued")
        session.add(run); session.flush([run])
        session.add_all([
            CompositeRunItemRecord(id=_id(), composite_run_id=run.id, composite_plan_item_id=item.item_id, status="pending")
            for item in topological_items(items)
        ])
        record_artifact_version(
            session, project_id=project_id, artifact_type="composite_run", artifact_id=run.id,
            payload={"composite_run_id": run.id, "composite_plan_id": row.id, "status": run.status,
                     "item_count": len(items)}, metadata={"data_bundle_id": bundle.id},
            reason="composite_run_queued", schema_version="composite-result-bundle/v1",
        )
        persist_project_state(session, project_id, reason="composite_run_queued")
        response = _composite_run_dict(session, run)
    delivered = enqueue_composite(run.id)
    response["message"] = response["message"] if delivered else "组合运行已持久化，Redis 暂不可用，等待重投"
    return response


@app.get("/api/projects/{project_id}/composite-runs")
def list_composite_runs(project_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(
            select(CompositeRunRecord).where(CompositeRunRecord.project_id == project_id)
            .order_by(CompositeRunRecord.created_at.desc())
        ).all()
        return {"composite_runs": [_composite_run_dict(session, row) for row in rows]}


@app.get("/api/projects/{project_id}/analysis-modules")
def list_analysis_modules(project_id: str, dataset_id: str | None = None) -> dict[str, object]:
    """Return the public, Skill-backed schema for the dynamic plan editor.

    A dataset context contains only aggregate variable metadata.  It lets the
    browser populate variable selectors without ever reading patient rows.
    """
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        dataset_profile = None
        if dataset_id:
            dataset = session.get(DatasetRecord, dataset_id)
            if dataset is None or dataset.project_id != project_id or not is_active(dataset):
                raise HTTPException(status_code=422, detail="数据集不属于当前项目")
            dataset_profile = dataset_profile_from_legacy(
                json.loads(dataset.profile_json), dataset_id=dataset.id, sha256=dataset.content_sha256,
            )
        try:
            return catalog_response(dataset_profile)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/plans", status_code=status.HTTP_201_CREATED)
def create_plan(project_id: str, payload: PlanInput) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        if payload.dataset_id:
            dataset = session.get(DatasetRecord, payload.dataset_id)
            if dataset is None or dataset.project_id != project_id or not is_active(dataset):
                raise HTTPException(status_code=422, detail="数据集不属于当前项目")
        plan = PlanRecord(id=_id(), project_id=project_id, research_question=payload.research_question.strip(), dataset_id=payload.dataset_id,
                          config_json=json.dumps(payload.config, ensure_ascii=False))
        session.add(plan)
        session.flush([plan])
        record_artifact_version(session, project_id=project_id, artifact_type="analysis_plan", artifact_id=plan.id,
                                payload=_plan_dict(plan), metadata={"source": "plan_form"}, reason="plan_created")
        persist_project_state(session, project_id, reason="plan_created")
    return _plan_dict(plan)


@app.delete("/api/projects/{project_id}/plans/{plan_id}", status_code=status.HTTP_202_ACCEPTED)
def delete_plan(
    project_id: str, plan_id: str, payload: TrashMoveInput | None = Body(default=None),
) -> dict[str, object]:
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        try:
            entry = trash_object(
                session, project_id=project_id, object_type="analysis_plan", object_id=plan_id,
                reason=(payload.reason if payload else ""),
            )
        except LookupError:
            raise HTTPException(status_code=404, detail="分析方案不存在") from None
        except TrashConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        persist_project_state(session, project_id, reason="analysis_plan_trashed")
        return {"trash_entry": trash_entry_dict(session, entry)}


@app.get("/api/projects/{project_id}/plans")
def list_plans(project_id: str) -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(select(PlanRecord).where(
            PlanRecord.project_id == project_id, active_filter(PlanRecord),
        ).order_by(PlanRecord.created_at.desc())).all()
        return {"plans": [_plan_dict(row) for row in rows]}


@app.put("/api/plans/{plan_id}")
def update_plan(plan_id: str, payload: PlanUpdateInput) -> dict[str, object]:
    """Save edits made in the form-based plan reviewer before explicit confirmation."""
    with SessionLocal.begin() as session:
        plan = session.get(PlanRecord, plan_id)
        if plan is None or not is_active(plan):
            raise HTTPException(status_code=404, detail="分析方案不存在")
        if plan.status == "confirmed":
            raise HTTPException(status_code=409, detail="已确认方案不可直接编辑；请创建新方案")
        if payload.research_question:
            plan.research_question = payload.research_question.strip()
        _write_reviewed_skill_config(payload.config)
        plan.config_json = json.dumps(payload.config, ensure_ascii=False)
        # Every draft edit invalidates a prior deterministic check. A caller
        # must validate and explicitly approve this exact version again.
        plan.status = "draft"
        plan.validation_json = "{}"
        plan.approval_json = "{}"
        plan.plan_hash = None
        plan.approved_hash = None
        plan.confirmed_at = None
        record_artifact_version(session, project_id=plan.project_id, artifact_type="analysis_plan", artifact_id=plan.id,
                                payload=_plan_dict(plan), metadata={"source": "plan_form_edit"}, reason="plan_updated")
        persist_project_state(session, plan.project_id, reason="plan_updated")
        return _plan_dict(plan)


@app.put("/api/projects/{project_id}/plans/{plan_id}/module-form")
def save_module_plan_form(project_id: str, plan_id: str, payload: ModuleFormInput) -> dict[str, object]:
    """Persist a reviewed, module-specific plan without exposing raw YAML.

    This endpoint deliberately has project ID in its route.  Unlike the
    historic generic plan editor it can therefore enforce project ownership
    before accepting a variable binding or writing a private Skill config.
    """
    with SessionLocal.begin() as session:
        _project_or_404(session, project_id)
        plan = session.get(PlanRecord, plan_id)
        if plan is None or plan.project_id != project_id or not is_active(plan):
            raise HTTPException(status_code=404, detail="分析方案不存在")
        if plan.status == "confirmed":
            raise HTTPException(status_code=409, detail="已确认方案不可编辑；请创建新方案版本")
        target_dataset_id = payload.dataset_id or plan.dataset_id
        if not target_dataset_id:
            raise HTTPException(status_code=422, detail="模块化统计方案必须先关联已盘点数据集")
        dataset = session.get(DatasetRecord, target_dataset_id)
        if dataset is None or dataset.project_id != project_id or not is_active(dataset):
            raise HTTPException(status_code=422, detail="方案关联的数据集不属于当前项目")
        profile = dataset_profile_from_legacy(
            json.loads(dataset.profile_json), dataset_id=dataset.id, sha256=dataset.content_sha256,
        )
        try:
            form, completion_issues = normalise_form_submission(
                payload.model_dump(mode="python"), dataset=profile, fallback_question=plan.research_question,
            )
        except ModuleFormError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        contract = analysis_plan_from_module_form(
            plan_id=plan.id, project_id=project_id, dataset=profile, form=form, completion_issues=completion_issues,
        )
        deterministic = validate_plan(contract, profile)
        all_issues = list(dict.fromkeys(completion_issues + deterministic.errors + deterministic.decisions_required))
        contract = contract.model_copy(update={"decisions_required": all_issues})
        private_plan_dir = storage_root / "projects" / project_id / "plans" / plan.id
        plan_path = private_plan_dir / "analysis_plan.yml"
        skill_config = build_skill_config(
            form=form, plan_id=plan.id, dataset_path=Path(dataset.storage_path),
            output_dir=private_plan_dir,
        )
        # The Skill retains its own confirmation gate.  Carry any incomplete
        # form decisions forward so `confirm_plan.py` cannot be invoked before
        # the researcher has completed the module-specific review.
        skill_config["decisions_required"] = all_issues
        stored = json.loads(plan.config_json or "{}")
        stored.update({
            "module_form": form,
            "module_form_validation": {
                "valid": not all_issues,
                "errors": all_issues,
                "warnings": list(dict.fromkeys(deterministic.warnings)),
                "schema_version": "analysis-module-form-validation/v1",
            },
            "analysis_plan": contract.model_dump(mode="json"),
            "skill_plan_path": str(plan_path),
            "skill_config": skill_config,
            "review_state": "ready_for_human_confirmation" if not all_issues else "needs_module_review",
        })
        plan.research_question = form["research"]["primary_question"]
        plan.dataset_id = dataset.id
        plan.config_json = json.dumps(stored, ensure_ascii=False)
        plan.status = "draft"
        plan.validation_json = "{}"
        plan.approval_json = "{}"
        plan.plan_hash = None
        plan.approved_hash = None
        plan.confirmed_at = None
        _write_reviewed_skill_config(stored)
        record_artifact_version(
            session, project_id=project_id, artifact_type="analysis_plan", artifact_id=plan.id,
            payload=_plan_dict(plan), metadata={
                "source": "dynamic_module_form", "modules": form["selected_modules"],
                "form_valid": not all_issues, "schema_version": "analysis-module-form/v1",
            }, reason="analysis_module_form_saved",
        )
        persist_project_state(session, project_id, reason="analysis_module_form_saved")
        result = _plan_dict(plan)
        result["form_validation"] = stored["module_form_validation"]
        return result


def _queue_run(session, plan: PlanRecord, job_type: str) -> RunRecord:
    run = RunRecord(id=_id(), plan_id=plan.id, job_type=job_type, status="queued", message="等待 Redis Worker 执行")
    session.add(run)
    session.flush([run])
    record_artifact_version(
        session, project_id=plan.project_id, artifact_type="analysis_run", artifact_id=run.id,
        payload={"run_id": run.id, "plan_id": run.plan_id, "job_type": run.job_type, "status": run.status},
        metadata={"queued": True}, reason="analysis_run_queued",
    )
    persist_project_state(session, plan.project_id, reason="analysis_run_queued")
    return run


def _run_dict(run: RunRecord) -> dict[str, object]:
    return {"id": run.id, "plan_id": run.plan_id, "job_type": run.job_type, "status": run.status, "message": run.message, "output_path": run.output_path,
            "artifacts": json.loads(run.artifacts_json), "results": json.loads(run.results_json), "created_at": run.created_at.isoformat(),
            "started_at": run.started_at.isoformat() if run.started_at else None, "finished_at": run.finished_at.isoformat() if run.finished_at else None}


@app.post("/api/plans/{plan_id}/recommend", status_code=status.HTTP_202_ACCEPTED)
def recommend_plan(plan_id: str) -> dict[str, object]:
    with SessionLocal.begin() as session:
        plan = session.get(PlanRecord, plan_id)
        if plan is None or not is_active(plan):
            raise HTTPException(status_code=404, detail="分析方案不存在")
        if not plan.dataset_id:
            raise HTTPException(status_code=422, detail="生成统计建议前必须选择数据集")
        run = _queue_run(session, plan, "recommend")
    delivered = enqueue(run.id)
    return {"id": run.id, "plan_id": run.plan_id, "job_type": run.job_type, "status": run.status,
            "message": run.message if delivered else "任务已持久化，Redis 暂不可用，等待重投"}


@app.get("/api/projects/{project_id}/plans/{plan_id}/review-packet")
def get_plan_review_packet(project_id: str, plan_id: str) -> dict[str, object]:
    """Return the current, reference-only packet for one formal review."""
    with SessionLocal() as session:
        plan = _project_plan_or_404(session, project_id, plan_id)
        return _review_packet(session, project_id, plan)


@app.post("/api/projects/{project_id}/plans/{plan_id}/confirmations")
def confirm_plan_after_researcher_review(
    project_id: str,
    plan_id: str,
    payload: ResearcherConfirmationInput,
) -> dict[str, object]:
    """Confirm exactly the review packet the local researcher acknowledged."""
    with SessionLocal.begin() as session:
        plan = _project_plan_or_404(session, project_id, plan_id)
        return _confirm_reviewed_plan(session, project_id, plan, payload)


@app.post("/api/plans/{plan_id}/confirm", status_code=status.HTTP_410_GONE)
def retired_unsafe_plan_confirmation(plan_id: str) -> None:
    """Reject the former one-click endpoint so it cannot bypass review evidence."""
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="该确认接口已退役；请通过项目范围内的研究者审阅包完成确认",
    )


@app.post("/api/plans/{plan_id}/validate")
def validate_analysis_plan(plan_id: str) -> dict[str, object]:
    """Run the deterministic gate without granting execution permission."""
    with SessionLocal.begin() as session:
        plan = session.get(PlanRecord, plan_id)
        if plan is None or not is_active(plan):
            raise HTTPException(status_code=404, detail="分析方案不存在")
        if plan.status == "confirmed":
            raise HTTPException(status_code=409, detail="已确认方案不可重新校验；请先创建新版本")
        contract, validation = _validate_plan_record(session, plan)
        approval = approval_payload(contract, validation) if validation.valid else None
        plan.validation_json = json.dumps(validation.model_dump(mode="json"), ensure_ascii=False)
        plan.approval_json = json.dumps(approval.model_dump(mode="json") if approval else {}, ensure_ascii=False)
        plan.plan_hash = plan_hash(contract)
        plan.approved_hash = None
        plan.status = "validated" if validation.valid else "draft"
        record_artifact_version(session, project_id=plan.project_id, artifact_type="analysis_plan", artifact_id=plan.id,
                                payload=_plan_dict(plan), metadata={"source": "deterministic_validation", "valid": validation.valid}, reason="plan_validated")
        persist_project_state(session, plan.project_id, reason="plan_validated")
        return _plan_dict(plan)


@app.post("/api/plans/{plan_id}/runs", status_code=status.HTTP_202_ACCEPTED)
def create_run(plan_id: str) -> dict[str, object]:
    with SessionLocal.begin() as session:
        plan = session.get(PlanRecord, plan_id)
        if plan is None or not is_active(plan):
            raise HTTPException(status_code=404, detail="分析方案不存在")
        if plan.status != "confirmed":
            raise HTTPException(status_code=409, detail="只有已确认的方案才可执行")
        contract, validation = _validate_plan_record(session, plan)
        current_hash = plan_hash(contract)
        if not validation.valid:
            raise HTTPException(status_code=409, detail={"message": "方案已不满足执行校验", "validation": validation.model_dump(mode="json")})
        if not plan.approved_hash or plan.approved_hash != current_hash or plan.plan_hash != current_hash:
            raise HTTPException(status_code=409, detail="方案内容已变化或审批哈希缺失；请创建新版本并重新确认")
        try:
            approval = json.loads(plan.approval_json or "{}")
        except json.JSONDecodeError:
            approval = {}
        current_packet_hash = _review_packet(session, plan.project_id, plan)["review_packet_hash"]
        if approval.get("schema_version") != "researcher-review/v1" or approval.get("review_packet_hash") != current_packet_hash:
            raise HTTPException(
                status_code=409,
                detail="方案缺少与当前版本绑定的正式研究者审阅记录；请重新打开审阅包并确认",
            )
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
            .where(PlanRecord.project_id == project_id, active_filter(PlanRecord)).order_by(RunRecord.created_at.desc())
        ).all()
        return {"runs": [_run_dict(run) for run in rows]}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        run = session.get(RunRecord, run_id)
        plan = session.get(PlanRecord, run.plan_id) if run is not None else None
        dataset = session.get(DatasetRecord, plan.dataset_id) if plan is not None and plan.dataset_id else None
        if run is None or plan is None or not is_active(plan) or (dataset is not None and not is_active(dataset)):
            raise HTTPException(status_code=404, detail="运行记录不存在")
        return _run_dict(run)


@app.get("/api/projects/{project_id}/runs/{run_id}/result-bundle")
def get_result_bundle(project_id: str, run_id: str) -> dict[str, object]:
    """Expose only the validated, project-owned result contract."""
    with SessionLocal() as session:
        _, _, _, bundle, quality = _validated_result_bundle_or_error(session, project_id, run_id)
        return {"result_bundle": bundle.model_dump(mode="json"), "quality": quality.model_dump(mode="json")}


@app.get("/api/projects/{project_id}/runs/{run_id}/artifacts")
def list_result_artifacts(project_id: str, run_id: str) -> dict[str, object]:
    """List only allow-listed, project-owned deliverables for a completed run."""
    with SessionLocal() as session:
        run, plan, _, _, _ = _validated_result_bundle_or_error(session, project_id, run_id)
        try:
            artifacts, excluded = delivery_artifacts(storage_root, project_id, plan, run)
        except DeliveryError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "run_id": run.id,
            "artifacts": [delivery_artifact_dict(item) for item in artifacts],
            "excluded_patient_level_artifacts": excluded,
        }


@app.get("/api/projects/{project_id}/runs/{run_id}/artifacts/{artifact_id}/download")
def download_result_artifact(project_id: str, run_id: str, artifact_id: str):
    """Download one opaque-ID, allow-listed artifact without exposing disk paths."""
    with SessionLocal() as session:
        run, plan, _, _, _ = _validated_result_bundle_or_error(session, project_id, run_id)
        try:
            artifact = resolve_delivery_artifact(storage_root, project_id, plan, run, artifact_id)
        except DeliveryError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return FileResponse(artifact.absolute_path, media_type=artifact.media_type, filename=Path(artifact.path).name)


@app.get("/api/projects/{project_id}/runs/{run_id}/exports")
def list_result_exports(project_id: str, run_id: str) -> dict[str, object]:
    """Restore the completed delivery archives for one validated result run."""
    with SessionLocal() as session:
        run, _, _, _, _ = _validated_result_bundle_or_error(session, project_id, run_id)
        rows = session.scalars(
            select(ResultExportRecord)
            .where(ResultExportRecord.project_id == project_id, ResultExportRecord.run_id == run.id)
            .order_by(ResultExportRecord.created_at.desc())
        ).all()
        versions = session.scalars(
            select(ArtifactVersionRecord)
            .where(
                ArtifactVersionRecord.project_id == project_id,
                ArtifactVersionRecord.artifact_type == "result_export",
                ArtifactVersionRecord.artifact_id.in_([row.id for row in rows]),
            )
            .order_by(ArtifactVersionRecord.artifact_id, ArtifactVersionRecord.version.desc())
        ).all() if rows else []
        latest_versions: dict[str, int] = {}
        for version in versions:
            latest_versions.setdefault(version.artifact_id, version.version)
        return {"run_id": run.id, "exports": [_export_dict(row, artifact_version=latest_versions.get(row.id)) for row in rows]}


@app.post("/api/projects/{project_id}/runs/{run_id}/exports", status_code=status.HTTP_201_CREATED)
def create_result_export(project_id: str, run_id: str, payload: ExportInput) -> dict[str, object]:
    """Create a manifest-backed ZIP from safe result deliverables only."""
    with SessionLocal.begin() as session:
        run, plan, _, _, _ = _validated_result_bundle_or_error(session, project_id, run_id)
        try:
            export_id, path, checksum, manifest = build_delivery_export(
                storage_root, project_id, plan, run, include_runtime=payload.include_runtime,
            )
        except DeliveryError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        row = ResultExportRecord(
            id=export_id,
            project_id=project_id,
            run_id=run_id,
            status="completed",
            filename=path.name,
            storage_path=str(path),
            content_sha256=checksum,
            manifest_json=json.dumps(manifest, ensure_ascii=False),
        )
        session.add(row)
        artifact_version = record_artifact_version(
            session,
            project_id=project_id,
            artifact_type="result_export",
            artifact_id=export_id,
            payload={"export_id": export_id, "run_id": run_id, "sha256": checksum, "filename": path.name},
            metadata={"artifact_count": len(manifest["artifacts"]), "contains_patient_level_data": False},
            reason="result_delivery_exported",
            schema_version="result-delivery/v1",
        )
        persist_project_state(session, project_id, reason="result_delivery_exported")
        return {"export": _export_dict(row, artifact_version=artifact_version.version)}


@app.get("/api/projects/{project_id}/exports/{export_id}/download")
def download_result_export(project_id: str, export_id: str):
    """Download one completed project-private delivery archive."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        row = session.get(ResultExportRecord, export_id)
        if row is None or row.project_id != project_id or row.status != "completed":
            raise HTTPException(status_code=404, detail="结果交付包不存在")
        exports_root = (storage_root / "projects" / project_id / "exports").resolve()
        path = Path(row.storage_path).resolve()
        if exports_root not in path.parents or not path.is_file():
            raise HTTPException(status_code=404, detail="结果交付包不存在")
        return FileResponse(path, media_type="application/zip", filename=row.filename)


@app.post("/api/projects/{project_id}/runs/{run_id}/interpretation", status_code=status.HTTP_201_CREATED)
def create_result_interpretation(project_id: str, run_id: str) -> dict[str, object]:
    """Persist a conservative interpretation without granting execution rights."""
    with SessionLocal.begin() as session:
        _, _, analysis_plan, bundle, result_quality = _validated_result_bundle_or_error(session, project_id, run_id)
        specialist = run_specialist(
            "result_interpretation_agent",
            SpecialistContext(
                project_id=project_id,
                question="解释已完成统计运行",
                run_id=run_id,
                result_bundle=bundle.model_dump(mode="json"),
                analysis_plan=analysis_plan.model_dump(mode="json"),
            ),
        )
        if specialist.output is None:
            raise HTTPException(status_code=503, detail="结果解释 Agent 未产生有效 Contract")
        interpretation = specialist.output
        interpretation_quality = validate_interpretation(interpretation, bundle)
        if not interpretation_quality.passed:
            raise HTTPException(status_code=422, detail={"message": "结果解读未通过质量门", "errors": interpretation_quality.errors})
        row = session.get(ResultInterpretationRecord, run_id)
        if row is None:
            row = ResultInterpretationRecord(
                run_id=run_id,
                project_id=project_id,
                interpretation_json=json.dumps(interpretation.model_dump(mode="json"), ensure_ascii=False),
                quality_json=json.dumps(interpretation_quality.model_dump(mode="json"), ensure_ascii=False),
            )
            session.add(row)
        else:
            row.interpretation_json = json.dumps(interpretation.model_dump(mode="json"), ensure_ascii=False)
            row.quality_json = json.dumps(interpretation_quality.model_dump(mode="json"), ensure_ascii=False)
        record_artifact_version(session, project_id=project_id, artifact_type="result_interpretation", artifact_id=run_id,
                                payload=interpretation.model_dump(mode="json"), metadata={"quality_passed": interpretation_quality.passed}, reason="result_interpreted")
        persist_project_state(session, project_id, reason="result_interpreted")
        return {
            "interpretation": interpretation.model_dump(mode="json"),
            "quality": interpretation_quality.model_dump(mode="json"),
            "result_quality": result_quality.model_dump(mode="json"),
            "agent": specialist.as_observation(),
        }


@app.get("/api/projects/{project_id}/runs/{run_id}/interpretation")
def get_result_interpretation(project_id: str, run_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        _validated_result_bundle_or_error(session, project_id, run_id)
        row = session.get(ResultInterpretationRecord, run_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="尚未生成结果解读")
        return {"interpretation": json.loads(row.interpretation_json), "quality": json.loads(row.quality_json),
                "created_at": row.created_at.isoformat(), "updated_at": row.updated_at.isoformat()}


@app.post("/api/projects/{project_id}/writing/drafts", status_code=status.HTTP_201_CREATED)
def create_scientific_draft(project_id: str, payload: ScientificWritingInput) -> dict[str, object]:
    """Build a draft from a persisted interpretation and a fresh EvidenceMap."""
    with SessionLocal.begin() as session:
        _, _, analysis_plan, bundle, result_quality = _validated_result_bundle_or_error(session, project_id, payload.run_id)
        interpretation_row = session.get(ResultInterpretationRecord, payload.run_id)
        if interpretation_row is None or interpretation_row.project_id != project_id:
            raise HTTPException(status_code=409, detail="生成写作草稿前必须先生成并审阅该运行的结果解读")
        from app.contracts import ResultInterpretation

        interpretation = ResultInterpretation.model_validate(json.loads(interpretation_row.interpretation_json))
        interpretation_quality = validate_interpretation(interpretation, bundle)
        if not interpretation_quality.passed:
            raise HTTPException(status_code=422, detail={"message": "持久化结果解读未通过质量门", "errors": interpretation_quality.errors})
        evidence_map = build_evidence_map(bundle, analysis_plan, interpretation)
        evidence_quality = validate_evidence_map(evidence_map, bundle)
        if not evidence_quality.passed:
            raise HTTPException(status_code=422, detail={"message": "EvidenceMap 未通过质量门", "errors": evidence_quality.errors})
        evidence_row = EvidenceMapRecord(
            id=evidence_map.map_id,
            project_id=project_id,
            run_id=payload.run_id,
            map_json=json.dumps(evidence_map.model_dump(mode="json"), ensure_ascii=False),
            quality_json=json.dumps(evidence_quality.model_dump(mode="json"), ensure_ascii=False),
        )
        session.add(evidence_row)
        specialist = run_specialist(
            "scientific_writing_agent",
            SpecialistContext(
                project_id=project_id,
                question="生成科研写作草稿",
                run_id=payload.run_id,
                analysis_plan=analysis_plan.model_dump(mode="json"),
                interpretation=interpretation.model_dump(mode="json"),
                evidence_map=evidence_map.model_dump(mode="json"),
                writing_requirements=payload.requirements.model_dump(mode="json"),
            ),
        )
        if specialist.output is None:
            raise HTTPException(status_code=503, detail="Scientific Writing Agent 未产生有效 Contract")
        draft = specialist.output
        draft_quality = validate_scientific_draft(draft, evidence_map)
        if not draft_quality.passed:
            raise HTTPException(status_code=422, detail={"message": "写作草稿未通过质量门", "errors": draft_quality.errors})
        draft.status = "review_ready"
        session.add(ScientificDraftRecord(
            id=draft.draft_id,
            project_id=project_id,
            run_id=payload.run_id,
            evidence_map_id=evidence_map.map_id,
            requirements_json=json.dumps(payload.requirements.model_dump(mode="json"), ensure_ascii=False),
            draft_json=json.dumps(draft.model_dump(mode="json"), ensure_ascii=False),
            quality_json=json.dumps(draft_quality.model_dump(mode="json"), ensure_ascii=False),
        ))
        record_artifact_version(session, project_id=project_id, artifact_type="evidence_map", artifact_id=evidence_map.map_id,
                                payload=evidence_map.model_dump(mode="json"), metadata={"run_id": payload.run_id, "quality_passed": evidence_quality.passed}, reason="evidence_map_created")
        record_artifact_version(session, project_id=project_id, artifact_type="scientific_draft", artifact_id=draft.draft_id,
                                payload=draft.model_dump(mode="json"), metadata={
                                    "run_id": payload.run_id,
                                    "evidence_map_id": evidence_map.map_id,
                                    "quality_passed": draft_quality.passed,
                                    "composition_mode": payload.requirements.composition_mode,
                                    "model_applied": bool(specialist.metadata.get("model_applied")),
                                    "model": specialist.metadata.get("model"),
                                    "prompt_version": specialist.metadata.get("prompt_version"),
                                }, reason="scientific_draft_created")
        persist_project_state(session, project_id, reason="scientific_draft_created")
        return {
            "draft": draft.model_dump(mode="json"),
            "evidence_map": evidence_map.model_dump(mode="json"),
            "quality": draft_quality.model_dump(mode="json"),
            "evidence_quality": evidence_quality.model_dump(mode="json"),
            "result_quality": result_quality.model_dump(mode="json"),
            "agent": specialist.as_observation(),
        }


@app.get("/api/projects/{project_id}/writing/drafts")
def list_scientific_drafts(project_id: str) -> dict[str, list[dict[str, object]]]:
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        rows = session.scalars(
            select(ScientificDraftRecord).where(ScientificDraftRecord.project_id == project_id)
            .order_by(ScientificDraftRecord.created_at.desc())
        ).all()
        return {"drafts": [
            {"id": row.id, "run_id": row.run_id, "evidence_map_id": row.evidence_map_id,
             "requirements": json.loads(row.requirements_json), "draft": json.loads(row.draft_json),
             "quality": json.loads(row.quality_json), "created_at": row.created_at.isoformat()}
            for row in rows
        ]}


@app.get("/api/projects/{project_id}/writing/drafts/{draft_id}/download")
def download_scientific_draft(project_id: str, draft_id: str) -> Response:
    """Download a versioned, evidence-only writing draft as Markdown."""
    with SessionLocal() as session:
        _project_or_404(session, project_id)
        row = session.get(ScientificDraftRecord, draft_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404, detail="科研写作草稿不存在")
        quality = json.loads(row.quality_json or "{}")
        if not quality.get("passed"):
            raise HTTPException(status_code=409, detail="草稿未通过质量门，不能下载")
        draft = ScientificDraft.model_validate(json.loads(row.draft_json))
        filename = f"medstatforge-scientific-draft-{draft.draft_id[:8]}.md"
        return Response(
            content=scientific_draft_markdown(draft),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
