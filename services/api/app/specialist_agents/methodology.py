"""Methodology Specialist: extracts paper methods into MethodProfile."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable
from typing import Any

from app.contracts import EvidenceBundle, EvidenceItem, MethodProfile, MethodSynthesis
from app.method_extraction import extract_method_profile
from app.document_quality import method_region_candidates
from app.knowledge_privacy import safe_chunk, redact
from app.method_reproduction import synthesize_method_profiles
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

    scoped_chunks = [safe_chunk(item) for item in context.chunks
                     if item.get("project_id", context.project_id) == context.project_id
                     and (not context.resource_id or item.get("resource_id") == context.resource_id)]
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
    version = next((row["parse_version_id"] for row in scoped_chunks if row.get("parse_version_id")), "")
    deterministic = extract_method_profile(
        resource_id=context.resource_id or "project-knowledge", parse_version_id=version,
        chunks=scoped_chunks, method_regions=method_region_candidates(scoped_chunks))
    if not version:
        # Unversioned pre-migration consumers require the old underscore method identifiers.
        deterministic = deterministic.model_copy(update={
            "parse_version_id": None, "cache_key": None,
            "statistical_methods": [m.model_copy(update={"method": m.method.replace("-", "_")})
                                    for m in deterministic.statistical_methods],
        })
    evidence = [
        EvidenceItem(
            claim=str(doc.get("text", ""))[:500],
            document_id=str(doc.get("resource_id") or doc.get("filename") or "unknown"),
            section=doc.get("section"),
            page=doc.get("page_number"),
            chunk_id=doc.get("id"),
            evidence_text=str(doc.get("text", ""))[:1500],
            confidence=max(0.0, min(1.0, float(doc.get("score") or 0.0))),
            evidence_type="extracted",
        )
        for doc in evidence_docs[:12]
    ]
    bundle = EvidenceBundle(topic=context.question, synthesis="已检索方法章节并生成 MethodProfile。", evidence=evidence, retrieval_trace_id=trace.get("trace_id"))
    enriched, model_meta = invoke_structured_model(
        DEFINITION,
        MethodProfile,
        question=redact(context.question),
        payload={"deterministic_profile": deterministic.model_dump(mode="json"), "evidence": bundle.model_dump(mode="json")},
        state=state,
        allow_model=context.allow_model and bool(evidence),
    )
    if enriched:
        # Reject untraceable methods and references outside the actual evidence packet.
        allowed = {item.chunk_id for item in evidence if item.chunk_id}
        refs = set(enriched.evidence_refs)
        for item in [*enriched.statistical_methods, *enriched.fields, *enriched.variables]:
            refs.update(getattr(item, "evidence_refs", []))
        if not refs or not refs <= allowed or any(not item.evidence_refs for item in enriched.statistical_methods):
            state.model_applied = False
            state.emit("method_evidence_rejected")
            enriched = None
    # Keep the same version-bound core for ingestion, workflow and synthesis.
    # Proposed additions stay pending; the model cannot overwrite a reported field.
    output = deterministic
    if enriched:
        proposed = [f"{f.field}：{f.value}（{','.join(f.evidence_refs)}）" for f in enriched.fields
                    if f.evidence_refs and f.value and not any(
                        old.field == f.field and old.value == f.value for old in deterministic.fields)]
        proposed.extend(f"方法 {m.method}（{','.join(m.evidence_refs)}）" for m in enriched.statistical_methods
                        if not any(old.method == m.method for old in deterministic.statistical_methods))
        if proposed:
            output = deterministic.model_copy(update={"inferred_information": [
                *deterministic.inferred_information, *proposed], "extraction_status": "partial"})
    # Identity and project scope are controlled by the application, never by
    # the model response.
    output = output.model_copy(update={
        "profile_id": deterministic.profile_id or (context.resource_id or task.task_id),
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
        return []

    def invoke(resource_id: str) -> SpecialistRun[MethodProfile]:
        scoped_context = SpecialistContext(
            project_id=context.project_id,
            question=redact(context.question),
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
