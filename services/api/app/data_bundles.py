"""Reference-only contracts and deterministic audits for multi-file research data.

This module intentionally never returns a row, identifier, or join result.  It
may inspect normalized private CSV files transiently to calculate counts and
coverage.  The Worker repeats the same audit before a bundled execution.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Iterable, Mapping
from uuid import uuid4

from app.contracts import (
    BundleLinkAudit,
    BundleValidationReport,
    DataBundleLink,
    DataBundleMember,
    DatasetProfile,
    VariableConcept,
)


class DataBundleError(ValueError):
    """A reviewable malformed bundle; this is never silently corrected."""


def canonical_bundle_sha256(
    *, members: Iterable[DataBundleMember], links: Iterable[DataBundleLink], concepts: Iterable[VariableConcept],
) -> str:
    # ORM reads use stable semantic ordering (members by ordinal, concepts by
    # name). Do the same here so an audit is bound to the exact declaration,
    # not to incidental HTTP array order or database insertion order.
    member_payload = [item.model_dump(mode="json") for item in members]
    link_payload = [item.model_dump(mode="json") for item in links]
    concept_payload = [item.model_dump(mode="json") for item in concepts]
    member_payload.sort(key=lambda item: (int(item.get("ordinal") or 0), str(item.get("dataset_id") or "")))
    link_payload.sort(key=lambda item: (str(item.get("link_id") or ""), str(item.get("left_dataset_id") or ""), str(item.get("right_dataset_id") or "")))
    concept_payload.sort(key=lambda item: (str(item.get("name") or "").casefold(), str(item.get("concept_id") or "")))
    payload = {
        "members": member_payload,
        "links": link_payload,
        "variable_concepts": concept_payload,
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _profile_columns(profile: DatasetProfile) -> set[str]:
    return {item.name for item in profile.variables if item.name}


def validate_bundle_structure(
    *, members: list[DataBundleMember], links: list[DataBundleLink], concepts: list[VariableConcept],
    profiles: Mapping[str, DatasetProfile],
) -> None:
    """Validate only declared metadata; no source data is read in this step."""
    if not members:
        raise DataBundleError("数据包至少需要一个数据集成员")
    member_ids = [item.dataset_id for item in members]
    if len(set(member_ids)) != len(member_ids):
        raise DataBundleError("同一数据集不能在一个数据包中重复出现")
    if "primary_analysis" not in {item.role for item in members}:
        raise DataBundleError("数据包必须指定一个 primary_analysis 主分析数据集")
    if any(item.dataset_id not in profiles for item in members):
        raise DataBundleError("数据包成员不属于当前项目或尚未完成安全盘点")
    known = set(member_ids)
    link_pairs: set[tuple[str, str, str, str]] = set()
    for link in links:
        if link.left_dataset_id == link.right_dataset_id:
            raise DataBundleError("同一数据集不能作为跨文件连接的两端")
        if link.left_dataset_id not in known or link.right_dataset_id not in known:
            raise DataBundleError("连接关系只能引用数据包中的数据集成员")
        if link.left_key not in _profile_columns(profiles[link.left_dataset_id]):
            raise DataBundleError(f"连接键 {link.left_key} 不存在于左侧数据集")
        if link.right_key not in _profile_columns(profiles[link.right_dataset_id]):
            raise DataBundleError(f"连接键 {link.right_key} 不存在于右侧数据集")
        pair = (link.left_dataset_id, link.right_dataset_id, link.left_key, link.right_key)
        if pair in link_pairs:
            raise DataBundleError("同一连接关系不能重复声明")
        link_pairs.add(pair)
    names: set[str] = set()
    for concept in concepts:
        normalized = concept.name.strip().casefold()
        if not normalized:
            raise DataBundleError("变量概念名称不能为空")
        if normalized in names:
            raise DataBundleError("同一数据包中的变量概念名称不能重复")
        names.add(normalized)
        if not concept.bindings:
            raise DataBundleError(f"变量概念“{concept.name}”至少需要一个字段映射")
        for binding in concept.bindings:
            if binding.dataset_id not in known:
                raise DataBundleError(f"变量概念“{concept.name}”引用了非成员数据集")
            if binding.column not in _profile_columns(profiles[binding.dataset_id]):
                raise DataBundleError(f"变量概念“{concept.name}”引用了不存在的字段 {binding.column}")


def _key_counts(path: Path, key: str, *, project_id: str) -> tuple[int, int, Counter[str]]:
    """Build ephemeral, salted key counts; no clear-text key leaves this function."""
    if not path.is_file():
        raise DataBundleError("数据包成员的规范化文件不存在；请重新上传该数据集")
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or key not in reader.fieldnames:
                raise DataBundleError(f"连接键 {key} 不存在于规范化数据集")
            rows = 0
            hashes: Counter[str] = Counter()
            for row in reader:
                rows += 1
                value = (row.get(key) or "").strip()
                if value:
                    # Project salt prevents a reusable global identifier index.
                    digest = hashlib.sha256(f"{project_id}\x1f{value}".encode("utf-8")).hexdigest()
                    hashes[digest] += 1
    except (OSError, UnicodeError, csv.Error) as exc:
        raise DataBundleError("无法安全读取数据包成员的规范化数据") from exc
    return rows, sum(hashes.values()), hashes


def _audit_link(
    *, link: DataBundleLink, paths: Mapping[str, Path], project_id: str,
) -> BundleLinkAudit:
    left_rows, left_nonempty, left_counts = _key_counts(paths[link.left_dataset_id], link.left_key, project_id=project_id)
    right_rows, right_nonempty, right_counts = _key_counts(paths[link.right_dataset_id], link.right_key, project_id=project_id)
    common = set(left_counts).intersection(right_counts)
    left_matched = sum(left_counts[item] for item in common)
    right_matched = sum(right_counts[item] for item in common)
    left_duplicates = sum(max(0, count - 1) for count in left_counts.values())
    right_duplicates = sum(max(0, count - 1) for count in right_counts.values())
    warnings: list[str] = []
    cardinality_valid = True
    if link.cardinality == "one_to_one" and (left_duplicates or right_duplicates):
        cardinality_valid = False
        warnings.append("声明为一对一，但至少一侧连接键存在重复；必须人工修订连接关系")
    if link.cardinality == "one_to_many" and left_duplicates:
        cardinality_valid = False
        warnings.append("声明为一对多，但左侧连接键存在重复")
    if link.cardinality == "many_to_one" and right_duplicates:
        cardinality_valid = False
        warnings.append("声明为多对一，但右侧连接键存在重复")
    left_coverage = round(left_matched / left_nonempty, 4) if left_nonempty else 0.0
    right_coverage = round(right_matched / right_nonempty, 4) if right_nonempty else 0.0
    if not left_nonempty or not right_nonempty:
        warnings.append("至少一侧没有可用的非空连接键")
    elif left_coverage < 0.95 or right_coverage < 0.95:
        warnings.append("连接覆盖率低于 95%；必须确认缺失记录和目标人群定义")
    return BundleLinkAudit(
        link_id=link.link_id, left_dataset_id=link.left_dataset_id, right_dataset_id=link.right_dataset_id,
        left_rows=left_rows, right_rows=right_rows, left_nonempty_keys=left_nonempty, right_nonempty_keys=right_nonempty,
        left_duplicate_keys=left_duplicates, right_duplicate_keys=right_duplicates,
        matched_rows=min(left_matched, right_matched), left_coverage_rate=left_coverage,
        right_coverage_rate=right_coverage, cardinality_valid=cardinality_valid, warnings=warnings,
    )


def audit_data_bundle(
    *, data_bundle_id: str, project_id: str, members: list[DataBundleMember], links: list[DataBundleLink],
    concepts: list[VariableConcept], profiles: Mapping[str, DatasetProfile], paths: Mapping[str, Path],
    report_id: str | None = None,
) -> BundleValidationReport:
    """Return only aggregate join audit metadata for explicit human review."""
    validate_bundle_structure(members=members, links=links, concepts=concepts, profiles=profiles)
    audits = [_audit_link(link=link, paths=paths, project_id=project_id) for link in links]
    warnings = [warning for audit in audits for warning in audit.warnings]
    decisions = ["请确认数据包成员角色、字段映射、时间对齐、连接类型和目标分析人群"]
    if not links and len(members) > 1:
        decisions.append("多个数据集尚未声明连接关系；仅可作为并行输入，不能假定可合并")
    if any(not item.cardinality_valid for item in audits):
        decisions.append("至少一个连接关系的基数不符合声明；请修订后重新验证")
    if any(item.left_coverage_rate < 0.95 or item.right_coverage_rate < 0.95 for item in audits):
        decisions.append("连接覆盖率不足；请确认丢失记录是否符合研究设计")
    input_sha = canonical_bundle_sha256(members=members, links=links, concepts=concepts)
    return BundleValidationReport(
        report_id=report_id or str(uuid4()), data_bundle_id=data_bundle_id, project_id=project_id,
        member_count=len(members), links=audits, warnings=list(dict.fromkeys(warnings)),
        decisions_required=list(dict.fromkeys(decisions)), input_sha256=input_sha,
    )
