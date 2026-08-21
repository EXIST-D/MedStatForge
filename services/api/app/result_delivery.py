"""Private, allow-listed result delivery for completed analysis runs.

This module is deliberately independent from the Worker.  It never executes
statistics, trusts no browser-supplied filesystem path, and only exposes files
that the Worker recorded as artifacts below the exact project/run directory.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.database import PlanRecord, RunRecord


class DeliveryError(ValueError):
    """A safe, user-facing delivery boundary failure."""


_RAW_DATA_PATTERNS = (
    re.compile(r"^01_数据整理/(05|06)_"),
    re.compile(r"(^|/)source_data(/|$)"),
    re.compile(r"(^|/)(raw|input|patient|participant|subject)[_-]", re.IGNORECASE),
)
_DENIED_SUFFIXES = {".rds", ".rdata", ".rda", ".sav", ".dta", ".sas7bdat", ".parquet", ".feather"}
_MAX_EXPORT_BYTES = int(os.getenv("MEDSTATFORGE_EXPORT_MAX_BYTES", str(512 * 1024 * 1024)))


@dataclass(frozen=True)
class DeliveryArtifact:
    artifact_id: str
    path: str
    absolute_path: Path
    bytes: int
    sha256: str
    media_type: str


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _artifact_id(run_id: str, relative_path: str) -> str:
    return hashlib.sha256(f"result-delivery/v1:{run_id}:{relative_path}".encode("utf-8")).hexdigest()[:32]


def _media_type(path: Path) -> str:
    explicit = {
        ".csv": "text/csv; charset=utf-8",
        ".json": "application/json",
        ".md": "text/markdown; charset=utf-8",
        ".txt": "text/plain; charset=utf-8",
        ".yml": "application/x-yaml",
        ".yaml": "application/x-yaml",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }
    return explicit.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def _run_root(storage_root: Path, project_id: str, plan: PlanRecord, run: RunRecord) -> Path:
    expected = (storage_root / "projects" / project_id / "plans" / plan.id).resolve()
    if not run.output_path:
        raise DeliveryError("该运行尚未产生可交付结果目录")
    actual = Path(run.output_path).resolve()
    if actual != expected or not actual.is_dir():
        raise DeliveryError("运行结果目录未通过项目范围校验")
    return actual


def _is_patient_level(relative_path: str) -> bool:
    normalized = relative_path.replace("\\", "/")
    suffix = Path(normalized).suffix.lower()
    return suffix in _DENIED_SUFFIXES or any(pattern.search(normalized) for pattern in _RAW_DATA_PATTERNS)


def _declared_paths(run: RunRecord) -> list[str]:
    try:
        values = json.loads(run.artifacts_json or "[]")
    except json.JSONDecodeError as exc:
        raise DeliveryError("运行制品索引格式无效") from exc
    if not isinstance(values, list):
        raise DeliveryError("运行制品索引格式无效")
    result: list[str] = []
    for item in values:
        candidate = item.get("path") if isinstance(item, dict) else None
        if not isinstance(candidate, str) or not candidate.strip():
            continue
        normalized = candidate.replace("\\", "/").strip("/")
        if normalized and normalized not in result:
            result.append(normalized)
    return result


def delivery_artifacts(storage_root: Path, project_id: str, plan: PlanRecord, run: RunRecord) -> tuple[list[DeliveryArtifact], list[str]]:
    """Resolve public deliverables and excluded sensitive paths from one run.

    Both the relative path and the resolved target are checked.  A browser can
    only later refer to the opaque artifact ID; it never contributes a path.
    """

    root = _run_root(storage_root, project_id, plan, run)
    allowed: list[DeliveryArtifact] = []
    excluded: list[str] = []
    for relative in _declared_paths(run):
        target = (root / relative).resolve()
        if root not in target.parents or not target.is_file():
            continue
        if _is_patient_level(relative):
            excluded.append(relative)
            continue
        allowed.append(DeliveryArtifact(
            artifact_id=_artifact_id(run.id, relative), path=relative, absolute_path=target,
            bytes=target.stat().st_size, sha256=_sha256_file(target), media_type=_media_type(target),
        ))
    return sorted(allowed, key=lambda item: item.path), sorted(excluded)


def delivery_artifact_dict(item: DeliveryArtifact) -> dict[str, object]:
    return {
        "artifact_id": item.artifact_id,
        "path": item.path,
        "bytes": item.bytes,
        "sha256": item.sha256,
        "media_type": item.media_type,
        "downloadable": True,
    }


def resolve_delivery_artifact(
    storage_root: Path, project_id: str, plan: PlanRecord, run: RunRecord, artifact_id: str,
) -> DeliveryArtifact:
    for artifact in delivery_artifacts(storage_root, project_id, plan, run)[0]:
        if artifact.artifact_id == artifact_id:
            return artifact
    raise DeliveryError("可下载制品不存在")


def build_delivery_export(
    storage_root: Path,
    project_id: str,
    plan: PlanRecord,
    run: RunRecord,
    *,
    include_runtime: bool,
) -> tuple[str, Path, str, dict[str, Any]]:
    artifacts, excluded = delivery_artifacts(storage_root, project_id, plan, run)
    selected = [item for item in artifacts if include_runtime or not item.path.startswith("runtime/")]
    total = sum(item.bytes for item in selected)
    if total > _MAX_EXPORT_BYTES:
        raise DeliveryError("交付制品超出本地导出大小上限，请先缩小导出范围")
    export_id = str(uuid4())
    export_dir = storage_root / "projects" / project_id / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    destination = export_dir / f"run-{run.id[:8]}-{export_id[:8]}-delivery.zip"
    temporary = destination.with_suffix(".zip.part")
    manifest: dict[str, Any] = {
        "schema_version": "result-delivery/v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "project_id": project_id,
        "run_id": run.id,
        "analysis_plan_id": plan.id,
        "analysis_plan_hash": plan.approved_hash or plan.plan_hash,
        "includes_runtime": include_runtime,
        "contains_patient_level_data": False,
        "excluded_patient_level_artifacts": excluded,
        "artifacts": [delivery_artifact_dict(item) for item in selected],
    }
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for artifact in selected:
                archive.write(artifact.absolute_path, arcname=artifact.path)
            archive.writestr("EXPORT_MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return export_id, destination, _sha256_file(destination), manifest
