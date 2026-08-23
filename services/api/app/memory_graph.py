"""Neo4j projection/outbox processor for approved MedStatForge memories.

The graph is deliberately a disposable projection.  PostgreSQL review records
remain authoritative, so a graph outage cannot block review, retrieval fallback,
statistical confirmation, or a Worker execution.
"""

from __future__ import annotations

import os
from sqlalchemy import select

from app.database import MemoryCardRecord, MemoryGraphSyncRecord, SessionLocal, utc_now
from app.memory_system import graph_projection, memory_dict, project_memory_graph


_NODE_LABELS = {"Source", "Fragment", "Statement", "Entity", "Event"}
_RELATIONSHIP_TYPES = {"SUPPORTED_BY", "CONTAINS", "MENTIONS", "ON_TIMELINE"}


def graph_enabled() -> bool:
    return os.getenv("MEMORY_GRAPH_ENABLED", "false").lower() == "true" and bool(os.getenv("NEO4J_URI", "").strip())


def _driver():
    if not graph_enabled():
        return None
    from neo4j import GraphDatabase
    return GraphDatabase.driver(
        os.environ["NEO4J_URI"], auth=(os.getenv("NEO4J_USERNAME", "neo4j"), os.getenv("NEO4J_PASSWORD", "")),
        connection_timeout=float(os.getenv("MEMORY_GRAPH_TIMEOUT_SECONDS", "5")),
    )


def _write_projection(project_id: str, projection: dict[str, Any], communities: list[dict[str, Any]]) -> None:
    driver = _driver()
    if driver is None:
        raise RuntimeError("memory_graph_not_configured")
    memory_id = str(projection["memory_id"])
    memory_community = next((item["community_id"] for item in communities if memory_id in item["memory_ids"]), None)
    try:
        with driver.session() as session:
            session.run("MERGE (p:Project {project_id: $project_id})", project_id=project_id).consume()
            for node in projection["nodes"]:
                label = str(node["label"])
                if label not in _NODE_LABELS:
                    continue
                properties = {key: value for key, value in node.items() if key not in {"id", "label"} and value is not None}
                if node.get("memory_id") == memory_id and memory_community:
                    properties["community_id"] = memory_community
                # Labels cannot be Cypher parameters. The value is checked
                # against a constant allow-list before interpolating it.
                session.run(
                    f"MERGE (n:MemoryNode:{label} {{id: $id}}) SET n += $properties",
                    id=str(node["id"]), properties=properties,
                ).consume()
            for edge in projection["edges"]:
                relation = str(edge["type"])
                if relation not in _RELATIONSHIP_TYPES:
                    continue
                session.run(
                    f"MATCH (a:MemoryNode {{id: $source}}), (b:MemoryNode {{id: $target}}) MERGE (a)-[:{relation}]->(b)",
                    source=str(edge["from"]), target=str(edge["to"]),
                ).consume()
    finally:
        driver.close()


def _delete_memory(project_id: str, memory_id: str) -> None:
    driver = _driver()
    if driver is None:
        raise RuntimeError("memory_graph_not_configured")
    try:
        with driver.session() as session:
            session.run("MATCH (n:MemoryNode {project_id: $project_id, memory_id: $memory_id}) DETACH DELETE n", project_id=project_id, memory_id=memory_id).consume()
            # Entity nodes are shared per project and are removed only when no
            # approved statement still mentions them.
            session.run(
                "MATCH (e:MemoryNode:Entity {project_id: $project_id}) WHERE NOT (e)<-[:MENTIONS]-(:MemoryNode:Statement) DETACH DELETE e",
                project_id=project_id,
            ).consume()
    finally:
        driver.close()


def process_memory_graph_syncs(*, limit: int = 24) -> dict[str, int]:
    """Process a bounded Outbox batch; safe to call repeatedly from Worker."""
    if not graph_enabled():
        with SessionLocal.begin() as session:
            rows = session.scalars(
                select(MemoryGraphSyncRecord).where(MemoryGraphSyncRecord.status == "queued").order_by(MemoryGraphSyncRecord.created_at).limit(limit)
            ).all()
            for row in rows:
                row.status = "deferred"
                row.error_message = "Neo4j memory graph is not configured"
            return {"completed": 0, "deferred": len(rows), "failed": 0}

    completed = failed = 0
    with SessionLocal() as session:
        ids = [item.id for item in session.scalars(
            select(MemoryGraphSyncRecord).where(MemoryGraphSyncRecord.status.in_(["queued", "retrying"])).order_by(MemoryGraphSyncRecord.created_at).limit(limit)
        )]
    for sync_id in ids:
        with SessionLocal.begin() as session:
            record = session.get(MemoryGraphSyncRecord, sync_id)
            if record is None or record.status not in {"queued", "retrying"}:
                continue
            card = session.get(MemoryCardRecord, record.memory_id)
            record.attempts += 1
            record.last_attempt_at = utc_now()
            try:
                if card is None:
                    record.status, record.error_message, record.completed_at = "completed", "memory card already removed", utc_now()
                elif record.operation == "delete":
                    _delete_memory(record.project_id, record.memory_id)
                    record.status, record.error_message, record.completed_at = "completed", "", utc_now()
                else:
                    projection = project_memory_graph(session, project_id=record.project_id)
                    # The all-project graph carries communities; a card-only
                    # projection supplies exactly the nodes/edges to upsert.
                    _write_projection(record.project_id, graph_projection(memory_dict(session, card)), projection["communities"])
                    record.status, record.error_message, record.completed_at = "completed", "", utc_now()
                completed += 1
            except Exception as exc:  # graph is projection-only; retain retry evidence
                record.error_message = f"{type(exc).__name__}: {str(exc)[:500]}"
                record.status = "retrying" if record.attempts < 12 else "failed"
                failed += 1
    return {"completed": completed, "deferred": 0, "failed": failed}


def requeue_memory_graph(session, *, project_id: str) -> int:
    """Request a rebuild from approved relational cards without trusting Neo4j."""
    rows = session.scalars(
        select(MemoryGraphSyncRecord).where(MemoryGraphSyncRecord.project_id == project_id, MemoryGraphSyncRecord.status.in_(["deferred", "failed", "retrying"]))
    ).all()
    for row in rows:
        row.status, row.error_message, row.completed_at = "queued", "", None
    return len(rows)
