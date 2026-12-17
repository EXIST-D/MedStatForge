"""Regression cases for bounded retrieval, private ingestion and evidence handling."""
import json
from unittest.mock import Mock, patch

import fitz
from fastapi.testclient import TestClient
from app import main, rag_orchestrator, rag_retrieval
from app.database import SessionLocal, KnowledgeIngestionJobRecord, ResourceParseVersionRecord
from app.document_parser import document_chunks, section_chunks
from app.document_processing import parse_document_with_quality
from app.knowledge_privacy import redact
from app.method_extraction import extract_method_profile
from app.research_documents import jats_sections


def test_short_answer_requires_evidence_and_explicit_count(monkeypatch):
    grading = Mock(return_value=(None, {"grade_applied": False}))
    monkeypatch.setattr(rag_orchestrator, "_chat", grading)
    for query, text in [
        ("如何测量蛋白浓度", "The study used multiple imputation."),
        ("使用了多少次插补？", "Multiple imputation was used in 720 patients."),
        ("How many imputations?", "Missing data were not reported."),
    ]:
        decision, _ = rag_orchestrator._grade(query, [{"text": text}], project_id="p")
        assert decision["route"] == "clarify"
        assert decision["confidence"] is None
    decision, _ = rag_orchestrator._grade("多少次插补？", [{"text":"We generated 10 imputed datasets using multiple imputation."}],project_id="p")
    assert decision["reason"] == "excerpt_only"
    assert grading.called


def test_two_questions_have_separate_top_k_slots(monkeypatch):
    def retrieve(p, q, *args, **kwargs):
        return [{"id": q+str(i)} for i in range(8)], {}
    monkeypatch.setattr(rag_orchestrator, "retrieve", retrieve)
    result = rag_orchestrator._parallel_retrieve({"questions":["x","y"], "chunks":[], "project_id":"p", "top_k":8})
    assert len(result["docs"]) == 8
    assert {r["id"][0] for r in result["docs"]} == {"x","y"}


def test_scope_is_enforced_before_search_and_after_recall(monkeypatch):
    monkeypatch.setattr(rag_retrieval,"cache_get",lambda key:None)
    monkeypatch.setattr(rag_retrieval,"embed",lambda data:([[1.0]],{}))
    rows = [{"id":"1","resource_id":"selected","project_id":"P","text":"Use imputation."},
            {"id":"2","resource_id":"other","project_id":"Q","text":"Use imputation."}]
    with patch("app.milvus_store.native_hybrid_search",return_value=[{"id":"2","score":1}]) as search:
        docs,meta = rag_retrieval.retrieve("P","imputation",rows)
        assert search.call_args.kwargs["leaf_ids"] == ["1"]
        assert search.call_args.kwargs["resource_ids"] == ["selected"]
        assert [d["id"] for d in docs] == ["1"]
        assert meta["fallback_reason"] == "no_valid_hit"


def test_text_privacy_and_cross_page_method_inheritance(tmp_path):
    assert "张三" not in redact("患者姓名：张三，手机号：13912345678")
    assert "alice" not in redact("alice@example.org")
    path = tmp_path/"page.pdf"
    with fitz.open() as pdf:
        for text in ["2. Methods\nRegression analysis", "We adjusted for age and sex.\nResults\nThe outcome was rare."]:
            pdf.new_page().insert_text((60,70),text)
        pdf.save(path)
    _, chunks = document_chunks(path)
    assert any("Methods" in c["section"] and c["page_number"] == 2 and "adjusted" in c["text"] for c in chunks)
    assert any(c["section"]=="Results" and c["page_number"] == 2 for c in chunks)


