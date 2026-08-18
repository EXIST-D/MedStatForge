"""Methodology Specialist: extracts paper methods into MethodProfile."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.contracts import EvidenceBundle, EvidenceItem, MethodProfile
from app.contracts.adapters import method_profile_from_legacy
from app.profiles import method_profile
from app.rag_orchestrator import run_rag

from .base import (
    SpecialistContext,
    SpecialistDefinition,
    SpecialistRun,
    finish_result,
    invoke_structured_model,
    new_task,
)


DEFINITION = SpecialistDefinition(
    agent_type="methodology_agent",
    display_name="Methodology Agent",
    purpose="从项目私有文献证据中提取研究设计、统计方法和可复现步骤。",
    system_prompt="""你是 MedStatForge Methodology Agent。只使用当前项目提供的私有文献证据。
区分 EXTRACTED、INFERRED、UNKNOWN；不能把推断写成论文原文。不要执行统计、修改数据或访问其他项目。
输出必须符合 MethodProfile，缺失信息放入 unavailable_information。""",
    allowed_tools=("rag.search", "document.fetch_section", "citation.resolve"),
    output_schema="MethodProfile",
    model_env="AGENT_MODEL",
)


def run(context: SpecialistContext, *, on_step: Callable[[dict[str, Any]], None] | None = None) -> SpecialistRun[MethodProfile]:
    task, state = new_task(DEFINITION, context, objective=f"提取与问题相关的统计方法：{context.question}")
    state.emit("started", allowed_tools=list(DEFINITION.allowed_tools))
    if on_step:
        on_step({"type": "specialist_step", "agent": DEFINITION.agent_type, "label": "正在提取文献方法", "task_id": task.task_id})

    scoped_chunks = [item for item in context.chunks if not context.resource_id or item.get("resource_id") == context.resource_id]
    rag_result = run_rag(context.project_id, context.question, scoped_chunks, top_k=12, on_step=on_step)
    trace, docs = rag_result["trace"], rag_result["results"]
    state.emit("retrieval_completed", recall_count=len(docs), trace_status=trace.get("retrieval_status"))
    legacy = method_profile(context.resource_id or "project-knowledge", docs)
    deterministic = method_profile_from_legacy(legacy, resource_id=context.resource_id)
    evidence = [
        EvidenceItem(
            claim=str(doc.get("text", ""))[:500],
            document_id=str(doc.get("resource_id") or doc.get("filename") or "unknown"),
            section=doc.get("section"),
            page=doc.get("page_number"),
            chunk_id=doc.get("id"),
            evidence_text=str(doc.get("text", ""))[:1500],
            confidence=float(doc.get("score") or 0.0),
            evidence_type="extracted",
        )
        for doc in docs[:12]
    ]
    bundle = EvidenceBundle(topic=context.question, synthesis="已检索方法章节并生成 MethodProfile。", evidence=evidence, retrieval_trace_id=trace.get("trace_id"))
    enriched, model_meta = invoke_structured_model(
        DEFINITION,
        MethodProfile,
        question=context.question,
        payload={"deterministic_profile": deterministic.model_dump(mode="json"), "evidence": bundle.model_dump(mode="json")},
        state=state,
    )
    output = enriched or deterministic
    # Identity and project scope are controlled by the application, never by
    # the model response.
    output = output.model_copy(update={
        "profile_id": output.profile_id or (context.resource_id or task.task_id),
        "document_id": context.resource_id or output.document_id,
    })
    result = finish_result(
        task,
        state,
        summary="已完成项目私有文献的方法学提取。" if docs else "未找到足够方法证据，已返回保守的空 MethodProfile。",
        artifact_refs=[output.profile_id],
        evidence_refs=[item.chunk_id for item in evidence if item.chunk_id],
        unresolved_questions=output.unavailable_information,
        metadata={"trace": trace, "evidence_bundle": bundle.model_dump(mode="json"), "model": model_meta},
        schema_valid=True,
    )
    return SpecialistRun(task=task, state=state, output=output, result=result, metadata=model_meta)
