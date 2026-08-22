"""Version long-document method extraction and private cache keys.

Revision ID: 20260822_11
Revises: 20260822_10
"""

from alembic import op
import sqlalchemy as sa


revision = "20260822_11"
down_revision = "20260822_10"
branch_labels = None
depends_on = None


def _add(table: str, column: sa.Column) -> None:
    if column.name not in {item["name"] for item in sa.inspect(op.get_bind()).get_columns(table)}:
        op.add_column(table, column)


def _index(name: str, table: str, columns: list[str]) -> None:
    if name not in {item["name"] for item in sa.inspect(op.get_bind()).get_indexes(table)}:
        op.create_index(name, table, columns)


def upgrade() -> None:
    _add("method_profiles", sa.Column("parse_version_id", sa.String(length=36), nullable=True))
    _add("method_profiles", sa.Column("extractor_version", sa.String(length=64), nullable=False, server_default="legacy"))
    _add("method_profiles", sa.Column("prompt_version", sa.String(length=64), nullable=True))
    _add("method_profiles", sa.Column("model_route", sa.String(length=120), nullable=True))
    _add("method_profiles", sa.Column("cache_key", sa.String(length=64), nullable=True))
    _index("ix_method_profiles_parse_version_id", "method_profiles", ["parse_version_id"])
    _index("ix_method_profiles_cache_key", "method_profiles", ["cache_key"])
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "method_extraction_cache" not in tables:
        op.create_table(
            "method_extraction_cache",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("resource_id", sa.String(length=36), sa.ForeignKey("knowledge_resources.id", ondelete="CASCADE"), nullable=False),
            sa.Column("parse_version_id", sa.String(length=36), sa.ForeignKey("resource_parse_versions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("cache_key", sa.String(length=64), nullable=False),
            sa.Column("profile_sha256", sa.String(length=64), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("project_id", "cache_key", name="uq_method_extraction_cache_key"),
        )
    _index("ix_method_extraction_cache_project_id", "method_extraction_cache", ["project_id"])
    _index("ix_method_extraction_cache_resource_id", "method_extraction_cache", ["resource_id"])
    _index("ix_method_extraction_cache_parse_version_id", "method_extraction_cache", ["parse_version_id"])


def downgrade() -> None:
    op.drop_table("method_extraction_cache")
