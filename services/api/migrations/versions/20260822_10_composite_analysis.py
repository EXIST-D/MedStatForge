"""Add generic composite analysis plan and multi-run orchestration records.

Revision ID: 20260822_10
Revises: 20260822_09
"""

from alembic import op
import sqlalchemy as sa


revision = "20260822_10"
down_revision = "20260822_09"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "composite_analysis_plans",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("data_bundle_id", sa.String(length=36), sa.ForeignKey("data_bundles.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("research_question", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="draft"),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("confirmation_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_composite_analysis_plans_project_id", "composite_analysis_plans", ["project_id"])
    op.create_index("ix_composite_analysis_plans_data_bundle_id", "composite_analysis_plans", ["data_bundle_id"])
    op.create_index("ix_composite_analysis_plans_status", "composite_analysis_plans", ["status"])
    op.create_table(
        "composite_plan_items",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("composite_plan_id", sa.String(length=36), sa.ForeignKey("composite_analysis_plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("analysis_plan_id", sa.String(length=36), sa.ForeignKey("analysis_plans.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("input_mode", sa.String(length=32), nullable=False, server_default="single_dataset"),
        sa.Column("required_roles_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("depends_on_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("label", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("ordinal", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("composite_plan_id", "ordinal", name="uq_composite_plan_item_ordinal"),
    )
    op.create_index("ix_composite_plan_items_composite_plan_id", "composite_plan_items", ["composite_plan_id"])
    op.create_index("ix_composite_plan_items_analysis_plan_id", "composite_plan_items", ["analysis_plan_id"])
    op.create_table(
        "composite_runs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("composite_plan_id", sa.String(length=36), sa.ForeignKey("composite_analysis_plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("message", sa.Text(), nullable=False, server_default="等待 Redis Worker 编排"),
        sa.Column("result_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_composite_runs_composite_plan_id", "composite_runs", ["composite_plan_id"])
    op.create_index("ix_composite_runs_project_id", "composite_runs", ["project_id"])
    op.create_index("ix_composite_runs_status", "composite_runs", ["status"])
    op.create_table(
        "composite_run_items",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("composite_run_id", sa.String(length=36), sa.ForeignKey("composite_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("composite_plan_item_id", sa.String(length=36), sa.ForeignKey("composite_plan_items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("analysis_run_id", sa.String(length=36), sa.ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("composite_run_id", "composite_plan_item_id", name="uq_composite_run_item"),
    )
    op.create_index("ix_composite_run_items_composite_run_id", "composite_run_items", ["composite_run_id"])
    op.create_index("ix_composite_run_items_composite_plan_item_id", "composite_run_items", ["composite_plan_item_id"])
    op.create_index("ix_composite_run_items_analysis_run_id", "composite_run_items", ["analysis_run_id"])


def downgrade() -> None:
    op.drop_table("composite_run_items")
    op.drop_table("composite_runs")
    op.drop_table("composite_plan_items")
    op.drop_table("composite_analysis_plans")
