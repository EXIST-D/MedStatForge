"""Add append-only artifact version index.

Revision ID: 20260818_02
Revises: 20260818_01
"""

from alembic import op
import sqlalchemy as sa


revision = "20260818_02"
down_revision = "20260818_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "artifact_versions" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "artifact_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("artifact_type", sa.String(length=64), nullable=False),
        sa.Column("artifact_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("parent_version_id", sa.String(length=36), sa.ForeignKey("artifact_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("metadata_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "artifact_type", "artifact_id", "version", name="uq_artifact_version"),
    )
    op.create_index("ix_artifact_versions_project_id", "artifact_versions", ["project_id"])
    op.create_index("ix_artifact_versions_artifact_type", "artifact_versions", ["artifact_type"])
    op.create_index("ix_artifact_versions_artifact_id", "artifact_versions", ["artifact_id"])


def downgrade() -> None:
    op.drop_index("ix_artifact_versions_artifact_id", table_name="artifact_versions")
    op.drop_index("ix_artifact_versions_artifact_type", table_name="artifact_versions")
    op.drop_index("ix_artifact_versions_project_id", table_name="artifact_versions")
    op.drop_table("artifact_versions")
