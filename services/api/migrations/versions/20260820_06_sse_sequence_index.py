"""Make persisted SSE ordering explicit instead of timestamp-dependent.

Revision ID: 20260820_06
Revises: 20260820_05
"""

from alembic import op
import sqlalchemy as sa


revision = "20260820_06"
down_revision = "20260820_05"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("workflow_events")}
    if "sequence_no" not in columns:
        op.add_column(
            "workflow_events",
            sa.Column("sequence_no", sa.Integer(), nullable=False, server_default="0"),
        )
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("workflow_events")}
    if "ix_workflow_events_project_session_sequence" not in indexes:
        op.create_index(
            "ix_workflow_events_project_session_sequence",
            "workflow_events",
            ["project_id", "session_id", "sequence_no"],
        )


def downgrade() -> None:
    indexes = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes("workflow_events")}
    if "ix_workflow_events_project_session_sequence" in indexes:
        op.drop_index("ix_workflow_events_project_session_sequence", table_name="workflow_events")
