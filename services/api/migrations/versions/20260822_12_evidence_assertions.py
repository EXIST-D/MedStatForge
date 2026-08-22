"""Persist assertion-level evidence verification metadata.

Revision ID: 20260822_12
Revises: 20260822_11
"""

from alembic import op
import sqlalchemy as sa


revision = "20260822_12"
down_revision = "20260822_11"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evidence_assertions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("resource_id", sa.String(length=36), sa.ForeignKey("knowledge_resources.id", ondelete="CASCADE"), nullable=True),
        sa.Column("parse_version_id", sa.String(length=36), sa.ForeignKey("resource_parse_versions.id", ondelete="CASCADE"), nullable=True),
        sa.Column("assertion_type", sa.String(length=24), nullable=False),
        sa.Column("subject_field", sa.String(length=160), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="unknown"),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column("scope_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    for name, columns in (
        ("ix_evidence_assertions_project_id", ["project_id"]),
        ("ix_evidence_assertions_resource_id", ["resource_id"]),
        ("ix_evidence_assertions_parse_version_id", ["parse_version_id"]),
        ("ix_evidence_assertions_subject_field", ["subject_field"]),
        ("ix_evidence_assertions_status", ["status"]),
    ):
        op.create_index(name, "evidence_assertions", columns)
    op.create_table(
        "assertion_evidence_links",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("assertion_id", sa.String(length=36), sa.ForeignKey("evidence_assertions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chunk_id", sa.String(length=36), sa.ForeignKey("knowledge_chunks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("resource_id", sa.String(length=36), sa.ForeignKey("knowledge_resources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("section", sa.String(length=160), nullable=True),
        sa.Column("stance", sa.String(length=16), nullable=False),
        sa.Column("verifier_result", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("assertion_id", "chunk_id", "stance", name="uq_assertion_evidence_link"),
    )
    for name, columns in (
        ("ix_assertion_evidence_links_assertion_id", ["assertion_id"]),
        ("ix_assertion_evidence_links_chunk_id", ["chunk_id"]),
        ("ix_assertion_evidence_links_resource_id", ["resource_id"]),
    ):
        op.create_index(name, "assertion_evidence_links", columns)


def downgrade() -> None:
    op.drop_table("assertion_evidence_links")
    op.drop_table("evidence_assertions")
