"""Privacy-gated multimodal evidence for project-private documents.

This module deliberately treats an image as a versioned source occurrence,
not as an arbitrary prompt attachment.  The sequence is immutable extraction
→ quality assessment → local privacy gate → bounded OCR/caption/tags → index
outbox.  Only sanitised evidence text can reach search or an Agent citation.
"""

from __future__ import annotations
from app.knowledge_privacy import redact
from app.research_documents import chart_kind

import base64
import binascii
import hashlib
import io
import json
import os
import re
import zipfile
from collections import Counter
from pathlib import Path
from typing import Iterable
from uuid import uuid4

import httpx
from PIL import Image, ImageStat
from sqlalchemy import select

from app.artifact_versions import record_artifact_version
from app.database import (
    ImageAssetRecord,
    ImageEvidenceIndexSyncRecord,
    ImageEvidenceRecord,
    ImagePrivacyReviewRecord,
    ImageProcessingOutboxRecord,
    KnowledgeIngestionJobRecord,
    ResourceParseVersionRecord,
    ResourceRecord,
    SessionLocal,
    utc_now,
)
from app.document_parser import sanitize_text
from app.knowledge_index import eligible_image_evidence, image_index_entry


MULTIMODAL_SCHEMA_VERSION = "multimodal-document/v1"
storage_root = Path(os.getenv("STORAGE_ROOT", "/tmp/medstatforge")).resolve()
MIN_IMAGE_PIXELS = int(os.getenv("MULTIMODAL_MIN_IMAGE_PIXELS", "20000"))
MAX_IMAGES_PER_RESOURCE = int(os.getenv("MULTIMODAL_MAX_IMAGES_PER_RESOURCE", "80"))
MAX_RENDERED_PAGES = int(os.getenv("MULTIMODAL_MAX_RENDERED_PAGES", "8"))

_IDENTITY_NUMBER = re.compile(r"(?<!\d)\d{17}[0-9Xx](?!\d)")
_PHONE = re.compile(r"(?<!\d)(?:1[3-9]\d{9}|(?:\+?86[- ]?)?1[3-9]\d{9})(?!\d)")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_MEDICAL_IDENTIFIER = re.compile(r"(?:姓名|病案号|住院号|门诊号|身份证|患者(?:姓名|编号)?|病例号)\s*[:：]?\s*[^\n,，;；]{1,80}", re.I)


def _id() -> str:
    return str(uuid4())


def _digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _safe_path(value: str | Path) -> Path:
    path = Path(value).resolve()
    if storage_root not in path.parents and path != storage_root:
        raise ValueError("视觉处理只能访问项目私有存储中的文件")
    return path


def assess_image_quality(width: int, height: int, byte_size: int, *, source_kind: str) -> dict[str, object]:
    """Return inspectable technical quality metadata without visual content."""
    pixels = max(0, int(width)) * max(0, int(height))
    aspect_ratio = round(width / height, 4) if height else None
    reasons: list[str] = []
    score = 100
    if pixels < MIN_IMAGE_PIXELS:
        reasons.append("too_small")
        score -= 70
    elif pixels < 80_000:
        reasons.append("limited_resolution")
        score -= 20
    if min(width, height) < 80:
        reasons.append("short_side_too_small")
        score -= 30
    if byte_size < 1024:
        reasons.append("near_empty")
        score -= 35
    if aspect_ratio is not None and aspect_ratio > 10:
        reasons.append("extreme_aspect_ratio")
        score -= 15
    return {
        "schema_version": "image-quality/v1",
        "width": int(width), "height": int(height), "pixels": pixels,
        "byte_size": int(byte_size), "aspect_ratio": aspect_ratio,
        "source_kind": source_kind, "quality_score": max(0, min(100, score)),
        "eligible_for_visual_processing": pixels >= MIN_IMAGE_PIXELS and score >= 45,
        "reasons": reasons,
    }


