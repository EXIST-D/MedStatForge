"""Durable, tool-using research Agent with a deterministic safety fallback.

The Agent can inspect private project evidence and create drafts, but cannot
confirm or execute statistics.  Those actions remain outside its tool set.
"""
from __future__ import annotations

import json
import os
import re
import queue
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import AIMessageChunk, HumanMessage, SystemMessage

from app.contracts.adapters import (
    analysis_plan_from_legacy,
    analysis_result_from_run,
    dataset_profile_from_legacy,
    method_profile_from_legacy,
)
from app.rag_orchestrator import run_rag, _grade
from app.knowledge_privacy import redact
from app.request_router import route_request
from app.specialist_agents import SpecialistContext, run_specialist
from app.model_router import ModelCallContext, chat_models, invoke_text, model_route, record_chat_result
from app.prompts import prompt


MAX_TOOL_CALLS = int(os.getenv("AGENT_MAX_TOOL_CALLS", "3"))
HISTORY_LIMIT = int(os.getenv("AGENT_HISTORY_MESSAGES", "16"))
SPECIALIST_TOOLS = [
    {"name": "delegate_methodology_agent", "agent": "Methodology Agent", "description": "调度独立的方法学 Specialist，返回结构化 MethodProfile。"},
    {"name": "delegate_data_explorer_agent", "agent": "Data Explorer Agent", "description": "调度只读数据探索 Specialist，返回结构化 DatasetProfile。"},
    {"name": "delegate_statistical_planning_agent", "agent": "Statistical Planning Agent", "description": "调度只生成草稿的统计方案 Specialist，返回 AnalysisPlanDraft；不能确认或执行。"},
    {"name": "delegate_result_interpretation_agent", "agent": "Result Interpretation Agent", "description": "仅解释当前项目已验证且已完成的结果包；不能读取原始数据、确认或执行。"},
    {"name": "search_knowledge_base", "agent": "文献方法 Agent", "description": "检索当前项目私有文献、代码、量表或规范，并返回带章节引用的证据。"},
    {"name": "inspect_dataset", "agent": "数据探索 Agent", "description": "读取已保存数据集的聚合变量和缺失盘点；绝不返回患者级行。"},
    {"name": "summarize_statistical_methods", "agent": "文献方法 Agent", "description": "从指定资源的块级证据生成统计方法摘要。"},
    {"name": "synthesize_multi_paper_methods", "agent": "Methodology Agent", "description": "并行提取多个私有资源的 MethodProfile，并以结构化证据综合为 MethodSynthesis；不能执行统计。"},
    {"name": "create_method_reproduction_mapping", "agent": "方法复现 Agent", "description": "将 MethodSynthesis 与 DatasetProfile 映射为保守 ReproductionPlan；只生成审阅制品，不能确认或执行。"},
    {"name": "create_analysis_plan_draft", "agent": "统计方案 Agent", "description": "根据研究问题、数据盘点和文献证据创建可编辑草案；不能确认或执行。"},
    {"name": "explain_analysis_results", "agent": "结果解释 Agent", "description": "解释已导入的统一结果对象和审计产物，不生成未实际运行的结论。"},
    {"name": "propose_long_term_memory", "agent": "Memory Agent", "description": "仅从当前项目已完成运行创建待研究者审阅的长期记忆草稿；不能批准、撤销、确认或执行。"},
]

# Compatibility alias. The versioned source of truth lives in ``app.prompts``.
SYSTEM_PROMPT = prompt("orchestrator").body


@dataclass
class AgentReply:
    message: str
    tool_calls: list[str]
    trace: dict[str, Any] | None = None
    sources: list[dict[str, Any]] | None = None
    pending_hitl: dict[str, Any] | None = None
    plan_draft: dict[str, Any] | None = None
    memory_proposal: dict[str, Any] | None = None


def session_title(message: str) -> str:
    """Safe title fallback; model title generation is optional, never required."""
    compact = re.sub(r"\s+", " ", message).strip()
    return (compact[:38] + "…") if len(compact) > 39 else (compact or "新的研究对话")


def update_persistent_note(previous: str | None, message: str) -> str:
    """Keep a bounded local research-memory note without persisting raw data rows."""
    text = re.sub(r"\s+", " ", message).strip()
    if not text:
        return previous
    segments = [item.strip() for item in (previous or "").split("\n") if item.strip()]
    if text not in segments:
        segments.append(text[:400])
    return "\n".join(segments[-6:])[:2000]


def _events(kind: str, **payload: Any) -> dict[str, Any]:
    return {"type": kind, **payload}


