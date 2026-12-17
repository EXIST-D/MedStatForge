"""Project-specific live search index and parser lineage shared by API and Worker."""
from sqlalchemy import select
from app.knowledge_privacy import redact

from app.database import (
    ChunkRecord, ImageAssetRecord, ImageEvidenceRecord, ProjectIndexVersionRecord, ResourceRecord,
)


def chunk_dict(chunk: ChunkRecord) -> dict[str, object]:
    return {
        "id": chunk.id, "resource_id": chunk.resource_id, "project_id": chunk.project_id,
        "ordinal": chunk.ordinal, "section": redact(chunk.section), "text": redact(chunk.text),
        "parse_version_id": chunk.parse_version_id,
        "page_start": chunk.page_start, "page_number": chunk.page_start,
        "filename": redact(chunk.filename or ""), "file_type": chunk.file_type,
        "chunk_level": chunk.chunk_level, "chunk_idx": chunk.chunk_idx,
        "parent_chunk_id": chunk.parent_chunk_id, "root_chunk_id": chunk.root_chunk_id,
    }


def chunks_for_resource(session, resource_id: str, *, parse_version_id: str | None = None) -> list[ChunkRecord]:
    resource = session.get(ResourceRecord, resource_id)
    if resource is None or resource.lifecycle_state != "active":
        return []
    active = parse_version_id if parse_version_id is not None else resource.active_parse_version_id
    statement = select(ChunkRecord).where(ChunkRecord.resource_id == resource_id)
    if active:
        statement = statement.where(ChunkRecord.parse_version_id == active)
    return list(session.scalars(statement.order_by(ChunkRecord.ordinal)))


def active_index_collection(session, project_id: str) -> str | None:
    row = session.scalar(
        select(ProjectIndexVersionRecord)
        .where(ProjectIndexVersionRecord.project_id == project_id, ProjectIndexVersionRecord.status == "active")
        .order_by(ProjectIndexVersionRecord.activated_at.desc())
        .limit(1)
    )
    return row.collection_name if row is not None else None


def eligible_image_evidence(project_id: str):
    """Use the same authorization and parse lineage for search, sync and restore."""
    return (
        select(ImageEvidenceRecord, ImageAssetRecord)
        .join(ImageAssetRecord, ImageAssetRecord.id == ImageEvidenceRecord.image_asset_id)
        .join(ResourceRecord, ResourceRecord.id == ImageAssetRecord.resource_id)
        .where(
            ImageEvidenceRecord.project_id == project_id,
            ImageAssetRecord.project_id == project_id,
            ResourceRecord.project_id == project_id,
            ResourceRecord.lifecycle_state == "active",
            ResourceRecord.active_parse_version_id == ImageAssetRecord.parse_version_id,
            ImageAssetRecord.privacy_status.in_(["low_risk", "approved_local"]),
            ImageAssetRecord.processing_status == "completed",
            ImageEvidenceRecord.status == "completed",
            ImageEvidenceRecord.review_status == "eligible",
        )
    )


def image_index_entry(evidence: ImageEvidenceRecord, asset: ImageAssetRecord) -> dict[str, object]:
    return {
        "id": evidence.id, "project_id": evidence.project_id, "image_asset_id": asset.id,
        "resource_id": asset.resource_id, "evidence_kind": evidence.evidence_kind,
        "page_number": asset.page_number, "text": redact(evidence.text),
    }
