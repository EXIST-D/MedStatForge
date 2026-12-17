"""Run MedStatForge against a checksum-locked public corpus in a disposable project.

Use the native virtualenv. The normal model provider receives public excerpts.
The application and credentials are loaded only when the script is executed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

CASES = [
    ("PMC12776923", "文献中采用了什么模型研究防腐剂与癌症风险的关系？", r"proportional hazard|比例风险|Cox"),
    ("PMC12811813", "文献中主要结局的缺失数据采用了什么插补算法？", r"Markov chain Monte Carlo|马尔可夫链蒙特卡[罗洛]|MCMC"),
    ("PMC12915068", "文献中缺失数据采用了什么插补策略？", r"mode imputation|众数|most frequent"),
    ("PMC12958796", "文献中缺失数据采用了多少次多重插补？", r"\b10\s*(?:imputed data|个|次|套|份|组)|(?<!\d)10\s*(?:次|个|套|份|组)"),
    ("PMC13096985", "文献中缺失数据采用了多少次多重插补？", r"\b50\s*(?:imputed data|个|次|套|份|组)|(?<!\d)50\s*(?:次|个|套|份|组)"),
    ("PMC12811813", "文献中肝脂肪含量缺失采用了多少次多重插补？", None),
]


def save(path, obj):
    temp = path.with_suffix(".partial")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def configure():
    from service import ROOT, CONF, RUN
    from prepare_knowledge import TEST, papers
    from dotenv import dotenv_values
    papers(verify_only=True)
    sys.path.insert(0, str(ROOT / "services/api"))
    os.environ.update(
        DATABASE_URL=f"sqlite:///{TEST}/isolated.sqlite", STORAGE_ROOT=str(TEST / "storage"),
        REDIS_URL=f"unix://{RUN}/redis.sock?db=10", MILVUS_ENABLED="true",
        MILVUS_URI="http://127.0.0.1:19530", MILVUS_COLLECTION="medstatforge_public_trials_v4",
        MILVUS_IMAGE_EVIDENCE_COLLECTION="msf_public_trial_images",
        MEMORY_MILVUS_COLLECTION="msf_public_trial_memories", MEMORY_GRAPH_ENABLED="false",
        EMBEDDING_ENABLED="true", EMBEDDING_MODEL="BAAI/bge-m3",
        EMBEDDING_SERVICE_URL="http://127.0.0.1:18080", EMBEDDING_TIMEOUT_SECONDS="180",
        EMBEDDING_SERVICE_REQUIRED="true", RERANK_MODEL="BAAI/bge-reranker-v2-m3",
        RERANK_BINDING_HOST="http://127.0.0.1:18080", RERANK_TIMEOUT_SECONDS="180",
        PYTHON_DOTENV_DISABLED="1",
    )
    for key, value in dotenv_values(CONF / "models.env", interpolate=False).items():
        if value and (key.startswith(("OPENAI_", "MODEL_")) or key in ("FAST_MODEL", "GRADE_MODEL", "AGENT_MODEL")):
            os.environ[key] = value
    return TEST


def validate_case(item, chunks, index):
    code, question, expected = CASES[index]
    trace = item["trace"]
    docs, answer = item["sources"], item["answer"]
    refs = [int(n) for n in re.findall(r"\[(\d+)\]", answer)]
    current = {c["id"]: c for c in chunks}
    scoped = all(d["id"] in current and all(d.get(k) == current[d["id"]].get(k)
                 for k in ["resource_id", "parse_version_id", "text", "section", "page_number"]) for d in docs)
    retrievals = trace.get("retrievals", [])
    valid_sources = scoped and item["code"] == code and item["question"] == question
    route = trace.get("retrieval_status")
    if expected:
        answer_match = bool(re.search(expected, answer, re.I))
        supported = bool(refs) and all(1 <= i <= len(docs) for i in refs) and any(
            re.search(expected, docs[i-1]["text"][:1500], re.I) for i in refs)
        behavior = route == "answer" and trace.get("grade_applied") and trace.get("synthesis_applied")
    else:
        answer_match = route == "clarify" and bool(answer) and not docs
        supported = not refs and not docs
        behavior = trace.get("evidence_reason") == "missing_parameter" and not trace.get("synthesis_applied")
    retrieval = [(t.get("retrieval_mode"), t.get("rerank_applied"), t.get("retrieval_error"),
                  t.get("rerank_error")) for t in retrievals]
    engine = bool(retrieval) and all(m in {"cache", "native_hybrid"} and rerank and not error and not rerank_error
                                     for m, rerank, error, rerank_error in retrieval)
    return dict(code=code, seconds=item["check"]["seconds"], route=route, citations=sorted(set(refs)),
                grade=trace.get("grade_applied", False), synthesis=trace.get("synthesis_applied", False),
                retrieval=retrieval, in_scope=valid_sources, answer_match=answer_match, source_match=supported,
                passed=bool(engine and valid_sources and answer_match and supported and behavior))


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume", action="store_true", help="Recheck saved answers against live source IDs")
    parser.add_argument("--retry", action="store_true", help="Repeat failed cases only")
    parser.add_argument("--cold", action="store_true", help="Skip Redis reads for fresh Milvus retrieval")
    parser.add_argument("--case", type=int, choices=range(1, len(CASES)+1), help="Rerun one case, revalidate the other saved answers")
    args = parser.parse_args()
    test = configure()
    out = test / "results"
    out.mkdir(exist_ok=True, parents=True)
    from fastapi.testclient import TestClient
    from app import main, agent_runtime, rag_retrieval
    from app.database import SessionLocal
    from app.document_processing import parse_document_with_quality
    from app.document_quality import method_region_candidates
    from app.method_extraction import extract_method_profile
    from app.method_reproduction import synthesize_method_profiles
    from app.milvus_store import _client, verify_indexed_chunks, COLLECTION
    if args.cold:
        rag_retrieval.cache_get = lambda key: None
    client = TestClient(main.app)
    state_file = test / "state.json"
    if state_file.exists():
        state = json.loads(state_file.read_text())
    else:
        project = client.post("/api/projects", json={"name": "Open access KB regression"}).raise_for_status().json()
        state = {"project": project["id"], "resources": {}}
        save(state_file, state)
    project = state["project"]
    base = f"/api/projects/{project}"
    entries = json.loads((test / "manifest.json").read_text())
    by_paper, profiles, counts = {}, {}, {}
    vectors = _client()
    try:
        for paper in entries:
            code = paper["pmcid"]
            path = test / paper["xml"]["file"]
            if code not in state["resources"]:
                response = client.post(base + "/resources/upload?resource_type=paper",
                    files={"file": (path.name, path.read_bytes(), "application/xml")})
                rid = (response.json()["detail"]["resource_id"] if response.status_code == 409
                       else response.raise_for_status().json()["id"])
                state["resources"][code] = rid
                save(state_file, state)
            rid = state["resources"][code]
            with SessionLocal() as session:
                chunks = main._project_chunks(session, project, [rid])
            _, parsed, quality = parse_document_with_quality(path, filename=path.name, file_type="XML")
            def signature(rows):
                return [(r["chunk_level"], r["section"], r["page_number"], r["text"]) for r in rows]
            if not chunks or signature(parsed) != signature(chunks):
                raise RuntimeError(f"Stored text differs from current parser for {code}. Use a new test snapshot.")
            by_paper[code] = chunks
            leaves = [c for c in chunks if c["chunk_level"] == 3]
            verify_indexed_chunks(vectors, COLLECTION, leaves)
            counts[code] = dict(leaves=len(leaves), links=len(quality["section_links"]),
                                linked_targets=sum(bool(x["target_section"]) for x in quality["section_links"]),
                                version=chunks[0]["parse_version_id"])
            # Run the current extractor even if a previous test populated an older profile cache.
            profile = extract_method_profile(resource_id=rid, parse_version_id=chunks[0]["parse_version_id"],
                chunks=chunks, method_regions=method_region_candidates(chunks))
            if not set(profile.evidence_refs) <= {c["id"] for c in leaves}:
                raise RuntimeError(f"Invalid evidence lineage for {code}")
            profiles[code] = profile
            save(out / (code + "-profile.json"), profile.model_dump(mode="json"))
            print("verified", code, counts[code], flush=True)
    finally:
        vectors.close()
    save(out / "coverage.json", counts)
    selected = ["PMC12958796", "PMC13096985"]
    wanted = {state["resources"][k]: [n] for k, n in zip(selected, ("10", "50"))}
    synthesis = synthesize_method_profiles(project_id=project, resource_ids=list(wanted),
        profiles=[profiles[k] for k in selected], research_question="比较两项研究多重插补数据集的套数")
    save(out / "comparison.json", synthesis.model_dump(mode="json"))
    matrix = next(row for row in synthesis.conflict_matrix if row["field"] == "imputation_count")
    if ({v["document_id"]: v["value"] for v in matrix["values"]} != wanted
            or any(not v["evidence_refs"] for v in matrix["values"])):
        raise RuntimeError("The paper-level imputation counts were conflated")
    summary = []
    for index, (code, question, _) in enumerate(CASES):
        path = out / f"answer-{index}.json"
        chunks = by_paper[code]
        reuse = (args.resume or args.retry) if args.case is None else index + 1 != args.case
        item = json.loads(path.read_text()) if reuse and path.exists() else None
        if not item or (args.retry and not validate_case(item, chunks, index)["passed"]):
            start = time.monotonic()
            reply = agent_runtime.respond(project, question, [], "", chunks)
            item = dict(code=code, question=question, answer=reply.message, trace=reply.trace or {},
                        check={"seconds": round(time.monotonic()-start, 2)},
                        sources=[{k: doc.get(k) for k in ("id", "resource_id", "section", "parse_version_id",
                                 "page_number", "text", "rerank_score")} for doc in reply.sources or []])
        item["check"] = validate_case(item, chunks, index)
        save(path, item)
        summary.append(item["check"])
        save(out / "checks.json", summary)
        print(index, item["check"], item["answer"][:220], flush=True)
    if not all(case["passed"] for case in summary):
        sys.exit("Review failed checks and actual citations in results/")


if __name__ == "__main__":
    run()
