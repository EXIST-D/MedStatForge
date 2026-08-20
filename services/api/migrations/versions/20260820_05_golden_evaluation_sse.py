"""Add reproducibility metadata to golden and SSE evaluation runs.

Revision ID: 20260820_05
Revises: 20260820_04
"""

from alembic import op
import sqlalchemy as sa


revision = "20260820_05"
down_revision = "20260820_04"
branch_labels = None
depends_on = None


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns(table)}
    if column.name not in columns:
        op.add_column(table, column)


def _create_index_if_missing(name: str, table: str, columns: list[str]) -> None:
    indexes = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes(table)}
    if name not in indexes:
        op.create_index(name, table, columns)


def upgrade() -> None:
    _add_column_if_missing(
        "agent_evaluations",
        sa.Column("suite_sha256", sa.String(length=64), nullable=False, server_default=""),
    )
    _add_column_if_missing(
        "agent_evaluations",
        sa.Column("run_kind", sa.String(length=48), nullable=False, server_default="agent_regression"),
    )
    _create_index_if_missing("ix_agent_evaluations_run_kind", "agent_evaluations", ["run_kind"])


def downgrade() -> None:
    # Audit reports are append-only in normal operation. Fresh local test
    # databases may downgrade this schema, while production uses a forward
    # migration to retain historical evaluation records.
    indexes = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes("agent_evaluations")}
    if "ix_agent_evaluations_run_kind" in indexes:
        op.drop_index("ix_agent_evaluations_run_kind", table_name="agent_evaluations")
