"""Add multi-paper method synthesis and reproduction mapping artifacts.

Revision ID: 20260820_04
Revises: 20260820_03
"""

from alembic import op
import sqlalchemy as sa


revision = "20260820_04"
down_revision = "20260820_03"
branch_labels = None
depends_on = None


def _create_index_if_missing(name: str, table: str, columns: list[str]) -> None:
    existing = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "method_syntheses" not in tables:
        op.create_table(
            "method_syntheses",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("research_question", sa.Text(), nullable=False),
            sa.Column("resource_ids_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("profile_ids_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("synthesis_json", sa.Text(), nullable=False),
            sa.Column("input_sha256", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="completed"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    _create_index_if_missing("ix_method_syntheses_project_id", "method_syntheses", ["project_id"])

    if "reproduction_plans" not in tables:
        op.create_table(
            "reproduction_plans",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("method_synthesis_id", sa.String(length=36), sa.ForeignKey("method_syntheses.id", ondelete="CASCADE"), nullable=False),
            sa.Column("dataset_id", sa.String(length=36), sa.ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False),
            sa.Column("research_question", sa.Text(), nullable=False),
            sa.Column("profile_ids_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("plan_json", sa.Text(), nullable=False),
            sa.Column("content_sha256", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="needs_human_review"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name, columns in (
        ("ix_reproduction_plans_project_id", ["project_id"]),
        ("ix_reproduction_plans_method_synthesis_id", ["method_synthesis_id"]),
        ("ix_reproduction_plans_dataset_id", ["dataset_id"]),
    ):
        _create_index_if_missing(name, "reproduction_plans", columns)


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "reproduction_plans" in tables:
        for name in ("ix_reproduction_plans_dataset_id", "ix_reproduction_plans_method_synthesis_id", "ix_reproduction_plans_project_id"):
            if name in {item["name"] for item in sa.inspect(bind).get_indexes("reproduction_plans")}:
                op.drop_index(name, table_name="reproduction_plans")
        op.drop_table("reproduction_plans")
    if "method_syntheses" in tables:
        if "ix_method_syntheses_project_id" in {item["name"] for item in sa.inspect(bind).get_indexes("method_syntheses")}:
            op.drop_index("ix_method_syntheses_project_id", table_name="method_syntheses")
        op.drop_table("method_syntheses")