def test_jats_preserves_header_span_footnote_and_figure(tmp_path):
    file = tmp_path/"paper.xml"
    file.write_text('''<article><body><sec><title>Methods</title><p>MRN: ABC1122</p>
    <sec><title>Statistical analysis</title><p>Logistic regression.</p></sec></sec>
    <table-wrap><label>Table 1</label><caption>Results</caption><table><thead>
    <tr><th rowspan="2">Group</th><th colspan="2">Outcome</th></tr>
    <tr><th>HR</th><th>95% CI</th></tr></thead><tbody>
    <tr><td>A</td><td>1.25</td><td>1.04–1.39</td></tr></tbody></table>
    <table-wrap-foot>Age-adjusted</table-wrap-foot></table-wrap>
    <fig><label>Fig 2</label><caption>Forest plot</caption></fig></body></article>''')
    sections = dict(jats_sections(file))
    assert "ABC1122" not in str(sections)
    assert "Methods / Statistical analysis" in sections
    assert "Outcome / HR = 1.25" in sections["Table 1"]
    assert "Age-adjusted" in sections["Table 1"]
    assert "Fig 2 / forest" in sections


def test_ocr_rejects_worse_text_and_masks_identifiers(monkeypatch, tmp_path):
    page=section_chunks("A short native text",page_number=1)
    monkeypatch.setattr("app.document_processing.document_chunks",lambda *a,**kw:("A short native text",page))
    monkeypatch.setattr("app.document_processing._ocr_pages", lambda *a: ({1:"�"},None))
    content,_,quality = parse_document_with_quality(tmp_path/"x.pdf",filename="x.pdf",file_type="PDF")
    assert content=="A short native text" and quality["ocr_rejected_pages"] == [1]
    monkeypatch.setattr("app.document_processing._ocr_pages", lambda *a: ({1:"MRN: ABC1122. Statistical analysis using linear regression."},None))
    content,chunks,_ = parse_document_with_quality(tmp_path/"x.pdf",filename="x.pdf",file_type="PDF")
    assert "ABC1122" not in content+str(chunks)


def test_covariates_and_counter_search_are_version_bound():
    chunks = [
        {"id":"a","section":"Methods","text":"We used logistic regression adjusted for age and sex."},
        {"id":"b","section":"Results","text":"The primary outcome was mortality."},
    ]
    profile = extract_method_profile(resource_id="r",parse_version_id="v",chunks=chunks,method_regions=[])
    fields = {f.field:f for f in profile.fields}
    assert fields["covariates"].value == ["age","sex"]
    assert fields["outcomes"].value == ["mortality"] and fields["outcomes"].status == "inferred"
    assert fields["outcomes"].scope["source"] == "counter_search"
    assert profile.primary_outcomes == []
    assert fields["outcomes"].scope["parse_version_id"] == "v"


def test_durable_replay_and_index_retry(monkeypatch):
    client = TestClient(main.app)
    project = client.post("/api/projects",json={"name":"recovery"}).json()["id"]
    base=f"/api/projects/{project}"
    with patch("app.main.Thread"):
        job=client.post(base+"/knowledge/upload-jobs?resource_type=paper",
            files={"file":("broken.txt",b"Methods\nWe used logistic regression adjusted for age.","text/plain")}).raise_for_status().json()
    monkeypatch.setenv("MILVUS_ENABLED","true")
    with patch("app.main.index_chunks",side_effect=TimeoutError):
        main.recover_knowledge_jobs()
    resources=client.get(base+"/resources").json()["resources"]
    assert len(resources)==1 and resources[0]["index_status"]=="retrying"
    with SessionLocal.begin() as session:
        task=session.get(KnowledgeIngestionJobRecord,job["job_id"])
        assert task.status=="completed"
        version=session.get(ResourceParseVersionRecord,resources[0]["active_parse_version_id"])
        version.quality_json=json.dumps({**json.loads(version.quality_json),"index_retry_after":0})
    with patch("app.main.index_chunks") as repair:
        main.recover_knowledge_jobs()
        main.recover_knowledge_jobs()
        assert repair.call_count == 1
    assert client.get(base+"/resources").json()["resources"][0]["index_status"]=="indexed"


