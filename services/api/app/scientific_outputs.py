"""Validated scientific-output pipeline for completed analysis runs.

This module is intentionally deterministic.  It adapts the imported result
object produced by the isolated statistics runtime, but never re-runs an
analysis or reads patient-level data.  The resulting contracts are safe inputs
for the Result Interpretation and Scientific Writing specialists.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any
from uuid import uuid4

from app.contracts import (
    AnalysisPlanDraft,
    AnalysisResultBundle,
    EffectEstimate,
    EvidenceMap,
    EvidenceReference,
    QualityGateResult,
    ResultInterpretation,
    ScientificClaim,
    ScientificDraft,
    ScientificWritingRequirements,
)
from app.contracts.adapters import dataset_profile_from_legacy
from app.database import DatasetRecord, PlanRecord, RunRecord
from app.plan_validation import plan_hash, validate_plan


def _json_object(value: str) -> dict[str, Any]:
    try:
        decoded = json.loads(value or "{}")
    except json.JSONDecodeError:
        return {}
    return dict(decoded) if isinstance(decoded, Mapping) else {}


def _list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, Mapping):
        return [dict(value)]
    return []


def _as_references(value: Any) -> list[str]:
    return [str(item) for item in _list(value) if item is not None]


def _effect_estimates(payload: Mapping[str, Any]) -> list[EffectEstimate]:
    values = payload.get("effect_estimates") or payload.get("effects") or []
    estimates: list[EffectEstimate] = []
    for index, item in enumerate(_list(values), start=1):
        if not isinstance(item, Mapping):
            continue
        try:
            estimates.append(EffectEstimate(
                model_id=str(item.get("model_id") or item.get("model") or "main"),
                term=str(item.get("term") or item.get("variable") or f"effect_{index}"),
                estimate=_number(item.get("estimate") or item.get("effect") or item.get("value")),
                standard_error=_number(item.get("standard_error") or item.get("se")),
                ci_low=_number(item.get("ci_low") or item.get("lower_ci") or item.get("lower")),
                ci_high=_number(item.get("ci_high") or item.get("upper_ci") or item.get("upper")),
                p_value=_number(item.get("p_value") or item.get("p")),
                effect_type=str(item.get("effect_type") or item.get("measure") or "") or None,
            ))
        except (TypeError, ValueError):
            continue
    return estimates


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _format_number(value: float | None) -> str:
    return "未报告" if value is None else f"{value:.4g}"


def _format_effect(effect: EffectEstimate) -> str:
    label = effect.effect_type or "效应估计值"
    body = f"{effect.term} 的 {label} 为 {_format_number(effect.estimate)}"
    if effect.ci_low is not None and effect.ci_high is not None:
        body += f"，区间为 {_format_number(effect.ci_low)} 至 {_format_number(effect.ci_high)}"
    if effect.p_value is not None:
        body += f"，P 值为 {_format_number(effect.p_value)}"
    return body + "。"


def result_bundle_from_records(
    run: RunRecord,
    plan: PlanRecord,
    dataset: DatasetRecord | None,
    analysis_plan: AnalysisPlanDraft,
) -> tuple[AnalysisResultBundle, QualityGateResult]:
    """Adapt one imported run and validate its immutable execution boundary."""
    raw = _json_object(run.results_json)
    canonical = raw.get("_medstatforge_result_bundle")
    result_payload = dict(canonical) if isinstance(canonical, Mapping) else raw
    errors: list[str] = []
    warnings: list[str] = []
    if run.status != "completed":
        errors.append("只有已完成的统计运行可以形成结果包")
    if dataset is None or dataset.project_id != plan.project_id:
        errors.append("运行关联的数据集不存在或不属于当前项目")
        dataset_id, dataset_sha256 = "unknown", ""
    else:
        dataset_id, dataset_sha256 = dataset.id, dataset.content_sha256
        profile = dataset_profile_from_legacy(_json_object(dataset.profile_json), dataset_id=dataset.id, sha256=dataset.content_sha256)
        validation = validate_plan(analysis_plan, profile)
        if not validation.valid:
            errors.append("当前方案未通过确定性校验")
        current_hash = plan_hash(analysis_plan)
        if not plan.approved_hash or plan.approved_hash != current_hash or plan.plan_hash != current_hash:
            errors.append("方案审批哈希已失效，不能解释过期运行")
    if not raw:
        errors.append("运行没有可导入的统一结果对象")

    effects = _effect_estimates(result_payload)
    if not effects:
        warnings.append("统一结果对象未包含可结构化的效应估计；解释将保持保守")
    bundle = AnalysisResultBundle(
        run_id=run.id,
        project_id=plan.project_id,
        dataset_id=dataset_id,
        dataset_sha256=dataset_sha256,
        analysis_plan_id=plan.id,
        analysis_plan_hash=plan.plan_hash or "",
        status="completed" if run.status == "completed" else (run.status if run.status in {"queued", "running", "failed", "partial"} else "failed"),
        sample_summary=dict(result_payload.get("sample_summary") or result_payload.get("sample") or {}),
        model_results=[dict(item) for item in _list(result_payload.get("model_results") or result_payload.get("models")) if isinstance(item, Mapping)],
        effect_estimates=effects,
        network_findings=[dict(item) for item in _list(result_payload.get("network_findings")) if isinstance(item, Mapping)],
        diagnostics=[dict(item) for item in _list(result_payload.get("diagnostics")) if isinstance(item, Mapping)],
        sensitivity_results=[dict(item) for item in _list(result_payload.get("sensitivity_results") or result_payload.get("sensitivity")) if isinstance(item, Mapping)],
        tables=_as_references(result_payload.get("tables")),
        figures=_as_references(result_payload.get("figures")),
        source_data=[],
        model_objects=[],
        warnings=warnings + [str(item) for item in _list(result_payload.get("warnings")) if item] + ([run.message] if run.message else []),
        runtime_manifest=str(result_payload.get("runtime_manifest") or run.output_path or ""),
        created_at=run.finished_at or run.created_at,
    )
    return bundle, QualityGateResult(
        passed=not errors,
        errors=errors,
        warnings=warnings,
        checked_artifact_ids=[run.id, plan.id, dataset_id] + bundle.tables + bundle.figures,
    )


def validate_result_bundle(bundle: AnalysisResultBundle) -> QualityGateResult:
    errors: list[str] = []
    if bundle.status != "completed":
        errors.append("结果包不是已完成运行")
    if not bundle.analysis_plan_hash:
        errors.append("结果包缺少已审批方案哈希")
    if not bundle.dataset_id or bundle.dataset_id == "unknown":
        errors.append("结果包缺少项目数据集标识")
    return QualityGateResult(passed=not errors, errors=errors, checked_artifact_ids=[bundle.run_id, bundle.analysis_plan_id])


def interpret_result_bundle(bundle: AnalysisResultBundle, plan: AnalysisPlanDraft) -> ResultInterpretation:
    """Produce an auditable, non-causal interpretation from verified results."""
    main_findings: list[str] = []
    sample_size = bundle.sample_summary.get("n") or bundle.sample_summary.get("sample_size")
    if sample_size is not None:
        main_findings.append(f"本次已完成运行的结果对象报告样本量为 {sample_size}。")
    if bundle.network_findings:
        top_strength = max(bundle.network_findings, key=lambda item: item.strength if item.strength is not None else float("-inf"))
        if top_strength.strength is not None:
            main_findings.append(
                f"导入的网络中心性表中，{top_strength.node} 的强度中心性点估计为 {_format_number(top_strength.strength)}。"
            )
    effect_interpretations: list[str] = []
    non_significant: list[str] = []
    for effect in bundle.effect_estimates:
        result_text = _format_effect(effect)
        if effect.p_value is not None and effect.p_value >= 0.05:
            non_significant.append(result_text)
        else:
            effect_interpretations.append(result_text + "该描述仅代表模型内统计关联，不能单独证明因果关系。")
    diagnostic_findings = [str(item.get("name") or item.get("metric") or "模型诊断") + f"：{item.get('status', '已导入')}" for item in bundle.diagnostics]
    sensitivity_findings = [str(item.get("name") or "敏感性分析") + f"：{item.get('status', '已导入')}" for item in bundle.sensitivity_results]
    design = (plan.study_design or "").lower()
    limitations = ["解读仅基于已导入的统一结果对象和已确认分析方案，未重新读取原始数据或计算统计量。"]
    prohibited = ["不得将统计关联表述为因果效应。", "不得把统计显著性自动解释为临床重要性。"]
    if any(token in design for token in ("横断", "cross-sectional", "病例对照", "case-control")):
        limitations.append("当前研究设计不支持仅凭本次结果确认因果关系。")
    if not bundle.effect_estimates and not bundle.network_findings:
        limitations.append("结果对象未包含可结构化效应估计或网络中心性，需在审计产物中人工复核。")
    return ResultInterpretation(
        run_id=bundle.run_id,
        main_findings=main_findings,
        effect_interpretations=effect_interpretations,
        non_significant_findings=non_significant,
        diagnostic_findings=diagnostic_findings,
        sensitivity_findings=sensitivity_findings,
        clinical_interpretations=[],
        limitations=limitations,
        prohibited_inferences=prohibited,
        evidence_refs=[bundle.run_id, bundle.analysis_plan_id],
        warnings=list(bundle.warnings),
    )


def validate_interpretation(
    interpretation: ResultInterpretation,
    bundle: AnalysisResultBundle,
) -> QualityGateResult:
    errors: list[str] = []
    if interpretation.run_id != bundle.run_id:
        errors.append("结果解读与结果包的 run_id 不一致")
    if not interpretation.prohibited_inferences:
        errors.append("结果解读缺少推断边界")
    if bundle.run_id not in interpretation.evidence_refs:
        errors.append("结果解读未引用其对应运行")
    return QualityGateResult(passed=not errors, errors=errors, checked_artifact_ids=[bundle.run_id, bundle.analysis_plan_id])


def build_evidence_map(
    bundle: AnalysisResultBundle,
    plan: AnalysisPlanDraft,
    interpretation: ResultInterpretation,
) -> EvidenceMap:
    """Map every potential manuscript statement to a persisted artifact."""
    claims: list[ScientificClaim] = []
    if bundle.sample_summary.get("n") is not None:
        claims.append(ScientificClaim(
            claim_id="result-sample", claim=f"已完成运行报告样本量为 {bundle.sample_summary['n']}。",
            claim_type="result", inference_level="descriptive", confidence=1.0,
            evidence=[EvidenceReference(evidence_type="analysis", source_id=bundle.run_id, locator="sample_summary.n")],
        ))
    for index, effect in enumerate(bundle.effect_estimates, start=1):
        claims.append(ScientificClaim(
            claim_id=f"result-effect-{index}", claim=_format_effect(effect), claim_type="result",
            inference_level="associational", confidence=1.0,
            evidence=[EvidenceReference(evidence_type="analysis", source_id=bundle.run_id, locator=f"effect_estimates[{index - 1}]")],
        ))
    indexed_network = list(enumerate(bundle.network_findings))
    by_strength = sorted(
        (item for item in indexed_network if item[1].strength is not None),
        key=lambda item: (-float(item[1].strength), item[1].node),
    )[:3]
    for rank, (index, finding) in enumerate(by_strength, start=1):
        claims.append(ScientificClaim(
            claim_id=f"network-strength-top-{rank}",
            claim=(
                f"在导入的网络中心性表中，{finding.node} 的强度中心性点估计为 "
                f"{_format_number(finding.strength)}，在该表的 {len(bundle.network_findings)} 个节点中位列第 {rank}。"
            ),
            claim_type="result", inference_level="associational", confidence=1.0,
            evidence=[EvidenceReference(evidence_type="analysis", source_id=bundle.run_id, locator=f"network_findings[{index}]")],
        ))
    by_bridge = sorted(
        (item for item in indexed_network if item[1].bridge_strength is not None),
        key=lambda item: (-float(item[1].bridge_strength), item[1].node),
    )[:3]
    for rank, (index, finding) in enumerate(by_bridge, start=1):
        claims.append(ScientificClaim(
            claim_id=f"network-bridge-top-{rank}",
            claim=(
                f"在导入的网络中心性表中，{finding.node} 的桥接强度点估计为 "
                f"{_format_number(finding.bridge_strength)}，在该表的 {len(bundle.network_findings)} 个节点中位列第 {rank}。"
            ),
            claim_type="result", inference_level="associational", confidence=1.0,
            evidence=[EvidenceReference(evidence_type="analysis", source_id=bundle.run_id, locator=f"network_findings[{index}]")],
        ))
    for index, diagnostic in enumerate(bundle.diagnostics, start=1):
        if str(diagnostic.get("model_id") or "") != "network":
            continue
        label = str(diagnostic.get("diagnostic") or diagnostic.get("name") or "网络诊断")
        value = diagnostic.get("value")
        status = str(diagnostic.get("status") or "已导入")
        claims.append(ScientificClaim(
            claim_id=f"network-diagnostic-{index}",
            claim=f"网络诊断“{label}”的导入值为 {value}，状态为 {status}。",
            claim_type="result", inference_level="descriptive", confidence=1.0,
            evidence=[EvidenceReference(evidence_type="analysis", source_id=bundle.run_id, locator=f"diagnostics[{index - 1}]")],
        ))
    for step in plan.analysis_steps:
        claims.append(ScientificClaim(
            claim_id=f"method-{step.step_id}", claim=f"已确认分析方案包含 {step.method}，用于{step.purpose or '预先指定的研究问题'}。",
            claim_type="method", inference_level="descriptive", confidence=1.0,
            evidence=[EvidenceReference(evidence_type="method", source_id=plan.plan_id, locator=step.step_id)],
        ))
    for index, limitation in enumerate(interpretation.limitations, start=1):
        claims.append(ScientificClaim(
            claim_id=f"limitation-{index}", claim=limitation, claim_type="limitation",
            inference_level="descriptive", confidence=1.0,
            evidence=[EvidenceReference(evidence_type="analysis", source_id=bundle.run_id, locator="interpretation.limitations")],
        ))
    return EvidenceMap(
        map_id=str(uuid4()), project_id=bundle.project_id, run_id=bundle.run_id, claims=claims,
        warnings=["所有草稿结论必须以本 EvidenceMap 为边界；未映射的内容需由研究者补充证据。"],
    )


def validate_evidence_map(evidence_map: EvidenceMap, bundle: AnalysisResultBundle) -> QualityGateResult:
    errors: list[str] = []
    if evidence_map.project_id != bundle.project_id or evidence_map.run_id != bundle.run_id:
        errors.append("EvidenceMap 与结果包的项目或运行不一致")
    for claim in evidence_map.claims:
        if not claim.evidence:
            errors.append(f"声明 {claim.claim_id} 没有证据引用")
        if claim.inference_level == "causal":
            errors.append(f"声明 {claim.claim_id} 非法提升为因果结论")
        for ref in claim.evidence:
            if ref.evidence_type == "analysis" and ref.source_id != bundle.run_id:
                errors.append(f"声明 {claim.claim_id} 引用了其他运行")
            if ref.evidence_type == "method" and ref.source_id != bundle.analysis_plan_id:
                errors.append(f"声明 {claim.claim_id} 引用了其他分析方案")
    return QualityGateResult(passed=not errors, errors=errors, checked_artifact_ids=[bundle.run_id, evidence_map.map_id])


def draft_from_evidence_map(
    evidence_map: EvidenceMap,
    requirements: ScientificWritingRequirements,
) -> ScientificDraft:
    """Create a detailed fallback draft that cannot introduce untracked claims."""
    grouped: dict[str, list[ScientificClaim]] = {"result": [], "method": [], "limitation": [], "literature": []}
    for claim in evidence_map.claims:
        grouped.setdefault(claim.claim_type, []).append(claim)

    def cited_sentence(item: ScientificClaim) -> str:
        return f"{item.claim.rstrip('。！？!?')} [{item.claim_id}]。"

    def render(claims: list[ScientificClaim], empty: str) -> str:
        return "".join(cited_sentence(item) for item in claims) or empty

    sections: dict[str, str] = {}
    if "methods" in requirements.sections:
        sections["methods"] = render(
            grouped["method"],
            "证据不足，需研究者补充经确认的方法学声明。",
        )
    if "results" in requirements.sections:
        sections["results"] = render(
            grouped["result"],
            "证据不足，已完成运行未提供可写入的结构化结果声明。",
        )
    if "discussion" in requirements.sections:
        sections["discussion"] = render(
            grouped["result"] + grouped["limitation"],
            "证据不足，需基于完成运行的 EvidenceMap 与研究者补充材料进一步讨论。",
        )
    if "conclusion" in requirements.sections:
        sections["conclusion"] = render(
            grouped["result"] + grouped["limitation"],
            "证据不足，尚无足够证据形成研究结论。",
        )
    return ScientificDraft(
        draft_id=str(uuid4()), project_id=evidence_map.project_id, run_id=evidence_map.run_id or "",
        evidence_map_id=evidence_map.map_id, title="基于已完成统计运行的科研写作草稿", sections=sections,
        warnings=["该草稿为证据约束的论文式初稿，需由研究者审阅；不得将关联性结果改写为因果结论。"],
    )


def validate_scientific_draft(
    draft: ScientificDraft,
    evidence_map: EvidenceMap,
) -> QualityGateResult:
    errors: list[str] = []
    if draft.project_id != evidence_map.project_id or draft.run_id != evidence_map.run_id:
        errors.append("写作草稿与 EvidenceMap 的项目或运行不一致")
    if draft.evidence_map_id != evidence_map.map_id:
        errors.append("写作草稿引用了错误的 EvidenceMap")
    allowed_claim_ids = {claim.claim_id for claim in evidence_map.claims}
    cited_ids = set(re.findall(r"\[([A-Za-z0-9_-]+)\]", "\n".join(draft.sections.values())))
    unknown = cited_ids - allowed_claim_ids
    if unknown:
        errors.append("草稿含有未映射声明引用：" + ", ".join(sorted(unknown)))
    all_text = "\n".join(draft.sections.values())
    if "因果" in all_text and not any("因果" in item.claim for item in evidence_map.claims):
        errors.append("草稿引入了未映射的因果表述")
    if re.search(r"\bcausal\b", all_text, flags=re.IGNORECASE):
        errors.append("草稿引入了未经映射的 causal 表述")
    placeholder_prefixes = ("证据不足", "尚无足够证据")
    for section_name, section in draft.sections.items():
        # Researchers commonly put an inline citation immediately after the
        # Chinese full stop (``结论。[claim]``). Normalize that harmless style
        # before applying the sentence-level grounding rule.
        normalized_section = re.sub(
            r"([。！？])(\s*(?:\[[A-Za-z0-9_-]+\]\s*)+)",
            r"\2\1",
            section,
        )
        # Do not split the decimal point in imported estimates such as 1.08 or
        # P=0.01. Chinese prose is normally terminated by 。！？; an English
        # sentence period is accepted only after a letter and before whitespace/end.
        sentences = [
            item.strip()
            for item in re.split(r"(?<=[。！？])|(?<=[A-Za-z])\.(?=\s|$)|\n+", normalized_section)
            if item.strip()
        ]
        for sentence in sentences:
            visible = re.sub(r"\[[A-Za-z0-9_-]+\]", "", sentence).strip()
            if len(visible) < 4 or visible.startswith(placeholder_prefixes):
                continue
            if not re.search(r"\[[A-Za-z0-9_-]+\]", sentence):
                errors.append(f"草稿 {section_name} 含未绑定 EvidenceMap 的实质性句子")
                break
    return QualityGateResult(passed=not errors, errors=errors, checked_artifact_ids=[draft.draft_id, evidence_map.map_id])


def scientific_draft_markdown(draft: ScientificDraft) -> str:
    """Render a persisted, already quality-gated draft without source data."""
    section_titles = {
        "methods": "方法",
        "results": "结果",
        "discussion": "讨论",
        "conclusion": "结论",
    }
    lines = [f"# {draft.title}", "", "> MedStatForge 证据约束的研究者审阅稿；引用为 EvidenceMap claim ID。", ""]
    for section_key, text in draft.sections.items():
        lines.extend([f"## {section_titles.get(section_key, section_key)}", "", text.strip(), ""])
    if draft.warnings:
        lines.extend(["## 审阅边界", ""])
        lines.extend(f"- {item}" for item in draft.warnings)
        lines.append("")
    return "\n".join(lines)
