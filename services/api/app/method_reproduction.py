"""Evidence-preserving Map-Reduce synthesis and conservative reproduction mapping.

The reducer consumes typed MethodProfiles only.  The mapper consumes a
DatasetProfile only, never source rows.  Both outputs are research artifacts
for human review; neither creates, confirms, or executes an analysis plan.
"""

from __future__ import annotations

import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Iterable
from uuid import uuid4

import yaml

from app.contracts import (
    DatasetProfile,
    MethodProfile,
    MethodSynthesis,
    ReproductionMapping,
    ReproductionPlan,
    StatisticalMethod,
    VariableProfile,
)
from app.method_extraction import reduce_field_consensus


_FALLBACK_MODULES = {
    "descriptive", "group-comparison", "correlation", "linear-regression",
    "logistic-regression", "reliability-validity", "factor-analysis",
    "mixed-effects", "missing-data", "generalized-regression", "survival",
    "diagnostic-accuracy", "gee", "measurement-invariance", "competing-risks",
    "propensity-score", "sem", "network", "bayesian",
}

_METHOD_ALIASES = {
    "descriptivestatistics": "descriptive",
    "descriptive": "descriptive",
    "groupcomparison": "group-comparison",
    "anova": "group-comparison",
    "linearregression": "linear-regression",
    "regression": "linear-regression",
    "logisticregression": "logistic-regression",
    "binarylogisticregression": "logistic-regression",
    "coxregression": "survival",
    "coxproportionalhazards": "survival",
    "survivalanalysis": "survival",
    "mixedeffects": "mixed-effects",
    "mixedeffectsmodel": "mixed-effects",
    "missingdata": "missing-data",
    "multipleimputation": "missing-data",
    "propensityscore": "propensity-score",
    "networkanalysis": "network",
    "structuralequationmodel": "sem",
    "sem": "sem",
    "gee": "gee",
}


def _ordered(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(item for item in values if item))