def _image_quality_from_bytes(payload: bytes, *, source_kind: str) -> tuple[Image.Image, dict[str, object], str]:
    image = Image.open(io.BytesIO(payload))
    image.load()
    if image.mode not in {"RGB", "RGBA", "L"}:
        image = image.convert("RGB")
    width, height = image.size
    quality = assess_image_quality(width, height, len(payload), source_kind=source_kind)
    # Variance is a safe technical quality feature. It helps distinguish
    # blank scans from potentially meaningful evidence without storing pixels.
    try:
        stat = ImageStat.Stat(image.convert("L").resize((min(256, width), min(256, height))))
        variance = float(stat.var[0]) if stat.var else 0.0
        quality["luminance_variance"] = round(variance, 3)
        if variance < 1.0:
            quality["quality_score"] = max(0, int(quality["quality_score"]) - 30)
            quality["eligible_for_visual_processing"] = False
            quality["reasons"] = [*list(quality["reasons"]), "near_uniform"]
    except Exception:
        pass
    output = io.BytesIO()
    (image.convert("RGBA") if image.mode == "RGBA" else image.convert("RGB")).save(output, format="PNG", optimize=True)
    return image, quality, "image/png"


def privacy_assessment(text: str, *, face_count: int = 0, qr_detected: bool = False) -> dict[str, object]:
    """Conservative local privacy classification; text never gets persisted here."""
    clean = sanitize_text(text)[:40_000]
    reasons: list[str] = []
    if _IDENTITY_NUMBER.search(clean):
        reasons.append("identity_number")
    if _PHONE.search(clean):
        reasons.append("phone_number")
    if _EMAIL.search(clean):
        reasons.append("email_address")
    if _MEDICAL_IDENTIFIER.search(clean):
        reasons.append("medical_identifier")
    if face_count > 0:
        reasons.append("face_detected")
    if qr_detected:
        reasons.append("qr_code_detected")
    return {
        "schema_version": "image-privacy/v1",
        "status": "requires_review" if reasons else "low_risk",
        "reasons": sorted(set(reasons)),
        "face_count": max(0, int(face_count)), "qr_detected": bool(qr_detected),
        "ocr_character_count": len(clean),
    }


def _destination(project_id: str, sha256: str) -> Path:
    return storage_root / "projects" / project_id / "multimodal" / sha256[:2] / f"{sha256}.png"


def _write_normalized_image(project_id: str, payload: bytes, *, source_kind: str) -> tuple[Path, str, dict[str, object], str]:
    image, quality, mime_type = _image_quality_from_bytes(payload, source_kind=source_kind)
    output = io.BytesIO()
    (image.convert("RGBA") if image.mode == "RGBA" else image.convert("RGB")).save(output, format="PNG", optimize=True)
    normalized = output.getvalue()
    sha256 = _digest(normalized)
    target = _destination(project_id, sha256)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_bytes(normalized)
    quality["normalized_mime_type"] = mime_type
    return target, sha256, quality, mime_type


def _pdf_occurrences(path: Path) -> Iterable[dict[str, object]]:
    import fitz

    document = fitz.open(path)
    try:
        for page_index in range(document.page_count):
            page = document.load_page(page_index)
            # get_images(full=True) is intentionally page-scoped: a reused
            # figure on two pages remains two cited occurrences.
            seen: set[int] = set()
            for raw in page.get_images(full=True):
                xref = int(raw[0])
                if xref <= 0 or xref in seen:
                    continue
                seen.add(xref)
                try:
                    extracted = document.extract_image(xref)
                    payload = extracted.get("image")
                    if not isinstance(payload, bytes) or not payload:
                        continue
                    rects = page.get_image_rects(xref)
                    rect = rects[0] if rects else None
                    bbox = {"x0": rect.x0, "y0": rect.y0, "x1": rect.x1, "y1": rect.y1} if rect else {}
                    yield {
                        "payload": payload, "source_kind": "embedded", "page_number": page_index + 1,
                        "anchor": f"pdf:xref:{xref}", "bbox": bbox,
                    }
                except Exception:
                    continue
    finally:
        document.close()


def _office_occurrences(path: Path) -> Iterable[dict[str, object]]:
    prefix = "word/media/" if path.suffix.lower() == ".docx" else "ppt/media/"
    with zipfile.ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            if not name.startswith(prefix) or name.endswith("/"):
                continue
            try:
                yield {"payload": archive.read(name), "source_kind": "office_embedded", "page_number": None, "anchor": f"office:{name}", "bbox": {}}
            except (KeyError, OSError):
                continue


