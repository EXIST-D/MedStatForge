"""Acceptance tests for the researcher review, result delivery and safe export loop."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from app.database import RunRecord, SessionLocal, utc_now
from app.main import app, storage_root


def _typed_plan(project_id: str, dataset_id: str) -> dict[str, object]:
    return {
        "analysis_plan": {
            "plan_id": "client-draft",
            "project_id": project_id,
            "research_question": "治疗暴露与 30 天再入院是否相关？",
            "dataset_id": dataset_id,
            "study_design": "横断面研究",
            "primary_outcomes": ["outcome"],
            "exposures": ["age"],
            "analysis_steps": [{
                "step_id": "main",
                "method": "logistic-regression",
                "outcome": ["outcome"],
                "predictors": ["age"],
            }],
            "missing_data_strategy": "complete-case analysis",
        }
    }


def _project_and_reviewable_plan(client: TestClient) -> tuple[str, str]:
    project_id = client.post("/api/projects", json={"name": "Review delivery project"}).json()["id"]
    dataset_id = client.post(
        f"/api/projects/{project_id}/datasets/csv",
        json={"name": "cohort.csv", "content": "id,age,outcome\n1,40,0\n2,55,1\n3,65,1\n"},
    ).json()["id"]
    plan_id = client.post(
        f"/api/projects/{project_id}/plans",
        json={
            "research_question": "治疗暴露与 30 天再入院是否相关？",
            "dataset_id": dataset_id,
            "config": _typed_plan(project_id, dataset_id),
        },
    ).json()["id"]
    return project_id, plan_id


def _approve(client: TestClient, project_id: str, plan_id: str) -> None:
    packet = client.get(f"/api/projects/{project_id}/plans/{plan_id}/review-packet")
    assert packet.status_code == 200
    response = client.post(
        f"/api/projects/{project_id}/plans/{plan_id}/confirmations",
        json={
            "reviewed_by": "local-researcher",
            "review_packet_hash": packet.json()["review_packet_hash"],
            "acknowledged_sections": ["data_scope", "methods", "risks"],
            "comment": "已完成研究者审阅。",
        },
    )
    assert response.status_code == 200


def _completed_run_with_files(client: TestClient) -> tuple[str, str]:
    project_id, plan_id = _project_and_reviewable_plan(client)
    _approve(client, project_id, plan_id)
    run_id = client.post(f"/api/plans/{plan_id}/runs").json()["id"]
    root = storage_root / "projects" / project_id / "plans" / plan_id
    (root / "30_网络分析").mkdir(parents=True, exist_ok=True)
    (root / "01_数据整理").mkdir(parents=True, exist_ok=True)
    (root / "30_网络分析" / "network.png").write_bytes(b"safe-figure")
    (root / "30_网络分析" / "centrality.csv").write_text("node,strength\nfatigue,0.8\n", encoding="utf-8")
    (root / "01_数据整理" / "05_清洁分析数据.csv").write_text("id,age\n1,40\n", encoding="utf-8")
    with SessionLocal.begin() as session:
        run = session.get(RunRecord, run_id)
        assert run is not None
        run.status = "completed"
        run.message = "已从隔离统计运行导入结果"
        run.finished_at = utc_now()
        run.output_path = str(root)
        run.artifacts_json = json.dumps([
            {"path": "30_网络分析/network.png", "bytes": 11},
            {"path": "30_网络分析/centrality.csv", "bytes": 26},
            {"path": "01_数据整理/05_清洁分析数据.csv", "bytes": 12},
        ])
        run.results_json = json.dumps({
            "sample_summary": {"n": 3},
            "tables": ["30_网络分析/centrality.csv"],
            "figures": ["30_网络分析/network.png"],
        })
    return project_id, run_id


def test_researcher_must_review_a_current_packet_before_confirming_a_plan() -> None:
    client = TestClient(app)
    project_id, plan_id = _project_and_reviewable_plan(client)

    packet = client.get(f"/api/projects/{project_id}/plans/{plan_id}/review-packet")

    assert packet.status_code == 200
    assert packet.json()["status"] == "ready_for_researcher_review"
    assert packet.json()["review_packet_hash"]
    assert client.post(f"/api/plans/{plan_id}/confirm", json={"confirmed_by": "bypass"}).status_code == 410
    assert client.post(
        f"/api/projects/{project_id}/plans/{plan_id}/confirmations",
        json={"reviewed_by": "local-researcher", "review_packet_hash": packet.json()["review_packet_hash"], "acknowledged_sections": ["data_scope"]},
    ).status_code == 422

    _approve(client, project_id, plan_id)
    assert client.post(f"/api/plans/{plan_id}/runs").status_code == 202


def test_project_scoped_delivery_lists_safe_artifacts_and_excludes_patient_level_exports() -> None:
    client = TestClient(app)
    project_id, run_id = _completed_run_with_files(client)

    listed = client.get(f"/api/projects/{project_id}/runs/{run_id}/artifacts")

    assert listed.status_code == 200
    artifacts = listed.json()["artifacts"]
    assert {item["path"] for item in artifacts} == {"30_网络分析/network.png", "30_网络分析/centrality.csv"}
    downloaded = client.get(f"/api/projects/{project_id}/runs/{run_id}/artifacts/{artifacts[0]['artifact_id']}/download")
    assert downloaded.status_code == 200
    assert downloaded.content
    other_project = client.post("/api/projects", json={"name": "Foreign delivery project"}).json()["id"]
    assert client.get(f"/api/projects/{other_project}/runs/{run_id}/artifacts").status_code == 404


def test_export_is_manifested_downloadable_and_never_contains_patient_level_artifacts() -> None:
    client = TestClient(app)
    project_id, run_id = _completed_run_with_files(client)

    created = client.post(f"/api/projects/{project_id}/runs/{run_id}/exports", json={"include_runtime": True})

    assert created.status_code == 201
    export = created.json()["export"]
    assert export["status"] == "completed"
    downloaded = client.get(f"/api/projects/{project_id}/exports/{export['id']}/download")
    assert downloaded.status_code == 200
    with zipfile.ZipFile(io.BytesIO(downloaded.content)) as archive:
        names = set(archive.namelist())
        manifest = json.loads(archive.read("EXPORT_MANIFEST.json"))
    assert "30_网络分析/network.png" in names
    assert "01_数据整理/05_清洁分析数据.csv" not in names
    assert manifest["run_id"] == run_id
    assert manifest["excluded_patient_level_artifacts"]

    history = client.get(f"/api/projects/{project_id}/runs/{run_id}/exports")
    assert history.status_code == 200
    assert history.json()["exports"][0]["id"] == export["id"]
    assert history.json()["exports"][0]["artifact_version"] == 1
    assert history.json()["exports"][0]["manifest"]["contains_patient_level_data"] is False
    versions = client.get(f"/api/projects/{project_id}/artifacts/result_export/{export['id']}/versions")
    assert versions.status_code == 200
    assert versions.json()["versions"][-1]["version"] == 1
    other_project = client.post("/api/projects", json={"name": "Foreign export history project"}).json()["id"]
    assert client.get(f"/api/projects/{other_project}/runs/{run_id}/exports").status_code == 404