def _safe_execution_request(message: str) -> bool:
    lowered = message.lower()
    return any(value in lowered for value in ("直接执行", "执行", "运行", "run analysis", "execute analysis"))


def _needs_knowledge(message: str) -> bool:
    lowered = message.lower()
    return any(value in lowered for value in ("文献", "参考", "方法", "统计", "回归", "logistic", "cox", "检索", "复现"))


def _direct_evidence_question(message: str) -> bool:
    """Recognise a bounded question answerable by one evidence retrieval.

    This avoids spending a heavyweight Agent-model round merely to decide to
    call the obvious knowledge-base tool.  Planning, execution and ambiguous
    multi-part research requests still go through the full tool-using Agent.
    """
    lowered = message.lower()
    answer_markers = ("哪些统计", "统计方法", "使用了什么", "怎么使用", "方法是什么", "主要使用", "采用了", "回归")
    complex_markers = ("方案", "创建", "比较", "以及", "并且", "同时", "执行", "数据集")
    return _needs_knowledge(message) and any(marker in lowered for marker in answer_markers) and not any(marker in lowered for marker in complex_markers)


def _tool_search(
    project_id: str,
    message: str,
    chunks: list[dict[str, Any]],
    *,
    top_k: int | None = None,
    on_step: Any | None = None,
    image_searcher: Any | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    message = redact(message)
    result = run_rag(project_id, message, chunks, top_k=top_k, on_step=on_step)
    trace = result["trace"]
    docs = result["results"]
    # Visual assets are never injected as binaries.  The request-scoped
    # callback supplies only privacy-eligible OCR/caption/tag evidence that
    # already has a page/anchor citation.  Treat it as a distinct source type
    # rather than silently mixing it into document chunks.
    visual_hits = image_searcher(message, top_k or 8) if image_searcher is not None else []
    visual_docs = [{
        "id": f"image-evidence:{item.get('id')}", "resource_id": item.get("resource_id"),
        "filename": "图片证据", "file_type": "IMAGE_EVIDENCE", "section": item.get("kind", "image"),
        "page_number": (item.get("citation") or {}).get("page"), "text": item.get("text", ""),
        "score": item.get("score", 0), "chunk_level": 3, "citation": item.get("citation"),
        "evidence_type": (item.get("citation") or {}).get("evidence_type"),
    } for item in visual_hits if isinstance(item, dict)]
    if visual_docs:
        from app.knowledge_privacy import safe_chunk
        visual_docs = [safe_chunk(row) for row in visual_docs]
        grade, grading = _grade(message, docs + visual_docs, project_id=project_id)
        route = grade["route"] if grade["route"] != "rewrite" else "clarify"
        trace.update(grading, retrieval_status=route, evidence_reason=grade.get("reason"),
                     evidence_confidence=grade.get("confidence"), evidence_relevance=grade.get("relevance"),
                     evidence_ambiguity=grade.get("ambiguity"), hitl_options=grade.get("hitl_options", []),
                     evidence_answerability=grade.get("answerability"), hitl_prompt=grade.get("hitl_prompt"))
    docs = [*docs, *visual_docs] if trace.get("retrieval_status") == "answer" else []
    trace["multimodal_evidence"] = {
        "enabled": image_searcher is not None, "retrieved_count": len(visual_docs),
        "citation_types": sorted({str(item.get("evidence_type")) for item in visual_docs if item.get("evidence_type")}),
    }
    return trace, docs


def _source_position(doc: dict[str, Any]) -> str:
    unit = "节" if str(doc.get("file_type", "")).upper() in {"XML", "NXML"} else "页"
    return f"第{doc['page_number']}{unit}" if doc.get("page_number") else "位置未知"


def _fast_evidence_synthesis(project_id: str, question: str, docs: list[dict[str, Any]]) -> tuple[str | None, dict[str, Any]]:
    """Use FAST_MODEL to turn retrieved evidence into a cited research answer.

    The model receives only project-scoped excerpts and is deliberately
    bounded.  It may explain and organise evidence, but cannot introduce an
    ungrounded method or an uncited numerical claim.
    """
    spec = prompt("evidence_synthesis")
    route = model_route("evidence_synthesis")
    meta: dict[str, Any] = {"synthesis_model": route.model, "synthesis_applied": False, "synthesis_error": None,
                            "prompt_key": spec.key, "prompt_version": spec.version}
    if not route.enabled or not docs:
        meta["synthesis_error"] = "not_configured_or_no_evidence"
        return None, meta
    evidence = "\n\n".join(
        f"[{index}] 文件：{doc.get('filename', '知识资源')}；章节：{doc.get('section', '未分类')}；位置：{_source_position(doc)}\n{str(doc.get('text', ''))[:1500]}"
        for index, doc in enumerate(docs, start=1)
    )
    content, result = invoke_text(
        "evidence_synthesis", system=spec.body, user=f"问题：{redact(question)}\n\n可引用证据：\n{evidence}",
        prompt_key=spec.key, prompt_version=spec.version, context=ModelCallContext(project_id=project_id),
    )
    if content:
        citations = [int(m) for m in re.findall(r"\[(\d+)\]", content)]
        if not citations or any(i < 1 or i > len(docs) for i in citations):
            meta["synthesis_error"] = "invalid_citations"
            return None, meta
        meta.update({"synthesis_applied": True, "synthesis_elapsed_ms": result.get("elapsed_ms")})
        return content, meta
    meta["synthesis_error"] = result.get("error")
    return None, meta


def _offline_reply(
    project_id: str,
    message: str,
    chunks: list[dict[str, Any]],
    *,
    pending_hitl: dict[str, Any] | None = None,
    project_context: dict[str, Any] | None = None,
    draft_creator: Any | None = None,
    method_synthesis_creator: Any | None = None,
    reproduction_plan_creator: Any | None = None,
    memory_proposal_creator: Any | None = None,
    session_id: str | None = None,
    image_searcher: Any | None = None,
) -> AgentReply:
    if _safe_execution_request(message):
        return AgentReply(
            message="统计执行必须先经过数据盘点、方案编辑与研究者明确确认。我可以先检索方法证据并创建可审阅草案。",
            tool_calls=[],
        )
    if pending_hitl:
        message = f"{pending_hitl.get('original_question', '')}\n用户补充：{message}"
    if "创建" in message and "方案" in message and draft_creator:
        draft = draft_creator(message, None)
        return AgentReply(
            message="已创建一份可编辑的统计方案草案。请在方案页补充研究人群、结局、暴露、协变量与缺失值策略；确认与执行仍必须由研究者完成。",
            tool_calls=["create_analysis_plan_draft"],
            plan_draft=draft,
        )
    if _needs_knowledge(message) or pending_hitl:
        evidence_top_k = 18 if _direct_evidence_question(message) else None
        trace, docs = _tool_search(project_id, message, chunks, top_k=evidence_top_k, image_searcher=image_searcher)
        if trace.get("retrieval_status") != "answer":
            hitl = {
                "original_question": message,
                "route": trace.get("retrieval_status"),
                "prompt": trace.get("hitl_prompt") or "请补充研究范围。",
                "options": trace.get("hitl_options") or [],
            }
            return AgentReply(message=str(hitl["prompt"]), tool_calls=["search_knowledge_base"], trace=trace, pending_hitl=hitl)
        trace["tool_used"] = "search_knowledge_base"
        synthesized, synthesis_meta = _fast_evidence_synthesis(project_id, message, docs) if _direct_evidence_question(message) and trace.get("evidence_reason") != "excerpt_only" else (None, {"synthesis_applied": False, "synthesis_error": "delegated_to_main_agent"})
        trace.update(synthesis_meta)
        citations = [f"{doc.get('filename', '资源')} · {doc.get('section', '未分类章节')} · {_source_position(doc)}" for doc in docs[:3]]
        if not docs:
            return AgentReply(message="当前私有知识库未找到足够的直接证据。请补充目标文献或限定需要检索的方法章节。", tool_calls=["search_knowledge_base"], trace=trace, sources=[])
        if synthesized:
            return AgentReply(message=synthesized, tool_calls=["search_knowledge_base"], trace=trace, sources=docs)
        excerpts = "\n".join(
            f"- 【{citation}】{str(doc.get('text', '')).replace(chr(10), ' ')[:420]}"
            for citation, doc in zip(citations, docs[:3])
        )
        return AgentReply(
            message=f"我已完成私有知识库检索。以下是与问题最直接相关的原文证据摘录，便于你快速核查：\n{excerpts}\n\n证据来源：{'；'.join(citations)}。如需，我可以继续据此整理为可审阅的统计方法复现清单。",
            tool_calls=["search_knowledge_base"], trace=trace, sources=docs,
        )
    return AgentReply(message="请描述研究问题、结局、暴露与可用数据；我会按需检索文献方法、盘点数据，并生成可审阅方案。", tool_calls=[])


def _model_available() -> bool:
    return model_route("orchestrator").enabled


def _tool_observation(summary: str, *, status: str = "success", next_actions: list[str] | None = None, artifacts: list[str] | None = None, **extra: Any) -> str:
    """Stable, compact tool response schema for model observations."""
    return json.dumps({
        "status": status,
        "summary": summary,
        "next_actions": next_actions or [],
        "artifacts": artifacts or [],
        **extra,
    }, ensure_ascii=False)


def _model_agent_reply(
    project_id: str,
    message: str,
    history: list[dict[str, str]],
    note: str,
    chunks: list[dict[str, Any]],
    *,
    project_context: dict[str, Any] | None = None,
    draft_creator: Any | None = None,
    method_synthesis_creator: Any | None = None,
    reproduction_plan_creator: Any | None = None,
    memory_proposal_creator: Any | None = None,
    on_event: Any | None = None,
    on_token: Any | None = None,
    model_context: ModelCallContext | None = None,
    image_searcher: Any | None = None,
) -> AgentReply:
    """Use LangChain create_agent when enabled; fall back on any model/tool error.

    Dynamic request-scoped tools keep project identity outside LLM-controlled
    arguments.  The tool list intentionally excludes confirm/execute.
    """
    from langchain.agents import create_agent
    from langchain_core.tools import tool

    calls: list[str] = []
    traces: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    drafts: list[dict[str, Any]] = []
    method_syntheses: list[dict[str, Any]] = []
    reproduction_plans: list[dict[str, Any]] = []
    memory_proposals: list[dict[str, Any]] = []
    context_data = project_context or {}

    def emit(kind: str | dict[str, Any], **payload: Any) -> None:
        if on_event is not None:
            # RAG and Specialist callbacks already provide complete event
            # objects; tool callbacks provide an event kind plus payload.
            on_event(kind if isinstance(kind, dict) else _events(kind, **payload))

    def allow(name: str) -> bool:
        if len(calls) >= MAX_TOOL_CALLS:
            return False
        calls.append(name)
        emit("tool_call", name=name, status="running")
        return True

    @tool("search_knowledge_base")
    def search_knowledge_base(query: str) -> str:
        """Search the current project's private knowledge base for cited evidence."""
        if not allow("search_knowledge_base"):
            return _tool_observation("本轮工具调用预算已用尽，请基于已有证据给出结论。", status="warning")
        emit("retrieval_started", tool="search_knowledge_base")
        trace, docs = _tool_search(project_id, query, chunks, on_step=on_event, image_searcher=image_searcher)
        traces.append(trace)
        if trace.get("retrieval_status") != "answer":
            return _tool_observation("证据不足，请补充原文或限定范围，不可推断答案。", status="warning", documents=[], trace=trace)
        sources.extend(docs[:8])
        emit("tool_call", name="search_knowledge_base", status="completed")
        return _tool_observation("已完成项目私有知识库检索。", next_actions=["必要时询问研究范围", "基于章节引用形成建议"], documents=docs[:8], trace=trace)

    @tool("delegate_methodology_agent")
    def delegate_methodology_agent(question: str, resource_id: str = "") -> str:
        """Delegate bounded paper-method extraction to the independent Methodology Agent."""
        if not allow("delegate_methodology_agent"):
            return _tool_observation("本轮工具调用预算已用尽。", status="warning")
        run = run_specialist(
            "methodology_agent",
            SpecialistContext(project_id=project_id, question=question, chunks=chunks, project_context=context_data,
                              resource_id=resource_id or None, session_id=(model_context.session_id if model_context else None)),
            on_step=on_event,
        )
        return json.dumps(run.as_observation(), ensure_ascii=False)

    @tool("delegate_data_explorer_agent")
    def delegate_data_explorer_agent(dataset_id: str = "", question: str = "请盘点当前项目数据集") -> str:
        """Delegate aggregate-only dataset interpretation to the independent Data Explorer Agent."""
        if not allow("delegate_data_explorer_agent"):
            return _tool_observation("本轮工具调用预算已用尽。", status="warning")
        run = run_specialist(
            "data_explorer_agent",
            SpecialistContext(project_id=project_id, question=question, project_context=context_data,
                              dataset_id=dataset_id or None, session_id=(model_context.session_id if model_context else None)),
            on_step=on_event,
        )
        return json.dumps(run.as_observation(), ensure_ascii=False)

    @tool("delegate_statistical_planning_agent")
    def delegate_statistical_planning_agent(research_question: str, dataset_id: str = "") -> str:
        """Delegate review-only plan drafting; confirmation and execution remain API-only."""
        if not allow("delegate_statistical_planning_agent"):
            return _tool_observation("本轮工具调用预算已用尽。", status="warning")
        run = run_specialist(
            "statistical_planning_agent",
            SpecialistContext(project_id=project_id, question=research_question, project_context=context_data,
                              dataset_id=dataset_id or None, session_id=(model_context.session_id if model_context else None)),
            on_step=on_event,
        )
        return json.dumps(run.as_observation(), ensure_ascii=False)

    @tool("delegate_result_interpretation_agent")
    def delegate_result_interpretation_agent(run_id: str = "") -> str:
        """Delegate interpretation of a validated completed result; no raw rows or execution are available."""
        if not allow("delegate_result_interpretation_agent"):
            return _tool_observation("本轮工具调用预算已用尽。", status="warning")
        bundles = list(context_data.get("validated_result_bundles", []))
        selected = [item for item in bundles if not run_id or item.get("run_id") == run_id]
        if not selected:
            return _tool_observation("没有通过审批哈希校验的已完成结果可解释。", status="warning", next_actions=["选择已完成运行", "在结果页先生成结果解读"])
        bundle = selected[0]
        plans = dict(context_data.get("approved_analysis_plans", {}))
        plan = plans.get(bundle.get("analysis_plan_id"))
        if not plan:
            return _tool_observation("结果关联方案不再通过当前安全校验。", status="warning")
        run = run_specialist(
            "result_interpretation_agent",
            SpecialistContext(project_id=project_id, question="解释已完成统计运行", run_id=str(bundle.get("run_id")),
                              result_bundle=bundle, analysis_plan=plan, session_id=(model_context.session_id if model_context else None)),
            on_step=on_event,
        )
        return json.dumps(run.as_observation(), ensure_ascii=False)

    @tool("inspect_dataset")
    def inspect_dataset(dataset_id: str = "") -> str:
        """Inspect aggregate metadata for datasets attached to this project; never return raw rows."""
        if not allow("inspect_dataset"):
            return _tool_observation("本轮工具调用预算已用尽。", status="warning")
        datasets = list(context_data.get("datasets", []))
        selected = [item for item in datasets if not dataset_id or item.get("id") == dataset_id]
        if not selected:
            return _tool_observation("当前项目没有可盘点的数据集，或指定数据集不属于当前项目。", status="warning", next_actions=["上传 CSV", "选择当前项目的数据集"])
        profiles = [
            dataset_profile_from_legacy(item.get("profile", {}), dataset_id=str(item.get("id", ""))).model_dump(mode="json")
            for item in selected
        ]
        return _tool_observation(
            "已读取仅含聚合信息的数据盘点。",
            next_actions=["明确主要结局与暴露", "生成统计方案草案"],
            datasets=selected,
            dataset_profiles=profiles,
        )

    @tool("summarize_statistical_methods")
    def summarize_statistical_methods(resource_id: str = "") -> str:
        """Return a saved MethodProfile for one current-project resource, never external knowledge."""
        if not allow("summarize_statistical_methods"):
            return _tool_observation("本轮工具调用预算已用尽。", status="warning")
        profiles = list(context_data.get("method_profiles", []))
        selected = [item for item in profiles if not resource_id or item.get("resource_id") == resource_id]
        if not selected:
            return _tool_observation("未找到已生成的 MethodProfile。", status="warning", next_actions=["先在知识库为目标资源生成方法摘要", "改用 search_knowledge_base 检索章节证据"])
        contracts = [
            method_profile_from_legacy(item.get("profile", {}), resource_id=str(item.get("resource_id", ""))).model_dump(mode="json")
            for item in selected
        ]
        return _tool_observation(
            "已返回当前项目资源的结构化统计方法摘要。",
            next_actions=["核对研究设计是否可复现", "创建可编辑方案草案"],
            method_profiles=selected,
            method_profile_contracts=contracts,
        )

    @tool("synthesize_multi_paper_methods")
    def synthesize_multi_paper_methods(resource_ids: list[str], research_question: str) -> str:
        """Create a durable MethodSynthesis from 2-12 current-project private resources."""
        if not allow("synthesize_multi_paper_methods"):
            return _tool_observation("本轮工具调用预算已用尽。", status="warning")
        if method_synthesis_creator is None:
            return _tool_observation("当前会话无法创建多篇论文方法综合。", status="error", next_actions=["从研究工作流发起综合"])
        try:
            created = method_synthesis_creator(resource_ids, research_question)
        except ValueError as exc:
            return _tool_observation(str(exc), status="warning", next_actions=["选择同一项目内至少两份知识资源"])
        method_syntheses.append(created)
        synthesis = created["method_synthesis"]
        return _tool_observation(
            "已完成多篇私有文献的方法综合。",
            next_actions=["查看共同方法与冲突", "选择数据集生成保守复现映射"],
            artifacts=[str(synthesis["synthesis_id"])], method_synthesis=synthesis,
        )

    @tool("create_method_reproduction_mapping")
    def create_method_reproduction_mapping(method_synthesis_id: str, dataset_id: str, research_question: str) -> str:
        """Create a review-only ReproductionPlan from current-project artifact IDs."""
        if not allow("create_method_reproduction_mapping"):
            return _tool_observation("本轮工具调用预算已用尽。", status="warning")
        if reproduction_plan_creator is None:
            return _tool_observation("当前会话无法创建方法复现映射。", status="error", next_actions=["从复现映射页面发起"])
        try:
            created = reproduction_plan_creator(method_synthesis_id, dataset_id, research_question)
        except ValueError as exc:
            return _tool_observation(str(exc), status="warning", next_actions=["选择当前项目的方法综合和数据集"])
        reproduction_plans.append(created)
        plan = created["reproduction_plan"]
        return _tool_observation(
            "已创建保守的变量与方法复现映射；尚未创建或确认统计执行。",
            next_actions=["审阅缺失信息与适配假设", "按需生成可编辑 AnalysisPlanDraft"],
            artifacts=[str(plan["reproduction_plan_id"])], reproduction_plan=plan,
        )

    @tool("create_analysis_plan_draft")
    def create_analysis_plan_draft(research_question: str, dataset_id: str = "") -> str:
        """Create a review-only analysis-plan draft. It cannot confirm or execute a plan."""
        if not allow("create_analysis_plan_draft"):
            return _tool_observation("本轮工具调用预算已用尽。", status="warning")
        if draft_creator is None:
            return _tool_observation("当前请求无法创建草案。", status="error", next_actions=["从方案页创建草案"])
        draft = draft_creator(research_question, dataset_id or None)
        drafts.append(draft)
        plan_contract = analysis_plan_from_legacy(draft).model_dump(mode="json")
        return _tool_observation(
            "已创建等待研究者审阅的统计方案草案。",
            next_actions=["打开表单化方案审阅", "补齐变量角色与缺失值策略"],
            artifacts=[str(draft["id"])],
            plan=draft,
            analysis_plan=plan_contract,
        )

    @tool("explain_analysis_results")
    def explain_analysis_results(run_id: str = "") -> str:
        """Explain only imported, completed run objects and their audit artifacts."""
        if not allow("explain_analysis_results"):
            return _tool_observation("本轮工具调用预算已用尽。", status="warning")
        runs = list(context_data.get("runs", []))
        selected = [item for item in runs if not run_id or item.get("id") == run_id]
        completed = [item for item in selected if item.get("status") == "completed"]
        if not completed:
            return _tool_observation("没有可解释的已完成运行结果。", status="warning", next_actions=["先在方案页确认并提交运行", "选择已完成的运行记录"])
        result_contracts = [analysis_result_from_run(item).model_dump(mode="json") for item in completed]
        return _tool_observation(
            "已读取已导入的结果对象与审计产物；不可据此虚构未运行分析。",
            next_actions=["核对模型假设和审计产物", "在结果页复核"],
            runs=completed,
            analysis_results=result_contracts,
        )

    @tool("propose_long_term_memory")
    def propose_long_term_memory(
        run_id: str,
        title: str,
        summary: str,
        statements: list[dict[str, Any]],
        entities: list[dict[str, Any]] | None = None,
        event_at: str = "",
    ) -> str:
        """Create a review-only memory proposal from a completed current-project run.

        This tool cannot approve a memory, modify a card, confirm a plan or
        execute analysis. Every statement must be derived from the completed
        result/audit context and remains editable by the researcher.
        """
        if not allow("propose_long_term_memory"):
            return _tool_observation("本轮工具调用预算已用尽。", status="warning")
        if memory_proposal_creator is None:
            return _tool_observation("当前会话无法创建长期记忆草稿。", status="warning", next_actions=["在结果与交付页选择已完成运行", "创建记忆草稿并审阅"])
        try:
            proposal = memory_proposal_creator(run_id, title, summary, statements, entities or [], event_at or None)
        except ValueError as exc:
            return _tool_observation(str(exc), status="warning", next_actions=["选择已完成运行", "检查记忆陈述是否为可核对的聚合经验"])
        memory_proposals.append(proposal)
        emit("tool_call", name="propose_long_term_memory", status="completed")
        return _tool_observation(
            "已创建待研究者审阅的长期记忆草稿；它尚未进入长期记忆库，也不会触发统计执行。",
            next_actions=["在记忆库核对来源与陈述", "由研究者批准或拒绝"],
            artifacts=[str(proposal.get("id"))], memory_proposal=proposal,
        )

    context = "\n".join(f"{item['role']}: {item['content']}" for item in history[-HISTORY_LIMIT:])
    context = redact(context)
    note = redact(note)
    memory_context = redact(str(context_data.get("memory_context") or ""))
    request = {"messages": [SystemMessage(content=(
        f"Persistent research note:\n{note}\n\n"
        f"Approved project memory (experience only, not literature evidence or a current result):\n{memory_context or 'None'}\n\n"
        f"Recent history:\n{context}"
    )), HumanMessage(content=redact(message))]}
    config = {"recursion_limit": MAX_TOOL_CALLS * 2 + 2}
    spec = prompt("orchestrator")
    call_context = model_context or ModelCallContext(project_id=project_id)
    errors: list[Exception] = []
    for model, route, model_name in chat_models("orchestrator"):
        started = time.perf_counter()
        try:
            agent = create_agent(
                model=model,
                tools=[
                    delegate_methodology_agent, delegate_data_explorer_agent, delegate_statistical_planning_agent,
                    delegate_result_interpretation_agent, search_knowledge_base, inspect_dataset,
                    summarize_statistical_methods, synthesize_multi_paper_methods, create_method_reproduction_mapping,
                    create_analysis_plan_draft, explain_analysis_results, propose_long_term_memory,
                ],
                system_prompt=spec.render(budget=MAX_TOOL_CALLS),
            )
            if on_token is None:
                response = agent.invoke(request, config=config)
                content = str(response["messages"][-1].content)
            else:
                fragments: list[str] = []
                for item, _metadata in agent.stream(request, stream_mode="messages", config=config):
                    if not isinstance(item, AIMessageChunk) or getattr(item, "tool_call_chunks", None):
                        continue
                    text = item.content if isinstance(item.content, str) else ""
                    if text:
                        fragments.append(text)
                        on_token(text)
                content = "".join(fragments).strip()
                if not content:
                    raise RuntimeError("agent_stream_returned_empty_content")
            record_chat_result(route, call_context, model_name=model_name, prompt_key=spec.key,
                               prompt_version=spec.version, started=started)
            return AgentReply(message=content, tool_calls=calls, trace=traces[-1] if traces else None,
                              sources=sources[:8] or None, plan_draft=drafts[-1] if drafts else None,
                              memory_proposal=memory_proposals[-1] if memory_proposals else None)
        except Exception as exc:
            record_chat_result(route, call_context, model_name=model_name, prompt_key=spec.key,
                               prompt_version=spec.version, started=started, error=exc)
            errors.append(exc)
    raise (errors[-1] if errors else RuntimeError("agent_model_not_configured"))


def respond(
    project_id: str,
    message: str,
    history: list[dict[str, str]],
    note: str,
    chunks: list[dict[str, Any]],
    *,
    pending_hitl: dict[str, Any] | None = None,
    project_context: dict[str, Any] | None = None,
    draft_creator: Any | None = None,
    method_synthesis_creator: Any | None = None,
    reproduction_plan_creator: Any | None = None,
    memory_proposal_creator: Any | None = None,
    session_id: str | None = None,
    image_searcher: Any | None = None,
) -> AgentReply:
    if _safe_execution_request(message):
        return _offline_reply(project_id, message, chunks, pending_hitl=pending_hitl, project_context=project_context, draft_creator=draft_creator,
                              memory_proposal_creator=memory_proposal_creator, image_searcher=image_searcher)
    if _direct_evidence_question(message):
        return _offline_reply(project_id, message, chunks, pending_hitl=pending_hitl, project_context=project_context, draft_creator=draft_creator,
                              memory_proposal_creator=memory_proposal_creator, image_searcher=image_searcher)
    if _model_available() and not pending_hitl:
        try:
            return _model_agent_reply(
                project_id, message, history, note, chunks, project_context=project_context,
                draft_creator=draft_creator, method_synthesis_creator=method_synthesis_creator,
                reproduction_plan_creator=reproduction_plan_creator,
                memory_proposal_creator=memory_proposal_creator,
                model_context=ModelCallContext(project_id=project_id, session_id=session_id),
                image_searcher=image_searcher,
            )
        except Exception:
            # Do not expose provider internals or keys. Trace remains truthful
            # through the deterministic tool path.
            return _offline_reply(project_id, message, chunks, project_context=project_context, draft_creator=draft_creator,
                                  memory_proposal_creator=memory_proposal_creator, image_searcher=image_searcher)
    return _offline_reply(project_id, message, chunks, pending_hitl=pending_hitl, project_context=project_context, draft_creator=draft_creator,
                          memory_proposal_creator=memory_proposal_creator, image_searcher=image_searcher)


def stream_reply(
    project_id: str,
    message: str,
    history: list[dict[str, str]],
    note: str,
    chunks: list[dict[str, Any]],
    *,
    pending_hitl: dict[str, Any] | None = None,
    project_context: dict[str, Any] | None = None,
    draft_creator: Any | None = None,
    method_synthesis_creator: Any | None = None,
    reproduction_plan_creator: Any | None = None,
    memory_proposal_creator: Any | None = None,
    memory_trace: dict[str, Any] | None = None,
    session_id: str | None = None,
    image_searcher: Any | None = None,
) -> Iterator[dict[str, Any]]:
    """SuperMew-style request stream: run the Agent in a worker thread and
    relay retrieval/tool events immediately while it is still answering.

    The persistent API transaction remains owned by ``main.py``; this iterator
    only turns the request-scoped tool/runtime signals into SSE events.
    """
    context_data = project_context or {}
    route = route_request(
        message,
        has_dataset=bool(context_data.get("datasets", [])),
        has_documents=bool(chunks),
    )
    # These lifecycle records are additive: legacy ``type`` values below are
    # retained for the current Vue workbench while the normalized envelope
    # exposes one stable, replayable SSE protocol.
    yield _events("task_created", status="accepted")
    yield _events("route_selected", route=route.model_dump(mode="json"))
    yield _events("agent_started", agent="orchestrator", status="running")
    if memory_trace is not None:
        yield _events("memory_retrieval", **memory_trace)
    yield _events("rag_step", step={"icon": "📨", "label": "请求已接收，正在准备回答", "detail": "", "elapsed_ms": 0, "stage_elapsed_ms": 0})
    event_queue: queue.Queue[dict[str, Any] | None] = queue.Queue()
    holder: dict[str, Any] = {}

    def emit(event: dict[str, Any]) -> None:
        event_queue.put(event)

    def worker() -> None:
        try:
            emit(_events("rag_step", step={"icon": "🧭", "label": "正在理解研究需求…", "detail": "主 Agent 选择工具", "elapsed_ms": 0}))
            if _model_available() and not pending_hitl and not _safe_execution_request(message) and not _direct_evidence_question(message):
                holder["reply"] = _model_agent_reply(
                    project_id, message, history, note, chunks,
                    project_context=project_context, draft_creator=draft_creator, on_event=emit,
                    method_synthesis_creator=method_synthesis_creator, reproduction_plan_creator=reproduction_plan_creator,
                    memory_proposal_creator=memory_proposal_creator,
                    on_token=lambda token: emit(_events("content", content=token)),
                    model_context=ModelCallContext(project_id=project_id, session_id=session_id),
                    image_searcher=image_searcher,
                )
                holder["content_streamed"] = True
            else:
                # Preserve the safe specialist fallback for execution/HITL.
                offline_search = _needs_knowledge(message) and not _safe_execution_request(message)
                if offline_search:
                    emit(_events("tool_call", name="search_knowledge_base", status="running"))
                    emit(_events("retrieval_started", tool="search_knowledge_base"))
                holder["reply"] = _offline_reply(
                    project_id, message, chunks, pending_hitl=pending_hitl,
                    project_context=project_context, draft_creator=draft_creator,
                    memory_proposal_creator=memory_proposal_creator, image_searcher=image_searcher,
                )
                if offline_search:
                    emit(_events("tool_call", name="search_knowledge_base", status="completed"))
        except Exception:
            holder["reply"] = _offline_reply(
                project_id, message, chunks, pending_hitl=pending_hitl,
                project_context=project_context, draft_creator=draft_creator,
                memory_proposal_creator=memory_proposal_creator, image_searcher=image_searcher,
            )
            holder["content_streamed"] = False
        finally:
            event_queue.put(None)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    while True:
        event = event_queue.get()
        if event is None:
            break
        yield event

    reply = holder.get("reply")
    if not isinstance(reply, AgentReply):
        reply = AgentReply(message="研究助手暂时无法完成本次回答，请稍后重试。", tool_calls=[])
    # The model has already provided grounded content; keep the exact token
    # sequence protocol that SuperMew's MessageItem consumes.
    if reply.trace:
        yield _events("trace", rag_trace=reply.trace)
    if reply.sources:
        yield _events("sources", sources=reply.sources)
    if reply.pending_hitl:
        yield _events("hitl_request", hitl=reply.pending_hitl)
    if not holder.get("content_streamed"):
        for fragment in re.findall(r"\S+\s*", reply.message):
            yield _events("content", content=fragment)
    yield _events("agent_completed", agent="orchestrator", status="completed")
    yield _events("done")
