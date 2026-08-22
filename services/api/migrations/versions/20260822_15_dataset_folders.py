"""Add project-private dataset folders and nullable membership references.

Revision ID: 20260822_15
Revises: 20260822_14
"""

from alembic import op
import sqlalchemy as sa


revision = "20260822_15"
down_revision = "20260822_14"
branch_labels = None
depends_on = None


def _create_index_if_missing(name: str, table: str, columns: list[str]) -> None:
    existing = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "dataset_folders" not in tables:
        op.create_table(
            "dataset_folders",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("project_id", "name", name="uq_dataset_folder_name"),
        )
    _create_index_if_missing("ix_dataset_folders_project_id", "dataset_folders", ["project_id"])

    dataset_columns = {item["name"] for item in sa.inspect(bind).get_columns("datasets")}
    if "folder_id" not in dataset_columns:
        # Nullable makes existing datasets safely land in the explicit
        # "unclassified" collection. This is metadata only; no data file is
        # copied or moved during the migration.
        op.add_column("datasets", sa.Column("folder_id", sa.String(length=36), nullable=True))
    _create_index_if_missing("ix_datasets_folder_id", "datasets", ["folder_id"])


def downgrade() -> None:
    # Forward production migrations retain the nullable reference so historical
    # dataset organization is never silently discarded. Fresh/dev databases can
    # still remove the folder table after clearing memberships explicitly.
    bind = op.get_bind()
    if "dataset_folders" in set(sa.inspect(bind).get_table_names()):
        op.drop_table("dataset_folders")
