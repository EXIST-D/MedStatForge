"""Statistical Planning Specialist: draft only, never confirm or execute."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.contracts import AnalysisPlanDraft, AnalysisStep, DatasetProfile, MethodProfile

from .base import SpecialistContext, SpecialistDefinition, SpecialistRun, finish_result, invoke_structured_model, new_task


DEFINITION = SpecialistDefinition(
    agent_type="statistical_planning_agent",
    display_name="Statistical Planning Agent",
    purpose="根据研究问题、DatasetProfile 和 MethodProfile 创建可编辑统计方案草稿。",
    system_prompt="""你是 MedStatForge Statistical Planning Agent。你只能生成 AnalysisPlanDraft。
不得调用 confirm_plan、execute_plan、run_r 或修改数据。每个方法必须说明目的、变量和假设；
缺失变量、参照组、事件定义和缺失处理必须进入 decisions_required。""",
    allowed_tools=("read_dataset_profile", "read_method_profile", "read_method_registry"),
    output_schema="AnalysisPlanDraft",
    model_env="AGENT_MODEL",
)


def run(context: SpecialistContext, *, on_step: Callable[[dict[str, Any]], None] | None = None) -> SpecialistRun[AnalysisPlanDraft]:
    task, state = new_task(DEFINITION, context, objective=f"为研究问题创建统计方案草稿：{context.question}")
    state.emit("started", allowed_tools=list(DEFINITION.allowed_tools))
    if on_step:
        on_step({"type": "specialist_step", "agent": DEFINITION.agent_type, "label": "正在生成统计方案草稿", "task_id": task.task_id})
    datasets = list(context.project_context.get("datasets", []))
    dataset_item = next((item for item in datasets if not context.dataset_id or item.get("id") == context.dataset_id), None)
    dataset = DatasetProfile.model_validate(dataset_item.get("dataset_profile") or dataset_item.get("profile", {})) if dataset_item else None
    profiles = context.method_profiles or list(context.project_context.get("method_profiles", []))
    method_contracts = []
    for item in profiles:
        candidate = item.get("method_profile") if isinstance(item, dict) else item
        if candidate:
            method_contracts.append(MethodProfile.model_validate(candidate))
    steps: list[AnalysisStep] = []
    if method_contracts:
        for index, method in enumerate(method_contracts[0].statistical_methods, start=1):
            steps.append(AnalysisStep(step_id=f"step-{index}", method=method.method, purpose=method.purpose, assumptions=method.assumptions, diagnostics=method.diagnostics, literature_basis=method.evidence_refs))
    if not steps:
        # The deterministic starter is descriptive only. It makes the draft
        # reviewable when a document has no extractable method, but does not
        # select an inferential model or bypass the later explicit confirmation.
        steps.append(AnalysisStep(
            step_id="step-1", method="descriptive_statistics", purpose="描述主要结局与候选暴露变量的分布",
            outcome=list(dataset.candidate_outcomes) if dataset else [], predictors=list(dataset.candidate_exposures) if dataset else [],
        ))
    deterministic = AnalysisPlanDraft(
        plan_id=task.task_id,
        project_id=context.project_id,
        research_question=context.question,
        study_design="待研究者确认",
        primary_outcomes=dataset.candidate_outcomes if dataset else [],
        exposures=dataset.candidate_exposures if dataset else [],
        groups=dataset.candidate_groups if dataset else [],
        covariates=dataset.candidate_covariates if dataset else [],
        analysis_steps=steps,
        data_feasibility=["仅基于聚合盘点，变量语义和可用性仍需研究者确认"],
        decisions_required=(dataset.decisions_required if dataset else ["请先上传并盘点数据集"]),
        warnings=["这是可编辑草稿，必须经过确定性校验和人工确认后才能执行"],
        dataset_id=dataset.dataset_id if dataset else context.dataset_id,
        dataset_sha256=dataset.sha256 if dataset else None,
    )
    enriched, model_meta = invoke_structured_model(
        DEFINITION,
        AnalysisPlanDraft,
        question=context.question,
        payload={"dataset_profile": dataset.model_dump(mode="json") if dataset else None, "method_profiles": [item.model_dump(mode="json") for item in method_contracts], "draft": deterministic.model_dump(mode="json")},
        state=state,
    )
    output = enriched or deterministic
    output = output.model_copy(update={"plan_id": deterministic.plan_id, "project_id": context.project_id, "status": "draft"})
    result = finish_result(
        task,
        state,
        summary="已生成等待研究者审阅的 AnalysisPlanDraft。",
        artifact_refs=[output.plan_id],
        unresolved_questions=output.decisions_required,
        metadata={"method_profile_count": len(method_contracts), "dataset_id": output.dataset_id, "model": model_meta},
    )
    return SpecialistRun(task=task, state=state, output=output, result=result, metadata=model_meta)
