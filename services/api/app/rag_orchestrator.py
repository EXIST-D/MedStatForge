"""Corrective RAG orchestration with optional OpenAI-compatible model gateway.

This module never creates an analysis run. It only produces evidence-backed
research guidance; the existing plan confirmation endpoint remains the sole
execution gate for the medical statistics worker.
"""
from __future__ import annotations

import os
import re
from app.knowledge_privacy import redact, safe_chunk
import time
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable
from typing import Any, NotRequired, TypedDict

from app.database import SessionLocal
from app.knowledge_index import active_index_collection
from app.rag_retrieval import retrieve
from app.model_router import ModelCallContext, invoke_json
from app.prompts import prompt


def _chat(role: str, system: str, user: str, *, project_id: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    route_role, prompt_key = ("fast_rag", "rag_fast") if role == "fast" else ("grade_rag", "rag_grade")
    spec = prompt(prompt_key)
    result, routing = invoke_json(
        route_role, system=f"{spec.body}\n\nTask instruction:\n{system}", user=user,
        prompt_key=spec.key, prompt_version=spec.version, context=ModelCallContext(project_id=project_id),
    )
    return result, {
        f"{role}_model": routing.get("model"), f"{role}_applied": bool(routing.get("applied")),
        f"{role}_error": routing.get("error"), f"{role}_fallback_used": bool(routing.get("fallback_used")),
        f"{role}_prompt_key": spec.key, f"{role}_prompt_version": spec.version,
    }


def _plan_complexity(query: str, *, project_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    if len(query) < 80 and not any(word in query.lower() for word in ("and", "compare", "以及", "并且", "分别", "同时")):
        return {"complexity": "simple", "reason": "heuristic_fast_path", "sub_questions": []}, {"fast_model": None, "fast_applied": False, "fast_error": "heuristic_fast_path"}
    result, meta = _chat("fast", "Return JSON only: {complexity: simple|complex, reason: string, sub_questions: string[]}. For complex queries create 2-4 independently searchable subquestions.", query, project_id=project_id)
    if not result:
        return {"complexity": "simple", "reason": "model_unavailable", "sub_questions": []}, meta
    questions = [str(item) for item in result.get("sub_questions", [])[:4] if str(item).strip()]
    return {"complexity": "complex" if result.get("complexity") == "complex" and questions else "simple", "reason": str(result.get("reason", "model")), "sub_questions": questions}, meta


def _grade(query: str, docs: list[dict[str, Any]], *, project_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    def insufficient(reason):
        return {
            "relevance": "weak" if docs else "none", "answerability": "none",
            "ambiguity": "missing_slot", "confidence": None, "route": "clarify",
            "hitl_prompt": "当前证据不足以确认该问题。请补充原文、附录或限定研究范围。",
            "hitl_options": ["上传相关资源", "限定方法章节"], "reason": reason,
        }, {"grade_model": None, "grade_applied": False, "grade_error": reason}

    if not docs:
        return insufficient("no_retrieved_documents")
    combined = "\n".join(str(doc.get("text", "")) for doc in docs).lower()
    q = query.lower()
    # A method name alone cannot answer a request for a numerical parameter.
    for subject, evidence in (
        (r"插补|imput", r"\b(?:m\s*=\s*\d+|\d+\s+(?:multiply )?imput(?:ations|ed data ?sets))\b|插补.{0,10}\d+\s*次|\d+\s*次插补"),
        (r"bootstrap|自助法", r"(?:bootstrap|nboots|自助法)[^。.;\n]{0,40}\d+|\d[\d,]*\s*(?:次)?\s*bootstrap"),
    ):
        if re.search(subject, q) and re.search(r"多少次|次数|几次|how many|number of", q) and not re.search(evidence, combined):
            return insufficient("missing_parameter")
    context = "\n\n---\n".join(f"[{index}] {doc.get('filename', '')} / {doc.get('section', '')}: {doc.get('text', '')[:1200]}" for index, doc in enumerate(docs, start=1))
    system = "Return JSON only with relevance(none|weak|strong), answerability(none|partial|sufficient), ambiguity(none|missing_slot|multiple_candidates), confidence(0..1), route(answer|rewrite|clarify|scope_select|no_knowledge), hitl_prompt, hitl_options, reason. Judge strictly from supplied evidence."
    result, meta = _chat("grade", system, f"Question:\n{query}\n\nEvidence:\n{context}", project_id=project_id)
    if result and result.get("route") in {"answer", "rewrite", "clarify", "scope_select", "no_knowledge"}:
        if result["route"] != "answer" or (
            result.get("relevance") == "strong" and result.get("answerability") in {"partial", "sufficient"}
        ):
            return result, meta
        return insufficient("unsupported_model_answer")[0], meta
    # In offline mode allow only matching excerpts. Never invent a probability.
    terms = {w for w in re.findall(r"[a-z0-9_]{3,}", q)
             if w not in {"the","how","and","for","was","did","which","with","what","were","study","this","paper"}}
    terms.update(re.findall(r"(?=([\u4e00-\u9fff]{2}))", q))
    aliases = {"回归":"regression","插补":"imputation","缺失":"missing","结局":"outcome",
               "生存":"survival","队列":"cohort","统计":"statistical","调整":"adjusted",
               "置信":"confidence interval","随机":"random","网络":"network","软件":"software"}
    matched = [t for t in terms if t in combined or (t in aliases and aliases[t] in combined)]
    if not matched or (len(terms) > 4 and len(matched) < 2 and not any(t in aliases for t in matched)):
        return insufficient("no_matching_evidence")[0], meta
    return {"relevance": "weak", "answerability": "partial", "ambiguity": "none", "confidence": None,
            "route": "answer", "reason": "excerpt_only", "hitl_options": []}, meta


def _rewrite(query: str, *, project_id: str) -> tuple[str, dict[str, Any]]:
    result, meta = _chat("fast", "Return JSON only: {method: step_back|hyde, query: string}. Pick exactly one rewrite which improves document retrieval without inventing facts.", query, project_id=project_id)
    if not result or not str(result.get("query", "")).strip():
        return query, {**meta, "rewrite_applied": False, "rewrite_method": None}
    return str(result["query"]), {**meta, "rewrite_applied": True, "rewrite_method": result.get("method", "step_back")}


class RagGraphState(TypedDict):
    """State for one observable RAG run; all evidence stays project-scoped."""

    project_id: str
    query: str
    chunks: list[dict[str, Any]]
    top_k: int
    index_collection: NotRequired[str | None]
    started: float
    plan: NotRequired[dict[str, Any]]
    plan_meta: NotRequired[dict[str, Any]]
    questions: NotRequired[list[str]]
    initial: NotRequired[list[tuple[str, list[dict[str, Any]], dict[str, Any]]]]
    docs: NotRequired[list[dict[str, Any]]]
    grade: NotRequired[dict[str, Any]]
    grade_meta: NotRequired[dict[str, Any]]
    rewrite_meta: NotRequired[dict[str, Any]]
    result: NotRequired[dict[str, Any]]


def _parallel_retrieve(state: RagGraphState) -> dict[str, Any]:
    """Parallel specialist retrieval node; each sub-question remains in one project."""
    questions = state["questions"]
    with ThreadPoolExecutor(max_workers=min(4, len(questions))) as executor:
        initial = list(executor.map(
            lambda question: (question, *retrieve(
                state["project_id"], question, state["chunks"], top_k=state["top_k"],
                index_collection=state.get("index_collection"),
            )),
            questions,
        ))
    # Give every non-empty question a turn, then fill remaining slots by cross-query RRF.
    by_id, scores, owners = {}, {}, {}
    selected = {}
    for idx, (_, docs, _) in enumerate(initial):
        for rank, doc in enumerate(docs, 1):
            key = str(doc["id"])
            by_id.setdefault(key, doc)
            scores[key] = scores.get(key, 0.0) + 1 / (60 + rank)
            owners.setdefault(key, []).append(idx)
        new = next((doc for doc in docs if str(doc["id"]) not in selected), None)
        if new:
            selected[str(new["id"])] = new
    for key in sorted(by_id, key=lambda key: -scores[key]):
        selected.setdefault(key, by_id[key])
    docs = [{**doc, "question_indices": owners[key]} for key, doc in list(selected.items())[:state["top_k"]]]
    return {"initial": initial, "docs": docs}


def _assemble_result(state: RagGraphState) -> dict[str, Any]:
    plan = state["plan"]
    initial = state["initial"]
    grade = state["grade"]
    retrieval_metas = [item[2] for item in initial]
    rewrite_meta = state.get("rewrite_meta", {"rewrite_applied": False, "rewrite_method": None})
    trace = {
        "query": state["query"], "complexity": plan["complexity"], "complexity_reason": plan["reason"],
        "sub_questions": plan["sub_questions"], "coverage_by_question": [sum(i in d.get("question_indices", []) for d in state["docs"]) for i in range(len(state["questions"]))], "sub_agent_count": max(0, len(state["questions"]) - 1),
        "retrieval_stage": "rewritten" if rewrite_meta["rewrite_applied"] else "initial",
        "retrievals": retrieval_metas,
        "retrieval_mode": retrieval_metas[-1].get("retrieval_mode") if retrieval_metas else "failed",
        "recall_count": sum(int(meta.get("recall_count", 0)) for meta in retrieval_metas),
        "evidence_relevance": grade.get("relevance"), "evidence_answerability": grade.get("answerability"),
        "evidence_ambiguity": grade.get("ambiguity"), "evidence_confidence": grade.get("confidence"),
        "retrieval_status": grade.get("route"), "hitl_prompt": grade.get("hitl_prompt", ""),
        "hitl_options": grade.get("hitl_options", []), "evidence_reason": grade.get("reason", ""),
        **state["plan_meta"], **state["grade_meta"], **rewrite_meta,
        "elapsed_ms": round((time.perf_counter() - state["started"]) * 1000),
    }
    return {"result": {"results": state["docs"], "trace": trace}}


def build_rag_orchestration_graph(on_step: Callable[[dict[str, Any]], None] | None = None):
    """LangGraph RAG graph: classify → fan-out retrieval → grade → rewrite once.

    ``parallel_sub_agents`` executes up to four independent retrieval workers in
    parallel. This keeps the graph inspectable while avoiding LLM-controlled
    database scope or unbounded sub-agent fan-out.
    """
    from langgraph.graph import END, START, StateGraph

    started = time.perf_counter()

    def emit(icon: str, label: str, detail: str = "") -> None:
        """Mirror SuperMew's request-owned RAG step protocol.

        The callback is deliberately outside graph state: it is transport-only
        and never affects retrieval or evidence decisions.
        """
        if on_step is not None:
            on_step({"type": "rag_step", "step": {
                "icon": icon, "label": label, "detail": detail,
                "elapsed_ms": round((time.perf_counter() - started) * 1000),
            }})

    def classify_complexity(state: RagGraphState) -> dict[str, Any]:
        emit("🧭", "正在分析问题复杂度…", "FAST_MODEL 规划检索路径")
        plan, plan_meta = _plan_complexity(state["query"], project_id=state["project_id"])
        if plan["complexity"] == "complex":
            for index, question in enumerate(plan["sub_questions"], start=1):
                emit("📌", f"子问题 {index}", question[:90])
        else:
            emit("⚡", "简单问题 → 标准 RAG 流程", plan["reason"])
        return {"plan": plan, "plan_meta": plan_meta, "questions": plan["sub_questions"] or [state["query"]]}

    def retrieve_with_trace(state: RagGraphState) -> dict[str, Any]:
        emit("🔍", "正在检索知识库…", "Dense + BM25 混合召回")
        result = _parallel_retrieve(state)
        emit("🧱", "三级分块检索完成", f"已召回 {len(result.get('docs', []))} 个候选片段")
        emit("🧩", "Auto-merging 合并", "按父级上下文聚合相邻命中")
        return result

    def evidence_grade(state: RagGraphState) -> dict[str, Any]:
        emit("📊", "正在评估证据质量…", "GRADE_MODEL 判断相关性与可回答性")
        grade, grade_meta = _grade(state["query"], state["docs"], project_id=state["project_id"])
        emit("✅" if grade.get("route") == "answer" else "⚠️", "证据评分完成", f"{grade.get('relevance', '—')} / {grade.get('answerability', '—')}")
        return {"grade": grade, "grade_meta": grade_meta, "rewrite_meta": {"rewrite_applied": False, "rewrite_method": None}}

    def rewrite_once(state: RagGraphState) -> dict[str, Any]:
        emit("✏️", "证据不足，正在重写查询…", "本轮仅允许一次 Step-back / HyDE")
        rewritten, rewrite_meta = _rewrite(state["query"], project_id=state["project_id"])
        if not rewrite_meta["rewrite_applied"]:
            return {"rewrite_meta": rewrite_meta}
        emit("🔄", "正在执行重写检索…", str(rewrite_meta.get("rewrite_method") or "query rewrite"))
        docs, retry_meta = retrieve(
            state["project_id"], rewritten, state["chunks"], top_k=state["top_k"],
            index_collection=state.get("index_collection"),
        )
        # Keep the original evidence and coverage when a rewrite loses relevant passages.
        docs = list({str(d["id"]): d for d in [*docs[:1], *state["docs"], *docs]}.values())[:state["top_k"]]
        grade, retry_grade_meta = _grade(state["query"], docs, project_id=state["project_id"])
        if grade.get("route") == "rewrite":
            grade = {**grade, "route": "clarify", "hitl_prompt": "一次改写后仍缺少证据，请补充文献范围。"}
        return {
            "docs": docs,
            "initial": [*state["initial"], (rewritten, docs, retry_meta)],
            "grade": grade,
            "grade_meta": {**state["grade_meta"], **{f"rewrite_{key}": value for key, value in retry_grade_meta.items()}},
            "rewrite_meta": rewrite_meta,
        }

    def route_after_grade(state: RagGraphState) -> str:
        return "rewrite_once" if state["grade"].get("route") == "rewrite" else "finalize"

    graph = StateGraph(RagGraphState)
    graph.add_node("classify_complexity", classify_complexity)
    graph.add_node("parallel_sub_agents", retrieve_with_trace)
    graph.add_node("evidence_grade", evidence_grade)
    graph.add_node("rewrite_once", rewrite_once)
    graph.add_node("finalize", _assemble_result)
    graph.add_edge(START, "classify_complexity")
    graph.add_edge("classify_complexity", "parallel_sub_agents")
    graph.add_edge("parallel_sub_agents", "evidence_grade")
    graph.add_conditional_edges("evidence_grade", route_after_grade, {"rewrite_once": "rewrite_once", "finalize": "finalize"})
    graph.add_edge("rewrite_once", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile()


def run_rag(
    project_id: str,
    query: str,
    chunks: list[dict[str, Any]],
    *,
    top_k: int | None = None,
    index_collection: str | None = None,
    on_step: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Run the bounded, traceable LangGraph retrieval pipeline for one project."""
    # Resolve once for all graph branches, including Agent and workflow calls.
    if index_collection is None and os.getenv("MILVUS_ENABLED", "false").lower() == "true":
        with SessionLocal() as session:
            index_collection = active_index_collection(session, project_id)
    query = redact(query)
    chunks = [safe_chunk(row) for row in chunks]
    graph = build_rag_orchestration_graph(on_step=on_step)
    state = graph.invoke({
        "project_id": project_id, "query": query, "chunks": chunks,
        "top_k": top_k or int(os.getenv("RETRIEVAL_TOP_K", "8")), "index_collection": index_collection,
        "started": time.perf_counter(),
    })
    return state["result"]
