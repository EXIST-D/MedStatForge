"""Add generic multi-file research data bundles and sanitized link audits.

Revision ID: 20260822_08
Revises: 20260821_07
"""

from alembic import op
import sqlalchemy as sa


revision = "20260822_08"
down_revision = "20260821_07"
branch_labels = None
depends_on = None


def _create_index_if_missing(name: str, table: str, columns: list[str]) -> None:
    existing = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "data_bundles" not in tables:
        op.create_table(
            "data_bundles",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("research_question", sa.Text(), nullable=False, server_default=""),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="needs_validation"),
            sa.Column("validation_report_id", sa.String(length=36), nullable=True),
            sa.Column("confirmation_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("content_sha256", sa.String(length=64), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name, columns in (
        ("ix_data_bundles_project_id", ["project_id"]),
        ("ix_data_bundles_status", ["status"]),
        ("ix_data_bundles_validation_report_id", ["validation_report_id"]),
    ):
        _create_index_if_missing(name, "data_bundles", columns)

    if "data_bundle_members" not in tables:
        op.create_table(
            "data_bundle_members",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("data_bundle_id", sa.String(length=36), sa.ForeignKey("data_bundles.id", ondelete="CASCADE"), nullable=False),
            sa.Column("dataset_id", sa.String(length=36), sa.ForeignKey("datasets.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("role", sa.String(length=40), nullable=False),
            sa.Column("label", sa.String(length=160), nullable=False, server_default=""),
            sa.Column("ordinal", sa.Integer(), nullable=False, server_default="0"),
            sa.UniqueConstraint("data_bundle_id", "dataset_id", name="uq_data_bundle_member_dataset"),
        )
    for name, columns in (("ix_data_bundle_members_data_bundle_id", ["data_bundle_id"]), ("ix_data_bundle_members_dataset_id", ["dataset_id"])):
        _create_index_if_missing(name, "data_bundle_members", columns)

    if "data_bundle_links" not in tables:
        op.create_table(
            "data_bundle_links",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("data_bundle_id", sa.String(length=36), sa.ForeignKey("data_bundles.id", ondelete="CASCADE"), nullable=False),
            sa.Column("left_dataset_id", sa.String(length=36), sa.ForeignKey("datasets.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("right_dataset_id", sa.String(length=36), sa.ForeignKey("datasets.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("left_key", sa.String(length=255), nullable=False),
            sa.Column("right_key", sa.String(length=255), nullable=False),
            sa.Column("cardinality", sa.String(length=24), nullable=False),
            sa.Column("join_type", sa.String(length=16), nullable=False),
            sa.Column("time_alignment", sa.String(length=255), nullable=True),
            sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        )
    for name, columns in (
        ("ix_data_bundle_links_data_bundle_id", ["data_bundle_id"]),
        ("ix_data_bundle_links_left_dataset_id", ["left_dataset_id"]),
        ("ix_data_bundle_links_right_dataset_id", ["right_dataset_id"]),
    ):
        _create_index_if_missing(name, "data_bundle_links", columns)

    if "variable_concepts" not in tables:
        op.create_table(
            "variable_concepts",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("data_bundle_id", sa.String(length=36), sa.ForeignKey("data_bundles.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("bindings_json", sa.Text(), nullable=False, server_default="[]"),
            sa.UniqueConstraint("data_bundle_id", "name", name="uq_variable_concept_name"),
        )
    _create_index_if_missing("ix_variable_concepts_data_bundle_id", "variable_concepts", ["data_bundle_id"])

    if "bundle_validation_reports" not in tables:
        op.create_table(
            "bundle_validation_reports",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("data_bundle_id", sa.String(length=36), sa.ForeignKey("data_bundles.id", ondelete="CASCADE"), nullable=False),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="needs_human_review"),
            sa.Column("report_json", sa.Text(), nullable=False),
            sa.Column("input_sha256", sa.String(length=64), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("data_bundle_id", "version", name="uq_bundle_validation_report_version"),
        )
    for name, columns in (
        ("ix_bundle_validation_reports_data_bundle_id", ["data_bundle_id"]),
        ("ix_bundle_validation_reports_project_id", ["project_id"]),
    ):
        _create_index_if_missing(name, "bundle_validation_reports", columns)


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for table in ("bundle_validation_reports", "variable_concepts", "data_bundle_links", "data_bundle_members", "data_bundles"):
        if table in tables:
            op.drop_table(table)
