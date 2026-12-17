"""Assertion-level verification without duplicating private source text."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any
from uuid import uuid4

from sqlalchemy import delete, select

from app.contracts import AssertionEvidenceLink, EvidenceAssertion, MethodProfile
from app.database import AssertionEvidenceLinkRecord, ChunkRecord, EvidenceAssertionRecord


FIELD_PATTERNS = {
    "study_design": r"retrospective|prospective|cross[ -]?sectional|case[ -]?control|randomi[sz]ed|回顾性|前瞻性|横断面|病例对照|随机",
    "sample_size": r"\bn\s*=\s*\d+|included\s+\d+|enrolled\s+\d+|纳入\s*\d+",
    "missing_data": r"imputation|complete[ -]?case|listwise|多重插补|完整案例|删除缺失",
    "software": r"\bR\b|SPSS|SAS|Stata|Python",
    "significance_standard": r"(?:alpha|α|significance level|显著性水平)\s*(?:=|<|≤)?\s*0?\.0\d+",
    "outcomes": r"outcome|endpoint|结局",
    "exposures": r"exposure|treatment|干预|暴露",
    "covariates": r"covariate|adjusted for|协变量|调整",
    "preprocessing": r"standardi[sz]|transform|normaliz|标准化|转换",
    "sensitivity_analysis": r"sensitivity|subgroup|敏感性|亚组",
    "reporting_limitations": r"limitation|limitations|局限",
    "statistical_methods": r"regression|analysis|test|模型|回归|检验|分析",
}


def _id() -> str:
    return str(uuid4())


def _statement(field: str, value: Any | None, status: str) -> tuple[str, str]:
    if status == "conflicted":
        return "inferred", f"{field} 有多个候选值，需按分析范围核对"
    if status == "reported":
        return "reported", f"论文在当前已解析范围内报告了 {field}：{value}"
    return "negative", f"当前已解析且覆盖的方法章节范围内未发现 {field} 的直接报告"


def _link(chunk: ChunkRecord, *, stance: str, verifier: str) -> AssertionEvidenceLink:
    return AssertionEvidenceLink(
        chunk_id=chunk.id, resource_id=chunk.resource_id, page=chunk.page_start, section=chunk.section,
        stance=stance, verifier_result=verifier,
    )


def build_assertions(profile: MethodProfile, chunks: Iterable[ChunkRecord]) -> list[EvidenceAssertion]:
    """Derive field assertions and run one bounded counter-search for negatives."""
    by_id = {item.id: item for item in chunks}
    all_chunks = [c for c in by_id.values() if c.chunk_level == 3] or list(by_id.values())
    assertions: list[EvidenceAssertion] = []
    for field in profile.fields:
        assertion_type, statement = _statement(field.field, field.value, field.status)
        links = [_link(by_id[ref], stance="supports", verifier="rule_match") for ref in field.evidence_refs if ref in by_id]
        status = "supported" if field.status == "reported" and links else "insufficient"
        confidence = field.confidence if status == "supported" else 0.0
        # A negative/unknown conclusion is provisional. Search the current
        # active parse scope for counterevidence exactly once and attach it.
        if assertion_type == "negative":
            pattern = FIELD_PATTERNS.get(field.field, re.escape(field.field.replace(".", " ")))
            counter = [item for item in all_chunks if re.search(pattern, item.text or "", re.IGNORECASE)]
            if field.status in {"conflicted", "inferred"}:
                counter = [by_id[ref] for ref in field.evidence_refs if ref in by_id]
            if counter:
                links = [_link(item, stance="contradicts", verifier="counter_search") for item in counter[:12]]
                status, confidence = "contradicted", 0.0
                if field.status in {"conflicted", "inferred"}:
                    statement = f"尚不能认定论文未报告 {field.field}，方法区外存在待审阅候选值"
            else:
                status, confidence = "insufficient", 0.25
        assertions.append(EvidenceAssertion(
            assertion_id=_id(), project_id="", resource_id=profile.document_id,
            parse_version_id=profile.parse_version_id, statement=statement, assertion_type=assertion_type,
            subject_field=field.field, status=status, confidence=confidence,
            scope=field.scope, evidence_links=links,
        ))
    return assertions


def persist_assertions(session, *, project_id: str, profile: MethodProfile, chunks: Iterable[ChunkRecord]) -> list[EvidenceAssertion]:
    """Replace current parse-version verdicts while retaining other versions' audit."""
    assertions = build_assertions(profile, chunks)
    for assertion in assertions:
        assertion.project_id = project_id
    # The profile is immutable for a specific cache key. Rebuilding it replaces
    # only its same parse-version/field verdicts, never assertions for older
    # resource parse versions.
    previous = list(session.scalars(select(EvidenceAssertionRecord).where(
        EvidenceAssertionRecord.project_id == project_id,
        EvidenceAssertionRecord.resource_id == profile.document_id,
        EvidenceAssertionRecord.parse_version_id == profile.parse_version_id,
    )))
    if previous:
        session.execute(delete(AssertionEvidenceLinkRecord).where(
            AssertionEvidenceLinkRecord.assertion_id.in_([item.id for item in previous])
        ))
        session.execute(delete(EvidenceAssertionRecord).where(EvidenceAssertionRecord.id.in_([item.id for item in previous])))
        session.flush()
    for assertion in assertions:
        row = EvidenceAssertionRecord(
            id=assertion.assertion_id, project_id=project_id, resource_id=assertion.resource_id,
            parse_version_id=assertion.parse_version_id, assertion_type=assertion.assertion_type,
            subject_field=assertion.subject_field, statement=assertion.statement, status=assertion.status,
            confidence=assertion.confidence, scope_json=json.dumps(assertion.scope, ensure_ascii=False),
        )
        session.add(row)
        session.add_all([
            AssertionEvidenceLinkRecord(
                id=_id(), assertion_id=row.id, chunk_id=link.chunk_id, resource_id=link.resource_id,
                page=link.page, section=link.section, stance=link.stance, verifier_result=link.verifier_result,
            ) for link in assertion.evidence_links
        ])
    session.flush()
    return assertions


def assertion_dict(session, row: EvidenceAssertionRecord) -> dict[str, Any]:
    links = session.scalars(
        select(AssertionEvidenceLinkRecord).where(AssertionEvidenceLinkRecord.assertion_id == row.id)
        .order_by(AssertionEvidenceLinkRecord.created_at)
    ).all()
    return EvidenceAssertion(
        assertion_id=row.id, project_id=row.project_id, resource_id=row.resource_id,
        parse_version_id=row.parse_version_id, statement=row.statement, assertion_type=row.assertion_type,
        subject_field=row.subject_field, status=row.status, confidence=float(row.confidence),
        scope=json.loads(row.scope_json or "{}"),
        evidence_links=[AssertionEvidenceLink(
            chunk_id=item.chunk_id, resource_id=item.resource_id, page=item.page, section=item.section,
            stance=item.stance, verifier_result=item.verifier_result,
        ) for item in links],
    ).model_dump(mode="json")
