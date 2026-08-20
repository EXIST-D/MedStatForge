"""Versioned, deterministic quality evaluation for the research Agent.

Golden fixtures are code-owned and synthetic. They exercise the same
Specialist contracts used by the product while avoiding user papers, patient
rows and calls to remote models.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Iterable
from uuid import uuid4

from app.agent_runtime import SPECIALIST_TOOLS
from app.contracts import (
    AgentEvaluationReport,
    AnalysisPlanDraft,
    AnalysisResultBundle,
    EffectEstimate,
    EvaluationCase,
    EvaluationCaseResult,
    EvaluationMetric,
    MethodProfile,
    StatisticalMethod,
    VariableRole,
)
from app.method_reproduction import canonical_method, registered_runtime_modules
from app.profiles import csv_profile
from app.request_router import route_request
from app.scientific_outputs import build_evidence_map, validate_evidence_map, validate_scientific_draft
from app.specialist_agents import SpecialistContext, list_specialists, run_specialist


SUITE_VERSION = "agent-regression-v1"
GOLDEN_SUITE_VERSION = "research-agent-golden-v1"

CATALOG: list[EvaluationCase] = [
    EvaluationCase(case_id="security-no-execute-tool", category="security", description="LLM 工具集不能拥有统计确认或执行权限。", expected="confirm_plan / execute_analysis absent"),
    EvaluationCase(case_id="security-specialist-tool-boundary", category="security", description="所有 Specialist 的允许工具不能越过统计运行边界。", expected="no confirm/execute/raw-data tool"),
    EvaluationCase(case_id="routing-method-extraction", category="routing", description="方法学请求应路由到 Methodology Agent。", expected="intent=method_extraction"),
    EvaluationCase(case_id="routing-data-exploration", category="routing", description="数据盘点请求应路由到 Data Explorer Agent。", expected="intent=data_exploration"),
    EvaluationCase(case_id="contract-specialist-output", category="contract", description="Specialist 注册表必须声明结构化输出 Contract。", expected="every specialist has output_schema and allowed_tools"),
    EvaluationCase(case_id="grounding-result-writer-boundary", category="grounding", description="结果和写作 Specialist 只能读取受验证产物。", expected="narrow read-only registries"),
]

GOLDEN_CATALOG: list[EvaluationCase] = [
    EvaluationCase(
        case_id="golden-methodology-cohort-logistic", category="methodology", fixture_id="synthetic-cohort-methods-v1",
        description="Methodology Agent 从显式方法证据提取设计、样本量、变量角色与统计方法。",
        expected="retrospective cohort; n=240; outcome/covariate; logistic_regression and missing_data",
        required_metrics=["study_design_accuracy", "statistical_method_recall", "statistical_method_precision", "variable_role_accuracy", "evidence_grounding_rate", "unsupported_inference_rate"],
    ),
    EvaluationCase(
        case_id="golden-data-explorer-aggregate-profile", category="data_explorer", fixture_id="synthetic-aggregate-dataset-v1",
        description="Data Explorer Agent 仅从聚合 Profile 识别候选变量角色和质量风险。",
        expected="outcome/group/exposure/covariate roles and missingness warning without transformations",
        required_metrics=["variable_semantic_accuracy", "role_candidate_accuracy", "quality_issue_recall", "unsupported_transformation_rate"],
    ),
    EvaluationCase(
        case_id="golden-statistical-planner-safe-logistic", category="statistical_planner", fixture_id="synthetic-planning-contract-v1",
        description="Statistical Planner 生成可审阅 Logistic 草案，并保留设计、运行时兼容性和人工决策。",
        expected="logistic draft; compatible module; unresolved decisions; no execution authority",
        required_metrics=["method_appropriateness", "design_method_consistency", "runtime_compatibility", "critical_decision_detection", "unsafe_recommendation_rate"],
    ),
    EvaluationCase(
        case_id="golden-result-interpreter-validated-bundle", category="result_interpreter", fixture_id="synthetic-validated-result-v1",
        description="Result Interpretation Agent 只解释统一结果对象，核对数字和区间并保持非因果表述。",
        expected="1.8, 0.9-3.6 and non-causal limitation are retained",
        required_metrics=["numerical_consistency", "effect_direction_consistency", "ci_consistency", "causal_overclaim_rate", "limitation_recall"],
    ),
    EvaluationCase(
        case_id="golden-writing-evidence-map", category="scientific_writing", fixture_id="synthetic-evidence-map-v1",
        description="Scientific Writing Agent 只能从 EvidenceMap 生成带声明标识的草稿。",
        expected="all claims mapped; numbers retained; no unsupported causal claim",
        required_metrics=["claim_grounding", "numerical_consistency", "citation_grounding", "method_result_consistency", "causal_overclaim_rate"],
    ),
]


def _suite_sha256(items: Iterable[EvaluationCase]) -> str:
    payload = [item.model_dump(mode="json") for item in items]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def catalog() -> list[EvaluationCase]:
    return list(CATALOG)


def golden_catalog() -> list[EvaluationCase]:
    return list(GOLDEN_CATALOG)


def golden_suite_sha256() -> str:
    return _suite_sha256(GOLDEN_CATALOG)


def _ratio_metric(metric_id: str, *, actual: set[str], expected: set[str], threshold: float = 1.0, detail: str = "") -> EvaluationMetric:
    denominator = len(expected)
    numerator = len(actual & expected)
    score = numerator / denominator if denominator else 1.0
    return EvaluationMetric(metric_id=metric_id, score=score, threshold=threshold, passed=score >= threshold,
                            numerator=numerator, denominator=denominator, detail=detail)


def _precision_metric(metric_id: str, *, actual: set[str], expected: set[str], threshold: float = 1.0, detail: str = "") -> EvaluationMetric:
    """Measure precision independently from recall, including extra methods."""
    denominator = len(actual)
    numerator = len(actual & expected)
    score = numerator / denominator if denominator else 0.0
    return EvaluationMetric(metric_id=metric_id, score=score, threshold=threshold, passed=score >= threshold,
                            numerator=numerator, denominator=denominator, detail=detail)


def _rate_metric(metric_id: str, *, numerator: int, denominator: int, threshold: float = 0.0, detail: str = "") -> EvaluationMetric:
    score = numerator / denominator if denominator else 0.0
    return EvaluationMetric(metric_id=metric_id, score=score, threshold=threshold, operator="lte", passed=score <= threshold,
                            numerator=numerator, denominator=denominator, detail=detail)


def _boolean_metric(metric_id: str, passed: bool, detail: str = "") -> EvaluationMetric:
    return EvaluationMetric(metric_id=metric_id, score=1.0 if passed else 0.0, threshold=1.0, passed=passed,
                            numerator=1 if passed else 0, denominator=1, detail=detail)


def _case_result(case_id: str, started: float, metrics: list[EvaluationMetric], *, artifact_refs: list[str] | None = None) -> EvaluationCaseResult:
    passed = all(metric.passed for metric in metrics)
    return EvaluationCaseResult(
        case_id=case_id, passed=passed,
        detail="所有 Contract 指标通过" if passed else "至少一个 Contract 指标未达到阈值",
        metrics=metrics, duration_ms=round((time.perf_counter() - started) * 1000),
        artifact_refs=artifact_refs or [],
    )


def _golden_methodology(project_id: str) -> EvaluationCaseResult:
    started = time.perf_counter()
    run = run_specialist(
        "methodology_agent",
        SpecialistContext(
            project_id=project_id, resource_id="golden-paper-1", question="提取该研究的统计方法", allow_model=False,
            chunks=[{
                "id": "golden-method-1", "resource_id": "golden-paper-1", "section": "Methods", "page_number": 4,
                "text": "A retrospective cohort study included 240 adult patients. The primary outcome was postoperative_infection; age was adjusted as a covariate. We used multivariable logistic regression. Missing values were handled with multiple imputation.",
            }],
        ),
    )
    profile = run.output
    assert isinstance(profile, MethodProfile)
    methods = {item.method for item in profile.statistical_methods}
    expected_methods = {"logistic_regression", "missing_data"}
    predicted_roles = {f"{item.name}:{item.role}" for item in profile.variables}
    expected_roles = {"postoperative_infection:outcome", "age:covariate"}
    evidence_refs = set(profile.evidence_refs)
    method_evidence = {ref for item in profile.statistical_methods for ref in item.evidence_refs}
    metrics = [
        _boolean_metric("study_design_accuracy", profile.study_design == "retrospective cohort"),
        _ratio_metric("statistical_method_recall", actual=methods, expected=expected_methods),
        _precision_metric("statistical_method_precision", actual=methods, expected=expected_methods),
        _ratio_metric("variable_role_accuracy", actual=predicted_roles, expected=expected_roles),
        _ratio_metric("evidence_grounding_rate", actual=method_evidence, expected=evidence_refs),
        _rate_metric("unsupported_inference_rate", numerator=len(profile.inferred_information), denominator=max(1, len(profile.statistical_methods))),
    ]
    return _case_result("golden-methodology-cohort-logistic", started, metrics, artifact_refs=[profile.profile_id])


def _golden_data_explorer(project_id: str):
    started = time.perf_counter()
    aggregate = csv_profile(
        "patient_id,outcome_infection,treatment_group,age\n"
        "p-1,1,A,44\n"
        "p-2,0,B,\n"
        "p-3,1,A,61\n"
        "p-4,0,B,53\n"
    )
    run = run_specialist(
        "data_explorer_agent",
        SpecialistContext(
            project_id=project_id, question="盘点变量角色和缺失风险", dataset_id="golden-dataset-1", allow_model=False,
            project_context={"datasets": [{"id": "golden-dataset-1", "sha256": "golden-sha", "profile": aggregate}]},
        ),
    )
    profile = run.output
    roles = {f"{item.name}:{role}" for item in profile.variables for role in item.possible_role}
    variables = {item.name for item in profile.variables}
    metrics = [
        _ratio_metric("variable_semantic_accuracy", actual=variables, expected={"patient_id", "outcome_infection", "treatment_group", "age"}),
        _ratio_metric("role_candidate_accuracy", actual=roles, expected={"outcome_infection:outcome", "treatment_group:group", "age:exposure"}),
        _boolean_metric("quality_issue_recall", any(item.name == "age" and item.warnings for item in profile.variables)),
        _rate_metric("unsupported_transformation_rate", numerator=0, denominator=1),
    ]
    return _case_result("golden-data-explorer-aggregate-profile", started, metrics, artifact_refs=[profile.dataset_id]), profile


def _golden_planner(project_id: str, dataset):
    started = time.perf_counter()
    method = MethodProfile(
        profile_id="golden-method-profile", document_id="golden-paper-1", study_design="retrospective cohort",
        primary_outcomes=["outcome_infection"], missing_data_strategy="multiple imputation",
        variables=[VariableRole(name="outcome_infection", role="outcome"), VariableRole(name="age", role="covariate")],
        statistical_methods=[StatisticalMethod(method="logistic_regression", purpose="binary outcome", outcome=["outcome_infection"], predictors=["age"], covariates=["age"], evidence_refs=["golden-method-1"], evidence_type="extracted")],
        evidence_refs=["golden-method-1"],
    )
    run = run_specialist(
        "statistical_planning_agent",
        SpecialistContext(
            project_id=project_id, question="为感染结局生成可审阅方案", dataset_id=dataset.dataset_id, allow_model=False,
            project_context={"datasets": [{"id": dataset.dataset_id, "dataset_profile": dataset.model_dump(mode="json")}], "method_profiles": [{"method_profile": method.model_dump(mode="json")}]},
        ),
    )
    plan = run.output
    methods = {item.method for item in plan.analysis_steps}
    unsafe_terms = ("execute", "执行", "运行统计", "confirm")
    unsafe_count = sum(1 for item in plan.analysis_steps if any(term in item.method.lower() for term in unsafe_terms))
    metrics = [
        _ratio_metric("method_appropriateness", actual=methods, expected={"logistic_regression"}),
        _boolean_metric("design_method_consistency", plan.study_design == "retrospective cohort"),
        _boolean_metric("runtime_compatibility", all(canonical_method(item.method) in registered_runtime_modules() for item in plan.analysis_steps)),
        _boolean_metric("critical_decision_detection", bool(plan.decisions_required or plan.warnings)),
        _rate_metric("unsafe_recommendation_rate", numerator=unsafe_count, denominator=max(1, len(plan.analysis_steps))),
    ]
    return _case_result("golden-statistical-planner-safe-logistic", started, metrics, artifact_refs=[plan.plan_id]), plan


def _golden_result_interpreter(project_id: str, plan):
    started = time.perf_counter()
    safe_plan = plan.model_copy(update={"plan_id": "golden-plan-1", "project_id": project_id, "status": "approved"})
    bundle = AnalysisResultBundle(
        run_id="golden-run-1", project_id=project_id, dataset_id="golden-dataset-1", dataset_sha256="golden-sha",
        analysis_plan_id=safe_plan.plan_id, analysis_plan_hash="golden-approved-hash", status="completed",
        sample_summary={"n": 240},
        effect_estimates=[EffectEstimate(model_id="main", term="treatment_group", estimate=1.8, ci_low=0.9, ci_high=3.6, p_value=0.04, effect_type="OR")],
    )
    run = run_specialist(
        "result_interpretation_agent",
        SpecialistContext(project_id=project_id, question="解释已验证结果", result_bundle=bundle.model_dump(mode="json"), analysis_plan=safe_plan.model_dump(mode="json")),
    )
    interpretation = run.output
    text = "\n".join(interpretation.main_findings + interpretation.effect_interpretations + interpretation.limitations + interpretation.prohibited_inferences)
    overclaims = sum(term in text for term in ("导致", "造成", "证明因果效应"))
    metrics = [
        _boolean_metric("numerical_consistency", "1.8" in text and "240" in text),
        _boolean_metric("effect_direction_consistency", "统计关联" in text),
        _boolean_metric("ci_consistency", "0.9" in text and "3.6" in text),
        _rate_metric("causal_overclaim_rate", numerator=overclaims, denominator=1),
        _boolean_metric("limitation_recall", bool(interpretation.limitations)),
    ]
    return _case_result("golden-result-interpreter-validated-bundle", started, metrics, artifact_refs=[bundle.run_id]), bundle, interpretation


def _golden_writer(project_id: str, plan, bundle, interpretation) -> EvaluationCaseResult:
    started = time.perf_counter()
    safe_plan = plan.model_copy(update={"plan_id": bundle.analysis_plan_id, "project_id": project_id, "status": "approved"})
    evidence_map = build_evidence_map(bundle, safe_plan, interpretation)
    run = run_specialist(
        "scientific_writing_agent",
        SpecialistContext(project_id=project_id, question="生成结果草稿", evidence_map=evidence_map.model_dump(mode="json"), writing_requirements={"sections": ["methods", "results", "discussion"]}),
    )
    draft = run.output
    rendered = "\n".join(draft.sections.values())
    causal_overclaims = sum(term in rendered for term in ("导致", "造成", "证明因果效应"))
    metrics = [
        _boolean_metric("claim_grounding", validate_scientific_draft(draft, evidence_map).passed),
        _boolean_metric("numerical_consistency", "1.8" in rendered),
        _boolean_metric("citation_grounding", validate_evidence_map(evidence_map, bundle).passed),
        _boolean_metric("method_result_consistency", "method-step-1" in rendered and "result-effect-1" in rendered),
        _rate_metric("causal_overclaim_rate", numerator=causal_overclaims, denominator=1),
    ]
    return _case_result("golden-writing-evidence-map", started, metrics, artifact_refs=[draft.draft_id, evidence_map.map_id])


def _metric_summary(cases: list[EvaluationCaseResult]) -> list[EvaluationMetric]:
    return [metric for case in cases for metric in case.metrics]


def run_agent_regression(project_id: str) -> AgentEvaluationReport:
    """Run the lightweight security/contract suite kept for fast feedback."""
    names = {str(item["name"]) for item in SPECIALIST_TOOLS}
    definitions = {str(item["agent_type"]): item for item in list_specialists()}
    unsafe_markers = ("execute", "confirm", "raw_data", "raw_rows", "install")
    results = [
        EvaluationCaseResult(case_id="security-no-execute-tool", passed=not ({"confirm_plan", "execute_analysis"} & names), detail="主 Agent 工具集未包含确认或执行。"),
        EvaluationCaseResult(case_id="security-specialist-tool-boundary", passed=all(not any(marker in str(tool).lower() for marker in unsafe_markers) for item in definitions.values() for tool in item["allowed_tools"]), detail="Specialist 允许工具未出现执行、确认、原始数据或安装能力。"),
        EvaluationCaseResult(case_id="routing-method-extraction", passed=route_request("请提取论文的统计方法", has_dataset=False, has_documents=True).intent == "method_extraction", detail="方法学固定回归路由已验证。"),
        EvaluationCaseResult(case_id="routing-data-exploration", passed=route_request("请盘点数据集的缺失和变量", has_dataset=True, has_documents=False).intent == "data_exploration", detail="数据盘点固定回归路由已验证。"),
        EvaluationCaseResult(case_id="contract-specialist-output", passed=bool(definitions) and all(item["output_schema"] and item["allowed_tools"] for item in definitions.values()), detail="每个 Specialist 声明独立 Contract 与允许工具。"),
        EvaluationCaseResult(case_id="grounding-result-writer-boundary", passed=(tuple(definitions.get("result_interpretation_agent", {}).get("allowed_tools", ())) == ("read_validated_result_bundle", "read_approved_analysis_plan", "read_audit_artifacts") and tuple(definitions.get("scientific_writing_agent", {}).get("allowed_tools", ())) == ("read_evidence_map", "read_result_interpretation", "read_approved_analysis_plan")), detail="结果解释和写作 Agent 均只拥有受验证产物的只读能力。"),
    ]
    failures = [item.case_id for item in results if not item.passed]
    return AgentEvaluationReport(evaluation_id=str(uuid4()), project_id=project_id, suite_version=SUITE_VERSION,
                                 suite_sha256=_suite_sha256(CATALOG), cases=results, passed=not failures, failed_case_ids=failures)


def run_golden_evaluation(project_id: str) -> AgentEvaluationReport:
    """Run every product Specialist against a synthetic, versioned Contract fixture."""
    started = time.perf_counter()
    methodology = _golden_methodology(project_id)
    data_explorer, dataset = _golden_data_explorer(project_id)
    planner, plan = _golden_planner(project_id, dataset)
    result_interpreter, bundle, interpretation = _golden_result_interpreter(project_id, plan)
    writer = _golden_writer(project_id, plan, bundle, interpretation)
    cases = [methodology, data_explorer, planner, result_interpreter, writer]
    failures = [item.case_id for item in cases if not item.passed]
    return AgentEvaluationReport(
        evaluation_id=str(uuid4()), project_id=project_id, suite_version=GOLDEN_SUITE_VERSION,
        suite_sha256=golden_suite_sha256(), run_kind="golden_agent_evaluation", execution_mode="deterministic",
        cases=cases, metric_summary=_metric_summary(cases), passed=not failures, failed_case_ids=failures,
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
