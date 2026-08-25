"""Reference-only ProjectState and SessionState aggregation services.

Domain records remain the source of truth.  These services provide a stable,
typed aggregate for orchestration/UI restoration and append immutable snapshots
whenever a meaningful project mutation completes.  Neither service reads nor
stores document chunks, extracted text, or patient-level rows.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select

from app.artifact_versions import record_artifact_version
from app.contracts import ArtifactRef, ProjectState, SessionState
from app.database import (
    ArtifactVersionRecord,
    CompositeAnalysisPlanRecord,
    CompositeRunRecord,
    DataBundleMemberRecord,
    DataBundleRecord,
    DatasetFolderRecord,
    DatasetRecord,
    EvidenceMapRecord,
    KnowledgeIngestionJobRecord,
    MethodProfileRecord,
    MethodSynthesisRecord,
    MemoryCardRecord,
    PlanRecord,
    ProjectRecord,
    ProjectIndexVersionRecord,
    ProjectStateSnapshotRecord,
    RagTraceRecord,
    ResearchMessageRecord,
    ResearchSessionRecord,
    ResearchWorkflowRecord,
    ResourceRecord,
    ReproductionPlanRecord,
    RunRecord,
    ScientificDraftRecord,
)


def _loads(value: str | None, fallback: Any) -> Any:
    try:
        return json.loads(value or "")
    except json.JSONDecodeError:
        return fallback


def _digest(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _latest_version(session, project_id: str, kind: str, artifact_id: str) -> ArtifactVersionRecord | None:
    return session.scalar(
        select(ArtifactVersionRecord)
        .where(
            ArtifactVersionRecord.project_id == project_id,
            ArtifactVersionRecord.artifact_type == kind,
            ArtifactVersionRecord.artifact_id == artifact_id,
        )
        .order_by(ArtifactVersionRecord.version.desc())
        .limit(1)
    )


def _ref(
    session,
    *,
    project_id: str,
    kind: str,
    artifact_id: str,
    uri: str | None = None,
    sha256: str | None = None,
    media_type: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> ArtifactRef:
    version = _latest_version(session, project_id, kind, artifact_id)
    return ArtifactRef(
        artifact_id=artifact_id, kind=kind, uri=uri,
        version=str(version.version) if version else None,
        sha256=sha256 or (version.content_sha256 if version else None),
        media_type=media_type, metadata=metadata or {},
    )


def _newest(*timestamps: datetime | None) -> datetime | None:
    # SQLite returns DateTime(timezone=True) values without tzinfo while
    # PostgreSQL retains UTC offsets. Normalize at this boundary so the public
    # state contract is stable across the supported test/runtime backends.
    values = [
        item if item is not None and item.tzinfo is not None else item.replace(tzinfo=timezone.utc)
        for item in timestamps if item is not None
    ]
    return max(values) if values else None


def build_project_state(session, project_id: str) -> ProjectState:
    """Assemble every project artifact as references, never as source content."""
    project = session.get(ProjectRecord, project_id)
    if project is None:
        raise LookupError("研究项目不存在")
    resources = list(session.scalars(select(ResourceRecord).where(ResourceRecord.project_id == project_id, ResourceRecord.lifecycle_state == "active").order_by(ResourceRecord.created_at)))
    datasets = list(session.scalars(select(DatasetRecord).where(DatasetRecord.project_id == project_id, DatasetRecord.lifecycle_state == "active").order_by(DatasetRecord.created_at)))
    dataset_folders = list(session.scalars(select(DatasetFolderRecord).where(DatasetFolderRecord.project_id == project_id, DatasetFolderRecord.lifecycle_state == "active").order_by(DatasetFolderRecord.created_at)))
    # A ProjectState is an authorization boundary for Agent/UI restoration.
    # Derived contracts disappear from it as soon as any required source moves
    # to the recycle bin, rather than being presented as still reproducible.
    active_resource_ids = {item.id for item in resources}
    active_dataset_ids = {item.id for item in datasets}
    candidate_bundles = list(session.scalars(select(DataBundleRecord).where(DataBundleRecord.project_id == project_id, DataBundleRecord.lifecycle_state == "active").order_by(DataBundleRecord.updated_at)))
    bundle_members = list(session.scalars(select(DataBundleMemberRecord).where(DataBundleMemberRecord.data_bundle_id.in_([item.id for item in candidate_bundles]))) if candidate_bundles else [])
    member_ids_by_bundle: dict[str, set[str]] = {}
    for member in bundle_members:
        member_ids_by_bundle.setdefault(member.data_bundle_id, set()).add(member.dataset_id)
    data_bundles = [
        item for item in candidate_bundles
        if member_ids_by_bundle.get(item.id, set()) and member_ids_by_bundle[item.id].issubset(active_dataset_ids)
    ]
    active_bundle_ids = {item.id for item in data_bundles}
    composite_plans = list(session.scalars(select(CompositeAnalysisPlanRecord).where(
        CompositeAnalysisPlanRecord.project_id == project_id,
        CompositeAnalysisPlanRecord.lifecycle_state == "active",
        CompositeAnalysisPlanRecord.data_bundle_id.in_(active_bundle_ids) if active_bundle_ids else False,
    ).order_by(CompositeAnalysisPlanRecord.updated_at)))
    composite_runs = list(session.scalars(select(CompositeRunRecord).where(CompositeRunRecord.project_id == project_id).order_by(CompositeRunRecord.created_at)))
    index_versions = list(session.scalars(select(ProjectIndexVersionRecord).where(ProjectIndexVersionRecord.project_id == project_id).order_by(ProjectIndexVersionRecord.created_at)))
    profiles = list(session.scalars(select(MethodProfileRecord).join(ResourceRecord).where(ResourceRecord.project_id == project_id, ResourceRecord.lifecycle_state == "active")))
    candidate_syntheses = list(session.scalars(select(MethodSynthesisRecord).where(MethodSynthesisRecord.project_id == project_id).order_by(MethodSynthesisRecord.updated_at)))
    syntheses = [
        item for item in candidate_syntheses
        if (source_ids := {str(value) for value in _loads(item.resource_ids_json, [])})
        and source_ids.issubset(active_resource_ids)
    ]
    active_synthesis_ids = {item.id for item in syntheses}
    reproduction_plans = [
        item for item in session.scalars(select(ReproductionPlanRecord).where(ReproductionPlanRecord.project_id == project_id).order_by(ReproductionPlanRecord.updated_at))
        if item.dataset_id in active_dataset_ids and item.method_synthesis_id in active_synthesis_ids
    ]
    plans = list(session.scalars(select(PlanRecord).where(PlanRecord.project_id == project_id, PlanRecord.lifecycle_state == "active").order_by(PlanRecord.created_at)))
    plan_by_id = {item.id: item for item in plans}
    runs = [
        item for item in session.scalars(select(RunRecord).join(PlanRecord).where(
            PlanRecord.project_id == project_id, PlanRecord.lifecycle_state == "active",
        ).order_by(RunRecord.created_at))
        if (plan := plan_by_id.get(item.plan_id)) is not None
        and (not plan.dataset_id or plan.dataset_id in active_dataset_ids)
    ]
    active_run_ids = {item.id for item in runs}
    evidence_maps = list(session.scalars(select(EvidenceMapRecord).where(
        EvidenceMapRecord.project_id == project_id,
        EvidenceMapRecord.run_id.in_(active_run_ids) if active_run_ids else False,
    ).order_by(EvidenceMapRecord.created_at)))
    drafts = list(session.scalars(select(ScientificDraftRecord).where(
        ScientificDraftRecord.project_id == project_id,
        ScientificDraftRecord.run_id.in_(active_run_ids) if active_run_ids else False,
    ).order_by(ScientificDraftRecord.created_at)))
    workflows = list(session.scalars(select(ResearchWorkflowRecord).where(ResearchWorkflowRecord.project_id == project_id).order_by(ResearchWorkflowRecord.updated_at)))
    sessions = list(session.scalars(select(ResearchSessionRecord).where(ResearchSessionRecord.project_id == project_id).order_by(ResearchSessionRecord.updated_at)))
    jobs = list(session.scalars(select(KnowledgeIngestionJobRecord).where(KnowledgeIngestionJobRecord.project_id == project_id).order_by(KnowledgeIngestionJobRecord.updated_at)))
    traces = list(session.scalars(select(RagTraceRecord).where(RagTraceRecord.project_id == project_id).order_by(RagTraceRecord.updated_at)))
    memories = list(session.scalars(select(MemoryCardRecord).where(MemoryCardRecord.project_id == project_id).order_by(MemoryCardRecord.updated_at)))
    # Keep reviewed long-term memories dormant while a reversible upstream
    # data/plan source is in the recycle bin; no raw outcome data is examined.
    from app.memory_system import memory_sources_available
    memories = [item for item in memories if item.status != "approved" or memory_sources_available(session, item)]

    refs: list[ArtifactRef] = []
    refs.extend(
        _ref(session, project_id=project_id, kind="knowledge_resource", artifact_id=item.id,
             uri=f"/api/projects/{project_id}/resources/{item.id}", sha256=item.content_sha256,
             media_type=item.mime_type, metadata={"name": item.name, "resource_type": item.resource_type})
        for item in resources
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="method_profile", artifact_id=item.resource_id,
             uri=f"/api/resources/{item.resource_id}/method-profile", metadata={"status": item.status})
        for item in profiles
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="method_synthesis", artifact_id=item.id,
             uri=f"/api/projects/{project_id}/method-syntheses/{item.id}", sha256=item.input_sha256,
             metadata={"status": item.status, "resource_count": len(_loads(item.resource_ids_json, [])), "profile_count": len(_loads(item.profile_ids_json, []))})
        for item in syntheses
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="reproduction_plan", artifact_id=item.id,
             uri=f"/api/projects/{project_id}/reproduction-plans/{item.id}", sha256=item.content_sha256,
             metadata={"status": item.status, "dataset_id": item.dataset_id, "method_synthesis_id": item.method_synthesis_id})
        for item in reproduction_plans
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="dataset", artifact_id=item.id,
             uri=f"/api/projects/{project_id}/datasets/{item.id}", sha256=item.content_sha256,
             media_type="text/csv", metadata={"name": item.name})
        for item in datasets
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="dataset_profile", artifact_id=item.id,
             uri=f"/api/projects/{project_id}/datasets/{item.id}", sha256=item.content_sha256,
             metadata={"dataset_id": item.id})
        for item in datasets
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="dataset_folder", artifact_id=item.id,
             uri=f"/api/projects/{project_id}/dataset-folders/{item.id}",
             metadata={"name": item.name})
        for item in dataset_folders
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="data_bundle", artifact_id=item.id,
             uri=f"/api/projects/{project_id}/data-bundles/{item.id}", sha256=item.content_sha256,
             metadata={"name": item.name, "status": item.status, "validation_report_id": item.validation_report_id})
        for item in data_bundles
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="composite_analysis_plan", artifact_id=item.id,
             uri=f"/api/projects/{project_id}/composite-plans/{item.id}", sha256=item.content_sha256,
             metadata={"status": item.status, "data_bundle_id": item.data_bundle_id})
        for item in composite_plans
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="composite_run", artifact_id=item.id,
             uri=f"/api/projects/{project_id}/composite-runs", metadata={"status": item.status, "composite_plan_id": item.composite_plan_id})
        for item in composite_runs
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="project_index_version", artifact_id=item.id,
             uri=f"/api/projects/{project_id}/knowledge/index-versions", sha256=item.config_sha256,
             metadata={"status": item.status, "chunk_count": item.chunk_count})
        for item in index_versions
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="analysis_plan", artifact_id=item.id,
             uri=f"/api/projects/{project_id}/plans/{item.id}", sha256=item.plan_hash,
             metadata={"status": item.status, "dataset_id": item.dataset_id})
        for item in plans
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="analysis_run", artifact_id=item.id,
             uri=f"/api/runs/{item.id}", metadata={"status": item.status, "plan_id": item.plan_id, "job_type": item.job_type})
        for item in runs
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="evidence_map", artifact_id=item.id,
             metadata={"run_id": item.run_id})
        for item in evidence_maps
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="scientific_draft", artifact_id=item.id,
             metadata={"run_id": item.run_id, "evidence_map_id": item.evidence_map_id})
        for item in drafts
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="research_workflow", artifact_id=item.id,
             uri=f"/api/projects/{project_id}/workflows/{item.id}", metadata={"status": item.status, "session_id": item.session_id})
        for item in workflows
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="rag_trace", artifact_id=item.id,
             metadata={"status": item.status})
        for item in traces
    )
    refs.extend(
        _ref(session, project_id=project_id, kind="memory_card", artifact_id=item.id,
             uri=f"/api/projects/{project_id}/memories/{item.id}", sha256=item.canonical_sha256,
             metadata={"status": item.status, "memory_type": item.memory_type})
        for item in memories
    )

    active = [item.id for item in workflows if item.status in {"running", "awaiting_confirmation", "needs_revision"}]
    pending_hitl = [
        {"session_id": item.id, "kind": str(value.get("route") or value.get("kind") or "pending")}
        for item in sessions
        if isinstance((value := _loads(item.pending_hitl_json, {})), dict) and value
    ]
    warnings = [
        f"{item.filename} 正在知识库入库" for item in jobs if item.status in {"queued", "running"}
    ]
    decisions = [
        {"plan_id": item.id, "status": item.status, "dataset_id": item.dataset_id}
        for item in plans if item.status in {"draft", "validated", "awaiting_confirmation"}
    ]
    decisions.extend(
        {"data_bundle_id": item.id, "status": item.status}
        for item in data_bundles if item.status in {"needs_validation", "needs_human_review"}
    )
    decisions.extend(
        {"composite_plan_id": item.id, "status": item.status, "data_bundle_id": item.data_bundle_id}
        for item in composite_plans if item.status == "needs_human_review"
    )
    updated_at = _newest(
        project.created_at,
        *(item.created_at for item in resources), *(item.created_at for item in datasets),
        *(item.updated_at for item in data_bundles),
        *(item.updated_at for item in composite_plans), *(item.created_at for item in composite_runs),
        *(item.created_at for item in index_versions),
        *(item.updated_at for item in syntheses), *(item.updated_at for item in reproduction_plans),
        *(item.created_at for item in plans), *(item.updated_at for item in workflows),
        *(item.updated_at for item in sessions), *(item.updated_at for item in jobs),
        *(item.updated_at for item in memories),
    ) or project.created_at
    return ProjectState(
        project_id=project_id,
        research_context={"project_name": project.name, "resource_count": len(resources), "dataset_count": len(datasets), "data_bundle_count": len(data_bundles), "composite_plan_count": len(composite_plans), "composite_run_count": len(composite_runs), "active_index_version_id": next((item.id for item in reversed(index_versions) if item.status == "active"), None)},
        document_ids=[item.id for item in resources], dataset_ids=[item.id for item in datasets], data_bundle_ids=[item.id for item in data_bundles],
        composite_analysis_plan_ids=[item.id for item in composite_plans], composite_run_ids=[item.id for item in composite_runs],
        index_version_ids=[item.id for item in index_versions],
        method_profile_ids=[item.resource_id for item in profiles], method_synthesis_ids=[item.id for item in syntheses],
        reproduction_plan_ids=[item.id for item in reproduction_plans], dataset_profile_ids=[item.id for item in datasets],
        analysis_plan_ids=[item.id for item in plans], analysis_run_ids=[item.id for item in runs],
        evidence_map_ids=[item.id for item in evidence_maps], manuscript_ids=[item.id for item in drafts],
        long_term_memory_ids=[item.id for item in memories if item.status == "approved"],
        decisions=decisions, warnings=warnings, active_workflow_ids=active, pending_hitl=pending_hitl,
        artifact_refs=refs, updated_at=updated_at,
    )


def persist_project_state(session, project_id: str, *, reason: str) -> ProjectState:
    """Snapshot only a changed aggregate and link it to the version index."""
    session.flush()
    state = build_project_state(session, project_id)
    latest = session.scalar(
        select(ProjectStateSnapshotRecord)
        .where(ProjectStateSnapshotRecord.project_id == project_id)
        .order_by(ProjectStateSnapshotRecord.revision.desc()).limit(1)
    )
    baseline = state.model_dump(mode="json")
    baseline.pop("revision", None); baseline.pop("snapshot_id", None)
    baseline_digest = _digest(baseline)
    if latest is not None:
        stored = _loads(latest.state_json, {})
        stored.pop("revision", None); stored.pop("snapshot_id", None)
        if _digest(stored) == baseline_digest:
            return state.model_copy(update={"revision": latest.revision, "snapshot_id": latest.id})
    revision = (latest.revision + 1) if latest else 1
    snapshot_id = str(uuid4())
    materialized = state.model_copy(update={"revision": revision, "snapshot_id": snapshot_id})
    payload = materialized.model_dump(mode="json")
    snapshot = ProjectStateSnapshotRecord(
        id=snapshot_id, project_id=project_id, revision=revision,
        state_json=json.dumps(payload, ensure_ascii=False), state_sha256=_digest(payload), reason=reason[:80],
    )
    session.add(snapshot)
    session.flush([snapshot])
    record_artifact_version(
        session, project_id=project_id, artifact_type="project_state", artifact_id=project_id,
        payload=payload, metadata={"snapshot_id": snapshot_id, "revision": revision},
        reason=f"state:{reason}", schema_version="project-state/v1",
    )
    return materialized


def project_state_snapshot_dict(record: ProjectStateSnapshotRecord) -> dict[str, Any]:
    return {
        "id": record.id, "project_id": record.project_id, "revision": record.revision,
        "state_sha256": record.state_sha256, "reason": record.reason,
        "created_at": record.created_at.isoformat(),
    }


def build_session_state(session, record: ResearchSessionRecord, *, message_count: int | None = None) -> SessionState:
    count = message_count
    if count is None:
        count = int(session.scalar(select(func.count(ResearchMessageRecord.id)).where(ResearchMessageRecord.session_id == record.id)) or 0)
    refs = [ArtifactRef.model_validate(item) for item in _loads(record.recent_artifact_refs_json, []) if isinstance(item, dict)]
    pending = _loads(record.pending_hitl_json, {})
    return SessionState(
        session_id=record.id, project_id=record.project_id, title=record.title,
        persistent_summary=record.persistent_note, current_intent=record.current_intent,
        pending_hitl=pending or None,
        active_workflow_id=record.active_workflow_id, active_task_id=record.active_task_id,
        selected_dataset_id=record.selected_dataset_id, selected_plan_id=record.selected_plan_id,
        selected_resource_ids=[str(item) for item in _loads(record.selected_resource_ids_json, [])],
        selected_memory_ids=[str(item) for item in _loads(record.selected_memory_ids_json, [])],
        recent_artifact_refs=refs, message_count=count, created_at=record.created_at, updated_at=record.updated_at,
    )


def update_session_state(
    session,
    record: ResearchSessionRecord,
    *,
    selected_resource_ids: list[str] | None = None,
    selected_memory_ids: list[str] | None = None,
    selected_dataset_id: str | None = None,
    selected_plan_id: str | None = None,
    current_intent: str | None = None,
    active_workflow_id: str | None = None,
    active_task_id: str | None = None,
    pending_hitl: dict[str, Any] | None = None,
    artifact_refs: list[ArtifactRef] | None = None,
) -> SessionState:
    """Apply prevalidated session changes and retain a bounded artifact trail."""
    if selected_resource_ids is not None:
        record.selected_resource_ids_json = json.dumps(list(dict.fromkeys(selected_resource_ids))[:24], ensure_ascii=False)
    if selected_memory_ids is not None:
        record.selected_memory_ids_json = json.dumps(list(dict.fromkeys(selected_memory_ids))[:24], ensure_ascii=False)
    if selected_dataset_id is not None:
        record.selected_dataset_id = selected_dataset_id
    if selected_plan_id is not None:
        record.selected_plan_id = selected_plan_id
    if current_intent is not None:
        # Intents are controlled server-side from a bounded vocabulary / graph
        # route.  Do not store the free-form user question here.
        record.current_intent = current_intent[:64]
    if active_workflow_id is not None:
        record.active_workflow_id = active_workflow_id
    if active_task_id is not None:
        record.active_task_id = active_task_id
    if pending_hitl is not None:
        record.pending_hitl_json = json.dumps(pending_hitl, ensure_ascii=False)
    if artifact_refs is not None:
        record.recent_artifact_refs_json = json.dumps([item.model_dump(mode="json") for item in artifact_refs[-24:]], ensure_ascii=False)
    session.flush()
    state = build_session_state(session, record)
    record_artifact_version(
        session, project_id=record.project_id, artifact_type="session_state", artifact_id=record.id,
        payload=state.model_dump(mode="json"), metadata={"session_id": record.id},
        reason="session_state_update", schema_version="session-state/v1",
    )
    return state