def _html_occurrences(path: Path) -> Iterable[dict[str, object]]:
    from bs4 import BeautifulSoup

    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    soup = BeautifulSoup(text, "html.parser")
    for ordinal, tag in enumerate(soup.find_all("img"), start=1):
        source = str(tag.get("src") or "")
        if not source.startswith("data:image/") or "," not in source:
            # Never fetch external URLs as a side effect of document parsing.
            continue
        header, encoded = source.split(",", 1)
        if ";base64" not in header:
            continue
        try:
            yield {"payload": base64.b64decode(encoded, validate=True), "source_kind": "html_embedded", "page_number": None, "anchor": f"html:img:{ordinal}", "bbox": {}}
        except (ValueError, binascii.Error):  # type: ignore[name-defined]
            continue


def _rendered_pages(path: Path, *, max_pages: int) -> Iterable[dict[str, object]]:
    """Fallback for scans with no qualifying embedded visual evidence."""
    import fitz

    document = fitz.open(path)
    try:
        for page_index in range(min(document.page_count, max_pages)):
            page = document.load_page(page_index)
            pix = page.get_pixmap(matrix=fitz.Matrix(1.25, 1.25), alpha=False)
            yield {
                "payload": pix.tobytes("png"), "source_kind": "page_rendered", "page_number": page_index + 1,
                "anchor": f"pdf:rendered-page:{page_index + 1}", "bbox": {},
            }
    finally:
        document.close()


def _candidate_occurrences(path: Path, *, render_pdf_pages: bool) -> list[dict[str, object]]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        values = list(_pdf_occurrences(path))
        return values if values or not render_pdf_pages else list(_rendered_pages(path, max_pages=MAX_RENDERED_PAGES))
    if suffix in {".docx", ".pptx"}:
        return list(_office_occurrences(path))
    if suffix in {".html", ".htm"}:
        return list(_html_occurrences(path))
    if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
        try:
            return [{"payload": path.read_bytes(), "source_kind": "standalone", "page_number": 1, "anchor": "image:source", "bbox": {}}]
        except OSError:
            return []
    return []


def extract_document_image_occurrences(
    session,
    *,
    resource: ResourceRecord,
    parse_version_id: str,
    ingestion_job_id: str | None = None,
    render_pdf_pages: bool = False,
) -> list[ImageAssetRecord]:
    """Extract eligible image occurrences and append durable local work rows.

    Invalid, decorative and oversize candidates are recorded only through the
    parse-quality aggregate; they are not silently put into Agent-visible
    retrieval.  Each accepted occurrence is bound to a parser version.
    """
    if not resource.storage_path:
        return []
    path = _safe_path(resource.storage_path)
    if not path.is_file():
        return []
    extracted: list[ImageAssetRecord] = []
    existing = {
        (row.anchor, row.ordinal)
        for row in session.scalars(select(ImageAssetRecord).where(ImageAssetRecord.parse_version_id == parse_version_id)).all()
    }
    for ordinal, occurrence in enumerate(_candidate_occurrences(path, render_pdf_pages=render_pdf_pages), start=1):
        if len(extracted) >= MAX_IMAGES_PER_RESOURCE:
            break
        anchor = str(occurrence["anchor"])
        if (anchor, ordinal) in existing:
            continue
        try:
            target, sha256, quality, mime_type = _write_normalized_image(
                resource.project_id, bytes(occurrence["payload"]), source_kind=str(occurrence["source_kind"]),
            )
        except Exception:
            continue
        if not bool(quality.get("eligible_for_visual_processing")):
            # A 1x1 tracking image / logo should never become a captioning task.
            continue
        asset = ImageAssetRecord(
            id=_id(), project_id=resource.project_id, resource_id=resource.id, parse_version_id=parse_version_id,
            content_sha256=sha256, storage_path=str(target), source_kind=str(occurrence["source_kind"]),
            page_number=occurrence.get("page_number") if isinstance(occurrence.get("page_number"), int) else None,
            anchor=anchor, ordinal=ordinal, mime_type=mime_type,
            width=int(quality["width"]), height=int(quality["height"]), byte_size=int(quality["byte_size"]),
            bbox_json=json.dumps(occurrence.get("bbox") or {}, ensure_ascii=False), quality_json=json.dumps(quality, ensure_ascii=False),
            privacy_status="pending", privacy_reasons_json="[]", processing_status="queued",
        )
        session.add(asset)
        session.flush([asset])
        session.add(ImageProcessingOutboxRecord(
            # The first process job deliberately shares the occurrence ID:
            # it makes the initial extraction→queue hand-off auditable with a
            # single identifier. Later explicit privacy requeues use fresh IDs.
            id=asset.id, project_id=resource.project_id, image_asset_id=asset.id, ingestion_job_id=ingestion_job_id,
            operation="process", status="queued", payload_json=json.dumps({"schema_version": MULTIMODAL_SCHEMA_VERSION}, ensure_ascii=False),
        ))
        record_artifact_version(
            session, project_id=resource.project_id, artifact_type="image_asset", artifact_id=asset.id,
            payload={
                "image_asset_id": asset.id, "resource_id": resource.id, "parse_version_id": parse_version_id,
                "content_sha256": sha256, "source_kind": asset.source_kind, "page_number": asset.page_number,
                "anchor": asset.anchor, "ordinal": asset.ordinal, "mime_type": mime_type,
                "width": asset.width, "height": asset.height, "quality_score": quality.get("quality_score"),
                "privacy_status": "pending", "processing_status": "queued",
            }, metadata={"schema_version": MULTIMODAL_SCHEMA_VERSION}, reason="image_asset_extracted", schema_version="image-asset/v1",
        )
        extracted.append(asset)
    return extracted


