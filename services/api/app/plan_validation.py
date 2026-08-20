"""Deterministic validation and hash locking for statistical plans."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.contracts import AnalysisPlanDraft, ApprovalPayload, DatasetProfile, PlanValidationResult
from app.contracts.adapters import analysis_plan_from_legacy


# A primary outcome is indispensable for inferential outcome models but not for
# pure data-quality, descriptive, scale, correlation, network or structure
# discovery modules.  Requiring one for every plan made those ready Skill
# modules impossible to confirm through the otherwise safe UI workflow.
OUTCOME_REQUIRED_MODULES = {
    "linear-regression", "logistic-regression", "generalized-regression",
    "mixed-effects", "survival", "diagnostic-accuracy", "gee",
    "competing-risks", "propensity-score",
}


def plan_contract_from_record(
    *,
    plan_id: str,
    project_id: str,
    research_question: str,
    dataset_id: str | None,
    status: str,
    config_json: str,
) -> AnalysisPlanDraft:
    """Resolve a persisted plan without importing the FastAPI/Agent runtime.

    The Redis Worker must be able to repeat the safety check in an execution
    image that intentionally does not carry LangChain or HTTP dependencies.
    """
    config = json.loads(config_json or "{}")
    candidate = config.get("analysis_plan")
    if isinstance(candidate, dict):
        return AnalysisPlanDraft.model_validate({
            **candidate,
            "plan_id": plan_id,
            "project_id": project_id,
            "research_question": research_question,
            "dataset_id": dataset_id,
        })
    return analysis_plan_from_legacy({
        "id": plan_id,
        "project_id": project_id,
        "research_question": research_question,
        "dataset_id": dataset_id,
        "status": status,
        "config": config,
    })


def plan_hash(plan: AnalysisPlanDraft) -> str:
    """Hash only normalized executable intent, not timestamps or UI metadata."""
    canonical = plan.model_dump(mode="json", exclude_none=True)
    canonical.pop("status", None)
    encoded = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def validate_plan(plan: AnalysisPlanDraft, dataset: DatasetProfile | None) -> PlanValidationResult:
    errors: list[str] = []
    warnings = list(plan.warnings)
    decisions = list(plan.decisions_required)
    if not plan.research_question.strip():
        errors.append("缺少研究问题")
    if not plan.dataset_id or dataset is None:
        errors.append("统计执行前必须关联并盘点当前项目数据集")
    elif plan.dataset_id != dataset.dataset_id:
        errors.append("方案数据集与当前 DatasetProfile 不一致")
    selected_methods = {step.method for step in plan.analysis_steps if step.method}
    if not plan.primary_outcomes and selected_methods.intersection(OUTCOME_REQUIRED_MODULES):
        errors.append("必须明确主要结局变量")
    if not plan.analysis_steps:
        errors.append("至少需要一个分析步骤")
    for step in plan.analysis_steps:
        if not step.method or step.method == "待确定":
            errors.append(f"分析步骤 {step.step_id} 尚未选择受支持的统计方法")
        if not step.outcome and step.method in OUTCOME_REQUIRED_MODULES:
            decisions.append(f"分析步骤 {step.step_id} 需要明确结局变量")
    if not plan.missing_data_strategy:
        decisions.append("需要确认缺失数据处理策略")
    if dataset:
        variables = {item.name for item in dataset.variables}
        referenced = set(plan.primary_outcomes + plan.exposures + plan.groups + plan.covariates)
        unknown = sorted(name for name in referenced if variables and name not in variables)
        if unknown:
            errors.append(f"方案引用了数据集中不存在的变量：{', '.join(unknown)}")
        if dataset.data_quality_warnings:
            warnings.extend(dataset.data_quality_warnings)
    return PlanValidationResult(
        valid=not errors,
        errors=list(dict.fromkeys(errors)),
        warnings=list(dict.fromkeys(warnings)),
        decisions_required=list(dict.fromkeys(decisions)),
    )


def approval_payload(plan: AnalysisPlanDraft, validation: PlanValidationResult) -> ApprovalPayload:
    modules = sorted({step.method for step in plan.analysis_steps if step.method and step.method != "待确定"})
    summary = (
        f"研究问题：{plan.research_question}；主要结局：{', '.join(plan.primary_outcomes) or '未明确'}；"
        f"分析方法：{', '.join(modules) or '未明确'}。"
    )
    return ApprovalPayload(
        plan_id=plan.plan_id,
        plan_hash=plan_hash(plan),
        summary=summary,
        critical_decisions=validation.decisions_required,
        warnings=validation.warnings,
        executable_modules=modules,
    )
