"""Recoverable, project-private object lifecycle for MedStatForge.

PostgreSQL lifecycle state is authoritative.  Files only move inside the
project Docker volume, and asynchronous projection work contains object IDs
only—never document text, image pixels, patient rows or result content.
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import timedelta
from pathlib import Path
from typing import Any, TypeAlias
from uuid import uuid4

from sqlalchemy import delete, func, select

from app.artifact_versions import record_artifact_version
from app.database import (
    BundleValidationReportRecord,
    ChunkRecord,
    CompositeAnalysisPlanRecord,
    CompositePlanItemRecord,
    CompositeRunRecord,
    DataBundleMemberRecord,
    DataBundleRecord,
    DatasetFolderRecord,
    DatasetRecord,
    EvidenceMapRecord,
    ImageAssetRecord,
    ImageEvidenceIndexSyncRecord,
    ImageEvidenceRecord,
    ImagePrivacyReviewRecord,
    ImageProcessingOutboxRecord,
    KnowledgeIngestionJobRecord,
    MemoryCardRecord,
    MemoryGraphSyncRecord,
    MemoryIndexSyncRecord,
    MemorySourceRecord,
    MethodExtractionCacheRecord,
    MethodProfileRecord,
    PlanRecord,
    ProjectIndexVersionRecord,
    ReproductionPlanRecord,
    ResourceParseVersionRecord,
    ResourceRecord,
    ResultExportRecord,
    ResultInterpretationRecord,
    RunRecord,
    ScientificDraftRecord,
    TrashEntryRecord,
    TrashOperationRecord,
    utc_now,
)


storage_root = Path(os.getenv("STORAGE_ROOT", "/tmp/medstatforge")).resolve()
TRASH_SCHEMA_VERSION = "trash-lifecycle/v1"
PERMANENT_CONFIRMATION = "PERMANENTLY_DELETE"
ACTIVE_STATES = {"active"}
TRASHABLE_TYPES = {
    "knowledge_resource": ResourceRecord,
    "dataset": DatasetRecord,
    "dataset_folder": DatasetFolderRecord,
    "data_bundle": DataBundleRecord,
    "composite_analysis_plan": CompositeAnalysisPlanRecord,
    "analysis_plan": PlanRecord,
}
TrashableRecord: TypeAlias = ResourceRecord | DatasetRecord | DatasetFolderRecord | DataBundleRecord | CompositeAnalysisPlanRecord | PlanRecord


class TrashDomainError(ValueError):
    """A safe lifecycle error suitable for a researcher-facing API response."""


class TrashConflictError(TrashDomainError):
    """The requested transition is unsafe or no longer applicable."""


def _id() -> str:
    return str(uuid4())


def _loads(value: str | None, fallback: Any) -> Any:
    try:
        return json.loads(value or "")
    except json.JSONDecodeError:
        return fallback


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def is_active(record: Any | None) -> bool:
    return record is not None and str(getattr(record, "lifecycle_state", "active")) in ACTIVE_STATES


def active_filter(model):
    """Reusable SQLAlchemy predicate for list/query boundaries."""
    return model.lifecycle_state == "active"


def _object_type_for(record: TrashableRecord) -> str:
    for name, model in TRASHABLE_TYPES.items():
        if isinstance(record, model):
            return name
    raise TrashDomainError("该对象类型暂不支持回收站")


def _object_name(record: TrashableRecord) -> str:
    if isinstance(record, PlanRecord):
        return (record.research_question or "未命名统计方案")[:255]
    return str(getattr(record, "name", "未命名对象"))[:255]


def _record_for(session, *, project_id: str, object_type: str, object_id: str, include_inactive: bool = True) -> TrashableRecord:
    model = TRASHABLE_TYPES.get(object_type)
    if model is None:
        raise TrashDomainError("不支持的回收站对象类型")
    record = session.get(model, object_id)
    if record is None or record.project_id != project_id:
        raise LookupError("回收站对象不存在或不属于当前项目")
    if not include_inactive and not is_active(record):
        raise LookupError("对象已在回收站或已永久清除")
    return record


def active_record_or_error(session, *, project_id: str, object_type: str, object_id: str) -> TrashableRecord:
    return _record_for(session, project_id=project_id, object_type=object_type, object_id=object_id, include_inactive=False)


def _project_trash_root(project_id: str) -> Path:
    return (storage_root / "projects" / project_id / "trash").resolve()


def _safe_private_path(value: str | None) -> Path | None:
    if not value:
        return None
    try:
        path = Path(value).resolve()
    except OSError:
        return None
    if storage_root not in path.parents:
        return None
    return path


def _move_to_trash(record: TrashableRecord, *, project_id: str, entry_id: str) -> dict[str, object]:
    """Move only managed project files and return private restoration metadata."""
    if isinstance(record, ResourceRecord):
        source = _safe_private_path(record.storage_path)
        if source is None or not source.exists():
            return {"kind": "none", "managed_files": 0}
        destination = _project_trash_root(project_id) / "knowledge_resource" / entry_id / source.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            raise TrashConflictError("回收站中已存在同名私有文件，无法安全移动")
        shutil.move(str(source), str(destination))
        record.storage_path = str(destination)
        return {"kind": "file", "managed_files": 1, "original_path": str(source), "trash_path": str(destination)}
    if isinstance(record, DatasetRecord):
        analysis_path = _safe_private_path(record.storage_path)
        if analysis_path is None or not analysis_path.exists():
            return {"kind": "none", "managed_files": 0}
        source_dir = analysis_path.parent
        destination = _project_trash_root(project_id) / "dataset" / entry_id / source_dir.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            raise TrashConflictError("回收站中已存在同名数据目录，无法安全移动")
        relative = analysis_path.relative_to(source_dir)
        shutil.move(str(source_dir), str(destination))
        record.storage_path = str(destination / relative)
        return {
            "kind": "directory", "managed_files": 1, "original_path": str(source_dir),
            "trash_path": str(destination), "analysis_relative_path": str(relative),
        }
    return {"kind": "none", "managed_files": 0}


def _restore_from_manifest(record: TrashableRecord, manifest: dict[str, object]) -> bool:
    """Restore a managed file move and report whether a physical move occurred.

    This is deliberately separate from the database state transition.  It is
    also used as compensation when the enclosing SQL transaction cannot be
    committed after a file has already moved.
    """
    kind = str(manifest.get("kind") or "none")
    if kind == "none":
        return False
    source = _safe_private_path(str(manifest.get("trash_path") or ""))
    original = _safe_private_path(str(manifest.get("original_path") or ""))
    if source is None or original is None:
        raise TrashConflictError("回收站存储记录无效，不能恢复")
    if not source.exists():
        raise TrashConflictError("回收站私有文件不存在，不能恢复")
    if original.exists():
        raise TrashConflictError("原始位置已有同名文件，不能覆盖恢复")
    original.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(original))
    if isinstance(record, ResourceRecord):
        record.storage_path = str(original)
    elif isinstance(record, DatasetRecord):
        record.storage_path = str(original / str(manifest.get("analysis_relative_path") or "analysis.csv"))
    return True


def _restore_from_trash(record: TrashableRecord, entry: TrashEntryRecord) -> bool:
    return _restore_from_manifest(record, _loads(entry.storage_manifest_json, {}))


def _return_to_trash_after_failed_restore(record: TrashableRecord, manifest: dict[str, object]) -> None:
    """Best-effort compensation for a failed restore transaction.

    It never overwrites an existing path.  The caller lets the original
    database exception propagate so an operator can investigate a rare I/O
    failure instead of silently reporting a successful restore.
    """
    if str(manifest.get("kind") or "none") == "none":
        return
    source = _safe_private_path(str(manifest.get("original_path") or ""))
    destination = _safe_private_path(str(manifest.get("trash_path") or ""))
    if source is None or destination is None or not source.exists() or destination.exists():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(destination))
    if isinstance(record, ResourceRecord):
        record.storage_path = str(destination)
    elif isinstance(record, DatasetRecord):
        record.storage_path = str(destination / str(manifest.get("analysis_relative_path") or "analysis.csv"))


def _remove_trash_storage(entry: TrashEntryRecord) -> None:
    manifest = _loads(entry.storage_manifest_json, {})
    target = _safe_private_path(str(manifest.get("trash_path") or ""))
    if target is None or not target.exists():
        return
    root = _project_trash_root(entry.project_id)
    if root not in target.parents:
        raise TrashConflictError("拒绝清理回收站范围外的文件")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink(missing_ok=True)


def _count(session, statement) -> int:
    return int(session.scalar(statement) or 0)


def _dependencies(session, record: TrashableRecord) -> dict[str, int]:
    """Aggregate-only dependency summary used by confirmation UI and audit."""
    if isinstance(record, ResourceRecord):
        return {
            "chunk_count": _count(session, select(func.count(ChunkRecord.id)).where(ChunkRecord.resource_id == record.id)),
            "image_asset_count": _count(session, select(func.count(ImageAssetRecord.id)).where(ImageAssetRecord.resource_id == record.id)),
            "method_profile_count": _count(session, select(func.count(MethodProfileRecord.resource_id)).where(MethodProfileRecord.resource_id == record.id)),
            "parse_version_count": _count(session, select(func.count(ResourceParseVersionRecord.id)).where(ResourceParseVersionRecord.resource_id == record.id)),
        }
    if isinstance(record, DatasetRecord):
        bundle_count = _count(session, select(func.count(DataBundleMemberRecord.id)).where(DataBundleMemberRecord.dataset_id == record.id))
        plan_count = _count(session, select(func.count(PlanRecord.id)).where(PlanRecord.dataset_id == record.id, PlanRecord.lifecycle_state == "active"))
        reproduction_count = _count(session, select(func.count(ReproductionPlanRecord.id)).where(ReproductionPlanRecord.dataset_id == record.id))
        return {"data_bundle_count": bundle_count, "analysis_plan_count": plan_count, "reproduction_plan_count": reproduction_count}
    if isinstance(record, DatasetFolderRecord):
        return {"dataset_count": _count(session, select(func.count(DatasetRecord.id)).where(DatasetRecord.folder_id == record.id, DatasetRecord.lifecycle_state == "active"))}
    if isinstance(record, DataBundleRecord):
        return {
            "member_count": _count(session, select(func.count(DataBundleMemberRecord.id)).where(DataBundleMemberRecord.data_bundle_id == record.id)),
            "composite_plan_count": _count(session, select(func.count(CompositeAnalysisPlanRecord.id)).where(CompositeAnalysisPlanRecord.data_bundle_id == record.id, CompositeAnalysisPlanRecord.lifecycle_state == "active")),
        }
    if isinstance(record, CompositeAnalysisPlanRecord):
        return {"run_count": _count(session, select(func.count(CompositeRunRecord.id)).where(CompositeRunRecord.composite_plan_id == record.id))}
    if isinstance(record, PlanRecord):
        return {
            "run_count": _count(session, select(func.count(RunRecord.id)).where(RunRecord.plan_id == record.id)),
            "composite_plan_count": _count(session, select(func.count(CompositePlanItemRecord.id)).where(CompositePlanItemRecord.analysis_plan_id == record.id)),
        }
    return {}


def _running_dependency_count(session, record: TrashableRecord) -> int:
    active_statuses = ("queued", "running")
    if isinstance(record, DatasetRecord):
        return _count(session, select(func.count(RunRecord.id)).join(PlanRecord).where(
            PlanRecord.dataset_id == record.id, RunRecord.status.in_(active_statuses),
        ))
    if isinstance(record, PlanRecord):
        return _count(session, select(func.count(RunRecord.id)).where(RunRecord.plan_id == record.id, RunRecord.status.in_(active_statuses)))
    if isinstance(record, CompositeAnalysisPlanRecord):
        return _count(session, select(func.count(CompositeRunRecord.id)).where(
            CompositeRunRecord.composite_plan_id == record.id, CompositeRunRecord.status.in_(active_statuses),
        ))
    return 0


def _queue_operation(session, *, entry: TrashEntryRecord, operation: str, payload: dict[str, object] | None = None) -> TrashOperationRecord:
    existing = session.scalar(select(TrashOperationRecord).where(
        TrashOperationRecord.trash_entry_id == entry.id,
        TrashOperationRecord.operation == operation,
        TrashOperationRecord.status.in_(("queued", "retrying", "deferred")),
    ).order_by(TrashOperationRecord.created_at.desc()).limit(1))
    if existing is not None:
        if existing.status == "deferred":
            existing.status, existing.error_message, existing.completed_at = "queued", "", None
        return existing
    row = TrashOperationRecord(
        id=_id(), project_id=entry.project_id, trash_entry_id=entry.id,
        object_type=entry.object_type, object_id=entry.object_id,
        operation=operation, status="queued", payload_json=_dumps(payload or {}),
    )
    session.add(row)
    return row


def _artifact(session, entry: TrashEntryRecord, *, reason: str) -> None:
    record_artifact_version(
        session, project_id=entry.project_id, artifact_type="trash_entry", artifact_id=entry.id,
        payload={
            "trash_entry_id": entry.id, "object_type": entry.object_type, "object_id": entry.object_id,
            "status": entry.status, "dependency_summary": _loads(entry.dependency_summary_json, {}),
            "has_managed_files": bool(_loads(entry.storage_manifest_json, {}).get("managed_files")),
        }, metadata={"schema_version": TRASH_SCHEMA_VERSION}, reason=reason, schema_version=TRASH_SCHEMA_VERSION,
    )


def trash_entry_dict(session, entry: TrashEntryRecord) -> dict[str, object]:
    operations = list(session.scalars(select(TrashOperationRecord).where(TrashOperationRecord.trash_entry_id == entry.id).order_by(TrashOperationRecord.created_at)))
    return {
        "id": entry.id, "project_id": entry.project_id, "object_type": entry.object_type,
        "object_id": entry.object_id, "display_name": entry.display_name, "status": entry.status,
        "reason": entry.reason, "dependencies": _loads(entry.dependency_summary_json, {}),
        "storage": {"managed_files": int(_loads(entry.storage_manifest_json, {}).get("managed_files") or 0)},
        "deleted_at": entry.deleted_at.isoformat(), "purge_after": entry.purge_after.isoformat() if entry.purge_after else None,
        "restored_at": entry.restored_at.isoformat() if entry.restored_at else None,
        "purged_at": entry.purged_at.isoformat() if entry.purged_at else None,
        "operations": [{"operation": row.operation, "status": row.status, "attempts": row.attempts, "error_message": row.error_message or None} for row in operations],
    }


def list_trash_entries(session, *, project_id: str, include_history: bool = False) -> list[TrashEntryRecord]:
    statuses = ("trashed", "restoring", "purging") if not include_history else ("trashed", "restoring", "restored", "purging", "purged")
    return list(session.scalars(select(TrashEntryRecord).where(
        TrashEntryRecord.project_id == project_id, TrashEntryRecord.status.in_(statuses),
    ).order_by(TrashEntryRecord.deleted_at.desc())))


def trash_object(session, *, project_id: str, object_type: str, object_id: str, reason: str = "") -> TrashEntryRecord:
    record = active_record_or_error(session, project_id=project_id, object_type=object_type, object_id=object_id)
    running = _running_dependency_count(session, record)
    if running:
        raise TrashConflictError(f"当前对象关联 {running} 个运行中的统计任务；请先等待完成或取消任务")
    entry = TrashEntryRecord(
        id=_id(), project_id=project_id, object_type=object_type, object_id=record.id,
        display_name=_object_name(record), status="trashed", reason=reason.strip()[:255],
        original_location_json=_dumps({"folder_id": getattr(record, "folder_id", None)}),
        dependency_summary_json=_dumps(_dependencies(session, record)),
        purge_after=purge_after_from_policy(),
    )
    session.add(entry); session.flush([entry])
    manifest: dict[str, object] = {"kind": "none", "managed_files": 0}
    moved = False
    try:
        manifest = _move_to_trash(record, project_id=project_id, entry_id=entry.id)
        moved = str(manifest.get("kind") or "none") != "none"
        entry.storage_manifest_json = _dumps(manifest)
        record.lifecycle_state, record.trashed_at = "trashed", utc_now()
        if isinstance(record, ResourceRecord):
            # Ingestion is never allowed to continue parsing a user-deleted file.
            for job in session.scalars(select(KnowledgeIngestionJobRecord).where(
                KnowledgeIngestionJobRecord.project_id == project_id,
                KnowledgeIngestionJobRecord.resource_id == record.id,
                KnowledgeIngestionJobRecord.status.in_(("queued", "running")),
            )):
                job.status, job.message = "cancelled", "来源已移入回收站"
            _queue_operation(session, entry=entry, operation="deindex")
        _artifact(session, entry, reason="object_trashed")
    except Exception:
        if moved:
            try:
                _restore_from_manifest(record, manifest)
            except Exception:
                # The DB transaction still rolls back.  Do not replace the
                # root failure with a cleanup failure, which would hide the
                # precise repair action in logs.
                pass
        raise
    return entry


def restore_object(session, *, project_id: str, trash_entry_id: str) -> TrashEntryRecord:
    entry = session.get(TrashEntryRecord, trash_entry_id)
    if entry is None or entry.project_id != project_id:
        raise LookupError("回收站条目不存在")
    if entry.status != "trashed":
        raise TrashConflictError("当前回收站条目不能恢复")
    record = _record_for(session, project_id=project_id, object_type=entry.object_type, object_id=entry.object_id)
    if str(record.lifecycle_state) != "trashed":
        raise TrashConflictError("对象生命周期状态已变化，拒绝覆盖恢复")
    manifest = _loads(entry.storage_manifest_json, {})
    entry.status = "restoring"
    moved = False
    try:
        moved = _restore_from_trash(record, entry)
        record.lifecycle_state, record.trashed_at = "active", None
        entry.status, entry.restored_at = "restored", utc_now()
        if isinstance(record, ResourceRecord):
            _queue_operation(session, entry=entry, operation="reindex")
        _artifact(session, entry, reason="object_restored")
    except Exception:
        if moved:
            try:
                _return_to_trash_after_failed_restore(record, manifest)
            except Exception:
                pass
        raise
    return entry


def request_purge(session, *, project_id: str, trash_entry_id: str, remove_downstream_artifacts: bool) -> TrashEntryRecord:
    entry = session.get(TrashEntryRecord, trash_entry_id)
    if entry is None or entry.project_id != project_id:
        raise LookupError("回收站条目不存在")
    if entry.status != "trashed":
        raise TrashConflictError("只有处于回收站中的对象可以永久清除")
    record = _record_for(session, project_id=project_id, object_type=entry.object_type, object_id=entry.object_id)
    if _running_dependency_count(session, record):
        raise TrashConflictError("仍有运行中的统计任务，不能永久清除来源")
    entry.status = "purging"
    record.lifecycle_state = "purging"
    _queue_operation(session, entry=entry, operation="purge", payload={"remove_downstream_artifacts": bool(remove_downstream_artifacts)})
    _artifact(session, entry, reason="object_purge_requested")
    return entry


def request_empty_trash(session, *, project_id: str, remove_downstream_artifacts: bool) -> list[TrashEntryRecord]:
    entries = list_trash_entries(session, project_id=project_id)
    output: list[TrashEntryRecord] = []
    for entry in entries:
        if entry.status != "trashed":
            continue
        output.append(request_purge(
            session, project_id=project_id, trash_entry_id=entry.id,
            remove_downstream_artifacts=remove_downstream_artifacts,
        ))
    return output


def _resource_chunks(session, resource_id: str) -> list[ChunkRecord]:
    return list(session.scalars(select(ChunkRecord).where(ChunkRecord.resource_id == resource_id).order_by(ChunkRecord.ordinal)))


def _resource_deindex(session, entry: TrashEntryRecord) -> None:
    from app.image_evidence_store import delete_evidence
    from app.milvus_store import delete_resource_chunks

    chunks = _resource_chunks(session, entry.object_id)
    collections = list(session.scalars(select(ProjectIndexVersionRecord.collection_name).where(ProjectIndexVersionRecord.project_id == entry.project_id)))
    collections.append(os.getenv("MILVUS_COLLECTION", "medstatforge_chunks_v2"))
    delete_resource_chunks([row.id for row in chunks if row.chunk_level == 3], collection_names=collections)
    assets = list(session.scalars(select(ImageAssetRecord).where(ImageAssetRecord.resource_id == entry.object_id)))
    asset_ids = [row.id for row in assets]
    if asset_ids:
        for evidence_id in session.scalars(select(ImageEvidenceRecord.id).where(ImageEvidenceRecord.image_asset_id.in_(asset_ids))):
            delete_evidence(evidence_id)


def _chunk_payload(row: ChunkRecord) -> dict[str, object]:
    return {
        "id": row.id, "project_id": row.project_id, "resource_id": row.resource_id,
        "section": row.section, "text": row.text, "page_number": row.page_start,
        "parent_chunk_id": row.parent_chunk_id, "root_chunk_id": row.root_chunk_id,
        "chunk_level": row.chunk_level, "chunk_idx": row.chunk_idx,
        "filename": row.filename, "file_type": row.file_type,
    }


def _resource_reindex(session, entry: TrashEntryRecord) -> str:
    if os.getenv("MILVUS_ENABLED", "false").lower() != "true":
        return "deferred"
    resource = session.get(ResourceRecord, entry.object_id)
    if resource is None or not is_active(resource):
        return "completed"
    from app.image_evidence_store import index_evidence
    from app.milvus_store import index_chunks

    index_chunks([_chunk_payload(row) for row in _resource_chunks(session, resource.id) if row.chunk_level == 3])
    assets = list(session.scalars(select(ImageAssetRecord).where(ImageAssetRecord.resource_id == resource.id)))
    for asset in assets:
        if asset.privacy_status not in {"low_risk", "approved_local"} or asset.processing_status != "completed":
            continue
        for evidence in session.scalars(select(ImageEvidenceRecord).where(
            ImageEvidenceRecord.image_asset_id == asset.id,
            ImageEvidenceRecord.status == "completed",
            ImageEvidenceRecord.review_status == "eligible",
        )):
            index_evidence({
                "id": evidence.id, "project_id": evidence.project_id, "image_asset_id": evidence.image_asset_id,
                "resource_id": resource.id, "evidence_kind": evidence.evidence_kind,
                "page_number": asset.page_number, "text": evidence.text,
            })
    return "completed"


def _safe_remove_image_paths(session, *, project_id: str, paths: list[str]) -> None:
    for value in set(paths):
        remaining = _count(session, select(func.count(ImageAssetRecord.id)).where(ImageAssetRecord.storage_path == value))
        if remaining:
            continue
        path = _safe_private_path(value)
        if path is None or not path.exists():
            continue
        project_root = (storage_root / "projects" / project_id / "multimodal").resolve()
        if project_root in path.parents:
            path.unlink(missing_ok=True)


def _clear_result_artifacts(session, *, plan_ids: list[str]) -> None:
    if not plan_ids:
        return
    runs = list(session.scalars(select(RunRecord).where(RunRecord.plan_id.in_(plan_ids))))
    run_ids = [row.id for row in runs]
    for run in runs:
        output = _safe_private_path(run.output_path)
        if output is not None and output.exists():
            root = (storage_root / "projects").resolve()
            if root in output.parents:
                shutil.rmtree(output) if output.is_dir() else output.unlink(missing_ok=True)
        run.output_path, run.artifacts_json, run.results_json = None, "[]", "{}"
        run.status, run.message = "source_purged", "上游来源已永久清除；结果制品已按研究者选择移除"
    if not run_ids:
        return
    exports = list(session.scalars(select(ResultExportRecord).where(ResultExportRecord.run_id.in_(run_ids))))
    for export in exports:
        archive = _safe_private_path(export.storage_path)
        if archive is not None and archive.exists():
            archive.unlink(missing_ok=True)
        export.status, export.storage_path, export.manifest_json, export.filename = "purged", "", "{}", "purged-delivery.zip"
    for item in session.scalars(select(ResultInterpretationRecord).where(ResultInterpretationRecord.run_id.in_(run_ids))):
        item.interpretation_json, item.quality_json = "{}", "{}"
    for item in session.scalars(select(EvidenceMapRecord).where(EvidenceMapRecord.run_id.in_(run_ids))):
        item.map_json, item.quality_json = "{}", "{}"
    for item in session.scalars(select(ScientificDraftRecord).where(ScientificDraftRecord.run_id.in_(run_ids))):
        item.draft_json, item.quality_json, item.requirements_json = "{}", "{}", "{}"
    memory_ids = list(session.scalars(select(MemorySourceRecord.memory_id).where(
        MemorySourceRecord.artifact_type == "analysis_run", MemorySourceRecord.artifact_id.in_(run_ids),
    )))
    for memory_id in set(memory_ids):
        card = session.get(MemoryCardRecord, memory_id)
        if card is None or card.status == "revoked":
            continue
        card.status, card.revoked_at, card.revoke_reason = "revoked", utc_now(), "上游统计来源已永久清除"
        session.add(MemoryIndexSyncRecord(id=_id(), project_id=card.project_id, memory_id=card.id, operation="delete", status="queued"))
        session.add(MemoryGraphSyncRecord(id=_id(), project_id=card.project_id, memory_id=card.id, operation="delete", status="queued"))


def _purge_entry(session, entry: TrashEntryRecord, *, remove_downstream_artifacts: bool) -> None:
    record = _record_for(session, project_id=entry.project_id, object_type=entry.object_type, object_id=entry.object_id)
    if isinstance(record, ResourceRecord):
        assets = list(session.scalars(select(ImageAssetRecord).where(ImageAssetRecord.resource_id == record.id)))
        image_paths = [row.storage_path for row in assets]
        asset_ids = [row.id for row in assets]
        if asset_ids:
            evidence_ids = list(session.scalars(select(ImageEvidenceRecord.id).where(ImageEvidenceRecord.image_asset_id.in_(asset_ids))))
            if evidence_ids:
                session.execute(delete(ImageEvidenceIndexSyncRecord).where(ImageEvidenceIndexSyncRecord.image_evidence_id.in_(evidence_ids)))
            session.execute(delete(ImageEvidenceRecord).where(ImageEvidenceRecord.image_asset_id.in_(asset_ids)))
            session.execute(delete(ImageProcessingOutboxRecord).where(ImageProcessingOutboxRecord.image_asset_id.in_(asset_ids)))
            session.execute(delete(ImagePrivacyReviewRecord).where(ImagePrivacyReviewRecord.image_asset_id.in_(asset_ids)))
            session.execute(delete(ImageAssetRecord).where(ImageAssetRecord.id.in_(asset_ids)))
        session.execute(delete(MethodProfileRecord).where(MethodProfileRecord.resource_id == record.id))
        session.execute(delete(MethodExtractionCacheRecord).where(MethodExtractionCacheRecord.resource_id == record.id))
        session.execute(delete(ChunkRecord).where(ChunkRecord.resource_id == record.id))
        _safe_remove_image_paths(session, project_id=entry.project_id, paths=image_paths)
        record.name, record.storage_path, record.extracted_text = "[已永久删除的知识资源]", None, ""
        record.active_parse_version_id, record.lifecycle_state, record.trashed_at = None, "purged", utc_now()
    elif isinstance(record, DatasetRecord):
        if remove_downstream_artifacts:
            plan_ids = list(session.scalars(select(PlanRecord.id).where(PlanRecord.dataset_id == record.id)))
            _clear_result_artifacts(session, plan_ids=plan_ids)
        record.name, record.storage_path, record.profile_json, record.folder_id = "[已永久删除的数据集]", "", "{}", None
        record.lifecycle_state, record.trashed_at = "purged", utc_now()
    elif isinstance(record, DatasetFolderRecord):
        record.lifecycle_state, record.trashed_at = "purged", utc_now()
    elif isinstance(record, DataBundleRecord):
        record.name, record.research_question, record.confirmation_json, record.status = "[已永久删除的数据包]", "", "{}", "purged"
        record.lifecycle_state, record.trashed_at = "purged", utc_now()
    elif isinstance(record, CompositeAnalysisPlanRecord):
        record.research_question, record.confirmation_json, record.status = "", "{}", "purged"
        record.lifecycle_state, record.trashed_at = "purged", utc_now()
    elif isinstance(record, PlanRecord):
        if remove_downstream_artifacts:
            _clear_result_artifacts(session, plan_ids=[record.id])
        record.research_question, record.config_json, record.validation_json, record.approval_json, record.status = "", "{}", "{}", "{}", "purged"
        record.lifecycle_state, record.trashed_at = "purged", utc_now()
    _remove_trash_storage(entry)
    entry.status, entry.purged_at = "purged", utc_now()
    _artifact(session, entry, reason="object_purged")


def process_trash_operations(*, limit: int = 24) -> dict[str, int]:
    """Consume projection/purge requests without making delete endpoints wait."""
    from app.database import SessionLocal

    with SessionLocal() as session:
        operation_ids = list(session.scalars(select(TrashOperationRecord.id).where(
            TrashOperationRecord.status.in_(("queued", "retrying")),
        ).order_by(TrashOperationRecord.created_at).limit(limit)))
    completed = deferred = failed = 0
    for operation_id in operation_ids:
        with SessionLocal.begin() as session:
            operation = session.get(TrashOperationRecord, operation_id)
            if operation is None or operation.status not in {"queued", "retrying"}:
                continue
            entry = session.get(TrashEntryRecord, operation.trash_entry_id)
            if entry is None:
                operation.status, operation.error_message, operation.completed_at = "completed", "回收站条目已不存在", utc_now()
                completed += 1
                continue
            operation.attempts += 1
            operation.last_attempt_at = utc_now()
            try:
                outcome = "completed"
                if operation.operation == "deindex" and entry.object_type == "knowledge_resource":
                    _resource_deindex(session, entry)
                elif operation.operation == "reindex" and entry.object_type == "knowledge_resource":
                    outcome = _resource_reindex(session, entry)
                elif operation.operation == "purge":
                    _purge_entry(session, entry, remove_downstream_artifacts=bool(_loads(operation.payload_json, {}).get("remove_downstream_artifacts")))
                if outcome == "deferred":
                    operation.status, operation.error_message, operation.completed_at = "deferred", "Milvus 索引未配置；恢复后将在下一次可用索引时重试", None
                    deferred += 1
                else:
                    operation.status, operation.error_message, operation.completed_at = "completed", "", utc_now()
                    completed += 1
            except Exception as exc:
                operation.error_message = f"{type(exc).__name__}: {str(exc)[:500]}"
                operation.status = "retrying" if operation.attempts < 12 else "failed"
                failed += 1
    return {"completed": completed, "deferred": deferred, "failed": failed}


def queue_expired_purges(session, *, project_id: str | None = None) -> int:
    """Queue opt-in expiry cleanup. Default 0 means no automatic purging."""
    retention_days = trash_retention_days()
    if retention_days <= 0:
        return 0
    now = utc_now()
    query = select(TrashEntryRecord).where(TrashEntryRecord.status == "trashed", TrashEntryRecord.purge_after.is_not(None), TrashEntryRecord.purge_after <= now)
    if project_id:
        query = query.where(TrashEntryRecord.project_id == project_id)
    count = 0
    for entry in session.scalars(query):
        record = _record_for(session, project_id=entry.project_id, object_type=entry.object_type, object_id=entry.object_id)
        if _running_dependency_count(session, record):
            continue
        entry.status, record.lifecycle_state = "purging", "purging"
        _queue_operation(session, entry=entry, operation="purge", payload={"remove_downstream_artifacts": False, "automatic": True})
        _artifact(session, entry, reason="object_auto_purge_requested")
        count += 1
    return count


def purge_after_from_policy() -> object:
    """Return a UTC timestamp or None; split out for deterministic testing."""
    days = trash_retention_days()
    return utc_now() + timedelta(days=days) if days > 0 else None


def trash_retention_days() -> int:
    """Read the opt-in retention setting once with a safe public fallback."""
    try:
        return max(0, int(os.getenv("TRASH_AUTO_PURGE_DAYS", "0")))
    except ValueError:
        return 0
