"""Versioned synthetic RAG quality metrics for the generic research pipeline.

Fixtures intentionally contain no uploaded user text or patient-level data.
They prove that the shipped retrieval path emits meaningful ranking metrics and
keeps citation evaluation auditable across future RAG changes.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_private_rag_golden_suite_reports_ranking_grounding_and_latency_metrics() -> None:
    client = TestClient(app)
    project_id = client.post("/api/projects", json={"name": "RAG golden metrics"}).json()["id"]

    catalog = client.get("/api/evaluations/rag-golden-cases")
    run = client.post(f"/api/projects/{project_id}/evaluations/rag-golden")

    assert catalog.status_code == 200
    assert catalog.json()["suite_version"] == "generic-rag-golden-v1"
    assert {item["category"] for item in catalog.json()["cases"]} >= {"retrieval", "grounding", "clarification"}
    assert run.status_code == 201
    report = run.json()["report"]
    assert report["passed"]
    metric_ids = {item["metric_id"] for item in report["metric_summary"]}
    assert {"recall_at_k", "mrr", "ndcg_at_k", "citation_correctness", "assertion_support_rate", "p50_retrieval_ms", "p95_retrieval_ms"} <= metric_ids
    assert all("patient" not in str(item).lower() and "raw" not in str(item).lower() for item in report["cases"])

    versions = client.get(f"/api/projects/{project_id}/artifacts/agent_evaluation/{report['evaluation_id']}/versions")
    assert versions.status_code == 200
    assert versions.json()["versions"][0]["reason"] == "rag_golden_evaluated"
