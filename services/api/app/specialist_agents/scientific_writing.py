"""Scientific Writing Specialist constrained to a persisted EvidenceMap."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from app.contracts import AcademicNarrative, EvidenceMap, ScientificDraft, ScientificWritingRequirements
from app.model_router import ModelCallContext, invoke_json
from app.scientific_outputs import draft_from_evidence_map, validate_scientific_draft
from app.prompts import prompt

from .base import SpecialistContext, SpecialistDefinition, SpecialistRun, finish_result, new_task


DEFINITION = SpecialistDefinition(
    agent_type="scientific_writing_agent",
    display_name="Scientific Writing Agent",
    purpose="从 EvidenceMap 生成可审阅的医学科研写作草稿，不能引入未映射结论。",
    system_prompt=prompt("scientific_writing_agent").body,
    allowed_tools=("read_evidence_map", "read_result_interpretation", "read_approved_analysis_plan"),
    output_schema="ScientificDraft",
    model_env="GRADE_MODEL",
    model_role="scientific_writing",
    prompt_key="scientific_writing_agent",
)


def _invoke_academic_narrative(
    *,
    question: str,
    payload: dict[str, Any],
    state: Any,
    allow_model: bool,
) -> tuple[AcademicNarrative | None, dict[str, Any]]:
    """Use one OpenAI-compatible JSON request instead of a two-pass tool call.

    DeepSeek-compatible endpoints may not accept LangChain's forced structured
    tool/response strategy reliably.  The shared JSON router keeps the role
    timeout, fallback route and no-content telemetry centralized, while this
    wrapper still validates the response as an explicit narrative contract.
    """
    spec = prompt(DEFINITION.prompt_key)
    if not allow_model:
        state.model_error = "disabled_by_runtime_context"
        state.emit("model_skipped", reason="disabled_by_runtime_context")
        return None, {"model": None, "applied": False, "error": "disabled_by_runtime_context", "prompt_version": spec.version}
    raw, metadata = invoke_json(
        "scientific_writing",
        system=spec.body,
        user=(
            f"用户任务：{question}\n\n"
            "仅使用下列 JSON 上下文，返回 AcademicNarrative JSON：\n"
            f"{json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}"
        ),
        prompt_key=spec.key,
        prompt_version=spec.version,
        context=ModelCallContext(project_id=state.project_id, task_id=state.task_id),
    )
    metadata = {**metadata, "prompt_version": spec.version}
    if raw is None:
        state.model_error = str(metadata.get("error") or "model_unavailable")
        state.emit("model_fallback", error=state.model_error)
        return None, metadata
    try:
        narrative = AcademicNarrative.model_validate(raw)
    except Exception as exc:
        state.model_error = "invalid_model_contract"
        state.emit("model_rejected", reason="invalid_model_contract", error=type(exc).__name__)
        return None, {**metadata, "applied": False, "error": "invalid_model_contract"}
    state.model_applied = True
    state.emit("model_completed", model=metadata.get("model"), prompt_version=spec.version)
    return narrative, metadata


def run(context: SpecialistContext, *, on_step: Callable[[dict[str, Any]], None] | None = None) -> SpecialistRun[ScientificDraft]:
    task, state = new_task(DEFINITION, context, objective="生成 EvidenceMap 约束的科研写作草稿")
    state.emit("started", allowed_tools=list(DEFINITION.allowed_tools))
    if on_step:
        on_step({"type": "specialist_step", "agent": DEFINITION.agent_type, "label": "正在依据证据映射生成草稿", "task_id": task.task_id})
    if not context.evidence_map:
        raise ValueError("Scientific Writing Agent 需要已验证 EvidenceMap")
    evidence_map = EvidenceMap.model_validate(context.evidence_map)
    requirements = ScientificWritingRequirements.model_validate(context.writing_requirements or {})
    output = draft_from_evidence_map(evidence_map, requirements)
    model_metadata: dict[str, Any] = {"model": None, "applied": False, "error": "deterministic_requested"}
    if requirements.composition_mode == "academic_llm":
        candidate, model_metadata = _invoke_academic_narrative(
            question=context.question,
            payload={
                "evidence_map": evidence_map.model_dump(mode="json"),
                "requirements": requirements.model_dump(mode="json"),
                "composition_contract": {
                    "citation_format": "[claim-id]",
                    "sentence_rule": "every substantive sentence must include one supplied claim-id",
                    "forbidden": ["new numeric results", "new methods", "new literature facts", "causal claims"],
                },
            },
            allow_model=context.allow_model,
            state=state,
        )
        if candidate is not None:
            candidate_draft = output.model_copy(update={
                "title": candidate.title,
                "sections": candidate.sections,
                "warnings": output.warnings + candidate.warnings,
            })
            candidate_quality = validate_scientific_draft(candidate_draft, evidence_map)
            if candidate_quality.passed:
                output = candidate_draft
            else:
                state.model_applied = False
                state.model_error = "grounding_gate_failed"
                state.emit("model_rejected", reason="grounding_gate_failed", errors=candidate_quality.errors)
                model_metadata = {**model_metadata, "applied": False, "error": "grounding_gate_failed"}
    state.emit("draft_completed", evidence_map_id=evidence_map.map_id, section_count=len(output.sections))
    result = finish_result(
        task, state, summary="已生成受 EvidenceMap 约束的可审阅写作草稿。",
        artifact_refs=[output.draft_id, evidence_map.map_id], evidence_refs=[claim.claim_id for claim in evidence_map.claims],
        unresolved_questions=["请研究者审阅措辞、研究背景及未映射的文献依据。"],
        metadata={
            "evidence_map_id": evidence_map.map_id,
            "composition_mode": requirements.composition_mode,
            "model_applied": bool(model_metadata.get("applied")),
            "model": model_metadata.get("model"),
            "model_error": model_metadata.get("error"),
            "prompt_version": model_metadata.get("prompt_version"),
        },
    )
    return SpecialistRun(task=task, state=state, output=output, result=result, metadata=result.metadata)