def record_multimodal_parse_quality(session, *, parse_version_id: str, assets: list[ImageAssetRecord]) -> None:
    """Attach non-content visual extraction metrics to the parser lineage."""
    parse_version = session.get(ResourceParseVersionRecord, parse_version_id)
    if parse_version is None:
        return
    try:
        quality = json.loads(parse_version.quality_json or "{}")
    except json.JSONDecodeError:
        quality = {}
    quality["multimodal"] = {
        "schema_version": MULTIMODAL_SCHEMA_VERSION,
        "extracted_asset_count": len(assets),
        "source_kinds": dict(Counter(item.source_kind for item in assets)),
        "quality_eligible_count": len(assets),
        "privacy_policy": "local_scan_then_researcher_review_when_required",
        "evidence_policy": "no_image_binary_or_raw_ocr_in_artifact_versions",
    }
    parse_version.quality_json = json.dumps(quality, ensure_ascii=False)


def _local_analysis(asset: ImageAssetRecord) -> dict[str, object]:
    """A deterministic, local fallback used if the isolated vision service is unavailable."""
    # This is intentionally conservative and does not pretend an unavailable
    # neural model has described an image. It still yields useful, traceable
    # structural evidence for offline/private deployments.
    orientation = "横向" if asset.width > asset.height * 1.15 else "纵向" if asset.height > asset.width * 1.15 else "近方形"
    return {
        "processor": {"name": "local-visual-baseline", "version": "v1", "model_status": "fallback"},
        "privacy": privacy_assessment(""), "ocr": {"text": "", "confidence": 0.0},
        "caption": {"text": f"一张{orientation}文档图像（{asset.width}×{asset.height} 像素）；请结合其所在页码与正文解释。", "confidence": 0.35},
        "object_tags": [{"text": "文档图像", "confidence": 0.55}],
        "scene_tags": [{"text": "研究文献插图", "confidence": 0.55}],
    }


