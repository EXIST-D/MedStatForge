"""Scientific Writing Specialist constrained to a persisted EvidenceMap."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.contracts import EvidenceMap, ScientificDraft, ScientificWritingRequirements
from app.scientific_outputs import draft_from_evidence_map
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
    state.emit("draft_completed", evidence_map_id=evidence_map.map_id, section_count=len(output.sections))
    result = finish_result(
        task, state, summary="已生成受 EvidenceMap 约束的可审阅写作草稿。",
        artifact_refs=[output.draft_id, evidence_map.map_id], evidence_refs=[claim.claim_id for claim in evidence_map.claims],
        unresolved_questions=["请研究者审阅措辞、研究背景及未映射的文献依据。"],
        metadata={"evidence_map_id": evidence_map.map_id, "deterministic": True},
    )
    return SpecialistRun(task=task, state=state, output=output, result=result, metadata={"deterministic": True})
