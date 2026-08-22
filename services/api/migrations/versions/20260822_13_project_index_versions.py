"""Add blue/green private knowledge-index versions.

Revision ID: 20260822_13
Revises: 20260822_12
"""

from alembic import op
import sqlalchemy as sa

revision = "20260822_13"
down_revision = "20260822_12"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "project_index_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("collection_name", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="building"),
        sa.Column("config_sha256", sa.String(length=64), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("validation_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("project_id", "collection_name", name="uq_project_index_collection"),
    )
    for name, columns in (
        ("ix_project_index_versions_project_id", ["project_id"]),
        ("ix_project_index_versions_status", ["status"]),
    ):
        op.create_index(name, "project_index_versions", columns)


def downgrade() -> None:
    op.drop_table("project_index_versions")
