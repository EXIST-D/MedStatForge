"""Phase 5 regression tests for results, evidence maps and writing artifacts."""

import json

from fastapi.testclient import TestClient

from app.database import PlanRecord, RunRecord, SessionLocal, utc_now
from app.main import app


def _typed_plan(project_id: str, dataset_id: str) -> dict:
    return {
        "analysis_plan": {
            "plan_id": "client-draft",
            "project_id": project_id,
            "research_question": "年龄与二分类结局的关联是什么？",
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


def _confirm_after_review(client: TestClient, project_id: str, plan_id: str):
    packet = client.get(f"/api/projects/{project_id}/plans/{plan_id}/review-packet")
    assert packet.status_code == 200
    return client.post(
        f"/api/projects/{project_id}/plans/{plan_id}/confirmations",
        json={
            "reviewed_by": "local-researcher",
            "review_packet_hash": packet.json()["review_packet_hash"],
            "acknowledged_sections": ["data_scope", "methods", "risks"],
        },
    )


def _project_and_completed_run(client: TestClient) -> tuple[str, str]:
    project_id = client.post("/api/projects", json={"name": "Scientific output project"}).json()["id"]
    dataset_id = client.post(
        f"/api/projects/{project_id}/datasets/csv",
        json={"name": "cohort.csv", "content": "id,age,outcome\n1,40,0\n2,55,1\n3,65,1\n"},
    ).json()["id"]
    plan = client.post(
        f"/api/projects/{project_id}/plans",
        json={"research_question": "年龄与二分类结局的关联是什么？", "dataset_id": dataset_id, "config": _typed_plan(project_id, dataset_id)},
    ).json()
    assert _confirm_after_review(client, project_id, plan["id"]).status_code == 200
    run = client.post(f"/api/plans/{plan['id']}/runs").json()
    with SessionLocal.begin() as session:
        row = session.get(RunRecord, run["id"])
        row.status = "completed"
        row.message = "已从隔离统计运行导入结果"
        row.finished_at = utc_now()
        row.results_json = json.dumps({
            "sample_summary": {"n": 120, "events": 48},
            "model_results": [{"model_id": "main", "method": "logistic regression"}],
            "effect_estimates": [{
                "model_id": "main", "term": "age", "estimate": 1.08,
                "ci_low": 1.02, "ci_high": 1.15, "p_value": 0.01, "effect_type": "OR",
            }],
            "diagnostics": [{"name": "convergence", "status": "passed"}],
            "sensitivity_results": [{"name": "complete-case", "status": "consistent"}],
            "tables": ["table-1"], "figures": ["figure-1"], "runtime_manifest": "runtime.json",
        }, ensure_ascii=False)
        row.artifacts_json = json.dumps(["table-1", "figure-1", "runtime.json"])
    return project_id, run["id"]


def test_completed_run_can_be_exposed_as_a_validated_result_bundle() -> None:
    client = TestClient(app)
    project_id, run_id = _project_and_completed_run(client)

    response = client.get(f"/api/projects/{project_id}/runs/{run_id}/result-bundle")

    assert response.status_code == 200
    payload = response.json()
    assert payload["result_bundle"]["run_id"] == run_id
    assert payload["result_bundle"]["status"] == "completed"
    assert payload["quality"]["passed"]
    assert payload["result_bundle"]["effect_estimates"][0]["term"] == "age"


def test_unfinished_or_cross_project_runs_never_expose_a_result_bundle() -> None:
    client = TestClient(app)
    project_id, run_id = _project_and_completed_run(client)
    other_project_id = client.post("/api/projects", json={"name": "Other scientific project"}).json()["id"]
    assert client.get(f"/api/projects/{other_project_id}/runs/{run_id}/result-bundle").status_code == 404

    with SessionLocal.begin() as session:
        session.get(RunRecord, run_id).status = "queued"
    response = client.get(f"/api/projects/{project_id}/runs/{run_id}/result-bundle")
    assert response.status_code == 409


def test_result_interpretation_persists_only_for_completed_approved_run() -> None:
    client = TestClient(app)
    project_id, run_id = _project_and_completed_run(client)

    response = client.post(f"/api/projects/{project_id}/runs/{run_id}/interpretation")

    assert response.status_code == 201
    body = response.json()
    assert body["quality"]["passed"]
    assert body["interpretation"]["run_id"] == run_id
    assert body["interpretation"]["prohibited_inferences"]
    retrieved = client.get(f"/api/projects/{project_id}/runs/{run_id}/interpretation")
    assert retrieved.status_code == 200
    assert retrieved.json()["interpretation"]["run_id"] == run_id


def test_evidence_mapped_writing_draft_is_cited_and_has_no_execution_capability() -> None:
    client = TestClient(app)
    project_id, run_id = _project_and_completed_run(client)
    assert client.post(f"/api/projects/{project_id}/runs/{run_id}/interpretation").status_code == 201

    response = client.post(
        f"/api/projects/{project_id}/writing/drafts",
        json={"run_id": run_id, "requirements": {"sections": ["methods", "results", "discussion"]}},
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["quality"]["passed"]
    assert payload["evidence_map"]["run_id"] == run_id
    assert all(claim["evidence"] for claim in payload["evidence_map"]["claims"])
    assert "[" in payload["draft"]["sections"]["results"]
    tools = client.get(f"/api/projects/{project_id}/agent/tools").json()["tools"]
    names = {tool["name"] for tool in tools}
    assert "confirm_plan" not in names
    assert "execute_analysis" not in names


def test_academic_writing_uses_a_grounded_model_narrative_when_configured(monkeypatch) -> None:
    """The model may polish wording, but only EvidenceMap claims can enter it."""
    from app.contracts import AcademicNarrative
    from app.specialist_agents import scientific_writing

    client = TestClient(app)
    project_id, run_id = _project_and_completed_run(client)
    assert client.post(f"/api/projects/{project_id}/runs/{run_id}/interpretation").status_code == 201

    def model_response(*, payload, state, **_kwargs):
        serialized = json.dumps(payload, ensure_ascii=False)
        assert "id,age,outcome" not in serialized
        state.model_applied = True
        return AcademicNarrative(
            title="年龄与二分类结局关联的统计学结果",
            sections={
                "methods": "依据已确认方案进行 Logistic 回归分析，并预先界定主要结局与暴露变量。[method-main]",
                "results": "完成运行报告了模型内年龄效应估计及其区间与 P 值。[result-effect-1]",
                "discussion": "该关联需要结合横断面设计和模型边界进行解释，不能直接推断因果关系。[result-effect-1][limitation-2]",
            },
            warnings=[],
        ), {"model": "test-model", "applied": True, "prompt_version": "v3"}

    monkeypatch.setattr(scientific_writing, "_invoke_academic_narrative", model_response)
    response = client.post(
        f"/api/projects/{project_id}/writing/drafts",
        json={"run_id": run_id, "requirements": {"sections": ["methods", "results", "discussion"], "composition_mode": "academic_llm"}},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["agent"]["metadata"]["model_applied"] is True
    assert body["agent"]["metadata"]["model"] == "test-model"
    assert "[result-effect-1]" in body["draft"]["sections"]["results"]
    assert body["quality"]["passed"] is True
    versions = client.get(
        f"/api/projects/{project_id}/artifacts/scientific_draft/{body['draft']['draft_id']}/versions"
    ).json()["versions"]
    assert versions[0]["metadata"]["model_applied"] is True
    assert versions[0]["metadata"]["prompt_version"] == "v3"


def test_review_ready_scientific_draft_is_downloadable_as_a_safe_markdown_artifact() -> None:
    client = TestClient(app)
    project_id, run_id = _project_and_completed_run(client)
    assert client.post(f"/api/projects/{project_id}/runs/{run_id}/interpretation").status_code == 201
    created = client.post(
        f"/api/projects/{project_id}/writing/drafts",
        json={"run_id": run_id, "requirements": {"sections": ["methods", "results"], "composition_mode": "deterministic"}},
    )
    assert created.status_code == 201

    download = client.get(f"/api/projects/{project_id}/writing/drafts/{created.json()['draft']['draft_id']}/download")

    assert download.status_code == 200
    assert download.headers["content-type"].startswith("text/markdown")
    assert "attachment" in download.headers["content-disposition"]
    assert "[result-effect-1]" in download.text
    assert "id,age,outcome" not in download.text


def test_network_centrality_findings_become_citable_result_assertions() -> None:
    """Network tables are aggregate results and must not disappear before writing."""
    from app.contracts import AnalysisPlanDraft, AnalysisResultBundle, NetworkCentralityFinding, ResultInterpretation
    from app.scientific_outputs import build_evidence_map

    plan = AnalysisPlanDraft.model_validate(_typed_plan("project-network", "dataset-network")["analysis_plan"])
    bundle = AnalysisResultBundle(
        run_id="run-network", project_id="project-network", dataset_id="dataset-network", dataset_sha256="sha",
        analysis_plan_id=plan.plan_id, analysis_plan_hash="approved-hash", status="completed",
        network_findings=[
            NetworkCentralityFinding(node="乏力", strength=2.75, bridge_strength=1.15, source_table="02_中心性"),
            NetworkCentralityFinding(node="睡眠不安", strength=2.11, bridge_strength=1.42, source_table="02_中心性"),
            NetworkCentralityFinding(node="口干", strength=1.86, bridge_strength=0.64, source_table="02_中心性"),
        ],
        diagnostics=[{"model_id": "network", "diagnostic": "Bootstrap成功比例", "value": 1, "status": "pass"}],
    )
    interpretation = ResultInterpretation(
        run_id=bundle.run_id,
        limitations=["网络边和中心性仅描述条件关联，不能确立因果方向。"],
        prohibited_inferences=["不得将统计关联表述为因果效应。"],
        evidence_refs=[bundle.run_id, bundle.analysis_plan_id],
    )

    evidence_map = build_evidence_map(bundle, plan, interpretation)
    claims = {item.claim_id: item for item in evidence_map.claims}

    assert "network-strength-top-1" in claims
    assert "乏力" in claims["network-strength-top-1"].claim
    assert "network-bridge-top-1" in claims
    assert "睡眠不安" in claims["network-bridge-top-1"].claim
    assert claims["network-strength-top-1"].evidence[0].locator == "network_findings[0]"


def test_network_result_adapter_preserves_declared_centrality_table(tmp_path) -> None:
    """Only declared aggregate result tables may be promoted to the bundle."""
    from app.worker import _normalise_result_modules

    (tmp_path / "centrality.csv").write_text(
        "node,strength,bridge_strength\n乏力,2.75,1.15\n睡眠不安,2.11,1.42\n",
        encoding="utf-8",
    )
    normalized = _normalise_result_modules({
        "network": {
            "module_id": "network",
            "method_id": "regularized-partial-correlation-network",
            "status": "completed",
            "tables": [{
                "table_id": "02_中心性", "columns": ["node", "strength", "bridge_strength"],
                "csv_path": "centrality.csv",
            }],
        },
    }, tmp_path)

    assert normalized["network_findings"] == [
        {"node": "乏力", "strength": 2.75, "bridge_strength": 1.15, "source_table": "02_中心性"},
        {"node": "睡眠不安", "strength": 2.11, "bridge_strength": 1.42, "source_table": "02_中心性"},
    ]


def test_result_bundle_rejects_stale_approval_hash() -> None:
    client = TestClient(app)
    project_id, run_id = _project_and_completed_run(client)
    with SessionLocal.begin() as session:
        run = session.get(RunRecord, run_id)
        session.get(PlanRecord, run.plan_id).approved_hash = "stale"

    response = client.get(f"/api/projects/{project_id}/runs/{run_id}/result-bundle")
    assert response.status_code == 409
