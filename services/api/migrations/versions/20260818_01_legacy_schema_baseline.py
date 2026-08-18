"""Adopt legacy MedStatForge schema under Alembic control.

Revision ID: 20260818_01
Revises: None
"""

from alembic import op
import sqlalchemy as sa

from app.database import Base


revision = "20260818_01"
down_revision = None
branch_labels = None
depends_on = None

# Freeze the set of tables adopted by this legacy baseline. Later application
# models must get a new migration rather than changing this historic revision.
BASELINE_TABLES = (
    "projects", "knowledge_resources", "knowledge_chunks", "method_profiles", "datasets", "analysis_plans",
    "analysis_runs", "result_interpretations", "evidence_maps", "scientific_drafts", "agent_traces",
    "workflow_replays", "agent_evaluations", "research_workflows", "rag_traces", "research_sessions",
    "research_messages", "knowledge_ingestion_jobs",
)


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    bind = op.get_bind()
    existing = {item["name"] for item in sa.inspect(bind).get_columns(table)}
    if column.name not in existing:
        op.add_column(table, column)


def upgrade() -> None:
    bind = op.get_bind()
    # This one-time adoption revision is deliberately idempotent because local
    # named volumes predate Alembic. New deployments still receive a normal
    # versioned migration history from this point forward.
    for name in BASELINE_TABLES:
        Base.metadata.tables[name].create(bind=bind, checkfirst=True)
    _add_column_if_missing("knowledge_chunks", sa.Column("filename", sa.String(255), nullable=False, server_default=""))
    _add_column_if_missing("knowledge_chunks", sa.Column("file_type", sa.String(50), nullable=False, server_default=""))
    _add_column_if_missing("knowledge_chunks", sa.Column("chunk_level", sa.Integer(), nullable=False, server_default="3"))
    _add_column_if_missing("knowledge_chunks", sa.Column("chunk_idx", sa.Integer(), nullable=False, server_default="0"))
    _add_column_if_missing("knowledge_chunks", sa.Column("parent_chunk_id", sa.String(512), nullable=False, server_default=""))
    _add_column_if_missing("knowledge_chunks", sa.Column("root_chunk_id", sa.String(512), nullable=False, server_default=""))
    _add_column_if_missing("analysis_plans", sa.Column("validation_json", sa.Text(), nullable=False, server_default="{}"))
    _add_column_if_missing("analysis_plans", sa.Column("approval_json", sa.Text(), nullable=False, server_default="{}"))
    _add_column_if_missing("analysis_plans", sa.Column("plan_hash", sa.String(64), nullable=True))
    _add_column_if_missing("analysis_plans", sa.Column("approved_hash", sa.String(64), nullable=True))


def downgrade() -> None:
    raise NotImplementedError("The legacy baseline is forward-only; use a new forward migration for production changes.")
