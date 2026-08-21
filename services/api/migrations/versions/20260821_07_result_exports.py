"""Persist manifest-backed, project-private result delivery archives.

Revision ID: 20260821_07
Revises: 20260820_06
"""

from alembic import op
import sqlalchemy as sa


revision = "20260821_07"
down_revision = "20260820_06"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "result_exports" not in tables:
        op.create_table(
            "result_exports",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("project_id", sa.String(length=36), nullable=False),
            sa.Column("run_id", sa.String(length=36), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="completed"),
            sa.Column("filename", sa.String(length=255), nullable=False),
            sa.Column("storage_path", sa.Text(), nullable=False),
            sa.Column("content_sha256", sa.String(length=64), nullable=False),
            sa.Column("manifest_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["run_id"], ["analysis_runs.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("result_exports")}
    if "ix_result_exports_project_id" not in indexes:
        op.create_index("ix_result_exports_project_id", "result_exports", ["project_id"])
    if "ix_result_exports_run_id" not in indexes:
        op.create_index("ix_result_exports_run_id", "result_exports", ["run_id"])


def downgrade() -> None:
    bind = op.get_bind()
    if "result_exports" in set(sa.inspect(bind).get_table_names()):
        op.drop_table("result_exports")
