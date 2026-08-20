"""Compatibility adapters from current MVP dictionaries to typed contracts."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from .models import (
    AnalysisPlanDraft,
    AnalysisResultBundle,
    DatasetProfile,
    MethodProfile,
    StatisticalMethod,
    VariableRole,
    VariableProfile,
)


def tool_observation(
    value: Mapping[str, Any] | str,
    *,
    default_summary: str = "工具已完成",
) -> dict[str, Any]:
    """Normalize legacy and LangChain tool responses to the stable observation shape."""
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            parsed = {"summary": value}
    else:
        parsed = dict(value)
    status = str(parsed.get("status", "success"))
    if status not in {"success", "warning", "error"}:
        status = "warning"
    return {
        **parsed,
        "status": status,
        "summary": str(parsed.get("summary") or default_summary),
        "next_actions": list(parsed.get("next_actions") or []),
        "artifacts": list(parsed.get("artifacts") or []),
    }


def method_profile_from_legacy(profile: Mapping[str, Any], *, resource_id: str | None = None) -> MethodProfile:
    """Map the existing conservative keyword profile without inventing fields."""
    # Newer Methodology Agent outputs are already typed contracts.  Keeping
    # this compatibility branch lets the current single-row resource index
    # hold both the historic keyword profile and the audited agent profile.
    if "statistical_methods" in profile:
        contract = MethodProfile.model_validate(profile)
        return contract.model_copy(update={
            "profile_id": contract.profile_id or str(resource_id or "unknown"),
            "document_id": str(resource_id or contract.document_id or "unknown"),
        })
    variables: list[VariableRole] = []
    for item in profile.get("variables") or []:
        if not isinstance(item, Mapping):
            continue
        name = str(item.get("name") or "").strip()
        role = str(item.get("role") or "unknown")
        if name and role in {"outcome", "exposure", "predictor", "covariate", "mediator", "moderator", "group", "time", "event", "unknown"}:
            variables.append(VariableRole(name=name, role=role, evidence_type="extracted"))
    outcomes = [item.name for item in variables if item.role == "outcome"]
    covariates = [item.name for item in variables if item.role == "covariate"]
    methods: list[StatisticalMethod] = []
    evidence_refs: list[str] = []
    for index, item in enumerate(profile.get("methods") or []):
        if not isinstance(item, Mapping):
            continue
        citation = item.get("citation") if isinstance(item.get("citation"), Mapping) else {}
        ref = str(item.get("chunk_id") or citation.get("chunk_id") or f"legacy-method-{index + 1}")
        evidence_refs.append(ref)
        methods.append(StatisticalMethod(
            method=str(item.get("label") or "unknown"),
            purpose="论文证据中的统计方法",
            outcome=outcomes,
            covariates=covariates,
            evidence_refs=[ref],
            evidence_type="extracted",
        ))
    identifier = str(profile.get("profile_id") or profile.get("resource_id") or resource_id or "unknown")
    return MethodProfile(
        profile_id=identifier,
        document_id=str(profile.get("resource_id") or resource_id or "unknown"),
        study_design=str(profile["study_design"]) if profile.get("study_design") else None,
        sample_size=int(profile["sample_size"]) if profile.get("sample_size") else None,
        primary_outcomes=outcomes,
        variables=variables,
        missing_data_strategy=str(profile["missing_data_strategy"]) if profile.get("missing_data_strategy") else None,
        statistical_methods=methods,
        evidence_refs=evidence_refs,
        confidence=0.5 if methods else 0.0,
        unavailable_information=["当前 MVP 规则提取未覆盖论文未检索到的字段"],
    )


def dataset_profile_from_legacy(profile: Mapping[str, Any], *, dataset_id: str, sha256: str = "") -> DatasetProfile:
    variables: list[VariableProfile] = []
    for item in profile.get("variables") or []:
        if not isinstance(item, Mapping):
            continue
        missing_n = int(item.get("missing_n") or item.get("n_missing") or 0)
        missing_pct = float(item.get("missing_pct") or 0.0)
        variables.append(VariableProfile(
            name=str(item.get("name") or "unknown"),
            n_missing=missing_n,
            missing_rate=max(0.0, min(1.0, missing_pct / 100.0)),
            warnings=["缺失比例超过 5%" ] if missing_pct > 5 else [],
        ))
    names = [item.name for item in variables]
    lower_names = {name: name.lower() for name in names}
    outcomes = [name for name in names if any(token in lower_names[name] for token in ("outcome", "endpoint", "event", "status", "death", "mortality", "结局", "事件"))]
    groups = [name for name in names if any(token in lower_names[name] for token in ("group", "arm", "treat", "treatment", "组别", "干预"))]
    excluded = {name for name in names if lower_names[name] in {"id", "patient_id", "subject_id", "编号"}}
    exposures = [name for name in names if name not in excluded and name not in outcomes and name not in groups][:1]
    covariates = [name for name in names if name not in excluded and name not in outcomes and name not in groups and name not in exposures]
    time_values = [name for name in names if any(token in lower_names[name] for token in ("time", "followup", "duration", "时间"))]
    event_values = [name for name in names if any(token in lower_names[name] for token in ("event", "death", "status", "事件", "结局"))]
    role_map: dict[str, list[str]] = {name: [] for name in names}
    for name in outcomes:
        role_map[name].append("outcome")
    for name in groups:
        role_map[name].append("group")
    for name in exposures:
        role_map[name].append("exposure")
    for name in covariates:
        role_map[name].append("covariate")
    for name in time_values:
        role_map[name].append("time")
    for name in event_values:
        role_map[name].append("event")
    variables = [item.model_copy(update={
        "possible_role": role_map.get(item.name, []),
        "semantic_type": "identifier" if item.name in excluded else ("outcome" if item.name in outcomes else None),
    }) for item in variables]
    return DatasetProfile(
        dataset_id=dataset_id,
        sha256=sha256,
        rows=int(profile.get("rows") or 0),
        columns=int(profile.get("columns") or len(variables)),
        variables=variables,
        candidate_outcomes=outcomes,
        candidate_exposures=exposures,
        candidate_groups=groups,
        candidate_covariates=covariates,
        candidate_time_variables=time_values,
        candidate_event_variables=event_values,
        data_quality_warnings=["MVP 盘点只返回聚合信息，变量语义仍需研究者确认"],
    )


def analysis_plan_from_legacy(plan: Mapping[str, Any]) -> AnalysisPlanDraft:
    """Normalize a persisted plan while preserving unknown user form fields."""
    config = plan.get("config") if isinstance(plan.get("config"), Mapping) else {}
    source = {**dict(config), **dict(plan)}
    return AnalysisPlanDraft(
        plan_id=str(source.get("id") or source.get("plan_id") or "unknown"),
        project_id=str(source.get("project_id") or "unknown"),
        research_question=str(source.get("research_question") or ""),
        dataset_id=str(source["dataset_id"]) if source.get("dataset_id") else None,
        status=str(source.get("status") or "draft") if source.get("status") in {"draft", "validated", "approved", "executed", "superseded"} else "draft",
        warnings=list(source.get("warnings") or []),
        decisions_required=list(source.get("decisions_required") or []),
    )


def analysis_result_from_run(run: Mapping[str, Any]) -> AnalysisResultBundle:
    """Create a safe result envelope; imported result fields remain opaque payloads."""
    status = str(run.get("status") or "failed")
    if status not in {"queued", "running", "completed", "failed", "partial"}:
        status = "failed"
    return AnalysisResultBundle(
        run_id=str(run.get("id") or run.get("run_id") or "unknown"),
        project_id=str(run.get("project_id") or "unknown"),
        dataset_id=str(run.get("dataset_id") or "unknown"),
        dataset_sha256=str(run.get("dataset_sha256") or ""),
        analysis_plan_id=str(run.get("plan_id") or run.get("analysis_plan_id") or "unknown"),
        analysis_plan_hash=str(run.get("analysis_plan_hash") or ""),
        status=status,
        warnings=[str(run["message"])] if run.get("message") else [],
        model_results=[dict(run.get("results") or {})] if isinstance(run.get("results"), Mapping) else [],
    )