def _token(value: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", value.lower())


def canonical_method(method: str) -> str:
    """Resolve paper wording to a known runtime module only when unambiguous."""
    raw = method.strip()
    token = _token(raw)
    if token in _METHOD_ALIASES:
        return _METHOD_ALIASES[token]
    hyphenated = raw.lower().replace("_", "-").replace(" ", "-")
    return hyphenated


def registered_runtime_modules() -> set[str]:
    """Read the versioned skill registry from the Docker-owned skill snapshot."""
    path = Path(os.getenv("MEDICAL_SKILL_ROOT", "/opt/medical-skill")) / "modules" / "registry.yml"
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        modules = {
            str(item.get("id")) for item in payload.get("modules", [])
            if isinstance(item, dict) and str(item.get("status", "ready")) == "ready" and item.get("id")
        }
        return modules or set(_FALLBACK_MODULES)
    except (OSError, UnicodeError, yaml.YAMLError):
        # A mapping should remain inspectable in hermetic tests even when the
        # optional skill image is intentionally absent.  Execution still has
        # its independent runtime and confirmation gates.
        return set(_FALLBACK_MODULES)


def _methods(profile: MethodProfile) -> dict[str, list[StatisticalMethod]]:
    grouped: dict[str, list[StatisticalMethod]] = defaultdict(list)
    for method in profile.statistical_methods:
        grouped[canonical_method(method.method)].append(method)
    return grouped


def _common(values: list[set[str]]) -> list[str]:
    populated = [item for item in values if item]
    if not populated:
        return []
    return sorted(set.intersection(*populated))


def synthesize_method_profiles(
    *,
    project_id: str,
    resource_ids: list[str],
    profiles: list[MethodProfile],
    research_question: str = "",
    synthesis_id: str | None = None,
) -> MethodSynthesis:
    """Reduce per-paper contracts without asking a model to invent consensus."""
    profile_ids = _ordered(profile.profile_id for profile in profiles)
    per_profile_methods = [set(_methods(profile)) for profile in profiles]
    all_methods = set().union(*per_profile_methods) if per_profile_methods else set()
    common_methods = _common(per_profile_methods)
    differing = sorted(all_methods - set(common_methods))

    covariate_sets: list[set[str]] = []
    outcome_sets: list[set[str]] = []
    preprocessing: list[str] = []
    sensitivity: list[str] = []
    unresolved: list[str] = []
    variable_roles: dict[str, set[str]] = defaultdict(set)
    for profile in profiles:
        covariates = {name for method in profile.statistical_methods for name in method.covariates if name}
        outcomes = set(profile.primary_outcomes) | {name for method in profile.statistical_methods for name in method.outcome if name}
        covariate_sets.append(covariates)
        outcome_sets.append(outcomes)
        preprocessing.extend(profile.preprocessing)
        if profile.missing_data_strategy:
            preprocessing.append(profile.missing_data_strategy)
        sensitivity.extend(profile.sensitivity_analysis)
        unresolved.extend(profile.unavailable_information)
        unresolved.extend(f"需要核实：{item}" for item in profile.inferred_information)
        for variable in profile.variables:
            if variable.role != "unknown":
                variable_roles[variable.name].add(variable.role)

    conflicts = [
        f"变量 {name} 在不同论文中具有冲突角色：{', '.join(sorted(roles))}"
        for name, roles in sorted(variable_roles.items()) if len(roles) > 1
    ]
    if not profiles:
        unresolved.append("没有可用于综合的 MethodProfile")
    if len(profiles) < len(_ordered(resource_ids)):
        unresolved.append("部分指定文献未生成 MethodProfile，综合结论仅覆盖成功提取的文献")

    field_consensus, conflict_matrix = reduce_field_consensus(profiles)
    conflicts.extend(
        f"字段 {item['field']} 在多篇文献中存在冲突；请在审阅面板选择采用规则"
        for item in conflict_matrix
    )
    partial_profiles = [profile.document_id for profile in profiles if profile.extraction_status != "completed"]
    if partial_profiles:
        unresolved.append("部分文献的方法章节提取不完整，不能将空字段解释为论文未报告")
    runtime_modules = registered_runtime_modules()
    recommended = [item for item in sorted(all_methods) if item in runtime_modules]
    return MethodSynthesis(
        synthesis_id=synthesis_id or str(uuid4()), project_id=project_id,
        resource_ids=_ordered(resource_ids), research_question=research_question.strip(),
        profile_ids=profile_ids, common_methods=common_methods, differing_methods=differing,
        common_covariates=_common(covariate_sets), common_outcomes=_common(outcome_sets),
        preprocessing_patterns=_ordered(preprocessing), sensitivity_patterns=_ordered(sensitivity),
        recommended_reproduction_candidates=recommended, conflicts=conflicts,
        unresolved_questions=_ordered(unresolved),
        status="completed" if not unresolved and not conflict_matrix else "partial",
        field_consensus=field_consensus, conflict_matrix=conflict_matrix,
        source_parse_versions={profile.document_id: profile.parse_version_id or "" for profile in profiles},
    )


def _dataset_match(source: str, candidates: list[str]) -> str | None:
    source_token = _token(source)
    return next((item for item in candidates if _token(item) == source_token), None)


def _role_candidates(dataset: DatasetProfile, role: str) -> list[str]:
    if role == "outcome":
        return dataset.candidate_outcomes
    if role == "predictor":
        return dataset.candidate_exposures
    if role == "covariate":
        return dataset.candidate_covariates
    if role == "time":
        return dataset.candidate_time_variables
    if role == "event":
        return dataset.candidate_event_variables
    return []


def _group_source_methods(profiles: list[MethodProfile]) -> dict[str, list[tuple[MethodProfile, StatisticalMethod]]]:
    groups: dict[str, list[tuple[MethodProfile, StatisticalMethod]]] = defaultdict(list)
    for profile in profiles:
        for method in profile.statistical_methods:
            groups[canonical_method(method.method)].append((profile, method))
    return groups


def build_reproduction_plan(
    *,
    project_id: str,
    research_question: str,
    dataset: DatasetProfile,
    method_synthesis: MethodSynthesis,
    profiles: list[MethodProfile],
    reproduction_plan_id: str | None = None,
) -> ReproductionPlan:
    """Map paper method requirements to aggregate dataset metadata conservatively."""
    available_variables = [item.name for item in dataset.variables]
    runtime_modules = registered_runtime_modules()
    mappings: list[ReproductionMapping] = []
    direct: list[str] = []
    adapted: list[str] = []
    blocked: list[str] = []
    missing_information: list[str] = []
    decisions: list[str] = []

    for runtime_module, members in sorted(_group_source_methods(profiles).items()):
        source_method = members[0][1].method
        source_papers = _ordered(profile.document_id for profile, _ in members)
        evidence_refs = _ordered(ref for _, method in members for ref in method.evidence_refs)
        required: list[tuple[str, str]] = []
        for _, method in members:
            source_module = canonical_method(method.method)
            # Survival papers frequently label the outcome fields as event and
            # time.  They cannot be safely substituted by an arbitrary single
            # generic outcome candidate, unlike a researcher-confirmed
            # covariate adaptation.
            for name in method.outcome:
                token = _token(name)
                role = "event" if source_module == "survival" and "event" in token else "outcome"
                required.append((name, role))
            required.extend((name, "predictor") for name in method.predictors)
            for name in method.covariates:
                token = _token(name)
                role = "time" if source_module == "survival" and "time" in token else "covariate"
                required.append((name, role))
        required = list(dict.fromkeys(required))
        bindings: dict[str, str] = {}
        target_variables: list[str] = []
        missing: list[str] = []
        adaptation_reasons: list[str] = []
        if not required:
            missing.append("论文未提供可映射的结局/预测变量/协变量")
        for source, role in required:
            exact = _dataset_match(source, available_variables)
            if exact:
                bindings[source] = exact
                target_variables.append(exact)
                continue
            semantic_candidates = _role_candidates(dataset, role)
            if len(semantic_candidates) == 1:
                bindings[source] = semantic_candidates[0]
                target_variables.append(semantic_candidates[0])
                adaptation_reasons.append(f"{source} 需由当前数据的 {semantic_candidates[0]} 代替")
            else:
                missing.append(source)

        module_supported = runtime_module in runtime_modules
        if not module_supported:
            missing.append(f"统计 skill 未注册方法：{runtime_module}")
        adaptation_required = bool(adaptation_reasons)
        directly_reproducible = module_supported and not missing and not adaptation_required
        if directly_reproducible:
            direct.append(source_method)
        elif module_supported and not missing and adaptation_required:
            adapted.append(source_method)
            decisions.append(f"{source_method} 需要研究者确认变量适配后才可进入统计方案")
        else:
            blocked.append(source_method)
            missing_information.extend(item for item in missing if not item.startswith("统计 skill 未注册"))
            decisions.append(f"{source_method} 当前不可直接复现，需补充或确认映射信息")
        mappings.append(ReproductionMapping(
            source_method=source_method, source_paper_ids=source_papers,
            source_evidence_refs=evidence_refs, target_variables=_ordered(target_variables),
            variable_bindings=bindings, missing_target_variables=_ordered(missing),
            target_runtime_module=runtime_module if module_supported else None,
            reproducible=directly_reproducible, adaptation_required=adaptation_required,
            adaptation_reason="；".join(adaptation_reasons) if adaptation_reasons else None,
            assumptions=[
                "变量匹配仅使用字段名和 DatasetProfile 候选角色，未读取患者级行。",
                "通过映射不代表研究设计、结局定义、参照组或模型假设已经确认。",
            ],
        ))

    if not mappings:
        missing_information.append("MethodSynthesis 中没有可映射的统计方法")
    return ReproductionPlan(
        reproduction_plan_id=reproduction_plan_id or str(uuid4()), project_id=project_id,
        method_synthesis_id=method_synthesis.synthesis_id, dataset_id=dataset.dataset_id,
        dataset_sha256=dataset.sha256, research_question=research_question.strip(),
        method_profiles=_ordered(profile.profile_id for profile in profiles), mappings=mappings,
        directly_reproducible=_ordered(direct), adapted_methods=_ordered(adapted),
        non_reproducible_methods=_ordered(blocked), missing_information=_ordered(missing_information),
        warnings=[
            "仅提供复现映射",
            "仅提供复现映射；不会创建、确认或执行统计分析。",
            "即使映射可行，仍需在 AnalysisPlan 中明确研究设计、结局定义、参照组、缺失处理和诊断。",
        ],
        decisions_required=_ordered(decisions),
    )


def build_bundle_reproduction_plan(
    *,
    project_id: str,
    research_question: str,
    data_bundle_id: str,
    primary_dataset: DatasetProfile,
    concepts: dict[str, list[str]],
    method_synthesis: MethodSynthesis,
    profiles: list[MethodProfile],
    reproduction_plan_id: str | None = None,
) -> ReproductionPlan:
    """Map literature names to reviewed DataBundle concepts, never join rows.

    A concept can bind columns from multiple files, hence mapping it is not a
    promise that a particular Skill can materialize the relation.  Every
    successful conceptual match remains an adaptation requiring a reviewed
    CompositeAnalysisPlan/input-mode decision.
    """
    names = sorted(concepts)
    conceptual_profile = primary_dataset.model_copy(update={
        "variables": [VariableProfile(name=name) for name in names],
        "candidate_outcomes": names,
        "candidate_exposures": names,
        "candidate_covariates": names,
    })
    plan = build_reproduction_plan(
        project_id=project_id, research_question=research_question, dataset=conceptual_profile,
        method_synthesis=method_synthesis, profiles=profiles, reproduction_plan_id=reproduction_plan_id,
    )
    mappings = [item.model_copy(update={
        "reproducible": False,
        "adaptation_required": True,
        "adaptation_reason": "变量已映射到数据包概念；仍需确认跨文件输入模式、连接审计和模块能力。",
        "assumptions": [*item.assumptions, "概念映射不读取患者级数据，也不执行跨文件合并。"],
    }) for item in plan.mappings]
    matched = [item.source_method for item in mappings if not item.missing_target_variables]
    decisions = list(plan.decisions_required)
    decisions.append("请选择每个方法的 single_dataset、linked_bundle、parallel_bundle 或 longitudinal_bundle 输入模式")
    return plan.model_copy(update={
        "data_bundle_id": data_bundle_id, "mappings": mappings,
        "directly_reproducible": [], "adapted_methods": list(dict.fromkeys([*plan.adapted_methods, *matched])),
        "warnings": list(dict.fromkeys([*plan.warnings, "数据包概念映射仅用于审阅；不会自动合并文件或启动统计执行。"])),
        "decisions_required": list(dict.fromkeys(decisions)), "status": "needs_human_review",
    })
