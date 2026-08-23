"""Durable outbox processor for the approved-memory Milvus index."""

from __future__ import annotations

from sqlalchemy import select

from app.database import MemoryCardRecord, MemoryIndexSyncRecord, SessionLocal, utc_now
from app.memory_system import memory_dict
from app.memory_vector_store import delete_memory_card, index_memory_card


def _enabled() -> bool:
    import os
    return os.getenv("MILVUS_ENABLED", "false").lower() == "true"


def process_memory_index_syncs(*, limit: int = 24) -> dict[str, int]:
    """Materialize / remove cards asynchronously; PostgreSQL still gates reads."""
    if not _enabled():
        with SessionLocal.begin() as session:
            rows = session.scalars(
                select(MemoryIndexSyncRecord).where(MemoryIndexSyncRecord.status == "queued").order_by(MemoryIndexSyncRecord.created_at).limit(limit)
            ).all()
            for row in rows:
                row.status, row.error_message = "deferred", "Milvus memory index is not configured"
            return {"completed": 0, "deferred": len(rows), "failed": 0}
    completed = failed = 0
    with SessionLocal() as session:
        ids = [item.id for item in session.scalars(
            select(MemoryIndexSyncRecord).where(MemoryIndexSyncRecord.status.in_(["queued", "retrying"])).order_by(MemoryIndexSyncRecord.created_at).limit(limit)
        )]
    for sync_id in ids:
        with SessionLocal.begin() as session:
            row = session.get(MemoryIndexSyncRecord, sync_id)
            if row is None or row.status not in {"queued", "retrying"}:
                continue
            row.attempts += 1
            row.last_attempt_at = utc_now()
            try:
                if row.operation == "delete":
                    delete_memory_card(row.memory_id)
                else:
                    card = session.get(MemoryCardRecord, row.memory_id)
                    if card is not None and card.status == "approved":
                        index_memory_card(memory_dict(session, card))
                row.status, row.error_message, row.completed_at = "completed", "", utc_now()
                completed += 1
            except Exception as exc:
                row.error_message = f"{type(exc).__name__}: {str(exc)[:500]}"
                row.status = "retrying" if row.attempts < 12 else "failed"
                failed += 1
    return {"completed": completed, "deferred": 0, "failed": failed}


def requeue_memory_index(session, *, project_id: str) -> int:
    """Requeue only projection failures; approved cards remain relationally safe."""
    rows = session.scalars(
        select(MemoryIndexSyncRecord).where(
            MemoryIndexSyncRecord.project_id == project_id,
            MemoryIndexSyncRecord.status.in_(["deferred", "failed", "retrying"]),
        )
    ).all()
    for row in rows:
        row.status, row.error_message, row.completed_at = "queued", "", None
    return len(rows)