def test_wrong_index_membership_with_correct_count_fails():
    import pytest
    from app.milvus_store import verify_indexed_chunks
    client = Mock()
    doc = {"id": "c", "project_id": "p", "resource_id": "r", "chunk_level": 3}
    client.query.return_value = [{**doc, "chunk_id": "c", "resource_id": "other"}]
    with pytest.raises(RuntimeError, match="identity"):
        verify_indexed_chunks(client, "test", [doc])
    assert client.query.call_args.kwargs["consistency_level"] == "Strong"


def test_scoped_resume_never_broadens_to_whole_project():
    client = TestClient(main.app)
    project = client.post("/api/projects", json={"name": "scope"}).json()["id"]
    base = f"/api/projects/{project}"
    for text in ["Linear regression", "Multiple imputation with 50 imputed data sets"]:
        result = client.post(base + "/resources/text", json={
            "name": "example.txt", "resource_type": "paper", "content": text,
        }).raise_for_status().json()
        if "Linear" in text:
            rid = result["id"]
    for scope in [[], [rid]]:
        q = client.post(base + "/rag/query", json={
            "question": "How many imputations?", "resource_ids": scope, "top_k": 3,
        }).raise_for_status().json()
        assert q["results"] == []
        resumed = client.post(base + "/rag/traces/" + q["trace_id"] + "/resume",
                              json={"answer": "multiple imputation"}).raise_for_status().json()
        assert resumed["results"] == []
        assert resumed["trace"]["resource_ids"] == scope and resumed["trace"]["top_k"] == 3
    assert client.post(base+"/rag/query", json={"question":"example", "resource_ids":["missing"]}).status_code == 404


def test_jats_reference_targets_and_nonduplicated_table(tmp_path):
    xml = tmp_path / "refs.nxml"
    xml.write_text('''<article><body><sec><title>Methods</title>
    <p>Before <xref ref-type="table" rid="t1">Table 1</xref>
    <table-wrap id="t1"><label>Table 1</label><caption>Only caption</caption></table-wrap>
    after <xref ref-type="supplementary-material" rid="s2">Appendix</xref>.</p>
    <supplementary-material id="s2"/></sec></body></article>''')
    text, chunks, quality = parse_document_with_quality(xml, filename=xml.name, file_type="NXML")
    assert text.count("Only caption") == 1 and "after" in text
    assert quality["locator"] == "section" and not quality["ocr_required_pages"]
    assert quality["section_links"][0]["target_section"] == 2
    assert quality["section_links"][1]["attachment_listed"]
    assert quality["section_links"][1]["target_section"] is None


def test_sample_counts_keep_thousands_and_do_not_merge_subgroups():
    methods = [{"id":"a", "section":"Methods", "text":"The cohort included 656 765 patients."}]
    profile = extract_method_profile(resource_id="r", parse_version_id="v", chunks=methods, method_regions=[])
    assert profile.sample_size == 656765
    methods.append({"id":"b", "section":"Methods", "text":"Exposed (n=12,456). All primary outcomes were obtained from the EHR."})
    profile = extract_method_profile(resource_id="r", parse_version_id="v", chunks=methods, method_regions=[])
    sample = next(field for field in profile.fields if field.field == "sample_size")
    assert profile.sample_size is None and sample.status == "conflicted"
    assert sample.scope["candidate_evidence"] == {"656765":["a"],"12456":["b"]}
    assert not profile.primary_outcomes


def test_unresolvable_model_citation_returns_only_original_evidence():
    from app import agent_runtime
    with patch.object(agent_runtime, "model_route", return_value=Mock(enabled=True, model="fixture")), \
         patch.object(agent_runtime, "invoke_text", return_value=("无法核对 [8]", {})):
        answer, meta = agent_runtime._fast_evidence_synthesis("p", "统计方法", [{"text":"One source"}])
    assert not answer and meta["synthesis_error"] == "invalid_citations"
