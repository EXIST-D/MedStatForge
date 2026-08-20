"""Methodology Specialist: extracts paper methods into MethodProfile."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable
from typing import Any

from app.contracts import EvidenceBundle, EvidenceItem, MethodProfile, MethodSynthesis
from app.contracts.adapters import method_profile_from_legacy
from app.method_reproduction import synthesize_method_profiles
from app.profiles import method_profile
from app.rag_orchestrator import run_rag
from app.prompts import prompt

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
    system_prompt=prompt("methodology_agent").body,
    allowed_tools=("rag.search", "document.fetch_section", "citation.resolve"),
    output_schema="MethodProfile",
    model_env="AGENT_MODEL",
    model_role="methodology",
    prompt_key="methodology_agent",
)


SYNTHESIS_DEFINITION = SpecialistDefinition(
    # This is intentionally the same specialist role, not a newly privileged
    # agent.  It has a narrower Contract-only reduce operation.
    agent_type="methodology_agent",
    display_name="Methodology Agent",
    purpose="基于多个 MethodProfile 综合共同方法、差异和复现候选。",
    system_prompt=prompt("methodology_synthesis").body,
    allowed_tools=("method_profile.read", "method_registry.read"),
    output_schema="MethodSynthesis",
    model_env="AGENT_MODEL",
    model_role="methodology",
    prompt_key="methodology_synthesis",
)


def run(context: SpecialistContext, *, on_step: Callable[[dict[str, Any]], None] | None = None) -> SpecialistRun[MethodProfile]:
    task, state = new_task(DEFINITION, context, objective=f"提取与问题相关的统计方法：{context.question}")
    state.emit("started", allowed_tools=list(DEFINITION.allowed_tools))
    if on_step:
        on_step({"type": "specialist_step", "agent": DEFINITION.agent_type, "label": "正在提取文献方法", "task_id": task.task_id})

    scoped_chunks = [item for item in context.chunks if not context.resource_id or item.get("resource_id") == context.resource_id]
    if context.allow_model:
        rag_result = run_rag(context.project_id, context.question, scoped_chunks, top_k=12, on_step=on_step)
        trace, docs = rag_result["trace"], rag_result["results"]
    else:
        # Deterministic regression fixtures are deliberately pre-scoped to one
        # synthetic document.  Skipping the model-assisted RAG graph here
        # keeps the evaluation hermetic even when a local deployment has real
        # FAST/GRADE models configured; it does not relax the Specialist's
        # evidence-only Contract.
        trace, docs = {
            "trace_id": None,
            "retrieval_status": "fixture_pre_scoped",
            "recall_count": len(scoped_chunks),
            "evaluation_mode": "deterministic",
        }, list(scoped_chunks)
    state.emit("retrieval_completed", recall_count=len(docs), trace_status=trace.get("retrieval_status"))
    # A paper selected explicitly by the researcher is already a bounded
    # private scope.  If a natural-language query has no lexical/vector hit
    # (for example an English Methods sentence and a Chinese question), use
    # that selected document's section chunks as a conservative fallback
    # rather than claiming there is no method evidence.
    evidence_docs = docs or scoped_chunks
    legacy = method_profile(context.resource_id or "project-knowledge", evidence_docs)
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
        for doc in evidence_docs[:12]
    ]
    bundle = EvidenceBundle(topic=context.question, synthesis="已检索方法章节并生成 MethodProfile。", evidence=evidence, retrieval_trace_id=trace.get("trace_id"))
    enriched, model_meta = invoke_structured_model(
        DEFINITION,
        MethodProfile,
        question=context.question,
        payload={"deterministic_profile": deterministic.model_dump(mode="json"), "evidence": bundle.model_dump(mode="json")},
        state=state,
        allow_model=context.allow_model,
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
        summary="已完成项目私有文献的方法学提取。" if evidence_docs else "未找到足够方法证据，已返回保守的空 MethodProfile。",
        artifact_refs=[output.profile_id],
        evidence_refs=[item.chunk_id for item in evidence if item.chunk_id],
        unresolved_questions=output.unavailable_information,
        metadata={"trace": trace, "evidence_bundle": bundle.model_dump(mode="json"), "model": model_meta},
        schema_valid=True,
    )
    return SpecialistRun(task=task, state=state, output=output, result=result, metadata=model_meta)


def run_many(
    context: SpecialistContext,
    *,
    resource_ids: list[str],
    on_step: Callable[[dict[str, Any]], None] | None = None,
) -> list[SpecialistRun[MethodProfile]]:
    """Map the same bounded specialist across private resources in parallel.

    The worker closures receive only the current project's runtime chunks.  A
    deterministic input order is retained for the later evidence reducer and
    for stable API responses.
    """
    scoped_ids = list(dict.fromkeys(item for item in resource_ids if item))
    if not scoped_ids:
        return [run(context, on_step=on_step)]

    def invoke(resource_id: str) -> SpecialistRun[MethodProfile]:
        scoped_context = SpecialistContext(
            project_id=context.project_id,
            question=context.question,
            session_id=context.session_id,
            workflow_id=context.workflow_id,
            chunks=context.chunks,
            project_context=context.project_context,
            dataset_id=context.dataset_id,
            resource_id=resource_id,
            allow_model=context.allow_model,
        )
        return run(scoped_context, on_step=on_step)

    with ThreadPoolExecutor(max_workers=min(4, len(scoped_ids))) as pool:
        return list(pool.map(invoke, scoped_ids))


def synthesize(
    context: SpecialistContext,
    *,
    resource_ids: list[str],
    profiles: list[MethodProfile],
    on_step: Callable[[dict[str, Any]], None] | None = None,
) -> SpecialistRun[MethodSynthesis]:
    """Reduce typed profiles without re-reading documents or calling execution."""
    task, state = new_task(SYNTHESIS_DEFINITION, context, objective=f"综合 {len(profiles)} 篇文献的方法学证据")
    state.emit("started", profile_count=len(profiles), resource_count=len(resource_ids))
    if on_step:
        on_step({"type": "specialist_step", "agent": DEFINITION.agent_type, "label": "正在综合多篇文献的方法证据", "task_id": task.task_id})
    output = synthesize_method_profiles(
        project_id=context.project_id,
        resource_ids=resource_ids,
        profiles=profiles,
        research_question=context.question,
    )
    state.emit("reduce_completed", common_method_count=len(output.common_methods), conflict_count=len(output.conflicts))
    result = finish_result(
        task,
        state,
        summary="已完成多篇私有文献的结构化方法综合。",
        artifact_refs=[output.synthesis_id],
        evidence_refs=list(output.profile_ids),
        unresolved_questions=output.unresolved_questions,
        metadata={
            "prompt_key": SYNTHESIS_DEFINITION.prompt_key,
            "prompt_version": prompt(SYNTHESIS_DEFINITION.prompt_key).version,
            "reducer": "deterministic-contract-reduce/v1",
        },
        schema_valid=True,
    )
    return SpecialistRun(task=task, state=state, output=output, result=result, metadata=result.metadata)
