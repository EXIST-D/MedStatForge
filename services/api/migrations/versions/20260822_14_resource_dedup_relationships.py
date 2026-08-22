"""Track private duplicate and version relationships without merging content.

Revision ID: 20260822_14
Revises: 20260822_13
"""

from alembic import op
import sqlalchemy as sa

revision = "20260822_14"
down_revision = "20260822_13"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "resource_relationships",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_resource_id", sa.String(length=36), sa.ForeignKey("knowledge_resources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_resource_id", sa.String(length=36), sa.ForeignKey("knowledge_resources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("relationship_type", sa.String(length=32), nullable=False),
        sa.Column("similarity_score", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "source_resource_id", "target_resource_id", "relationship_type", name="uq_resource_relationship"),
    )
    for name, columns in (
        ("ix_resource_relationships_project_id", ["project_id"]),
        ("ix_resource_relationships_source_resource_id", ["source_resource_id"]),
        ("ix_resource_relationships_target_resource_id", ["target_resource_id"]),
    ):
        op.create_index(name, "resource_relationships", columns)


def downgrade() -> None:
    op.drop_table("resource_relationships")
