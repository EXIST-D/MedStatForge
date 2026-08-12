"""Corrective RAG orchestration with optional OpenAI-compatible model gateway.

This module never creates an analysis run. It only produces evidence-backed
research guidance; the existing plan confirmation endpoint remains the sole
execution gate for the medical statistics worker.
"""
from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx

from app.rag_retrieval import retrieve


def _model_config(role: str) -> tuple[str, str, str]:
    model = os.getenv("FAST_MODEL" if role == "fast" else "GRADE_MODEL", "").strip()
    return os.getenv("OPENAI_BASE_URL", "https://api.deepseek.com").rstrip("/"), os.getenv("OPENAI_API_KEY", ""), model


def _chat(role: str, system: str, user: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    base_url, api_key, model = _model_config(role)
    meta: dict[str, Any] = {f"{role}_model": model or None, f"{role}_applied": False, f"{role}_error": None}
    if not api_key or not model:
        meta[f"{role}_error"] = "not_configured"
        return None, meta
    try:
        response = httpx.post(f"{base_url}/chat/completions", headers={"Authorization": f"Bearer {api_key}"}, json={"model": model, "temperature": 0, "response_format": {"type": "json_object"}, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}, timeout=float(os.getenv("MODEL_TIMEOUT_SECONDS", "20")))
        response.raise_for_status(); content = response.json()["choices"][0]["message"]["content"]; meta[f"{role}_applied"] = True
        return json.loads(content), meta
    except Exception as exc:
        meta[f"{role}_error"] = type(exc).__name__
        return None, meta


def _plan_complexity(query: str) -> tuple[dict[str, Any], dict[str, Any]]:
    if len(query) < 80 and not any(word in query.lower() for word in ("and", "compare", "以及", "并且", "分别", "同时")):
        return {"complexity": "simple", "reason": "heuristic_fast_path", "sub_questions": []}, {"fast_model": None, "fast_applied": False, "fast_error": "heuristic_fast_path"}
    result, meta = _chat("fast", "Return JSON only: {complexity: simple|complex, reason: string, sub_questions: string[]}. For complex queries create 2-4 independently searchable subquestions.", query)
    if not result:
        return {"complexity": "simple", "reason": "model_unavailable", "sub_questions": []}, meta
    questions = [str(item) for item in result.get("sub_questions", [])[:4] if str(item).strip()]
    return {"complexity": "complex" if result.get("complexity") == "complex" and questions else "simple", "reason": str(result.get("reason", "model")), "sub_questions": questions}, meta


def _grade(query: str, docs: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    context = "\n\n---\n".join(f"[{index}] {doc.get('filename', '')} / {doc.get('section', '')}: {doc.get('text', '')[:1200]}" for index, doc in enumerate(docs, start=1))
    system = "Return JSON only with relevance(none|weak|strong), answerability(none|partial|sufficient), ambiguity(none|missing_slot|multiple_candidates), confidence(0..1), route(answer|rewrite|clarify|scope_select|no_knowledge), hitl_prompt, hitl_options, reason. Judge strictly from supplied evidence."
    result, meta = _chat("grade", system, f"Question:\n{query}\n\nEvidence:\n{context}")
    if result: return result, meta
    if not docs:
        return {
            "relevance": "none", "answerability": "none", "ambiguity": "missing_slot", "confidence": 0.0,
            "route": "clarify", "hitl_prompt": "当前私有知识库没有足够证据。请上传相关文献/方案，或补充研究对象、结局与希望检索的方法范围。",
            "hitl_options": ["上传相关资源", "补充研究问题", "限定检索章节或资源"], "reason": "no_retrieved_documents",
        }, meta
    return {"relevance": "strong", "answerability": "partial", "ambiguity": "none", "confidence": None, "route": "answer", "hitl_prompt": "", "hitl_options": [], "reason": "model_unavailable"}, meta


def _rewrite(query: str) -> tuple[str, dict[str, Any]]:
    result, meta = _chat("fast", "Return JSON only: {method: step_back|hyde, query: string}. Pick exactly one rewrite which improves document retrieval without inventing facts.", query)
    if not result or not str(result.get("query", "")).strip():
        return query, {**meta, "rewrite_applied": False, "rewrite_method": None}
    return str(result["query"]), {**meta, "rewrite_applied": True, "rewrite_method": result.get("method", "step_back")}


def run_rag(project_id: str, query: str, chunks: list[dict[str, Any]], *, top_k: int | None = None) -> dict[str, Any]:
    started = time.perf_counter(); plan, plan_meta = _plan_complexity(query); questions = plan["sub_questions"] or [query]
    with ThreadPoolExecutor(max_workers=min(4, len(questions))) as executor:
        initial = list(executor.map(lambda question: (question, *retrieve(project_id, question, chunks, top_k=top_k or int(os.getenv("RETRIEVAL_TOP_K", "8")))), questions))
    docs_by_id: dict[str, dict[str, Any]] = {}
    for _, docs, _ in initial:
        for doc in docs: docs_by_id.setdefault(str(doc["id"]), doc)
    docs = list(docs_by_id.values())[:top_k or int(os.getenv("RETRIEVAL_TOP_K", "8"))]; grade, grade_meta = _grade(query, docs); rewrite_meta: dict[str, Any] = {"rewrite_applied": False, "rewrite_method": None}
    if grade.get("route") == "rewrite":
        rewritten, rewrite_meta = _rewrite(query)
        if rewrite_meta["rewrite_applied"]:
            docs, retry_meta = retrieve(project_id, rewritten, chunks, top_k=top_k or int(os.getenv("RETRIEVAL_TOP_K", "8"))); initial.append((rewritten, docs, retry_meta)); grade, retry_grade_meta = _grade(query, docs); grade_meta.update({f"rewrite_{key}": value for key, value in retry_grade_meta.items()})
    retrieval_metas = [item[2] for item in initial]
    return {"results": docs, "trace": {"query": query, "complexity": plan["complexity"], "complexity_reason": plan["reason"], "sub_questions": plan["sub_questions"], "sub_agent_count": max(0, len(questions) - 1), "retrieval_stage": "rewritten" if rewrite_meta["rewrite_applied"] else "initial", "retrievals": retrieval_metas, "retrieval_mode": retrieval_metas[-1].get("retrieval_mode") if retrieval_metas else "failed", "recall_count": sum(int(meta.get("recall_count", 0)) for meta in retrieval_metas), "evidence_relevance": grade.get("relevance"), "evidence_answerability": grade.get("answerability"), "evidence_ambiguity": grade.get("ambiguity"), "evidence_confidence": grade.get("confidence"), "retrieval_status": grade.get("route"), "hitl_prompt": grade.get("hitl_prompt", ""), "hitl_options": grade.get("hitl_options", []), "evidence_reason": grade.get("reason", ""), **plan_meta, **grade_meta, **rewrite_meta, "elapsed_ms": round((time.perf_counter() - started) * 1000)}}
