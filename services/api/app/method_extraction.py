"""Section-routed, evidence-linked extraction for long research papers.

The extractors are conservative rules with plugin hooks.  They never make a
negative claim from an unsearched whole document: absent values stay
``unknown`` and carry the coverage scope used for extraction.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Iterable
from typing import Any, Protocol

from app.method_fields import extract_fields
from app.contracts import MethodField, MethodProfile, StatisticalMethod


EXTRACTOR_VERSION = "method-extractor/v3"
COMMON_FIELDS = (
    "study_design", "sample_size", "population", "outcomes", "exposures", "covariates",
    "preprocessing", "missing_data", "descriptive_analysis", "statistical_methods",
    "sensitivity_analysis", "software", "significance_standard", "reporting_limitations",
)


def extraction_cache_key(*, parse_version_id: str, prompt_version: str, model_route: str, contract_version: str = "method-profile/v2") -> str:
    raw = json.dumps({
        "parse_version_id": parse_version_id, "extractor_version": EXTRACTOR_VERSION,
        "prompt_version": prompt_version, "model_route": model_route, "contract_version": contract_version,
    }, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _hits(chunks: Iterable[dict[str, Any]], pattern: str) -> list[dict[str, Any]]:
    compiled = re.compile(pattern, re.IGNORECASE)
    return [chunk for chunk in chunks if compiled.search(str(chunk.get("text") or ""))]


def _field(field: str, value: Any | None, hits: list[dict[str, Any]], *, scope: dict[str, Any], warning: str | None = None) -> MethodField:
    refs = list(dict.fromkeys(str(item.get("id")) for item in hits if item.get("id")))
    return MethodField(
        field=field, value=value,
        status="reported" if value not in (None, "", []) and refs else "unknown",
        confidence=0.85 if value not in (None, "", []) and refs else 0.0,
        evidence_refs=refs, scope=scope, warning=warning,
    )


def _first_value(chunks: list[dict[str, Any]], pattern: str, group: int = 1) -> tuple[str | None, list[dict[str, Any]]]:
    hits = _hits(chunks, pattern)
    for chunk in hits:
        match = re.search(pattern, str(chunk.get("text") or ""), re.IGNORECASE)
        if match:
            value = match.group(group) or next((v for v in match.groups() if v), None)
            if value:
                return value.strip(), [chunk]
    return None, hits


class MethodExtractorPlugin(Protocol):
    plugin_id: str

    def extract(self, chunks: list[dict[str, Any]], scope: dict[str, Any]) -> tuple[list[MethodField], list[StatisticalMethod]]: ...


class NetworkMethodPlugin:
    """Optional precision enhancer for network-analysis papers, not a router."""

    plugin_id = "network"

    def extract(self, chunks: list[dict[str, Any]], scope: dict[str, Any]) -> tuple[list[MethodField], list[StatisticalMethod]]:
        anchor = _hits(chunks, r"network\s+analysis|network model|网络分析|图模型|EBIC|GLASSO")
        if not anchor:
            return [], []
        fields: list[MethodField] = []
        methods: list[StatisticalMethod] = []
        correlation, corr_hits = _first_value(chunks, r"\b(Spearman|Pearson|Kendall)\b|(?:相关(?:类型|系数)?[：:]?\s*)(Spearman|Pearson|Kendall)")
        if correlation is None:
            for chunk in corr_hits:
                match = re.search(r"(Spearman|Pearson|Kendall)", str(chunk.get("text") or ""), re.IGNORECASE)
                if match:
                    correlation = match.group(1)
                    break
        tuning, tuning_hits = _first_value(chunks, r"(?:gamma|γ|tuning(?: parameter)?)\s*[=:]\s*([0-9]+(?:\.[0-9]+)?)")
        boots, bootstrap_hits = _first_value(chunks, r"(?:bootstrap|bootstrapping|nBoots)\s*[=:]?\s*([0-9][0-9, ]{1,8})")
        package_hits = _hits(chunks, r"\b(qgraph|bootnet|EGAnet|networktools)\b")
        packages = sorted({match.group(1) for chunk in package_hits for match in re.finditer(r"\b(qgraph|bootnet|EGAnet|networktools)\b", str(chunk.get("text") or ""), re.IGNORECASE)})
        fields.extend([
            _field("network.correlation", correlation, corr_hits, scope=scope),
            _field("network.tuning", tuning, tuning_hits, scope=scope),
            _field("network.bootstrap_iterations", boots.replace(",", "") if boots else None, bootstrap_hits, scope=scope),
            _field("network.packages", packages, package_hits, scope=scope),
        ])
        methods.append(StatisticalMethod(
            method="network", purpose="论文报告的网络分析", assumptions=["网络边不等于因果关系"],
            diagnostics=["Bootstrap 稳定性/准确性需按论文报告核实"], packages=packages,
            evidence_refs=list(dict.fromkeys(str(item.get("id")) for item in anchor if item.get("id"))), evidence_type="extracted",
        ))
        return fields, methods


PLUGINS: tuple[MethodExtractorPlugin, ...] = (NetworkMethodPlugin(),)


def extract_method_profile(
    *, resource_id: str, parse_version_id: str, chunks: list[dict[str, Any]], method_regions: list[dict[str, Any]],
    prompt_version: str = "methodology_agent/v1", model_route: str = "deterministic_section_router",
) -> MethodProfile:
    """Map high-quality method regions, then reduce them into a typed profile."""
    region_ids = [str(item.get("id")) for item in method_regions if item.get("id")]
    region_chunk_ids = {
        str(chunk_id) for region in method_regions if int(region.get("quality_score") or 0) >= 55
        for chunk_id in (region.get("chunk_ids") or [])
    }
    method_chunks = [
        chunk for chunk in chunks
        if int(chunk.get("chunk_level") or 3) == 3 and str(chunk.get("id")) in region_chunk_ids
    ]
    if not method_chunks:
        method_chunks = [
            chunk for chunk in chunks if int(chunk.get("chunk_level") or 3) == 3
            and re.search(r"methods?|statistical|analysis|方法|统计", str(chunk.get("section") or ""), re.IGNORECASE)
        ]
    if not method_chunks:
        # Plain-text notes and some PDF loaders do not preserve heading lines;
        # still constrain fallback to chunks explicitly containing a methods
        # cue rather than treating the whole paper as a Methods section.
        method_chunks = [
            chunk for chunk in chunks if int(chunk.get("chunk_level") or 3) == 3
            and re.search(r"\bmethods?\b|statistical\s+analysis|方法|统计", str(chunk.get("text") or ""), re.IGNORECASE)
        ]
    scope = {
        "source": "methods", "review_status": "needs_review",
        "parse_version_id": parse_version_id, "method_region_ids": region_ids,
        "chunk_count": len(method_chunks), "coverage": "method_regions" if region_chunk_ids else "section_fallback",
    }
    design, design_hits = _first_value(method_chunks, r"\b(retrospective\s+cohort|prospective\s+cohort|cross[ -]?sectional|case[ -]?control|randomi[sz]ed(?:[- ,]+(?:controlled|clinical|parallel|cluster|double[- ]blind|placebo[- ]controlled)){0,4}(?: trial)?)\b|(回顾性队列|前瞻性队列|横断面|病例对照|随机对照)")
    # A group size, an exclusion count and a total sample are not interchangeable.
    sizes: dict[int, list[dict[str, Any]]] = defaultdict(list)
    sample_pattern = re.compile(
        r"(?:\bn\s*=\s*|included\s+|enrolled\s+|纳入\s*)"
        r"(\d{1,3}(?:[,\u00a0\u2009\u202f ]\d{3})+|\d{2,8})(?!\d|[,\u00a0\u2009\u202f ]\d{3}|\.\d)", re.I)
    for chunk in method_chunks:
        text = str(chunk["text"])
        for match in sample_pattern.finditer(text):
            if re.match(r"\s*(?:%|years?|months?|days?|岁|年|个月|天|次)", text[match.end():], re.I):
                continue
            sizes[int(re.sub(r"\D", "", match[1]))].append(chunk)
    sample_size = next(iter(sizes)) if len(sizes) == 1 else None
    sample_hits = [chunk for group in sizes.values() for chunk in group]
    missing, missing_hits = _first_value(method_chunks, r"(multiple\s+imputation|mode imputation|complete[ -]?case|listwise deletion|多重插补|完整案例|删除缺失)")
    alpha, alpha_hits = _first_value(method_chunks, r"(?:alpha|α|significance level|显著性水平)\s*(?:=|<|≤)?\s*(0?\.0[0-9]+)")
    software_hits = _hits(method_chunks, r"\b(R|SPSS|SAS|Stata|Python)\b")
    software = sorted({match.group(1) for chunk in software_hits for match in re.finditer(r"\b(R|SPSS|SAS|Stata|Python)\b", str(chunk.get("text") or ""), re.IGNORECASE)})
    method_patterns = {
        "gee": r"generalized estimating equations?|generalised estimating equations?|广义估计方程",
        "log-binomial": r"log[- ]binomial regression",
        "logistic-regression": r"logistic\s+regression|Logistic 回归",
        "linear-regression": r"linear\s+regression|multiple\s+regression|线性回归|多元回归",
        "survival": r"\bproportional[- ]hazards? (?:cox )?(?:model|regression)|cox\s+(?:proportional hazards?|survival model|model|regression)|kaplan.?meier|生存分析|Cox 回归",
        "mixed-effects": r"mixed.?effects|混合效应",
        "group-comparison": r"\bt[- ]?tests?\b|ANOVA|Mann.?Whitney|Kruskal.?Wallis|方差分析|秩和检验",
        "missing-data": r"multiple\s+imputation|mode imputation|多重插补|众数插补",
        "factor-analysis": r"exploratory factor|confirmatory factor|EFA|CFA|因子分析",
    }
    methods: list[StatisticalMethod] = []
    sample_field = _field("sample_size", sample_size, sample_hits, scope=scope)
    if len(sizes) > 1:
        sample_field.status = "conflicted"
        sample_field.value = list(sizes)
        sample_field.warning = "多个样本数可能来自不同筛选阶段、组别或分析集，请核对。"
        sample_field.scope = {**scope, "candidate_evidence": {
            str(size): list(dict.fromkeys(c["id"] for c in rows if c.get("id")))
            for size, rows in sizes.items()}}
    fields: list[MethodField] = [
        _field("study_design", design, design_hits, scope=scope),
        sample_field,
        _field("missing_data", missing, missing_hits, scope=scope),
        _field("software", software, software_hits, scope=scope),
        _field("significance_standard", f"alpha={alpha}" if alpha else None, alpha_hits, scope=scope),
    ]
    for module_id, pattern in method_patterns.items():
        hits = _hits(method_chunks, pattern)
        if hits:
            refs = list(dict.fromkeys(str(item.get("id")) for item in hits if item.get("id")))
            methods.append(StatisticalMethod(method=module_id, purpose="论文报告的统计方法", evidence_refs=refs, evidence_type="extracted"))
    added, variables, values = extract_fields(chunks, method_chunks, scope, _field)
    fields.extend(added)
    # Only bind roles to a single unambiguous analysis, never to every model in a paper.
    analyses = [m for m in methods if m.method != "missing-data"]
    if len(analyses) == 1 and values.get("outcomes") and values.get("exposures"):
        analysis = analyses[0]
        analysis.outcome = values["outcomes"]
        analysis.predictors = values["exposures"]
        analysis.covariates = values.get("covariates", [])
        analysis.evidence_refs = list(dict.fromkeys(analysis.evidence_refs + [ref for v in variables for ref in v.evidence_refs]))
    for plugin in PLUGINS:
        plugin_fields, plugin_methods = plugin.extract(method_chunks, scope)
        fields.extend(plugin_fields)
        methods.extend(plugin_methods)
    methods = list({item.method: item for item in methods}.values())
    method_refs = list(dict.fromkeys(ref for item in methods for ref in item.evidence_refs))
    fields.append(_field("statistical_methods", [item.method for item in methods], [chunk for chunk in method_chunks if str(chunk.get("id")) in method_refs], scope=scope))
    # Explicit unknown fields prevent an empty profile from masquerading as a
    # complete extraction result.
    known = {item.field for item in fields}
    for field_name in COMMON_FIELDS:
        if field_name not in known:
            fields.append(_field(field_name, None, [], scope=scope, warning="当前已解析的方法章节范围内未发现直接报告"))
    unknown = [item.field for item in fields if item.status != "reported"]
    status = "completed" if method_chunks and methods and not unknown else "partial"
    cache_key = extraction_cache_key(parse_version_id=parse_version_id, prompt_version=prompt_version, model_route=model_route)
    return MethodProfile(
        profile_id=resource_id, document_id=resource_id, study_design=design, sample_size=sample_size,
        variables=variables, primary_outcomes=values.get("outcomes", []),
        population=(values.get("population") or [None])[0], preprocessing=values.get("preprocessing", []),
        descriptive_analysis=values.get("descriptive_analysis", []), sensitivity_analysis=values.get("sensitivity_analysis", []),
        missing_data_strategy=missing, statistical_methods=methods,
        evidence_refs=list(dict.fromkeys(ref for field in fields for ref in field.evidence_refs)),
        inferred_information=[f"{item.field}：{item.value}" for item in fields if item.status in {"inferred","conflicted"}],
        confidence=round(sum(item.confidence for item in fields) / len(fields), 2) if fields else 0.0,
        unavailable_information=[f"{item.field}：当前已解析的方法章节范围内未发现直接报告" for item in fields if item.status == "unknown"],
        parse_version_id=parse_version_id, extractor_version=EXTRACTOR_VERSION, prompt_version=prompt_version,
        model_route=model_route, cache_key=cache_key, extraction_status=status, fields=fields,
        method_region_ids=region_ids,
    )


def reduce_field_consensus(profiles: list[MethodProfile]) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Produce a field-level consensus/conflict matrix from evidence-backed values."""
    grouped: dict[str, list[tuple[str, MethodField]]] = defaultdict(list)
    for profile in profiles:
        for field in profile.fields:
            grouped[field.field].append((profile.document_id, field))
    consensus: dict[str, dict[str, Any]] = {}
    conflicts: list[dict[str, Any]] = []
    for name, values in grouped.items():
        reported = [(doc_id, field) for doc_id, field in values if field.status == "reported"]
        normalised = {json.dumps(field.value, ensure_ascii=False, sort_keys=True) for _, field in reported}
        if not reported:
            consensus[name] = {"status": "unknown", "value": None, "document_ids": [doc_id for doc_id, _ in values]}
        elif len(normalised) == 1 and len(reported) == len(profiles):
            consensus[name] = {"status": "consensus", "value": reported[0][1].value, "document_ids": [doc_id for doc_id, _ in reported]}
        elif len(normalised) > 1:
            matrix = [{"document_id": doc_id, "value": field.value, "evidence_refs": field.evidence_refs} for doc_id, field in reported]
            consensus[name] = {"status": "conflicted", "value": None, "document_ids": [doc_id for doc_id, _ in reported]}
            conflicts.append({"field": name, "values": matrix})
        else:
            consensus[name] = {"status": "partial", "value": reported[0][1].value, "document_ids": [doc_id for doc_id, _ in reported]}
    return consensus, conflicts
