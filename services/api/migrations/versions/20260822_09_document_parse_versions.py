"""Add versioned parser quality and method-region audit records.

Revision ID: 20260822_09
Revises: 20260822_08
"""

from alembic import op
import sqlalchemy as sa


revision = "20260822_09"
down_revision = "20260822_08"
branch_labels = None
depends_on = None


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    existing = {item["name"] for item in sa.inspect(op.get_bind()).get_columns(table)}
    if column.name not in existing:
        op.add_column(table, column)


def _create_index_if_missing(name: str, table: str, columns: list[str]) -> None:
    existing = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    _add_column_if_missing("knowledge_resources", sa.Column("active_parse_version_id", sa.String(length=36), nullable=True))
    _create_index_if_missing("ix_knowledge_resources_active_parse_version_id", "knowledge_resources", ["active_parse_version_id"])
    _add_column_if_missing("knowledge_chunks", sa.Column("parse_version_id", sa.String(length=36), nullable=True))
    _create_index_if_missing("ix_knowledge_chunks_parse_version_id", "knowledge_chunks", ["parse_version_id"])

    if "resource_parse_versions" not in tables:
        op.create_table(
            "resource_parse_versions",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("resource_id", sa.String(length=36), sa.ForeignKey("knowledge_resources.id", ondelete="CASCADE"), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="completed"),
            sa.Column("parser_version", sa.String(length=64), nullable=False),
            sa.Column("source_sha256", sa.String(length=64), nullable=False),
            sa.Column("quality_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name, columns in (
        ("ix_resource_parse_versions_project_id", ["project_id"]),
        ("ix_resource_parse_versions_resource_id", ["resource_id"]),
    ):
        _create_index_if_missing(name, "resource_parse_versions", columns)

    if "method_regions" not in tables:
        op.create_table(
            "method_regions",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("resource_id", sa.String(length=36), sa.ForeignKey("knowledge_resources.id", ondelete="CASCADE"), nullable=False),
            sa.Column("parse_version_id", sa.String(length=36), sa.ForeignKey("resource_parse_versions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("heading", sa.String(length=255), nullable=False),
            sa.Column("page_start", sa.Integer(), nullable=True),
            sa.Column("page_end", sa.Integer(), nullable=True),
            sa.Column("quality_score", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("chunk_ids_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="candidate"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name, columns in (
        ("ix_method_regions_project_id", ["project_id"]),
        ("ix_method_regions_resource_id", ["resource_id"]),
        ("ix_method_regions_parse_version_id", ["parse_version_id"]),
    ):
        _create_index_if_missing(name, "method_regions", columns)


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for table in ("method_regions", "resource_parse_versions"):
        if table in tables:
            op.drop_table(table)
    # Columns are intentionally retained for production forward migrations.
