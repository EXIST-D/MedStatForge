"""Review-gated, project-scoped short/long memory domain services.

PostgreSQL records are the audit source of truth.  Neo4j and Milvus are
rebuildable projections of *approved* cards only.  The module never reads a
dataset file, document chunk body, or a model's hidden reasoning.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from collections import defaultdict
from datetime import datetime
from typing import Any, Iterable
from uuid import uuid4

from sqlalchemy import select

from app.artifact_versions import record_artifact_version
from app.contracts import MemoryCard, MemoryContent, MemoryEntity, MemorySourceRef, MemoryStatement
from app.database import (
    ArtifactVersionRecord,
    MemoryCardRecord,
    MemoryGraphSyncRecord,
    MemoryIndexSyncRecord,
    MemoryProposalRecord,
    MemoryRetrievalAuditRecord,
    MemorySourceRecord,
    DatasetRecord,
    PlanRecord,
    RunRecord,
    utc_now,
)
from app.rag_embedding import embed


_FORBIDDEN_FIELDS = {
    "raw", "raw_data", "raw_rows", "patient_rows", "row_values", "source_text",
    "document_text", "extracted_text", "chunks", "chunk", "hidden_reasoning", "chain_of_thought",
}
_SAFE_STATEMENT_KINDS = {"workflow_lesson", "method_lesson", "result_lesson", "safety_constraint", "limitation"}
_SAFE_ENTITY_KINDS = {"profile", "event", "method", "dataset", "outcome", "constraint", "workflow"}


class MemoryDomainError(ValueError):
    """A safe, user-actionable memory domain error."""


class MemoryConflictError(MemoryDomainError):
    """A canonical duplicate was found before a second draft/card was made."""


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _normalise_text(value: str, *, limit: int) -> str:
    value = unicodedata.normalize("NFC", value)
    value = value.replace("\ufeff", "").replace("\u200b", "").replace("\u200c", "").replace("\u200d", "")
    value = "".join(character for character in value if character >= " " or character in "\n\t")
    value = re.sub(r"[\t\r\n ]+", " ", value).strip()
    if not value:
        raise MemoryDomainError("记忆内容不能为空")
    return value[:limit]


def _assert_safe_structure(value: Any, *, path: str = "memory") -> None:
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key).lower() in _FORBIDDEN_FIELDS:
                raise MemoryDomainError(f"记忆内容不能含原始内容字段：{path}.{key}")
            _assert_safe_structure(nested, path=f"{path}.{key}")
    elif isinstance(value, list):
        for index, nested in enumerate(value):
            _assert_safe_structure(nested, path=f"{path}[{index}]")


def _statement_id(text: str, kind: str) -> str:
    return f"statement:{hashlib.sha256(f'{kind}|{text}'.encode('utf-8')).hexdigest()[:20]}"


def build_memory_content(
    *, summary: str, statements: Iterable[dict[str, Any]], entities: Iterable[dict[str, Any]], event_at: datetime | str | None,
) -> MemoryContent:
    """Validate compact derived statements/entities before a review draft exists."""
    summary = _normalise_text(summary, limit=2_000)
    safe_statements: list[MemoryStatement] = []
    for value in statements:
        kind = str(value.get("kind") or "workflow_lesson")
        if kind not in _SAFE_STATEMENT_KINDS:
            raise MemoryDomainError("记忆陈述类型不受支持")
        text = _normalise_text(str(value.get("text") or ""), limit=800)
        confidence = float(value.get("confidence", 0.5))
        safe_statements.append(MemoryStatement(
            statement_id=str(value.get("statement_id") or _statement_id(text, kind)), text=text, kind=kind, confidence=confidence,
        ))
    if not safe_statements:
        raise MemoryDomainError("至少需要一条可审阅的记忆陈述")
    if len(safe_statements) > 12:
        raise MemoryDomainError("一张记忆卡最多包含 12 条陈述")

    safe_entities: list[MemoryEntity] = []
    seen_keys: set[str] = set()
    for value in entities:
        kind = str(value.get("kind") or "workflow")
        if kind not in _SAFE_ENTITY_KINDS:
            raise MemoryDomainError("记忆实体类型不受支持")
        key = _normalise_text(str(value.get("key") or ""), limit=180).lower()
        if key in seen_keys:
            continue
        seen_keys.add(key)
        safe_entities.append(MemoryEntity(
            key=key, label=_normalise_text(str(value.get("label") or key), limit=240), kind=kind,
            occurred_at=value.get("occurred_at"),
        ))
    if len(safe_entities) > 24:
        raise MemoryDomainError("一张记忆卡最多包含 24 个实体")
    content = MemoryContent(summary=summary, statements=safe_statements, entities=safe_entities, event_at=event_at)
    _assert_safe_structure(content.model_dump(mode="json"))
    return content


def _card_content(row: MemoryCardRecord | MemoryProposalRecord) -> MemoryContent:
    return MemoryContent.model_validate(json.loads(row.content_json or "{}"))


def _latest_artifact_version(session, project_id: str, artifact_type: str, artifact_id: str) -> ArtifactVersionRecord | None:
    return session.scalar(
        select(ArtifactVersionRecord)
        .where(
            ArtifactVersionRecord.project_id == project_id,
            ArtifactVersionRecord.artifact_type == artifact_type,
            ArtifactVersionRecord.artifact_id == artifact_id,
        )
        .order_by(ArtifactVersionRecord.version.desc())
        .limit(1)
    )


def _completed_run_source(session, project_id: str, run_id: str) -> tuple[RunRecord, PlanRecord, ArtifactVersionRecord | None]:
    run = session.get(RunRecord, run_id)
    plan = session.get(PlanRecord, run.plan_id) if run is not None else None
    dataset = session.get(DatasetRecord, plan.dataset_id) if plan is not None and plan.dataset_id else None
    if (
        run is None or plan is None or plan.project_id != project_id
        or plan.lifecycle_state != "active"
        or (dataset is not None and dataset.lifecycle_state != "active")
    ):
        raise LookupError("已完成运行不存在或不属于当前项目")
    if run.status != "completed":
        raise MemoryDomainError("只有已完成的统计运行才能生成长期记忆草稿")
    return run, plan, _latest_artifact_version(session, project_id, "analysis_run", run.id)


def _canonical_content(*, source_run_id: str, title: str, content: MemoryContent) -> str:
    return _sha({
        "source_run_id": source_run_id,
        "title": _normalise_text(title, limit=255).lower(),
        "content": content.model_dump(mode="json"),
    })


def _memory_text(title: str, content: MemoryContent) -> str:
    return "\n".join([title, content.summary, *[item.text for item in content.statements], *[item.label for item in content.entities]])


def _cosine(left: list[float], right: list[float]) -> float:
    return round(sum(a * b for a, b in zip(left, right)), 5) if left and right else 0.0


def _semantic_candidates(session, project_id: str, title: str, content: MemoryContent) -> list[dict[str, Any]]:
    """Second deduplication layer using the configured BGE vector/fallback.

    The first layer is a deterministic canonical hash.  This layer merely
    warns the reviewer about similar *approved* cards; it never auto-merges or
    suppresses a distinct methodological decision.
    """
    cards = list(session.scalars(
        select(MemoryCardRecord)
        .where(MemoryCardRecord.project_id == project_id, MemoryCardRecord.status == "approved")
        .order_by(MemoryCardRecord.approved_at.desc()).limit(80)
    ))
    cards = [card for card in cards if memory_sources_available(session, card)]
    if not cards:
        return []
    texts = [_memory_text(title, content), *[_memory_text(card.title, _card_content(card)) for card in cards]]
    vectors, metadata = embed(texts)
    candidates: list[dict[str, Any]] = []
    for card, vector in zip(cards, vectors[1:]):
        score = _cosine(vectors[0], vector)
        if score >= 0.62:
            candidates.append({"memory_id": card.id, "score": score, "mode": metadata.get("embedding_mode", "unknown"), "title": card.title})
    return sorted(candidates, key=lambda item: float(item["score"]), reverse=True)[:6]


def proposal_dict(session, proposal: MemoryProposalRecord) -> dict[str, Any]:
    content = _card_content(proposal)
    source = {
        "artifact_type": "analysis_run", "artifact_id": proposal.source_run_id,
        "artifact_version": proposal.source_artifact_version, "source_role": "completed_analysis",
    }
    return {
        "id": proposal.id, "project_id": proposal.project_id, "title": proposal.title,
        "status": proposal.status, "memory_type": "analysis_lesson", "content": content.model_dump(mode="json"),
        "source": source, "review_required": True, "created_by": proposal.created_by,
        "review_comment": proposal.review_comment, "reviewed_by": proposal.reviewed_by,
        "reviewed_at": proposal.reviewed_at.isoformat() if proposal.reviewed_at else None,
        "deduplication": {
            "canonical_duplicate_of": proposal.duplicate_of_memory_id,
            "semantic_candidates": json.loads(proposal.semantic_candidates_json or "[]"),
        },
        "created_at": proposal.created_at.isoformat(), "updated_at": proposal.updated_at.isoformat(),
    }


def _source_refs(session, memory_id: str) -> list[MemorySourceRef]:
    return [MemorySourceRef(
        artifact_type=row.artifact_type, artifact_id=row.artifact_id, artifact_version=row.artifact_version,
        source_role=row.source_role, source_sha256=row.source_sha256,
    ) for row in session.scalars(select(MemorySourceRecord).where(MemorySourceRecord.memory_id == memory_id))]


def memory_sources_available(session, card: MemoryCardRecord) -> bool:
    """Hide derived experience while its reviewed upstream source is trashed.

    We do not revoke the card on a reversible delete.  Restoring the source
    makes the exact reviewed memory available again without inventing a new
    approval event; permanently purging may revoke it through the trash worker.
    """
    sources = list(session.scalars(select(MemorySourceRecord).where(MemorySourceRecord.memory_id == card.id)))
    for source in sources:
        if source.artifact_type != "analysis_run":
            continue
        run = session.get(RunRecord, source.artifact_id)
        plan = session.get(PlanRecord, run.plan_id) if run is not None else None
        dataset = session.get(DatasetRecord, plan.dataset_id) if plan is not None and plan.dataset_id else None
        if (
            run is None or plan is None or plan.project_id != card.project_id
            or plan.lifecycle_state != "active"
            or (dataset is not None and dataset.lifecycle_state != "active")
        ):
            return False
    return True


def memory_dict(session, card: MemoryCardRecord) -> dict[str, Any]:
    contract = MemoryCard(
        memory_id=card.id, project_id=card.project_id, proposal_id=card.proposal_id, title=card.title,
        memory_type=card.memory_type, status=card.status, content=_card_content(card), source_refs=_source_refs(session, card.id),
        approved_by=card.approved_by, approved_at=card.approved_at, revoked_at=card.revoked_at, revoke_reason=card.revoke_reason,
    )
    payload = contract.model_dump(mode="json")
    payload["id"] = payload.pop("memory_id")
    payload["created_at"] = card.created_at.isoformat()
    payload["updated_at"] = card.updated_at.isoformat()
    sync = session.scalar(
        select(MemoryGraphSyncRecord).where(MemoryGraphSyncRecord.memory_id == card.id)
        .order_by(MemoryGraphSyncRecord.created_at.desc()).limit(1)
    )
    payload["graph_sync"] = {
        "status": sync.status, "operation": sync.operation, "attempts": sync.attempts,
        "error_message": sync.error_message or None,
    } if sync else {"status": "not_queued"}
    return payload


def create_memory_proposal(
    session,
    *,
    project_id: str,
    run_id: str,
    title: str,
    summary: str,
    statements: Iterable[dict[str, Any]],
    entities: Iterable[dict[str, Any]],
    event_at: datetime | str | None = None,
    created_by: str = "researcher",
    model_metadata: dict[str, Any] | None = None,
) -> MemoryProposalRecord:
    """Create a draft only; no caller can skip the later reviewer approval."""
    run, _plan, version = _completed_run_source(session, project_id, run_id)
    content = build_memory_content(summary=summary, statements=statements, entities=entities, event_at=event_at)
    title = _normalise_text(title, limit=255)
    canonical = _canonical_content(source_run_id=run.id, title=title, content=content)
    existing = session.scalar(select(MemoryProposalRecord).where(
        MemoryProposalRecord.project_id == project_id,
        MemoryProposalRecord.canonical_sha256 == canonical,
        MemoryProposalRecord.status == "draft",
    ))
    if existing is not None:
        raise MemoryConflictError("已存在内容相同的待审阅记忆草稿")
    approved = session.scalar(select(MemoryCardRecord).where(
        MemoryCardRecord.project_id == project_id,
        MemoryCardRecord.canonical_sha256 == canonical,
        MemoryCardRecord.status == "approved",
    ))
    if approved is not None:
        raise MemoryConflictError("已存在内容相同的已批准长期记忆")
    candidates = _semantic_candidates(session, project_id, title, content)
    proposal = MemoryProposalRecord(
        id=str(uuid4()), project_id=project_id, source_run_id=run.id,
        source_artifact_version=version.version if version else None, title=title,
        content_json=_canonical_json(content.model_dump(mode="json")), canonical_sha256=canonical,
        semantic_candidates_json=_canonical_json(candidates), created_by=created_by[:40],
        model_metadata_json=_canonical_json(model_metadata or {}),
    )
    session.add(proposal)
    session.flush([proposal])
    record_artifact_version(
        session, project_id=project_id, artifact_type="memory_proposal", artifact_id=proposal.id,
        payload={
            "proposal_id": proposal.id, "source_run_id": run.id, "status": proposal.status,
            "canonical_sha256": canonical, "statement_ids": [item.statement_id for item in content.statements],
            "entity_keys": [item.key for item in content.entities],
        }, metadata={"created_by": proposal.created_by, "semantic_candidate_count": len(candidates)},
        reason="memory_proposal_created", schema_version="memory-proposal/v1",
    )
    return proposal


def _memory_version_payload(session, card: MemoryCardRecord) -> dict[str, Any]:
    content = _card_content(card)
    return {
        "memory_id": card.id, "proposal_id": card.proposal_id, "status": card.status,
        "memory_type": card.memory_type, "canonical_sha256": card.canonical_sha256,
        "statement_ids": [item.statement_id for item in content.statements],
        "entity_keys": [item.key for item in content.entities],
        "source_refs": [item.model_dump(mode="json") for item in _source_refs(session, card.id)],
    }


def graph_projection(memory: dict[str, Any]) -> dict[str, Any]:
    """Produce a four-layer, source-text-free graph projection for Neo4j/UI."""
    memory_id = str(memory["id"])
    project_id = str(memory["project_id"])
    raw_content = dict(memory["content"])
    # ``id`` was used by the earliest in-memory draft shape. Accept it when
    # rebuilding an old projection, while all persisted v1 content uses the
    # explicit ``statement_id`` contract.
    raw_content["statements"] = [
        {**dict(item), "statement_id": str(item.get("statement_id") or item.get("id") or _statement_id(str(item.get("text") or ""), str(item.get("kind") or "workflow_lesson")))}
        for item in raw_content.get("statements") or [] if isinstance(item, dict)
    ]
    content = MemoryContent.model_validate(raw_content)
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    fragment_id = f"memory:{memory_id}:fragment"
    nodes.append({"id": fragment_id, "label": "Fragment", "memory_id": memory_id, "project_id": project_id,
                  "digest": _sha({"memory_id": memory_id, "summary": content.summary})})
    for source in memory.get("source_refs") or []:
        source_id = f"memory:{memory_id}:source:{source['artifact_type']}:{source['artifact_id']}:{source.get('artifact_version') or 'latest'}"
        nodes.append({"id": source_id, "label": "Source", "memory_id": memory_id, "project_id": project_id,
                      "artifact_type": source["artifact_type"], "artifact_id": source["artifact_id"],
                      "artifact_version": source.get("artifact_version")})
        edges.append({"from": fragment_id, "to": source_id, "type": "SUPPORTED_BY"})
    for statement in content.statements:
        statement_id = f"memory:{memory_id}:{statement.statement_id}"
        nodes.append({"id": statement_id, "label": "Statement", "memory_id": memory_id, "project_id": project_id,
                      "statement_id": statement.statement_id, "kind": statement.kind, "confidence": statement.confidence,
                      "text": statement.text})
        edges.append({"from": fragment_id, "to": statement_id, "type": "CONTAINS"})
        for entity in content.entities:
            entity_id = f"project:{project_id}:entity:{entity.key}"
            nodes.append({"id": entity_id, "label": "Entity", "project_id": project_id, "entity_key": entity.key,
                          "entity_kind": entity.kind, "name": entity.label})
            edges.append({"from": statement_id, "to": entity_id, "type": "MENTIONS"})
            if entity.kind == "event" and entity.occurred_at:
                # Events are card-local timeline observations.  Making their
                # identifier/card ownership explicit means revoking a card
                # removes exactly its event projection, even when a later
                # card records the same named event at the same instant.
                event_id = f"memory:{memory_id}:event:{entity.key}:{entity.occurred_at.isoformat()}"
                nodes.append({"id": event_id, "label": "Event", "memory_id": memory_id, "project_id": project_id, "entity_key": entity.key,
                              "occurred_at": entity.occurred_at.isoformat(), "name": entity.label})
                edges.append({"from": entity_id, "to": event_id, "type": "ON_TIMELINE"})
    deduplicated = {node["id"]: node for node in nodes}
    timeline = [
        {"entity_key": item.key, "label": item.label, "occurred_at": item.occurred_at.isoformat(), "memory_id": memory_id}
        for item in content.entities if item.kind == "event" and item.occurred_at
    ]
    return {"memory_id": memory_id, "project_id": project_id, "nodes": list(deduplicated.values()), "edges": edges, "timeline": sorted(timeline, key=lambda item: item["occurred_at"])}


def _queue_graph_sync(session, card: MemoryCardRecord, *, operation: str) -> MemoryGraphSyncRecord:
    projection = graph_projection(memory_dict(session, card))
    record = MemoryGraphSyncRecord(
        id=str(uuid4()), memory_id=card.id, project_id=card.project_id, operation=operation,
        status="queued", projection_sha256=_sha(projection),
    )
    session.add(record)
    return record


def _queue_index_sync(session, card: MemoryCardRecord, *, operation: str) -> MemoryIndexSyncRecord:
    """Queue vector/BM25 materialization separately from the Neo4j graph."""
    record = MemoryIndexSyncRecord(
        id=str(uuid4()), memory_id=card.id, project_id=card.project_id, operation=operation,
        status="queued", content_sha256=card.canonical_sha256,
    )
    session.add(record)
    return record


def approve_memory_proposal(session, *, project_id: str, proposal_id: str, reviewed_by: str, comment: str = "") -> MemoryCardRecord:
    proposal = session.get(MemoryProposalRecord, proposal_id)
    if proposal is None or proposal.project_id != project_id:
        raise LookupError("记忆草稿不存在或不属于当前项目")
    if proposal.status != "draft":
        raise MemoryConflictError("该记忆草稿已审阅，不能重复批准")
    duplicate = session.scalar(select(MemoryCardRecord).where(
        MemoryCardRecord.project_id == project_id,
        MemoryCardRecord.canonical_sha256 == proposal.canonical_sha256,
        MemoryCardRecord.status == "approved",
    ))
    if duplicate is not None:
        raise MemoryConflictError("已存在内容相同的已批准长期记忆")
    _completed_run_source(session, project_id, proposal.source_run_id)
    content = _card_content(proposal)
    card = MemoryCardRecord(
        id=str(uuid4()), project_id=project_id, proposal_id=proposal.id, title=proposal.title,
        content_json=_canonical_json(content.model_dump(mode="json")), canonical_sha256=proposal.canonical_sha256,
        approved_by=_normalise_text(reviewed_by, limit=120), approved_at=utc_now(),
    )
    session.add(card)
    session.flush([card])
    source_version = _latest_artifact_version(session, project_id, "analysis_run", proposal.source_run_id)
    session.add(MemorySourceRecord(
        id=str(uuid4()), memory_id=card.id, project_id=project_id, artifact_type="analysis_run",
        artifact_id=proposal.source_run_id, artifact_version=proposal.source_artifact_version,
        source_sha256=source_version.content_sha256 if source_version else None,
    ))
    proposal.status = "approved"
    proposal.reviewed_by = card.approved_by
    proposal.reviewed_at = card.approved_at
    proposal.review_comment = _normalise_text(comment, limit=2_000) if comment.strip() else ""
    session.flush()
    record_artifact_version(
        session, project_id=project_id, artifact_type="memory_proposal", artifact_id=proposal.id,
        payload={"proposal_id": proposal.id, "status": proposal.status, "canonical_sha256": proposal.canonical_sha256,
                 "reviewed_by": proposal.reviewed_by, "memory_id": card.id},
        metadata={"review_comment_present": bool(proposal.review_comment)}, reason="memory_proposal_approved", schema_version="memory-proposal/v1",
    )
    record_artifact_version(
        session, project_id=project_id, artifact_type="memory_card", artifact_id=card.id,
        payload=_memory_version_payload(session, card), metadata={"approved_by": card.approved_by},
        reason="memory_approved", schema_version="memory-card/v1",
    )
    _queue_graph_sync(session, card, operation="upsert")
    _queue_index_sync(session, card, operation="upsert")
    return card


def reject_memory_proposal(session, *, project_id: str, proposal_id: str, reviewed_by: str, comment: str = "") -> MemoryProposalRecord:
    proposal = session.get(MemoryProposalRecord, proposal_id)
    if proposal is None or proposal.project_id != project_id:
        raise LookupError("记忆草稿不存在或不属于当前项目")
    if proposal.status != "draft":
        raise MemoryConflictError("该记忆草稿已审阅，不能重复处理")
    proposal.status = "rejected"
    proposal.reviewed_by = _normalise_text(reviewed_by, limit=120)
    proposal.reviewed_at = utc_now()
    proposal.review_comment = _normalise_text(comment, limit=2_000) if comment.strip() else ""
    record_artifact_version(
        session, project_id=project_id, artifact_type="memory_proposal", artifact_id=proposal.id,
        payload={"proposal_id": proposal.id, "status": proposal.status, "canonical_sha256": proposal.canonical_sha256,
                 "reviewed_by": proposal.reviewed_by}, metadata={"review_comment_present": bool(proposal.review_comment)},
        reason="memory_proposal_rejected", schema_version="memory-proposal/v1",
    )
    return proposal


def revoke_memory(session, *, project_id: str, memory_id: str, reviewed_by: str, reason: str) -> MemoryCardRecord:
    card = session.get(MemoryCardRecord, memory_id)
    if card is None or card.project_id != project_id:
        raise LookupError("长期记忆不存在或不属于当前项目")
    if card.status != "approved":
        raise MemoryConflictError("该长期记忆已撤销或不再可用")
    card.status = "revoked"
    card.revoked_by = _normalise_text(reviewed_by, limit=120)
    card.revoked_at = utc_now()
    card.revoke_reason = _normalise_text(reason, limit=2_000)
    record_artifact_version(
        session, project_id=project_id, artifact_type="memory_card", artifact_id=card.id,
        payload=_memory_version_payload(session, card), metadata={"revoked_by": card.revoked_by},
        reason="memory_revoked", schema_version="memory-card/v1",
    )
    _queue_graph_sync(session, card, operation="delete")
    _queue_index_sync(session, card, operation="delete")
    return card


def _token_score(query: str, text: str) -> float:
    tokens = set(re.findall(r"[\w\u4e00-\u9fff]+", query.lower()))
    document = set(re.findall(r"[\w\u4e00-\u9fff]+", text.lower()))
    word_score = len(tokens & document) / max(1, len(tokens))
    # Chinese text is commonly written without whitespace, so a regex token
    # can become an entire sentence. Character bigrams make the fallback
    # deterministic and useful when the BGE service is temporarily offline.
    def grams(value: str) -> set[str]:
        compact = re.sub(r"\s+", "", value.lower())
        return {compact[index:index + 2] for index in range(max(0, len(compact) - 1))} or ({compact} if compact else set())
    left, right = grams(query), grams(text)
    char_score = len(left & right) / max(1, len(left))
    return max(word_score, char_score)


def retrieve_memories(
    session,
    *, project_id: str, query: str, session_id: str | None = None, limit: int = 6,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Project-scoped semantic recall with a deterministic, safe fallback."""
    query = _normalise_text(query, limit=4_000)
    cards = list(session.scalars(
        select(MemoryCardRecord)
        .where(MemoryCardRecord.project_id == project_id, MemoryCardRecord.status == "approved")
        .order_by(MemoryCardRecord.approved_at.desc()).limit(120)
    ))
    cards = [card for card in cards if memory_sources_available(session, card)]
    scored: list[tuple[float, MemoryCardRecord]] = []
    strategy = "lexical_fallback"
    if cards:
        # Prefer the asynchronous, project-filtered Dense+BM25 index when it
        # is current. PostgreSQL still revalidates every returned ID/status.
        try:
            from app.memory_vector_store import hybrid_memory_ids
            candidates = hybrid_memory_ids(project_id, query, limit=max(12, limit * 2))
        except Exception:
            candidates = []
        by_id = {item.id: item for item in cards}
        if candidates:
            strategy = "milvus_dense_bm25_rrf"
            scored = [(score, by_id[memory_id]) for memory_id, score in candidates if memory_id in by_id]
        else:
            texts = [query, *[_memory_text(card.title, _card_content(card)) for card in cards]]
            vectors, metadata = embed(texts)
            strategy = str(metadata.get("embedding_mode") or strategy)
            for card, vector, text in zip(cards, vectors[1:], texts[1:]):
                score = _cosine(vectors[0], vector)
                # Hash fallback can be sparse for Chinese; lexical overlap remains
                # a deterministic lower-bound so useful reviewed memories surface.
                score = max(score, _token_score(query, text))
                if score > 0:
                    scored.append((score, card))
    scored.sort(key=lambda item: (item[0], item[1].approved_at), reverse=True)
    results = []
    for score, card in scored[:max(1, min(limit, 12))]:
        value = memory_dict(session, card)
        value["retrieval_score"] = round(score, 5)
        results.append(value)
    audit = MemoryRetrievalAuditRecord(
        id=str(uuid4()), project_id=project_id, session_id=session_id,
        query_sha256=hashlib.sha256(query.encode("utf-8")).hexdigest(), strategy=strategy,
        memory_ids_json=_canonical_json([item["id"] for item in results]), result_count=len(results),
    )
    session.add(audit)
    return results, {"strategy": strategy, "audit_id": audit.id, "result_count": len(results)}


