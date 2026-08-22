"""Server-owned form catalogue for the medical statistical Skill.

The statistical runtime accepts YAML.  Letting a browser edit arbitrary YAML
would make plans unsafe, opaque and impossible to evolve.  This module is the
single translation boundary between the Skill's ready modules and the public,
typed form schema consumed by the Vue workbench.

Only aggregate variable names are placed in the catalogue response.  Neither
patient rows nor document text travel through this boundary.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
from pathlib import Path
from typing import Any, Mapping

import yaml

from app.contracts import AnalysisInputContract, AnalysisPlanDraft, AnalysisStep, DatasetProfile
from app.skill_adapter import skill_root


CATALOG_SCHEMA_VERSION = "analysis-module-catalog/v1"
FORM_SCHEMA_VERSION = "analysis-module-form/v1"

# The Workbench consumes this capability declaration when a plan is placed in
# a DataBundle.  It is deliberately module-level metadata rather than a
# disease- or example-specific branching rule.
_LONGITUDINAL_MODULES = {"mixed-effects", "gee", "measurement-invariance"}
_LINKED_MODULES = {"mixed-effects", "gee", "survival", "competing-risks", "network", "bayesian"}


def module_input_contract(module_id: str) -> AnalysisInputContract:
    modes: list[str] = ["single_dataset", "parallel_bundle"]
    optional_roles = ["covariates", "outcomes", "measurements", "codebook", "auxiliary"]
    requires_join = False
    if module_id in _LINKED_MODULES:
        modes.append("linked_bundle")
        requires_join = True
    if module_id in _LONGITUDINAL_MODULES:
        modes.append("longitudinal_bundle")
    return AnalysisInputContract(
        supported_input_modes=modes,
        required_roles=["primary_analysis"], optional_roles=optional_roles,
        requires_join_audit=requires_join, allows_parallel_subruns=True,
    )


class ModuleFormError(ValueError):
    """A malformed or unsafe form value that must not be persisted."""


@dataclass(frozen=True)
class ModuleDefinition:
    group: str
    description: str
    clinical_note: str
    form: dict[str, Any]


def _field(
    path: str,
    label: str,
    kind: str,
    *,
    required: bool = False,
    helper: str = "",
    options: list[dict[str, str]] | None = None,
    minimum: float | None = None,
    maximum: float | None = None,
    step: float | None = None,
    visible_when: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {"path": path, "label": label, "kind": kind, "required": required}
    if helper:
        result["helper"] = helper
    if options is not None:
        result["options"] = options
    if minimum is not None:
        result["minimum"] = minimum
    if maximum is not None:
        result["maximum"] = maximum
    if step is not None:
        result["step"] = step
    if visible_when is not None:
        result["visible_when"] = visible_when
    return result


def _section(section_id: str, title: str, description: str, *fields: dict[str, Any]) -> dict[str, Any]:
    return {"id": section_id, "title": title, "description": description, "fields": list(fields)}


def _options(*items: tuple[str, str]) -> list[dict[str, str]]:
    return [{"value": value, "label": label} for value, label in items]


YES_NO = _options(("true", "是"), ("false", "否"))
CONFIDENCE = _field("confidence_level", "置信水平", "number", minimum=0.8, maximum=0.999, step=0.001, helper="通常为 0.95。")
REFERENCE_LEVELS = _field("reference_levels", "分类变量参照水平", "reference-levels", helper="仅指定已有编码；不会对原始数据重编码。")


MODULE_DEFINITIONS: dict[str, ModuleDefinition] = {
    "descriptive": ModuleDefinition(
        "基础描述", "连续与分类变量的结构化描述统计，可按一个分层变量输出。", "描述性结果不控制混杂，也不用于因果推断。",
        {"defaults": {"continuous": [], "categorical": [], "stratify_by": None}, "sections": [
            _section("variables", "变量与分层", "选择需要在基线表或描述性结果中呈现的变量。",
                     _field("continuous", "连续变量", "variables", helper="如年龄、实验室数值、量表总分。"),
                     _field("categorical", "分类变量", "variables", helper="如性别、分组、结局编码。"),
                     _field("stratify_by", "分层变量", "variable", helper="可选；例如 treatment 或 group。")),
        ]},
    ),
    "group-comparison": ModuleDefinition(
        "基础比较", "独立或配对组间比较，支持自动方法、事后比较与多重校正。", "未经调整的差异可能受混杂影响。",
        {"defaults": {"group": None, "continuous": [], "categorical": [], "paired": False, "pair_id": None, "continuous_method": "auto", "posthoc": "none", "posthoc_adjust_method": "holm", "confidence_level": 0.95}, "sections": [
            _section("design", "比较设计", "先确定分组与是否为同一受试者配对数据。",
                     _field("group", "分组变量", "variable", required=True),
                     _field("paired", "配对设计", "boolean", helper="同一对象前后测量或匹配对时启用。"),
                     _field("pair_id", "配对 ID", "variable", required=True, visible_when={"path": "paired", "equals": True})),
            _section("outcomes", "待比较变量", "连续变量和分类变量分别进入对应检验。",
                     _field("continuous", "连续变量", "variables"), _field("categorical", "分类变量", "variables")),
            _section("method", "检验策略", "自动模式会按数据结构选择适当检验，但不替代研究者审阅。",
                     _field("continuous_method", "连续变量方法", "select", options=_options(("auto", "自动选择"), ("parametric", "参数方法"), ("nonparametric", "非参数方法"))),
                     _field("posthoc", "事后比较", "select", options=_options(("none", "不进行"), ("auto", "自动"), ("tukey", "Tukey"), ("dunn", "Dunn"))),
                     _field("posthoc_adjust_method", "事后比较校正", "select", options=_options(("holm", "Holm"), ("bonferroni", "Bonferroni"), ("fdr", "FDR"))), CONFIDENCE),
        ]},
    ),
    "correlation": ModuleDefinition(
        "关联探索", "Pearson、Spearman 或 Kendall 相关矩阵及成对检验。", "相关不表示因果；多变量矩阵应预先定义检验家族。",
        {"defaults": {"variables": [], "method": "spearman", "adjust_method": "holm", "confidence_level": 0.95}, "sections": [
            _section("matrix", "相关矩阵", "至少选择两个变量。", _field("variables", "分析变量", "variables", required=True, helper="至少选择两个变量。"),
                     _field("method", "相关方法", "select", options=_options(("pearson", "Pearson"), ("spearman", "Spearman"), ("kendall", "Kendall"))),
                     _field("adjust_method", "多重检验校正", "select", options=_options(("holm", "Holm"), ("bonferroni", "Bonferroni"), ("fdr", "FDR"), ("none", "不校正"))), CONFIDENCE),
        ]},
    ),
    "linear-regression": ModuleDefinition(
        "回归模型", "多元线性回归，提供稳健标准误与诊断产物。", "适用于连续结局；需审阅残差、函数形式与影响点。",
        {"defaults": {"outcome": None, "predictors": [], "categorical": [], "robust_se": False, "robust_se_type": "HC3", "confidence_level": 0.95, "reference_levels": {}}, "sections": [
            _section("model", "模型变量", "结果变量与自变量必须来自当前数据盘点。", _field("outcome", "连续结局", "variable", required=True), _field("predictors", "自变量", "variables", required=True), _field("categorical", "分类自变量", "variables"), REFERENCE_LEVELS),
            _section("inference", "稳健性设置", "稳健标准误不替代模型诊断。", _field("robust_se", "使用稳健标准误", "boolean"), _field("robust_se_type", "稳健标准误类型", "select", options=_options(("HC0", "HC0"), ("HC1", "HC1"), ("HC2", "HC2"), ("HC3", "HC3")), visible_when={"path": "robust_se", "equals": True}), CONFIDENCE),
        ]},
    ),
    "logistic-regression": ModuleDefinition(
        "回归模型", "二分类 Logistic 回归，输出 OR、校准与 ROC 诊断。", "常见结局下 OR 不等于风险比；需确认事件编码。",
        {"defaults": {"outcome": None, "event_level": None, "predictors": [], "categorical": [], "reference_levels": {}, "separation_strategy": "fail", "calibration_method": "apparent", "confidence_level": 0.95}, "sections": [
            _section("outcome", "二分类结局", "明确结局变量及要视为事件的编码。", _field("outcome", "结局变量", "variable", required=True), _field("event_level", "事件水平", "text", required=True, helper="例如 1、yes 或 death；请与数据编码完全一致。")),
            _section("model", "调整模型", "选择暴露、预测因子和分类变量。", _field("predictors", "预测因子 / 协变量", "variables", required=True), _field("categorical", "分类变量", "variables"), REFERENCE_LEVELS),
            _section("diagnostics", "诊断设置", "完全分离时可停止或仅给出警告。", _field("separation_strategy", "完全分离策略", "select", options=_options(("fail", "停止并要求修订"), ("warn", "保留警告继续"))), _field("calibration_method", "校准方法", "select", options=_options(("apparent", "表观校准"))), CONFIDENCE),
        ]},
    ),
    "reliability-validity": ModuleDefinition(
        "量表与测量", "内部一致性、条目分析、KMO/Bartlett 与效标关联效度。", "量表划分、反向计分和理论维度必须由研究者确认。",
        {"defaults": {"scales": {}, "compute_omega": True, "criterion_variables": [], "criterion_method": "spearman", "minimum_complete_n": 30, "ordinal_items": [], "correlation_type": "auto"}, "sections": [
            _section("scales", "量表构成", "为每个量表命名并选择至少 3 个条目。", _field("scales", "量表与条目", "scale-map", required=True, helper="每个量表至少 3 个条目；不会自动反向计分。"), _field("ordinal_items", "有序条目", "variables")),
            _section("reliability", "信度与效度设置", "可同时产生 α、ω 和效标关联证据。", _field("compute_omega", "计算 McDonald's ω", "boolean"), _field("criterion_variables", "效标变量", "variables"), _field("criterion_method", "效标相关方法", "select", options=_options(("pearson", "Pearson"), ("spearman", "Spearman"), ("kendall", "Kendall"))), _field("correlation_type", "条目相关类型", "select", options=_options(("auto", "自动"), ("pearson", "Pearson"), ("polychoric", "多分相关"))), _field("minimum_complete_n", "最小完整案例数", "integer", minimum=20, maximum=100000)),
        ]},
    ),
    "factor-analysis": ModuleDefinition(
        "量表与测量", "EFA、平行分析、CFA、CR、AVE 与模型修正指数。", "EFA 与 CFA 的理论依据和验证设计应在运行前记录。",
        {"defaults": {"items": [], "efa": {"enabled": False, "factors": None, "extraction": "minres", "rotation": "oblimin", "parallel_analysis": True, "parallel_iterations": 50, "loading_cutoff": 0.3}, "cfa": {"enabled": False, "model": "", "estimator": "MLR", "ordered": [], "missing": "fiml", "std_lv": True, "modification_index_threshold": 10}, "validation": {"enabled": False, "split_method": "random", "train_fraction": 0.7, "stratify_by": None}}, "sections": [
            _section("items", "分析条目", "至少选择三个条目。", _field("items", "量表条目", "variables", required=True)),
            _section("efa", "探索性因子分析", "EFA 用于探索结构；因子数仍需研究者判断。", _field("efa.enabled", "运行 EFA", "boolean"), _field("efa.factors", "因子数", "integer", required=True, minimum=1, maximum=20, visible_when={"path": "efa.enabled", "equals": True}), _field("efa.extraction", "提取方法", "select", options=_options(("minres", "MINRES"), ("pa", "主轴因子"))), _field("efa.rotation", "旋转方法", "select", options=_options(("oblimin", "Oblimin"), ("varimax", "Varimax"), ("promax", "Promax"))), _field("efa.parallel_analysis", "执行平行分析", "boolean"), _field("efa.parallel_iterations", "平行分析迭代次数", "integer", minimum=20, maximum=1000), _field("efa.loading_cutoff", "载荷呈现阈值", "number", minimum=0, maximum=1, step=0.05)),
            _section("cfa", "验证性因子分析", "启用后必须提供明确 lavaan 模型语法。", _field("cfa.enabled", "运行 CFA", "boolean"), _field("cfa.model", "CFA 模型语法", "model-syntax", required=True, visible_when={"path": "cfa.enabled", "equals": True}), _field("cfa.estimator", "估计量", "select", options=_options(("MLR", "MLR"), ("WLSMV", "WLSMV"), ("ML", "ML"))), _field("cfa.ordered", "有序条目", "variables"), _field("cfa.missing", "缺失值处理", "select", options=_options(("fiml", "FIML"), ("pairwise", "成对删除"), ("listwise", "完整案例"))), _field("cfa.std_lv", "潜变量标准化", "boolean"), _field("cfa.modification_index_threshold", "修正指数审阅阈值", "number", minimum=0, maximum=100, step=1)),
            _section("validation", "样本内验证", "可选的训练/验证划分；不会替代外部验证。", _field("validation.enabled", "启用样本划分", "boolean"), _field("validation.split_method", "划分方法", "select", options=_options(("random", "随机"))), _field("validation.train_fraction", "训练集比例", "number", minimum=0.5, maximum=0.9, step=0.05), _field("validation.stratify_by", "分层变量", "variable")),
        ]},
    ),
    "mixed-effects": ModuleDefinition(
        "纵向与聚类", "线性或二分类混合效应模型，含随机截距/斜率设置。", "需明确重复测量层级、随机效应结构和个体特异解释。",
        {"defaults": {"family": "gaussian", "outcome": None, "event_level": None, "fixed_effects": [], "interactions": [], "categorical": [], "reference_levels": {}, "group": None, "random_intercept": True, "random_slopes": [], "correlated_random_effects": True, "time_variable": None, "reml": True, "optimizer": "bobyqa"}, "sections": [
            _section("model", "模型结构", "group 是受试者/中心等聚类变量。", _field("family", "结局分布", "select", options=_options(("gaussian", "连续（Gaussian）"), ("binomial", "二分类（Binomial）"))), _field("outcome", "结局变量", "variable", required=True), _field("event_level", "事件水平", "text", required=True, visible_when={"path": "family", "equals": "binomial"}), _field("fixed_effects", "固定效应", "variables", required=True), _field("group", "聚类 / 受试者 ID", "variable", required=True), _field("time_variable", "时间 / 访视变量", "variable"), _field("categorical", "分类固定效应", "variables"), REFERENCE_LEVELS),
            _section("random", "随机效应与收敛", "随机斜率需要足够的重复测量信息。", _field("random_intercept", "随机截距", "boolean"), _field("random_slopes", "随机斜率变量", "variables"), _field("correlated_random_effects", "随机效应相关", "boolean"), _field("interactions", "交互项", "edge-list", helper="每一行选择两个变量，形成交互项。"), _field("reml", "连续结局使用 REML", "boolean"), _field("optimizer", "优化器", "select", options=_options(("bobyqa", "bobyqa"), ("Nelder_Mead", "Nelder_Mead")))),
        ]},
    ),
    "missing-data": ModuleDefinition(
        "数据质量", "缺失模式审计与 MICE 多重插补配置。", "缺失机制不能由软件自动证明，需结合研究过程判断。",
        {"defaults": {"variables": [], "method": "audit", "imputations": 5, "iterations": 10, "minimum_complete_n": 20}, "sections": [
            _section("missing", "缺失值策略", "先指定纳入审计或插补模型的变量。", _field("variables", "分析变量", "variables", required=True), _field("method", "处理方法", "select", options=_options(("audit", "仅审计"), ("mice", "MICE 多重插补"))), _field("imputations", "插补数据集数", "integer", minimum=2, maximum=100, visible_when={"path": "method", "equals": "mice"}), _field("iterations", "迭代次数", "integer", minimum=2, maximum=200, visible_when={"path": "method", "equals": "mice"}), _field("minimum_complete_n", "最小完整案例数", "integer", minimum=10, maximum=100000)),
        ]},
    ),
    "generalized-regression": ModuleDefinition(
        "回归模型", "有序 Logistic、多分类 Logistic、Poisson 与负二项广义回归。", "分布族、参照类别与 offset 必须由研究问题而非编码习惯决定。",
        {"defaults": {"family": "ordinal", "outcome": None, "predictors": [], "categorical": [], "reference_levels": {}, "outcome_reference": None, "offset": None, "confidence_level": 0.95}, "sections": [
            _section("model", "结局与分布", "按结局尺度选择分布族。", _field("family", "模型族", "select", options=_options(("ordinal", "有序 Logistic"), ("multinomial", "多分类 Logistic"), ("poisson", "Poisson"), ("negative-binomial", "负二项"))), _field("outcome", "结局变量", "variable", required=True), _field("outcome_reference", "结局参照类别", "text"), _field("offset", "Offset 变量", "variable", helper="计数模型中的暴露时间等；可选。")),
            _section("predictors", "预测因子", "选择模型中需要调整的变量。", _field("predictors", "预测因子 / 协变量", "variables", required=True), _field("categorical", "分类变量", "variables"), REFERENCE_LEVELS, CONFIDENCE),
        ]},
    ),
    "survival": ModuleDefinition(
        "生存与风险", "Kaplan–Meier、log-rank、Cox 比例风险回归。", "必须明确时间起点、删失规则和事件编码。",
        {"defaults": {"time": None, "event": None, "event_level": None, "group": None, "predictors": [], "categorical": [], "reference_levels": {}, "confidence_level": 0.95}, "sections": [
            _section("outcome", "生存结局", "时间和事件变量均为必填。", _field("time", "随访时间", "variable", required=True), _field("event", "事件状态", "variable", required=True), _field("event_level", "事件水平", "text", required=True), _field("group", "KM 分组变量", "variable")),
            _section("cox", "Cox 调整模型", "可为空，仅运行 KM / log-rank；有预测因子时运行 Cox。", _field("predictors", "预测因子 / 协变量", "variables"), _field("categorical", "分类变量", "variables"), REFERENCE_LEVELS, CONFIDENCE),
        ]},
    ),
    "diagnostic-accuracy": ModuleDefinition(
        "诊断与预测", "ROC、AUC、阈值表现和 DeLong AUC 比较。", "同一数据集选择阈值并评估会导致乐观偏倚。",
        {"defaults": {"outcome": None, "event_level": None, "markers": [], "thresholds": {}, "direction": "auto", "confidence_level": 0.95}, "sections": [
            _section("diagnostic", "金标准与标志物", "标志物可多选；阈值可留空以报告数据驱动表现。", _field("outcome", "金标准 / 结局", "variable", required=True), _field("event_level", "阳性水平", "text", required=True), _field("markers", "标志物", "variables", required=True), _field("thresholds", "预先指定阈值", "threshold-map", helper="以标志物为键，输入固定数值阈值；可选。"), _field("direction", "判别方向", "select", options=_options(("auto", "自动"), ("<", "数值越低越阳性"), (">", "数值越高越阳性"))), CONFIDENCE),
        ]},
    ),
    "gee": ModuleDefinition(
        "纵向与聚类", "群体平均效应的 Gaussian、Binomial 或 Poisson GEE。", "GEE 与混合模型的效应解释不同；聚类数过少时需谨慎。",
        {"defaults": {"family": "gaussian", "outcome": None, "event_level": None, "id": None, "time": None, "predictors": [], "categorical": [], "reference_levels": {}, "correlation_structure": "exchangeable", "confidence_level": 0.95}, "sections": [
            _section("structure", "重复测量结构", "id 必填；time 可选但建议提供。", _field("family", "结局分布", "select", options=_options(("gaussian", "连续（Gaussian）"), ("binomial", "二分类（Binomial）"), ("poisson", "计数（Poisson）"))), _field("outcome", "结局变量", "variable", required=True), _field("event_level", "事件水平", "text", required=True, visible_when={"path": "family", "equals": "binomial"}), _field("id", "聚类 / 受试者 ID", "variable", required=True), _field("time", "时间 / 波次", "variable")),
            _section("model", "模型与工作相关", "相关结构是工作假设，应结合设计审阅。", _field("predictors", "预测因子", "variables", required=True), _field("categorical", "分类变量", "variables"), REFERENCE_LEVELS, _field("correlation_structure", "工作相关结构", "select", options=_options(("exchangeable", "可交换"), ("ar1", "AR(1)"), ("independence", "独立"), ("unstructured", "非结构化"))), CONFIDENCE),
        ]},
    ),
    "measurement-invariance": ModuleDefinition(
        "量表与测量", "跨组配置、载荷、截距和残差测量不变性检验。", "须有明确量表模型和有意义的比较分组。",
        {"defaults": {"items": [], "group": None, "model": "", "ordered": [], "estimator": "MLR", "missing": "fiml", "levels": ["configural", "metric", "scalar", "strict"]}, "sections": [
            _section("model", "测量模型", "项目、组别与 lavaan 语法均需明确。", _field("items", "量表条目", "variables", required=True), _field("group", "比较组变量", "variable", required=True), _field("model", "测量模型语法", "model-syntax", required=True), _field("ordered", "有序条目", "variables")),
            _section("invariance", "检验层级", "按需要选择不变性层级。", _field("estimator", "估计量", "select", options=_options(("MLR", "MLR"), ("WLSMV", "WLSMV"), ("ML", "ML"))), _field("missing", "缺失处理", "select", options=_options(("fiml", "FIML"), ("pairwise", "成对删除"), ("listwise", "完整案例"))), _field("levels", "不变性层级", "multiselect", required=True, options=_options(("configural", "配置"), ("metric", "载荷"), ("scalar", "截距"), ("strict", "残差")))),
        ]},
    ),
    "competing-risks": ModuleDefinition(
        "生存与风险", "累积发生函数、Gray 检验和 Fine–Gray 回归。", "目标事件、竞争事件与删失编码必须互斥且完整。",
        {"defaults": {"time": None, "status": None, "event_code": None, "censor_code": "0", "group": None, "covariates": [], "categorical": [], "confidence_level": 0.95}, "sections": [
            _section("events", "事件编码", "status 应含目标事件、竞争事件和删失编码。", _field("time", "随访时间", "variable", required=True), _field("status", "事件状态", "variable", required=True), _field("event_code", "目标事件编码", "text", required=True), _field("censor_code", "删失编码", "text", required=True), _field("group", "累积发生分组", "variable")),
            _section("model", "Fine–Gray 调整模型", "可为空，仅输出累积发生函数与 Gray 检验。", _field("covariates", "协变量", "variables"), _field("categorical", "分类协变量", "variables"), CONFIDENCE),
        ]},
    ),
    "propensity-score": ModuleDefinition(
        "因果设计", "IPTW 或 Overlap weighting、平衡诊断与加权效应估计。", "仅能平衡已测量且正确建模的基线混杂；需审阅共同支持。",
        {"defaults": {"treatment": None, "treated_level": None, "covariates": [], "categorical": [], "weight_type": "overlap", "estimand": "ATO", "outcome": None, "outcome_type": "continuous", "event_level": None, "confidence_level": 0.95}, "sections": [
            _section("treatment", "处理与目标人群", "处理变量必须为二分类，且明确被处理水平。", _field("treatment", "处理 / 暴露", "variable", required=True), _field("treated_level", "处理水平", "text", required=True), _field("weight_type", "权重类型", "select", options=_options(("overlap", "Overlap weighting"), ("iptw", "IPTW"))), _field("estimand", "目标效应量", "select", options=_options(("ATO", "ATO"), ("ATE", "ATE")))),
            _section("balance", "基线混杂", "仅纳入处理前的混杂因素。", _field("covariates", "基线协变量", "variables", required=True), _field("categorical", "分类协变量", "variables")),
            _section("outcome", "加权结局", "可选；留空时仅输出倾向评分和平衡结果。", _field("outcome", "结局变量", "variable"), _field("outcome_type", "结局类型", "select", options=_options(("continuous", "连续"), ("binary", "二分类"))), _field("event_level", "二分类事件水平", "text", visible_when={"path": "outcome_type", "equals": "binary"}), CONFIDENCE),
        ]},
    ),
    "sem": ModuleDefinition(
        "结构模型", "基于 lavaan 的结构方程模型、间接效应、拟合指标与 R²。", "模型方向与间接效应需要由理论和时间顺序支持。",
        {"defaults": {"model": "", "estimator": "MLR", "ordered": [], "missing": "fiml", "std_lv": True, "bootstrap_iterations": 0}, "sections": [
            _section("syntax", "结构模型语法", "请输入完整 lavaan 语法，例如 `latent =~ q1 + q2 + q3`。", _field("model", "SEM 模型语法", "model-syntax", required=True), _field("ordered", "有序观测变量", "variables")),
            _section("estimation", "估计与不确定性", "Bootstrap > 0 时用于 bootstrap 标准误与区间。", _field("estimator", "估计量", "select", options=_options(("MLR", "MLR"), ("WLSMV", "WLSMV"), ("ML", "ML"))), _field("missing", "缺失处理", "select", options=_options(("fiml", "FIML"), ("pairwise", "成对删除"), ("listwise", "完整案例"))), _field("std_lv", "标准化潜变量方差", "boolean"), _field("bootstrap_iterations", "Bootstrap 次数", "integer", minimum=0, maximum=5000)),
        ]},
    ),
    "network": ModuleDefinition(
        "网络分析", "正则化网络、中心性、桥接中心性和 bootstrap 稳定性。", "网络边不等价于因果关系；稳定性不足时不能过度解释核心节点。",
        {"defaults": {"nodes": [], "correlation": "spearman", "tuning": 0.5, "bootstrap_iterations": 100, "communities": {}}, "sections": [
            _section("network", "节点与估计", "至少选择三个节点；社区可选，用于桥接中心性。", _field("nodes", "网络节点", "variables", required=True), _field("correlation", "相关类型", "select", options=_options(("spearman", "Spearman"), ("pearson", "Pearson"))), _field("tuning", "正则化调节参数", "number", minimum=0, maximum=1, step=0.05), _field("bootstrap_iterations", "Bootstrap 次数", "integer", minimum=20, maximum=5000), _field("communities", "节点社区", "variable-map", helper="为每个社区命名并选择所属节点；可选。")),
        ]},
    ),
    "bayesian": ModuleDefinition(
        "网络分析", "贝叶斯网络结构学习、bootstrap 弧强度和方向约束。", "数据驱动网络结构不应替代临床或时间顺序知识。",
        {"defaults": {"nodes": [], "algorithm": "hc", "bootstrap_iterations": 100, "strength_threshold": 0.85, "whitelist": [], "blacklist": []}, "sections": [
            _section("structure", "节点与学习算法", "节点应为同一分析数据集中的变量。", _field("nodes", "网络节点", "variables", required=True), _field("algorithm", "结构学习算法", "select", options=_options(("hc", "Hill climbing"), ("tabu", "Tabu"))), _field("bootstrap_iterations", "Bootstrap 次数", "integer", minimum=20, maximum=5000), _field("strength_threshold", "弧强度阈值", "number", minimum=0, maximum=1, step=0.05)),
            _section("constraints", "方向约束", "每行是“起点 → 终点”；仅在有明确先验知识时使用。", _field("whitelist", "允许的弧", "edge-list"), _field("blacklist", "禁止的弧", "edge-list")),
        ]},
    ),
}


def _deep_merge(defaults: Mapping[str, Any], incoming: Mapping[str, Any], path: str = "") -> dict[str, Any]:
    """Merge only declared module parameters; reject silent YAML injection."""
    result = deepcopy(dict(defaults))
    for key, value in incoming.items():
        current_path = f"{path}.{key}" if path else str(key)
        if key not in result:
            raise ModuleFormError(f"{current_path} 不是当前统计模块支持的参数")
        # These parameter maps have researcher-defined keys (for example a
        # scale name or a categorical variable).  Their values are still
        # validated later by the declared specialised field type.
        if isinstance(result[key], dict) and key in {"reference_levels", "scales", "thresholds", "communities"}:
            if not isinstance(value, Mapping):
                raise ModuleFormError(f"{current_path} 必须是对象")
            result[key] = deepcopy(dict(value))
        elif isinstance(result[key], dict):
            if not isinstance(value, Mapping):
                raise ModuleFormError(f"{current_path} 必须是对象")
            result[key] = _deep_merge(result[key], value, current_path)
        else:
            result[key] = deepcopy(value)
    return result


def _value_at(payload: Mapping[str, Any], path: str) -> Any:
    current: Any = payload
    for part in path.split("."):
        if not isinstance(current, Mapping):
            return None
        current = current.get(part)
    return current


def _visible(field: Mapping[str, Any], parameters: Mapping[str, Any]) -> bool:
    rule = field.get("visible_when")
    return not isinstance(rule, Mapping) or _value_at(parameters, str(rule.get("path") or "")) == rule.get("equals")


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _template() -> dict[str, Any]:
    path = skill_root() / "templates" / "analysis_config.yml"
    if not path.is_file():
        raise RuntimeError(f"医学统计 skill 配置模板不可用：{path}")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise RuntimeError("医学统计 skill 配置模板格式无效")
    return loaded


def _registry_entries() -> dict[str, dict[str, Any]]:
    path = skill_root() / "modules" / "registry.yml"
    if not path.is_file():
        raise RuntimeError(f"医学统计 skill 模块注册表不可用：{path}")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    items = loaded.get("modules") if isinstance(loaded, Mapping) else []
    return {str(item["id"]): dict(item) for item in items or [] if isinstance(item, Mapping) and item.get("id")}


def _descriptor(module_id: str) -> dict[str, Any]:
    path = skill_root() / "modules" / module_id / "module.yml"
    if not path.is_file():
        raise RuntimeError(f"医学统计模块说明不可用：{module_id}")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise RuntimeError(f"医学统计模块说明格式无效：{module_id}")
    return loaded


def _public_module(module_id: str, entry: Mapping[str, Any], definition: ModuleDefinition) -> dict[str, Any]:
    descriptor = _descriptor(module_id)
    return {
        "id": module_id,
        "name_zh": str(descriptor.get("name_zh") or module_id),
        "version": str(descriptor.get("version") or ""),
        "status": str(descriptor.get("status") or entry.get("status") or "unknown"),
        "group": definition.group,
        "description": definition.description,
        "clinical_note": definition.clinical_note,
        "methods": [str(item) for item in descriptor.get("methods") or []],
        "required_config": [str(item) for item in descriptor.get("required_config") or []],
        "outputs": descriptor.get("outputs") or {},
        "analysis_input_contract": module_input_contract(module_id).model_dump(mode="json"),
        "form": deepcopy(definition.form),
    }


def module_catalog() -> list[dict[str, Any]]:
    registry = _registry_entries()
    unknown = set(registry) - set(MODULE_DEFINITIONS)
    if unknown:
        raise RuntimeError(f"尚未定义前端表单的 Skill 模块：{', '.join(sorted(unknown))}")
    missing = set(MODULE_DEFINITIONS) - set(registry)
    if missing:
        raise RuntimeError(f"模块表单未在 Skill 注册表中登记：{', '.join(sorted(missing))}")
    result = [_public_module(module_id, entry, MODULE_DEFINITIONS[module_id]) for module_id, entry in registry.items()]
    return sorted(result, key=lambda item: (int((_registry_entries()[item["id"]]).get("order") or 999), item["id"]))


def _module_by_id(module_id: str) -> dict[str, Any]:
    for item in module_catalog():
        if item["id"] == module_id:
            return item
    raise ModuleFormError(f"未知或不可用的统计模块：{module_id}")


def dataset_variable_summary(dataset: DatasetProfile) -> dict[str, Any]:
    return {
        "id": dataset.dataset_id,
        "rows": dataset.rows,
        "columns": dataset.columns,
        "variables": [
            {
                "name": item.name,
                "dtype": item.dtype,
                "semantic_type": item.semantic_type,
                "missing_rate": item.missing_rate,
                "possible_role": item.possible_role,
                "warnings": item.warnings,
            }
            for item in dataset.variables
        ],
        "suggestions": {
            "outcomes": dataset.candidate_outcomes,
            "exposures": dataset.candidate_exposures,
            "groups": dataset.candidate_groups,
            "covariates": dataset.candidate_covariates,
            "time": dataset.candidate_time_variables,
            "event": dataset.candidate_event_variables,
            "scale_items": dataset.scale_candidates,
        },
        "warnings": dataset.data_quality_warnings,
    }


def catalog_response(dataset: DatasetProfile | None = None) -> dict[str, Any]:
    response: dict[str, Any] = {"schema_version": CATALOG_SCHEMA_VERSION, "modules": module_catalog()}
    if dataset is not None:
        response["dataset"] = dataset_variable_summary(dataset)
    return response


def _string(value: Any, label: str, *, allow_empty: bool = True, maximum: int = 5000) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ModuleFormError(f"{label} 必须是文本")
    result = value.strip()
    if not result and not allow_empty:
        raise ModuleFormError(f"{label} 不能为空")
    if len(result) > maximum:
        raise ModuleFormError(f"{label} 超过允许长度")
    return result or None


def _string_list(value: Any, label: str, *, maximum: int = 200) -> list[str]:
    if value in (None, ""):
        return []
    if not isinstance(value, list) or len(value) > maximum:
        raise ModuleFormError(f"{label} 必须是最多 {maximum} 项的列表")
    result: list[str] = []
    for item in value:
        text = _string(item, label, allow_empty=False, maximum=255)
        if text and text not in result:
            result.append(text)
    return result


def _variable_name(value: Any, label: str, known: set[str], *, allow_empty: bool = True) -> str | None:
    result = _string(value, label, allow_empty=allow_empty, maximum=255)
    if result and result not in known:
        raise ModuleFormError(f"{label} 引用了当前数据集中不存在的变量：{result}")
    return result


def _variables(value: Any, label: str, known: set[str]) -> list[str]:
    result = _string_list(value, label)
    unknown = [item for item in result if item not in known]
    if unknown:
        raise ModuleFormError(f"{label} 引用了当前数据集中不存在的变量：{', '.join(unknown)}")
    return result


def _mapping(value: Any, label: str, known: set[str], kind: str) -> dict[str, Any]:
    if value in (None, ""):
        return {}
    if not isinstance(value, Mapping) or len(value) > 100:
        raise ModuleFormError(f"{label} 必须是对象")
    result: dict[str, Any] = {}
    for raw_key, raw_value in value.items():
        key = _string(raw_key, label, allow_empty=False, maximum=255)
        if kind == "reference-levels":
            if key not in known:
                raise ModuleFormError(f"{label} 引用了当前数据集中不存在的变量：{key}")
            result[key] = _string(raw_value, label, allow_empty=False, maximum=255)
        elif kind == "threshold-map":
            if key not in known:
                raise ModuleFormError(f"{label} 引用了当前数据集中不存在的变量：{key}")
            try:
                result[key] = float(raw_value)
            except (TypeError, ValueError) as exc:
                raise ModuleFormError(f"{label} 中 {key} 的阈值必须是数值") from exc
        elif kind in {"scale-map", "variable-map"}:
            result[key] = _variables(raw_value, label, known)
        else:
            raise ModuleFormError(f"不支持的结构化字段：{kind}")
    return result


def _edges(value: Any, label: str, known: set[str]) -> list[list[str]]:
    if value in (None, ""):
        return []
    if not isinstance(value, list) or len(value) > 200:
        raise ModuleFormError(f"{label} 必须是最多 200 条的变量对列表")
    result: list[list[str]] = []
    for edge in value:
        if not isinstance(edge, list) or len(edge) != 2:
            raise ModuleFormError(f"{label} 的每一条必须恰好包含两个变量")
        source = _variable_name(edge[0], label, known, allow_empty=False)
        target = _variable_name(edge[1], label, known, allow_empty=False)
        if source == target:
            raise ModuleFormError(f"{label} 不允许自环：{source}")
        pair = [source or "", target or ""]
        if pair not in result:
            result.append(pair)
    return result


def _coerce_field(value: Any, field: Mapping[str, Any], known: set[str]) -> Any:
    label, kind = str(field["label"]), str(field["kind"])
    if kind == "variable":
        return _variable_name(value, label, known)
    if kind == "variables":
        return _variables(value, label, known)
    if kind == "multiselect":
        allowed = {str(item["value"]) for item in field.get("options") or []}
        selected = _string_list(value, label)
        invalid = [item for item in selected if item not in allowed]
        if invalid:
            raise ModuleFormError(f"{label} 包含不支持的选项：{', '.join(invalid)}")
        return selected
    if kind == "select":
        text = _string(value, label)
        allowed = {str(item["value"]) for item in field.get("options") or []}
        if text is not None and text not in allowed:
            raise ModuleFormError(f"{label} 包含不支持的选项：{text}")
        return text
    if kind == "boolean":
        if not isinstance(value, bool):
            raise ModuleFormError(f"{label} 必须为是或否")
        return value
    if kind in {"integer", "number"}:
        if isinstance(value, bool):
            raise ModuleFormError(f"{label} 必须是数值")
        try:
            result = int(value) if kind == "integer" else float(value)
        except (TypeError, ValueError) as exc:
            raise ModuleFormError(f"{label} 必须是数值") from exc
        if kind == "integer" and isinstance(value, float) and not value.is_integer():
            raise ModuleFormError(f"{label} 必须是整数")
        if field.get("minimum") is not None and result < field["minimum"]:
            raise ModuleFormError(f"{label} 不得小于 {field['minimum']}")
        if field.get("maximum") is not None and result > field["maximum"]:
            raise ModuleFormError(f"{label} 不得大于 {field['maximum']}")
        return result
    if kind in {"text", "textarea", "model-syntax"}:
        return _string(value, label, maximum=20000 if kind == "model-syntax" else 5000)
    if kind in {"reference-levels", "threshold-map", "scale-map", "variable-map"}:
        return _mapping(value, label, known, kind)
    if kind == "edge-list":
        return _edges(value, label, known)
    raise ModuleFormError(f"未实现的表单字段类型：{kind}")


def _set_path(payload: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    target = payload
    for part in parts[:-1]:
        nested = target.get(part)
        if not isinstance(nested, dict):
            nested = {}
            target[part] = nested
        target = nested
    target[parts[-1]] = value


def _required_issues(module: Mapping[str, Any], parameters: Mapping[str, Any]) -> list[str]:
    issues: list[str] = []
    for section in module["form"].get("sections") or []:
        for field in section.get("fields") or []:
            if field.get("required") and _visible(field, parameters) and _empty(_value_at(parameters, str(field["path"]))):
                issues.append(f"{module['name_zh']}：请填写“{field['label']}”")
    module_id = str(module["id"])
    if module_id == "correlation" and len(parameters.get("variables") or []) < 2:
        issues.append("相关性分析：至少选择两个变量")
    if module_id in {"factor-analysis", "measurement-invariance", "network"} and len(parameters.get("items") or parameters.get("nodes") or []) < 3:
        issues.append(f"{module['name_zh']}：至少选择三个条目或节点")
    if module_id == "reliability-validity":
        scales = parameters.get("scales") or {}
        if not scales or any(len(items or []) < 3 for items in scales.values() if isinstance(items, list)):
            issues.append("信度与效度分析：每个量表至少需要三个条目")
    if module_id == "factor-analysis" and not bool(_value_at(parameters, "efa.enabled")) and not bool(_value_at(parameters, "cfa.enabled")):
        issues.append("因子分析：请至少启用 EFA 或 CFA")
    return list(dict.fromkeys(issues))


def _normalise_module_parameters(module_ids: list[str], submitted: Mapping[str, Any], known: set[str]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    if not isinstance(submitted, Mapping):
        raise ModuleFormError("module_parameters 必须是对象")
    unexpected = sorted(set(str(key) for key in submitted) - set(module_ids))
    if unexpected:
        raise ModuleFormError(f"存在未选择模块的参数：{', '.join(unexpected)}")
    normalised: dict[str, dict[str, Any]] = {}
    issues: list[str] = []
    for module_id in module_ids:
        module = _module_by_id(module_id)
        incoming = submitted.get(module_id) or {}
        if not isinstance(incoming, Mapping):
            raise ModuleFormError(f"{module['name_zh']} 的参数必须是对象")
        parameters = _deep_merge(module["form"]["defaults"], incoming)
        for section in module["form"].get("sections") or []:
            for field in section.get("fields") or []:
                path = str(field["path"])
                value = _value_at(parameters, path)
                if value is not None:
                    _set_path(parameters, path, _coerce_field(value, field, known))
        normalised[module_id] = parameters
        issues.extend(_required_issues(module, parameters))
    return normalised, list(dict.fromkeys(issues))


def _normalise_variables(submitted: Mapping[str, Any], known: set[str]) -> dict[str, Any]:
    if not isinstance(submitted, Mapping):
        raise ModuleFormError("variables 必须是对象")
    allowed = {"id", "primary_outcome", "secondary_outcomes", "exposures", "covariates", "categorical", "grouping", "time", "event", "reference_levels"}
    unknown = sorted(set(str(key) for key in submitted) - allowed)
    if unknown:
        raise ModuleFormError(f"variables 包含不支持的字段：{', '.join(unknown)}")
    return {
        "id": _variable_name(submitted.get("id"), "研究 ID", known),
        "primary_outcome": _variable_name(submitted.get("primary_outcome"), "主要结局", known),
        "secondary_outcomes": _variables(submitted.get("secondary_outcomes"), "次要结局", known),
        "exposures": _variables(submitted.get("exposures"), "暴露 / 主要自变量", known),
        "covariates": _variables(submitted.get("covariates"), "协变量", known),
        "categorical": _variables(submitted.get("categorical"), "分类变量", known),
        "grouping": _variables(submitted.get("grouping"), "分组变量", known),
        "time": _variable_name(submitted.get("time"), "时间变量", known),
        "event": _variable_name(submitted.get("event"), "事件变量", known),
        "reference_levels": _mapping(submitted.get("reference_levels"), "分类变量参照水平", known, "reference-levels"),
    }


def _normalise_research(submitted: Mapping[str, Any], fallback_question: str) -> dict[str, str]:
    if not isinstance(submitted, Mapping):
        raise ModuleFormError("research 必须是对象")
    allowed = {"title", "primary_question", "design", "primary_objective", "estimand_or_target", "background", "keywords"}
    unknown = sorted(set(str(key) for key in submitted) - allowed)
    if unknown:
        raise ModuleFormError(f"research 包含不支持的字段：{', '.join(unknown)}")
    question = _string(submitted.get("primary_question"), "主要研究问题", maximum=5000) or fallback_question
    if len(question.strip()) < 5:
        raise ModuleFormError("主要研究问题至少需要 5 个字符")
    return {
        "title": _string(submitted.get("title"), "研究标题", maximum=500) or question,
        "primary_question": question,
        "design": _string(submitted.get("design"), "研究设计", maximum=500) or "unknown",
        "primary_objective": _string(submitted.get("primary_objective"), "主要目标", maximum=2000) or "",
        "estimand_or_target": _string(submitted.get("estimand_or_target"), "目标效应量", maximum=2000) or "",
        "background": _string(submitted.get("background"), "研究背景", maximum=5000) or "",
        "keywords": _string_list(submitted.get("keywords"), "关键词", maximum=20),
    }


def _normalise_data_handling(submitted: Mapping[str, Any]) -> dict[str, str]:
    if not isinstance(submitted, Mapping):
        raise ModuleFormError("data_handling 必须是对象")
    allowed = {"missing_strategy", "multiple_testing_method", "family_definition", "duplicate_strategy", "outlier_strategy"}
    unknown = sorted(set(str(key) for key in submitted) - allowed)
    if unknown:
        raise ModuleFormError(f"data_handling 包含不支持的字段：{', '.join(unknown)}")
    missing = _string(submitted.get("missing_strategy"), "缺失值策略", maximum=120) or "undecided"
    multiple = _string(submitted.get("multiple_testing_method"), "多重检验校正", maximum=120) or "holm"
    if multiple not in {"holm", "bonferroni", "fdr", "none"}:
        raise ModuleFormError("多重检验校正仅支持 holm、bonferroni、fdr 或 none")
    return {
        "missing_strategy": missing,
        "multiple_testing_method": multiple,
        "family_definition": _string(submitted.get("family_definition"), "检验家族定义", maximum=1000) or "within_each_confirmed_analysis_family",
        "duplicate_strategy": _string(submitted.get("duplicate_strategy"), "重复记录策略", maximum=120) or "report_only",
        "outlier_strategy": _string(submitted.get("outlier_strategy"), "离群值策略", maximum=120) or "report_only",
    }


def normalise_form_submission(
    submission: Mapping[str, Any], *, dataset: DatasetProfile, fallback_question: str,
) -> tuple[dict[str, Any], list[str]]:
    module_ids = _string_list(submission.get("selected_modules"), "已选择统计模块", maximum=len(MODULE_DEFINITIONS))
    if not module_ids:
        raise ModuleFormError("至少选择一个统计模块")
    if len(module_ids) != len(set(module_ids)):
        raise ModuleFormError("统计模块不能重复选择")
    for module_id in module_ids:
        module = _module_by_id(module_id)
        if module["status"] != "ready":
            raise ModuleFormError(f"统计模块尚未就绪：{module['name_zh']}")
    known = {item.name for item in dataset.variables}
    variables = _normalise_variables(submission.get("variables") or {}, known)
    parameters, issues = _normalise_module_parameters(module_ids, submission.get("module_parameters") or {}, known)
    research = _normalise_research(submission.get("research") or {}, fallback_question)
    handling = _normalise_data_handling(submission.get("data_handling") or {})
    if handling["missing_strategy"] == "undecided":
        issues.append("请确认缺失值处理策略")
    return {
        "schema_version": FORM_SCHEMA_VERSION,
        "research": research,
        "variables": variables,
        "data_handling": handling,
        "selected_modules": module_ids,
        "module_parameters": parameters,
    }, list(dict.fromkeys(issues))


def _first_parameter(parameters: Mapping[str, Any], *keys: str) -> list[str]:
    for key in keys:
        value = parameters.get(key)
        if isinstance(value, str) and value:
            return [value]
        if isinstance(value, list):
            return [str(item) for item in value if item]
    return []


def analysis_plan_from_module_form(
    *, plan_id: str, project_id: str, dataset: DatasetProfile, form: Mapping[str, Any], completion_issues: list[str],
) -> AnalysisPlanDraft:
    variables = form["variables"]
    steps: list[AnalysisStep] = []
    for index, module_id in enumerate(form["selected_modules"], start=1):
        module = _module_by_id(module_id)
        parameters = form["module_parameters"][module_id]
        outcomes = _first_parameter(parameters, "outcome", "event", "status") or ([variables["primary_outcome"]] if variables.get("primary_outcome") else [])
        predictors = _first_parameter(parameters, "predictors", "fixed_effects", "covariates", "nodes")
        steps.append(AnalysisStep(
            step_id=f"module-{index}-{module_id}", method=module_id, purpose=str(module["description"]), outcome=outcomes,
            predictors=predictors, covariates=list(variables["covariates"]), parameters=parameters,
            assumptions=[str(module["clinical_note"])], diagnostics=[str(item) for item in (module["outputs"].get("tables") or [])],
        ))
    return AnalysisPlanDraft(
        plan_id=plan_id, project_id=project_id, research_question=form["research"]["primary_question"],
        study_design=form["research"]["design"], primary_outcomes=[variables["primary_outcome"]] if variables.get("primary_outcome") else [],
        exposures=list(variables["exposures"]), groups=list(variables["grouping"]), covariates=list(variables["covariates"]),
        analysis_steps=steps, missing_data_strategy=form["data_handling"]["missing_strategy"],
        multiple_testing_strategy=form["data_handling"]["multiple_testing_method"], decisions_required=completion_issues,
        warnings=["表单仅使用数据盘点中的聚合变量目录；执行前仍须完成确定性校验与人工确认。"], dataset_id=dataset.dataset_id, dataset_sha256=dataset.sha256,
    )


def build_skill_config(
    *, form: Mapping[str, Any], plan_id: str, dataset_path: Path, output_dir: Path,
) -> dict[str, Any]:
    """Build the Skill contract for the exact normalized file it will read.

    `DatasetRecord.content_sha256` deliberately fingerprints the user-uploaded
    source for provenance.  The Worker, however, always consumes the private
    normalized ``analysis.csv``.  The Skill's execution gate must therefore
    bind its precondition to the latter; comparing the two would reject every
    non-CSV upload before any analysis starts.
    """
    input_path = dataset_path.resolve()
    if not input_path.is_file():
        raise ModuleFormError("规范化分析输入不存在，无法创建可执行方案")
    digest = hashlib.sha256()
    with input_path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    execution_sha256 = digest.hexdigest()
    config = _template()
    config["schema_version"] = "1.1"
    config["status"] = "proposed"
    config["run"] = {**dict(config.get("run") or {}), "run_id": plan_id, "mode": "confirm", "output_dir": str(output_dir), "random_seed": 20260726}
    config["input"] = {**dict(config.get("input") or {}), "path": str(input_path), "dataset": "", "format": "auto", "encoding": "auto", "read_only": True, "expected_sha256": execution_sha256, "prepared_data_path": "01_数据整理/05_清洁分析数据.csv"}
    config["research"] = {**dict(config.get("research") or {}), **dict(form["research"])}
    values = form["variables"]
    config["variables"] = {
        **dict(config.get("variables") or {}), "id": values["id"],
        "outcomes": {"primary": values["primary_outcome"], "secondary": values["secondary_outcomes"]}, "exposures": values["exposures"], "covariates": values["covariates"],
        "categorical": values["categorical"], "grouping": values["grouping"], "time": values["time"], "event": values["event"], "reference_levels": values["reference_levels"], "labels": {}, "units": {},
    }
    handling = form["data_handling"]
    config["data_handling"] = {**dict(config.get("data_handling") or {}), "missing_strategy": handling["missing_strategy"], "duplicate_strategy": handling["duplicate_strategy"], "outlier_strategy": handling["outlier_strategy"], "multiple_testing": {"method": handling["multiple_testing_method"], "family_definition": handling["family_definition"]}}
    analysis = dict(config.get("analysis") or {})
    analysis["modules"] = list(form["selected_modules"])
    analysis["methods"] = []
    all_parameters = dict(analysis.get("parameters") or {})
    all_parameters.update(deepcopy(form["module_parameters"]))
    analysis["parameters"] = all_parameters
    config["analysis"] = analysis
    config["runtime"] = {**dict(config.get("runtime") or {}), "language": "R", "auto_install_missing_packages": False, "auto_install_missing_python_packages": False}
    config["decisions_required"] = []
    config["approval"] = {"confirmed": False, "confirmed_by": "", "confirmed_at": "", "plan_sha256": "", "notes": ""}
    return config
