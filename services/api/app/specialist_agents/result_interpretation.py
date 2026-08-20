"""Result Interpretation Specialist with no data or execution capability."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.contracts import AnalysisPlanDraft, AnalysisResultBundle, ResultInterpretation
from app.scientific_outputs import interpret_result_bundle
from app.prompts import prompt

from .base import SpecialistContext, SpecialistDefinition, SpecialistRun, finish_result, new_task


DEFINITION = SpecialistDefinition(
    agent_type="result_interpretation_agent",
    display_name="Result Interpretation Agent",
    purpose="仅根据已验证的统一结果对象解释统计发现、边界和局限。",
    system_prompt=prompt("result_interpretation_agent").body,
    allowed_tools=("read_validated_result_bundle", "read_approved_analysis_plan", "read_audit_artifacts"),
    output_schema="ResultInterpretation",
    model_env="GRADE_MODEL",
    model_role="result_interpretation",
    prompt_key="result_interpretation_agent",
)


def run(context: SpecialistContext, *, on_step: Callable[[dict[str, Any]], None] | None = None) -> SpecialistRun[ResultInterpretation]:
    task, state = new_task(DEFINITION, context, objective="解释已完成运行的统计结果")
    state.emit("started", allowed_tools=list(DEFINITION.allowed_tools))
    if on_step:
        on_step({"type": "specialist_step", "agent": DEFINITION.agent_type, "label": "正在核对已验证统计结果", "task_id": task.task_id})
    if not context.result_bundle or not context.analysis_plan:
        raise ValueError("结果解释 Agent 需要已验证结果包和已确认分析方案")
    bundle = AnalysisResultBundle.model_validate(context.result_bundle)
    plan = AnalysisPlanDraft.model_validate(context.analysis_plan)
    output = interpret_result_bundle(bundle, plan)
    state.emit("interpretation_completed", run_id=bundle.run_id, effect_count=len(bundle.effect_estimates))
    result = finish_result(
        task, state, summary="已基于已验证结果包生成保守的结果解读。",
        artifact_refs=[bundle.run_id], evidence_refs=output.evidence_refs,
        unresolved_questions=output.limitations, metadata={"run_id": bundle.run_id, "deterministic": True},
    )
    return SpecialistRun(task=task, state=state, output=output, result=result, metadata={"deterministic": True})
