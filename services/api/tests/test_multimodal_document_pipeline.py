"""Acceptance coverage for privacy-gated multimodal document evidence."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select
import app.multimodal_document as multimodal

from app.database import (
    ArtifactVersionRecord,
    ImageAssetRecord,
    ImageEvidenceIndexSyncRecord,
    ImageEvidenceRecord,
    ImageProcessingOutboxRecord,
    KnowledgeIngestionJobRecord,
    ResourceParseVersionRecord,
    ResourceRecord,
    SessionLocal,
)

# These image-generation dependencies are intentionally imported after the
# production contract.  In a RED run the failure should prove that the
# multimodal persistence boundary is absent, rather than merely reflecting an
# optional PDF fixture dependency that is installed by the feature image.
import fitz
from PIL import Image, ImageDraw
from app.main import app, storage_root
from app.multimodal_document import (
    assess_image_quality,
    extract_document_image_occurrences,
    privacy_assessment,
    process_multimodal_outbox,
)


def _project(client: TestClient, name: str = "Multimodal document study") -> str:
    response = client.post("/api/projects", json={"name": name})
    assert response.status_code == 201
    return str(response.json()["id"])


def _image_pdf(project_id: str, name: str = "figure-paper.pdf") -> Path:
    target = storage_root / "projects" / project_id / "resources" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    source_image = target.with_suffix(".png")
    image = Image.new("RGB", (640, 360), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((55, 50, 585, 305), outline="#1d7a65", width=6)
    draw.line((90, 270, 180, 190, 280, 225, 385, 110, 520, 145), fill="#1d7a65", width=9)
    draw.text((100, 75), "Study flow / cohort", fill="#202938")
    image.save(source_image)
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((60, 70), "Methods and Figure 1", fontsize=13)
    page.insert_image(fitz.Rect(60, 120, 535, 390), filename=str(source_image))
    document.save(target)
    document.close()
    source_image.unlink(missing_ok=True)
    return target


def _resource(project_id: str) -> tuple[str, str]:
    target = _image_pdf(project_id)
    resource_id, parse_id = "multimodal-resource-" + project_id[:12], "multimodal-parse-" + project_id[:12]
    with SessionLocal.begin() as session:
        session.add(ResourceRecord(
            id=resource_id, project_id=project_id, name=target.name, resource_type="paper",
            mime_type="application/pdf", storage_path=str(target), content_sha256="a" * 64,
            extracted_text="Methods\nFigure 1 shows cohort flow.", active_parse_version_id=parse_id,
        ))
        session.add(ResourceParseVersionRecord(
            id=parse_id, project_id=project_id, resource_id=resource_id, status="completed",
            parser_version="document-parser/v2", source_sha256="a" * 64, quality_json="{}",
        ))
    return resource_id, parse_id


def test_multimodal_pdf_assets_are_versioned_private_and_citable(monkeypatch) -> None:
    # This unit acceptance path stubs only the isolated local-vision response.
    # Production requires its actual privacy service and fails closed if that
    # service is unreachable; no test ever asks a hosted visual model.
    monkeypatch.setattr(multimodal, "_vision_analysis", lambda asset, mode: {
        "processor": {"name": "test-local-vision", "version": "v1", "model_status": "local"},
        "privacy": {"status": "low_risk", "reasons": []},
        "ocr": {"text": "", "confidence": 0.0},
        "caption": {"text": "一张展示研究队列流程的流程图。", "confidence": 0.72},
        "object_tags": [{"text": "流程箭头", "confidence": 0.66}],
        "scene_tags": [{"text": "流程图", "confidence": 0.91}],
    })
    client = TestClient(app)
    project_id = _project(client)
    resource_id, parse_id = _resource(project_id)

    with SessionLocal.begin() as session:
        resource = session.get(ResourceRecord, resource_id)
        assert resource is not None
        assets = extract_document_image_occurrences(session, resource=resource, parse_version_id=parse_id)
        assert len(assets) == 1
        assert assets[0].privacy_status == "pending"
        assert assets[0].page_number == 1
        assert assets[0].content_sha256
        assert assets[0].quality_json
        assert session.get(ImageProcessingOutboxRecord, assets[0].id)

    processed = process_multimodal_outbox(limit=8)
    assert processed["completed"] == 1
    listed = client.get(f"/api/projects/{project_id}/resources/{resource_id}/images")
    assert listed.status_code == 200
    asset = listed.json()["images"][0]
    assert asset["source"]["parse_version_id"] == parse_id
    assert asset["privacy"]["status"] == "low_risk"
    assert {item["kind"] for item in asset["evidence"]} >= {"caption", "object_tag", "scene_tag"}
    assert all(item["citation"]["evidence_type"].startswith("image_") for item in asset["evidence"])

    with SessionLocal() as session:
        versions = session.scalars(select(ArtifactVersionRecord).where(
            ArtifactVersionRecord.project_id == project_id,
            ArtifactVersionRecord.artifact_type == "image_asset",
            ArtifactVersionRecord.artifact_id == asset["id"],
        )).all()
        assert versions
        # ArtifactVersion intentionally stores only a reference hash and safe
        # metadata; captions/OCR/source pixels are not copied into its schema.
        assert "Study flow" not in json.dumps(versions[0].metadata_json, ensure_ascii=False)


def test_privacy_risk_blocks_caption_index_and_agent_visible_evidence_until_review() -> None:
    client = TestClient(app)
    project_id = _project(client, "Sensitive multimodal study")
    resource_id, parse_id = _resource(project_id)
    privacy = privacy_assessment("姓名：张三\n住院号：A-7781\n身份证：11010519491231002X", face_count=1, qr_detected=False)
    assert privacy["status"] == "requires_review"
    assert "identity_number" in privacy["reasons"]

    with SessionLocal.begin() as session:
        asset = ImageAssetRecord(
            id="sensitive-image-" + project_id[:12], project_id=project_id, resource_id=resource_id,
            parse_version_id=parse_id, content_sha256="b" * 64, storage_path="/safe/private.png",
            source_kind="embedded", page_number=1, anchor="pdf:xref:99", ordinal=1, mime_type="image/png",
            width=900, height=600, quality_json=json.dumps(assess_image_quality(900, 600, 20_000, source_kind="embedded")),
            privacy_status=privacy["status"], privacy_reasons_json=json.dumps(privacy["reasons"]), processing_status="blocked",
        )
        session.add(asset)
        session.add(ImageProcessingOutboxRecord(
            id="sensitive-job-" + project_id[:12], project_id=project_id, image_asset_id=asset.id,
            operation="process", status="queued", payload_json="{}",
        ))
    assert process_multimodal_outbox(limit=8)["blocked"] >= 1
    response = client.get(f"/api/projects/{project_id}/resources/{resource_id}/images")
    sensitive = next(item for item in response.json()["images"] if item["id"].startswith("sensitive-image"))
    assert sensitive["privacy"]["status"] == "requires_review"
    assert sensitive["evidence"] == []

    review = client.post(
        f"/api/projects/{project_id}/images/{sensitive['id']}/privacy-review",
        json={"reviewed_by": "研究者", "decision": "allow_private_processing", "comment": "已确认仅供项目内审阅"},
    )
    assert review.status_code == 200
    assert review.json()["image"]["privacy"]["status"] == "approved_local"


def test_direct_pdf_upload_queues_visual_evidence():
    client = TestClient(app)
    project_id = _project(client)
    pdf = _image_pdf(project_id)
    resource = client.post(
        f"/api/projects/{project_id}/resources/upload?resource_type=paper",
        files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")},
    ).raise_for_status().json()
    with SessionLocal() as session:
        asset = session.scalar(select(ImageAssetRecord).where(ImageAssetRecord.resource_id == resource["id"]))
        assert asset is not None and asset.processing_status == "queued"
        assert asset.parse_version_id == session.get(ResourceRecord, resource["id"]).active_parse_version_id


def test_late_ingestion_failure_preserves_committed_source():
    from app.main import _run_knowledge_ingestion_job

    client = TestClient(app)
    project_id = _project(client)
    raw = b"Methods\nA synthetic study of the current method."
    with patch("app.main.Thread"):
        job = client.post(
            f"/api/projects/{project_id}/knowledge/upload-jobs?resource_type=paper",
            files={"file": ("synthetic.txt", raw, "text/plain")},
        ).raise_for_status().json()
    with patch("app.main.extract_document_image_occurrences", side_effect=ValueError("invalid image")):
        _run_knowledge_ingestion_job(job["job_id"], raw)
    with SessionLocal() as session:
        record = session.get(KnowledgeIngestionJobRecord, job["job_id"])
        assert record.status == "failed"
        source = session.get(ResourceRecord, record.resource_id)
        assert Path(source.storage_path).read_bytes() == raw


def test_final_image_work_item_completes_its_upload_job():
    project_id = _project(TestClient(app))
    resource_id, parse_id = _resource(project_id)
    job_id = "upload-" + project_id[:12]
    with SessionLocal.begin() as session:
        session.add(KnowledgeIngestionJobRecord(
            id=job_id, project_id=project_id, resource_id=resource_id, status="running",
            filename="figure.pdf", resource_type="paper", storage_path="/safe/figure.pdf",
        ))
        session.flush()
        resource = session.get(ResourceRecord, resource_id)
        assets = extract_document_image_occurrences(
            session, resource=resource, parse_version_id=parse_id, ingestion_job_id=job_id,
        )
        assert len(assets) == 1
    with SessionLocal.begin() as session:
        item = session.get(ImageProcessingOutboxRecord, assets[0].id)
        item.status = "completed"
        multimodal._finish_ingestion_multimodal_step(session, job_id)
        assert session.get(KnowledgeIngestionJobRecord, job_id).status == "completed"


def _searchable_image(project_id: str) -> tuple[str, str]:
    resource_id, parse_id = _resource(project_id)
    with SessionLocal.begin() as session:
        image_id = "visual-" + project_id[:12]
        session.add(ImageAssetRecord(
            id=image_id, project_id=project_id, resource_id=resource_id, parse_version_id=parse_id,
            content_sha256="a" * 64, storage_path="/safe/plot.png", source_kind="embedded",
            anchor="pdf:xref:1", page_number=1, privacy_status="low_risk", processing_status="completed",
        ))
        session.flush()
        evidence_id = "caption-" + project_id[:12]
        session.add(ImageEvidenceRecord(
            id=evidence_id, project_id=project_id, image_asset_id=image_id, evidence_kind="caption",
            text="Cohort flow", confidence=0.8, status="completed", review_status="eligible",
            processor_name="local", processor_version="v1",
        ))
        session.flush()
        session.add(ImageEvidenceIndexSyncRecord(
            id="sync-" + project_id[:12], project_id=project_id, image_evidence_id=evidence_id,
        ))
    return resource_id, evidence_id


def test_hybrid_image_search_reloads_approved_evidence_and_can_fall_back(monkeypatch):
    project_id = _project(TestClient(app))
    _, evidence_id = _searchable_image(project_id)
    monkeypatch.setenv("MILVUS_ENABLED", "true")
    with SessionLocal() as session, patch("app.image_evidence_store.hybrid_search") as search:
        search.return_value = [
            {"evidence_id": "deleted", "score": 1.0},
            {"evidence_id": evidence_id, "text": "obsolete", "score": 0.62},
        ]
        hits = multimodal.search_image_evidence(session, project_id=project_id, query="enrolment")
        search.assert_called_once()
        assert [(hit["id"], hit["text"], hit["score"]) for hit in hits] == [(evidence_id, "Cohort flow", 0.62)]
        search.side_effect = RuntimeError("offline")
        assert multimodal.search_image_evidence(session, project_id=project_id, query="cohort")
        assert not multimodal.search_image_evidence(session, project_id=project_id, query="unrelated")


def test_superseded_image_is_not_searchable_or_reindexed(monkeypatch):
    project_id = _project(TestClient(app))
    resource_id, _ = _searchable_image(project_id)
    with SessionLocal.begin() as session:
        session.get(ResourceRecord, resource_id).active_parse_version_id = "new-parser"
    monkeypatch.setenv("MILVUS_ENABLED", "true")
    with SessionLocal() as session, patch("app.image_evidence_store.hybrid_search", return_value=[]):
        assert not multimodal.search_image_evidence(session, project_id=project_id, query="cohort")
    with patch("app.image_evidence_store.index_evidence") as index:
        multimodal.process_image_evidence_index_syncs()
        sync_id = "sync-" + project_id[:12]
        with SessionLocal() as session:
            assert session.get(ImageEvidenceIndexSyncRecord, sync_id).status == "blocked"
        assert all(call.args[0]["project_id"] != project_id for call in index.call_args_list)


def test_image_evidence_search_is_project_scoped_and_keeps_citation_type() -> None:
    client = TestClient(app)
    project_id = _project(client, "Image evidence source")
    other_project = _project(client, "Other image evidence source")
    resource_id, parse_id = _resource(project_id)
    with SessionLocal.begin() as session:
        asset = ImageAssetRecord(
            id="search-image-" + project_id[:12], project_id=project_id, resource_id=resource_id,
            parse_version_id=parse_id, content_sha256="c" * 64, storage_path="/safe/chart.png",
            source_kind="embedded", page_number=1, anchor="pdf:xref:7", ordinal=1, mime_type="image/png",
            width=640, height=360, quality_json="{}", privacy_status="low_risk", privacy_reasons_json="[]", processing_status="completed",
        )
        session.add(asset)
        session.add_all([
            ImageEvidenceRecord(
                id="caption-" + project_id[:12], project_id=project_id, image_asset_id=asset.id,
                evidence_kind="caption", text="一张展示研究队列流程和纳入排除步骤的流程图。", confidence=0.72,
                processor_name="local_caption", processor_version="v1", status="completed", review_status="eligible",
                metadata_json="{}",
            ),
            ImageEvidenceRecord(
                id="tag-" + project_id[:12], project_id=project_id, image_asset_id=asset.id,
                evidence_kind="scene_tag", text="流程图", confidence=0.91,
                processor_name="local_tags", processor_version="v1", status="completed", review_status="eligible",
                metadata_json="{}",
            ),
        ])

    response = client.post(f"/api/projects/{project_id}/images/search", json={"query": "研究流程图", "limit": 6})
    assert response.status_code == 200
    hit = response.json()["results"][0]
    assert hit["resource_id"] == resource_id
    assert hit["citation"]["evidence_type"] in {"image_description", "image_tag"}
    assert client.post(f"/api/projects/{other_project}/images/search", json={"query": "研究流程图"}).json()["results"] == []
