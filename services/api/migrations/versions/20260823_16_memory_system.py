"""Add review-gated, project-scoped long-term memory source records.

Revision ID: 20260823_16
Revises: 20260822_15
"""

from alembic import op
import sqlalchemy as sa


revision = "20260823_16"
down_revision = "20260822_15"
branch_labels = None
depends_on = None


def _create_index_if_missing(name: str, table: str, columns: list[str]) -> None:
    if name not in {item["name"] for item in sa.inspect(op.get_bind()).get_indexes(table)}:
        op.create_index(name, table, columns)


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    if column.name not in {item["name"] for item in sa.inspect(op.get_bind()).get_columns(table)}:
        op.add_column(table, column)


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if "memory_proposals" not in tables:
        op.create_table(
            "memory_proposals",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("source_run_id", sa.String(length=36), sa.ForeignKey("analysis_runs.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("source_artifact_version", sa.Integer(), nullable=True),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("content_json", sa.Text(), nullable=False),
            sa.Column("canonical_sha256", sa.String(length=64), nullable=False),
            sa.Column("semantic_candidates_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="draft"),
            sa.Column("duplicate_of_memory_id", sa.String(length=36), nullable=True),
            sa.Column("created_by", sa.String(length=40), nullable=False, server_default="researcher"),
            sa.Column("model_metadata_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("review_comment", sa.Text(), nullable=False, server_default=""),
            sa.Column("reviewed_by", sa.String(length=120), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("project_id", "canonical_sha256", "status", name="uq_memory_proposal_canonical_status"),
        )
    for name, columns in (
        ("ix_memory_proposals_project_id", ["project_id"]),
        ("ix_memory_proposals_source_run_id", ["source_run_id"]),
        ("ix_memory_proposals_canonical_sha256", ["canonical_sha256"]),
        ("ix_memory_proposals_status", ["status"]),
        ("ix_memory_proposals_duplicate_of_memory_id", ["duplicate_of_memory_id"]),
    ):
        _create_index_if_missing(name, "memory_proposals", columns)

    if "memory_cards" not in tables:
        op.create_table(
            "memory_cards",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("proposal_id", sa.String(length=36), sa.ForeignKey("memory_proposals.id", ondelete="RESTRICT"), nullable=False, unique=True),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("memory_type", sa.String(length=40), nullable=False, server_default="analysis_lesson"),
            sa.Column("content_json", sa.Text(), nullable=False),
            sa.Column("canonical_sha256", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="approved"),
            sa.Column("approved_by", sa.String(length=120), nullable=False),
            sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("revoked_by", sa.String(length=120), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoke_reason", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("project_id", "canonical_sha256", name="uq_memory_card_canonical"),
        )
    for name, columns in (
        ("ix_memory_cards_project_id", ["project_id"]),
        ("ix_memory_cards_proposal_id", ["proposal_id"]),
        ("ix_memory_cards_memory_type", ["memory_type"]),
        ("ix_memory_cards_canonical_sha256", ["canonical_sha256"]),
        ("ix_memory_cards_status", ["status"]),
    ):
        _create_index_if_missing(name, "memory_cards", columns)

    if "memory_sources" not in tables:
        op.create_table(
            "memory_sources",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("memory_id", sa.String(length=36), sa.ForeignKey("memory_cards.id", ondelete="CASCADE"), nullable=False),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("artifact_type", sa.String(length=64), nullable=False),
            sa.Column("artifact_id", sa.String(length=64), nullable=False),
            sa.Column("artifact_version", sa.Integer(), nullable=True),
            sa.Column("source_role", sa.String(length=40), nullable=False, server_default="completed_analysis"),
            sa.Column("source_sha256", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("memory_id", "artifact_type", "artifact_id", "artifact_version", name="uq_memory_source_artifact"),
        )
    for name, columns in (
        ("ix_memory_sources_memory_id", ["memory_id"]),
        ("ix_memory_sources_project_id", ["project_id"]),
    ):
        _create_index_if_missing(name, "memory_sources", columns)

    if "memory_graph_syncs" not in tables:
        op.create_table(
            "memory_graph_syncs",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("memory_id", sa.String(length=36), sa.ForeignKey("memory_cards.id", ondelete="CASCADE"), nullable=False),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("operation", sa.String(length=24), nullable=False, server_default="upsert"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="queued"),
            sa.Column("projection_sha256", sa.String(length=64), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
            sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name, columns in (
        ("ix_memory_graph_syncs_memory_id", ["memory_id"]),
        ("ix_memory_graph_syncs_project_id", ["project_id"]),
        ("ix_memory_graph_syncs_status", ["status"]),
    ):
        _create_index_if_missing(name, "memory_graph_syncs", columns)

    if "memory_index_syncs" not in tables:
        op.create_table(
            "memory_index_syncs",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("memory_id", sa.String(length=36), sa.ForeignKey("memory_cards.id", ondelete="CASCADE"), nullable=False),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("operation", sa.String(length=24), nullable=False, server_default="upsert"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="queued"),
            sa.Column("content_sha256", sa.String(length=64), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
            sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name, columns in (
        ("ix_memory_index_syncs_memory_id", ["memory_id"]),
        ("ix_memory_index_syncs_project_id", ["project_id"]),
        ("ix_memory_index_syncs_status", ["status"]),
    ):
        _create_index_if_missing(name, "memory_index_syncs", columns)

    if "memory_retrieval_audits" not in tables:
        op.create_table(
            "memory_retrieval_audits",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("session_id", sa.String(length=36), sa.ForeignKey("research_sessions.id", ondelete="SET NULL"), nullable=True),
            sa.Column("query_sha256", sa.String(length=64), nullable=False),
            sa.Column("strategy", sa.String(length=64), nullable=False),
            sa.Column("memory_ids_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("result_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name, columns in (
        ("ix_memory_retrieval_audits_project_id", ["project_id"]),
        ("ix_memory_retrieval_audits_session_id", ["session_id"]),
        ("ix_memory_retrieval_audits_query_sha256", ["query_sha256"]),
    ):
        _create_index_if_missing(name, "memory_retrieval_audits", columns)

    _add_column_if_missing("research_sessions", sa.Column("selected_memory_ids_json", sa.Text(), nullable=False, server_default="[]"))


def downgrade() -> None:
    # Production rollbacks should normally use a forward corrective migration
    # so reviewed audit data is retained.  This reversible path is kept for
    # clean/dev deployments and proves the schema can be reconstructed.
    for table in ("memory_retrieval_audits", "memory_index_syncs", "memory_graph_syncs", "memory_sources", "memory_cards", "memory_proposals"):
        if table in set(sa.inspect(op.get_bind()).get_table_names()):
            op.drop_table(table)
    if "research_sessions" in set(sa.inspect(op.get_bind()).get_table_names()):
        columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("research_sessions")}
        if "selected_memory_ids_json" in columns:
            op.drop_column("research_sessions", "selected_memory_ids_json")
