"""Append-only version index for durable, project-scoped research artifacts."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from app.database import ArtifactVersionRecord


def _digest(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


_FORBIDDEN_RAW_KEYS = {
    "chunk", "chunks", "extracted_text", "raw", "raw_data", "raw_rows", "patient_rows",
    "row_values", "source_text", "document_text",
}


def _assert_reference_only(value: Any, *, path: str = "payload") -> None:
    """Reject accidental raw RAG/data material before it reaches audit tables."""
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key).lower() in _FORBIDDEN_RAW_KEYS:
                raise ValueError(f"artifact 版本索引不能保存原始内容字段：{path}.{key}")
            _assert_reference_only(nested, path=f"{path}.{key}")
    elif isinstance(value, list):
        for index, nested in enumerate(value):
            _assert_reference_only(nested, path=f"{path}[{index}]")


def record_artifact_version(
    session,
    *,
    project_id: str,
    artifact_type: str,
    artifact_id: str,
    payload: dict[str, Any],
    metadata: dict[str, Any] | None = None,
    reason: str = "unspecified",
    schema_version: str = "artifact/v1",
) -> ArtifactVersionRecord:
    """Append an immutable reference; the artifact itself remains source of truth."""
    _assert_reference_only(payload)
    _assert_reference_only(metadata or {}, path="metadata")
    # The application intentionally uses ``autoflush=False``. Flush prior
    # version rows here so several immutable revisions in one transaction form
    # one linear chain rather than racing on version=1.
    session.flush()
    previous = session.scalars(
        select(ArtifactVersionRecord)
        .where(
            ArtifactVersionRecord.project_id == project_id,
            ArtifactVersionRecord.artifact_type == artifact_type,
            ArtifactVersionRecord.artifact_id == artifact_id,
        )
        .order_by(ArtifactVersionRecord.version.desc())
        .limit(1)
    ).first()
    record = ArtifactVersionRecord(
        id=str(uuid4()), project_id=project_id, artifact_type=artifact_type, artifact_id=artifact_id,
        version=(previous.version + 1) if previous else 1,
        parent_version_id=previous.id if previous else None,
        content_sha256=_digest(payload), metadata_json=json.dumps(metadata or {}, ensure_ascii=False),
        reason=reason[:80], schema_version=schema_version[:40],
    )
    session.add(record)
    return record


def artifact_version_dict(record: ArtifactVersionRecord) -> dict[str, Any]:
    return {
        "id": record.id, "project_id": record.project_id, "artifact_type": record.artifact_type,
        "artifact_id": record.artifact_id, "version": record.version, "parent_version_id": record.parent_version_id,
        "content_sha256": record.content_sha256, "metadata": json.loads(record.metadata_json or "{}"),
        "reason": record.reason, "schema_version": record.schema_version,
        "created_at": record.created_at.isoformat(),
    }