def _vision_analysis(asset: ImageAssetRecord, *, mode: str) -> dict[str, object]:
    endpoint = os.getenv("VISION_SERVICE_URL", "").strip().rstrip("/")
    if not endpoint:
        if mode == "privacy":
            return {"privacy": {"status": "requires_review", "reasons": ["privacy_service_unavailable"]}, "processor": {"name": "unavailable", "version": "v1", "model_status": "blocked"}}
        return _local_analysis(asset)
    try:
        response = httpx.post(
            f"{endpoint}/analyze", json={"file_path": asset.storage_path, "mode": mode},
            timeout=float(os.getenv("VISION_TIMEOUT_SECONDS", "75")),
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("vision_response_not_object")
        return payload
    except Exception:
        # Privacy must fail closed. A caller may later make an explicit local
        # researcher decision, but an unreachable scanner can never make an
        # image Agent-visible by default.
        if mode == "privacy":
            return {"privacy": {"status": "requires_review", "reasons": ["privacy_service_unavailable"]}, "processor": {"name": "unavailable", "version": "v1", "model_status": "blocked"}}
        return _local_analysis(asset)


def _evidence_kind_to_citation(kind: str) -> str:
    return "image_description" if kind == "caption" else "image_ocr" if kind == "ocr" else "image_tag"


def _create_evidence(session, asset: ImageAssetRecord, *, kind: str, text: str, confidence: float, processor: dict[str, object], review_status: str) -> ImageEvidenceRecord | None:
    cleaned = redact(sanitize_text(text)).strip()
    if not cleaned:
        return None
    existing = session.scalars(select(ImageEvidenceRecord).where(
        ImageEvidenceRecord.image_asset_id == asset.id,
        ImageEvidenceRecord.evidence_kind == kind,
        ImageEvidenceRecord.text == cleaned,
    )).first()
    if existing is not None:
        return existing
    row = ImageEvidenceRecord(
        id=_id(), project_id=asset.project_id, image_asset_id=asset.id, evidence_kind=kind, text=cleaned[:4_000],
        confidence=max(0.0, min(1.0, float(confidence))), processor_name=str(processor.get("name") or "local-visual"),
        processor_version=str(processor.get("version") or "v1"), status="completed", review_status=review_status,
        metadata_json=json.dumps({"citation_type": _evidence_kind_to_citation(kind), "model_status": processor.get("model_status", "unknown")}, ensure_ascii=False),
    )
    session.add(row); session.flush([row])
    if review_status == "eligible":
        session.add(ImageEvidenceIndexSyncRecord(id=_id(), project_id=asset.project_id, image_evidence_id=row.id, operation="upsert", status="queued"))
    return row


def _finish_ingestion_multimodal_step(session, job_id: str | None) -> None:
    if not job_id:
        return
    job = session.get(KnowledgeIngestionJobRecord, job_id)
    if job is None:
        return
    # SessionLocal has autoflush disabled. Count pending items only after the
    # final worker update is visible in this transaction.
    session.flush()
    pending = session.scalars(select(ImageProcessingOutboxRecord).where(
        ImageProcessingOutboxRecord.ingestion_job_id == job_id,
        ImageProcessingOutboxRecord.status.in_(["queued", "retrying", "processing"]),
    )).first()
    if pending is not None:
        return
    steps = json.loads(job.steps_json or "[]")
    for item in steps:
        if item.get("key") == "multimodal":
            item.update({"status": "completed", "percent": 100, "message": "图像证据已完成隐私检查与本地处理"})
    job.steps_json = json.dumps(steps, ensure_ascii=False)
    job.status, job.message = "completed", "知识库入库完成，可开始检索"


def process_multimodal_outbox(*, limit: int = 12) -> dict[str, int]:
    """Run local privacy-first processing outside the API request lifecycle."""
    result = {"completed": 0, "blocked": 0, "failed": 0, "deferred": 0}
    with SessionLocal() as session:
        ids = [row.id for row in session.scalars(select(ImageProcessingOutboxRecord).where(
            ImageProcessingOutboxRecord.status.in_(["queued", "retrying"]),
        ).order_by(ImageProcessingOutboxRecord.created_at).limit(limit))]
    for outbox_id in ids:
        with SessionLocal.begin() as session:
            row = session.get(ImageProcessingOutboxRecord, outbox_id)
            if row is None or row.status not in {"queued", "retrying"}:
                continue
            asset = session.get(ImageAssetRecord, row.image_asset_id)
            if asset is None:
                row.status, row.error_message, row.completed_at = "failed", "image asset missing", utc_now(); result["failed"] += 1; continue
            row.attempts += 1; row.last_attempt_at = utc_now()
            if asset.privacy_status in {"requires_review", "quarantined"}:
                row.status, row.error_message, row.completed_at = "blocked", "requires researcher privacy review", utc_now()
                asset.processing_status = "blocked"; result["blocked"] += 1; _finish_ingestion_multimodal_step(session, row.ingestion_job_id); continue
            if asset.privacy_status not in {"pending", "low_risk", "approved_local"}:
                row.status, row.error_message, row.completed_at = "failed", "unsupported privacy state", utc_now(); result["failed"] += 1; continue
            asset.processing_status = "processing"

        # First do the strictly local privacy-only scan. No external visual
        # model exists in this architecture; the distinct service also mounts
        # only the project data volume read-only.
        with SessionLocal() as session:
            asset = session.get(ImageAssetRecord, row.image_asset_id)
            if asset is None:
                continue
            privacy_result = _vision_analysis(asset, mode="privacy")
        privacy = privacy_result.get("privacy") if isinstance(privacy_result.get("privacy"), dict) else privacy_assessment("")
        with SessionLocal.begin() as session:
            row = session.get(ImageProcessingOutboxRecord, outbox_id); asset = session.get(ImageAssetRecord, row.image_asset_id) if row else None
            if row is None or asset is None:
                continue
            if asset.privacy_status == "pending":
                asset.privacy_status = str(privacy.get("status") or "requires_review")
                asset.privacy_reasons_json = json.dumps(privacy.get("reasons") or [], ensure_ascii=False)
            if asset.privacy_status == "requires_review":
                asset.processing_status = "blocked"; row.status, row.error_message, row.completed_at = "blocked", "requires researcher privacy review", utc_now()
                record_artifact_version(session, project_id=asset.project_id, artifact_type="image_asset", artifact_id=asset.id,
                    payload={"image_asset_id": asset.id, "resource_id": asset.resource_id, "parse_version_id": asset.parse_version_id, "privacy_status": asset.privacy_status, "processing_status": asset.processing_status, "privacy_reasons": json.loads(asset.privacy_reasons_json or "[]")},
                    metadata={"schema_version": MULTIMODAL_SCHEMA_VERSION}, reason="image_privacy_blocked", schema_version="image-asset/v1")
                result["blocked"] += 1; _finish_ingestion_multimodal_step(session, row.ingestion_job_id); continue

        with SessionLocal() as session:
            asset = session.get(ImageAssetRecord, row.image_asset_id)
            if asset is None:
                continue
            analysis = _vision_analysis(asset, mode="describe")
        try:
            with SessionLocal.begin() as session:
                row = session.get(ImageProcessingOutboxRecord, outbox_id); asset = session.get(ImageAssetRecord, row.image_asset_id) if row else None
                if row is None or asset is None:
                    continue
                processor = analysis.get("processor") if isinstance(analysis.get("processor"), dict) else {}
                review_status = "eligible" if asset.privacy_status == "low_risk" else "needs_review"
                ocr = analysis.get("ocr") if isinstance(analysis.get("ocr"), dict) else {}
                caption = analysis.get("caption") if isinstance(analysis.get("caption"), dict) else {}
                _create_evidence(session, asset, kind="ocr", text=str(ocr.get("text") or ""), confidence=float(ocr.get("confidence") or 0), processor=processor, review_status=review_status)
                _create_evidence(session, asset, kind="caption", text=str(caption.get("text") or ""), confidence=float(caption.get("confidence") or 0), processor=processor, review_status=review_status)
                chart = chart_kind(str(ocr.get("text") or "") + " " + str(caption.get("text") or ""))
                if chart != "figure":
                    _create_evidence(session, asset, kind="scene_tag", text=f"{chart} chart (verify source)",
                                     confidence=0, processor=processor, review_status=review_status)
                for key, evidence_kind in (("object_tags", "object_tag"), ("scene_tags", "scene_tag")):
                    for tag in analysis.get(key) or []:
                        if isinstance(tag, dict):
                            _create_evidence(session, asset, kind=evidence_kind, text=str(tag.get("text") or ""), confidence=float(tag.get("confidence") or 0), processor=processor, review_status=review_status)
                asset.processing_status = "completed"; row.status, row.error_message, row.completed_at = "completed", "", utc_now()
                record_artifact_version(session, project_id=asset.project_id, artifact_type="image_asset", artifact_id=asset.id,
                    payload={"image_asset_id": asset.id, "resource_id": asset.resource_id, "parse_version_id": asset.parse_version_id, "privacy_status": asset.privacy_status, "processing_status": asset.processing_status, "evidence_kinds": sorted({item.evidence_kind for item in session.scalars(select(ImageEvidenceRecord).where(ImageEvidenceRecord.image_asset_id == asset.id)).all()})},
                    metadata={"schema_version": MULTIMODAL_SCHEMA_VERSION, "processor": {"name": processor.get("name"), "version": processor.get("version")}}, reason="image_evidence_processed", schema_version="image-asset/v1")
                result["completed"] += 1; _finish_ingestion_multimodal_step(session, row.ingestion_job_id)
        except Exception as exc:
            with SessionLocal.begin() as session:
                row = session.get(ImageProcessingOutboxRecord, outbox_id)
                if row is not None:
                    row.status = "retrying" if row.attempts < 5 else "failed"; row.error_message = f"{type(exc).__name__}: {str(exc)[:400]}"
            result["failed"] += 1
    return result


def process_image_evidence_index_syncs(*, limit: int = 24) -> dict[str, int]:
    """Project the eligible evidence into Milvus without weakening DB gates."""
    outcome = {"completed": 0, "deferred": 0, "failed": 0}
    with SessionLocal() as session:
        ids = [row.id for row in session.scalars(select(ImageEvidenceIndexSyncRecord).where(
            ImageEvidenceIndexSyncRecord.status.in_(["queued", "retrying"]),
        ).order_by(ImageEvidenceIndexSyncRecord.created_at).limit(limit))]
    for sync_id in ids:
        with SessionLocal.begin() as session:
            row = session.get(ImageEvidenceIndexSyncRecord, sync_id)
            if row is None or row.status not in {"queued", "retrying"}:
                continue
            row.attempts += 1
            row.last_attempt_at = utc_now()
            entry = session.execute(
                eligible_image_evidence(row.project_id).where(ImageEvidenceRecord.id == row.image_evidence_id)
            ).one_or_none()
            if row.operation != "delete" and entry is None:
                row.status, row.error_message, row.completed_at = "blocked", "evidence is not eligible for retrieval", utc_now()
                continue
            if os.getenv("MILVUS_ENABLED", "false").lower() != "true":
                row.status, row.error_message = "deferred", "Milvus image evidence index is not configured"; outcome["deferred"] += 1; continue
            try:
                from app.image_evidence_store import delete_evidence, index_evidence
                if row.operation == "delete":
                    delete_evidence(row.image_evidence_id)
                else:
                    index_evidence(image_index_entry(*entry))
                row.status, row.error_message, row.completed_at = "completed", "", utc_now(); outcome["completed"] += 1
            except Exception as exc:
                row.status = "retrying" if row.attempts < 8 else "failed"; row.error_message = f"{type(exc).__name__}: {str(exc)[:400]}"; outcome["failed"] += 1
    return outcome


def image_evidence_dict(asset: ImageAssetRecord, evidence: list[ImageEvidenceRecord]) -> dict[str, object]:
    def item(row: ImageEvidenceRecord) -> dict[str, object]:
        return {
            "id": row.id, "kind": row.evidence_kind, "text": row.text, "confidence": row.confidence,
            "status": row.status, "review_status": row.review_status,
            "processor": {"name": row.processor_name, "version": row.processor_version},
            "citation": {"evidence_type": _evidence_kind_to_citation(row.evidence_kind), "image_asset_id": asset.id, "resource_id": asset.resource_id, "page": asset.page_number, "anchor": asset.anchor},
        }
    return {
        "id": asset.id, "resource_id": asset.resource_id, "project_id": asset.project_id,
        "source": {"parse_version_id": asset.parse_version_id, "kind": asset.source_kind, "page": asset.page_number, "anchor": asset.anchor, "bbox": json.loads(asset.bbox_json or "{}")},
        "technical": {"mime_type": asset.mime_type, "width": asset.width, "height": asset.height, "byte_size": asset.byte_size, "quality": json.loads(asset.quality_json or "{}")},
        "privacy": {"status": asset.privacy_status, "reasons": json.loads(asset.privacy_reasons_json or "[]")},
        "processing": {"status": asset.processing_status, "preview_allowed": asset.privacy_status in {"low_risk", "approved_local"}},
        "evidence": [item(row) for row in evidence],
    }


def list_resource_images(session, *, project_id: str, resource_id: str) -> list[dict[str, object]]:
    assets = session.scalars(select(ImageAssetRecord).where(ImageAssetRecord.project_id == project_id, ImageAssetRecord.resource_id == resource_id).order_by(ImageAssetRecord.page_number, ImageAssetRecord.ordinal)).all()
    if not assets:
        return []
    evidence = session.scalars(select(ImageEvidenceRecord).where(ImageEvidenceRecord.image_asset_id.in_([item.id for item in assets])).order_by(ImageEvidenceRecord.created_at)).all()
    by_asset: dict[str, list[ImageEvidenceRecord]] = {}
    for row in evidence:
        by_asset.setdefault(row.image_asset_id, []).append(row)
    return [image_evidence_dict(item, by_asset.get(item.id, [])) for item in assets]


def review_image_privacy(session, *, asset: ImageAssetRecord, decision: str, reviewed_by: str, comment: str) -> dict[str, object]:
    if decision not in {"quarantine", "allow_private_processing", "approve_private_retrieval"}:
        raise ValueError("不支持的图像隐私审阅决定")
    risk = {"privacy_status": asset.privacy_status, "reasons": json.loads(asset.privacy_reasons_json or "[]")}
    session.add(ImagePrivacyReviewRecord(id=_id(), project_id=asset.project_id, image_asset_id=asset.id, decision=decision, reviewed_by=reviewed_by.strip(), comment=comment.strip(), risk_snapshot_json=json.dumps(risk, ensure_ascii=False)))
    if decision == "quarantine":
        asset.privacy_status, asset.processing_status = "quarantined", "blocked"
    elif decision == "allow_private_processing":
        asset.privacy_status, asset.processing_status = "approved_local", "queued"
        session.add(ImageProcessingOutboxRecord(id=_id(), project_id=asset.project_id, image_asset_id=asset.id, operation="process", status="queued", payload_json="{}"))
    else:
        if asset.privacy_status not in {"approved_local", "low_risk"}:
            raise ValueError("必须先允许本地处理后，才能批准私有图像检索")
        for evidence in session.scalars(select(ImageEvidenceRecord).where(ImageEvidenceRecord.image_asset_id == asset.id)).all():
            evidence.review_status = "eligible"
            session.add(ImageEvidenceIndexSyncRecord(id=_id(), project_id=asset.project_id, image_evidence_id=evidence.id, operation="upsert", status="queued"))
    record_artifact_version(session, project_id=asset.project_id, artifact_type="image_asset", artifact_id=asset.id,
        payload={"image_asset_id": asset.id, "resource_id": asset.resource_id, "parse_version_id": asset.parse_version_id, "privacy_status": asset.privacy_status, "processing_status": asset.processing_status, "review_decision": decision},
        metadata={"reviewed_by": reviewed_by.strip(), "schema_version": MULTIMODAL_SCHEMA_VERSION}, reason="image_privacy_reviewed", schema_version="image-asset/v1")
    evidence = session.scalars(select(ImageEvidenceRecord).where(ImageEvidenceRecord.image_asset_id == asset.id)).all()
    return image_evidence_dict(asset, evidence)


def search_image_evidence(session, *, project_id: str, query: str, limit: int = 8, resource_ids: list[str] | None = None) -> list[dict[str, object]]:
    """Use the index for ranking only. Always fetch eligible text and citations from the DB."""
    if not query.strip() or limit < 1:
        return []
    query = redact(query)
    statement = eligible_image_evidence(project_id)
    if resource_ids is not None:
        statement = statement.where(ImageAssetRecord.resource_id.in_(resource_ids))
    ranked: list[tuple[float, ImageEvidenceRecord, ImageAssetRecord]] = []
    if os.getenv("MILVUS_ENABLED", "false").lower() == "true":
        if not session.scalar(select(statement.exists())):
            return []
        from app.image_evidence_store import hybrid_search
        try:
            candidates = hybrid_search(project_id, query, limit=max(12, limit * 2), resource_ids=resource_ids)
        except Exception:
            candidates = []
        scores = {hit["evidence_id"]: float(hit["score"]) for hit in candidates if hit.get("evidence_id")}
        if scores:
            matches = statement.where(ImageEvidenceRecord.id.in_(scores))
            ranked = [(scores[evidence.id], evidence, asset) for evidence, asset in session.execute(matches)]
    if not ranked:
        terms = set(re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]{1,2}", query.lower()))
        for evidence, asset in session.execute(statement):
            text = evidence.text.lower()
            matches = sum(1 for term in terms if term in text)
            if matches:
                ranked.append((matches + evidence.confidence * 0.2, evidence, asset))
    ranked.sort(key=lambda item: (-item[0], item[1].id))
    return [{
        "id": evidence.id, "image_asset_id": asset.id, "resource_id": asset.resource_id, "text": redact(evidence.text),
        "score": round(score, 4), "kind": evidence.evidence_kind,
        "citation": {"evidence_type": _evidence_kind_to_citation(evidence.evidence_kind), "image_asset_id": asset.id, "resource_id": asset.resource_id, "page": asset.page_number, "anchor": asset.anchor},
    } for score, evidence, asset in ranked[:limit]]