def memory_agent_context(memories: Iterable[dict[str, Any]]) -> str:
    """Bound memory injected into the Agent as experience, never as evidence."""
    blocks: list[str] = []
    for item in memories:
        content = MemoryContent.model_validate(item["content"])
        citations = ", ".join(f"{source['artifact_type']}:{source['artifact_id']}" for source in item.get("source_refs") or [])
        statements = "；".join(statement.text for statement in content.statements[:4])
        blocks.append(f"- 记忆卡 {item['id']}《{item['title']}》：{content.summary}\n  可复用陈述：{statements}\n  来源：{citations}")
    return "\n".join(blocks)


def project_memory_graph(session, *, project_id: str) -> dict[str, Any]:
    """Build a deterministic all-card graph overview plus conservative communities."""
    cards = list(session.scalars(
        select(MemoryCardRecord).where(MemoryCardRecord.project_id == project_id, MemoryCardRecord.status == "approved")
        .order_by(MemoryCardRecord.approved_at)
    ))
    cards = [card for card in cards if memory_sources_available(session, card)]
    projections = [graph_projection(memory_dict(session, card)) for card in cards]
    nodes: dict[str, dict[str, Any]] = {}
    edges: dict[tuple[str, str, str], dict[str, Any]] = {}
    entity_to_memories: dict[str, set[str]] = defaultdict(set)
    for projection in projections:
        for node in projection["nodes"]:
            nodes[node["id"]] = node
            if node["label"] == "Entity":
                entity_to_memories[str(node["entity_key"])].add(str(projection["memory_id"]))
        for edge in projection["edges"]:
            edges[(edge["from"], edge["to"], edge["type"])] = edge

    # Connected components over co-mentioned entity keys are deterministic and
    # explainable. They are intentionally not an opaque LLM classification.
    parent = {memory_id: memory_id for memory_id in [card.id for card in cards]}
    def find(value: str) -> str:
        while parent[value] != value:
            parent[value] = parent[parent[value]]
            value = parent[value]
        return value
    def union(left: str, right: str) -> None:
        a, b = find(left), find(right)
        if a != b:
            parent[max(a, b)] = min(a, b)
    for memory_ids in entity_to_memories.values():
        ordered = sorted(memory_ids)
        for item in ordered[1:]:
            union(ordered[0], item)
    groups: dict[str, list[str]] = defaultdict(list)
    for memory_id in parent:
        groups[find(memory_id)].append(memory_id)
    communities = [
        {"community_id": f"community:{index + 1}", "memory_ids": sorted(values), "size": len(values)}
        for index, values in enumerate(sorted(groups.values(), key=lambda values: (min(values), len(values))))
    ]
    timeline = sorted((item for projection in projections for item in projection["timeline"]), key=lambda item: item["occurred_at"])
    return {"project_id": project_id, "nodes": list(nodes.values()), "edges": list(edges.values()), "communities": communities, "timeline": timeline}
