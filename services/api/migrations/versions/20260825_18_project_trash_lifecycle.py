"""Add recoverable project-object lifecycle and durable recycle-bin outbox.

Revision ID: 20260825_18
Revises: 20260825_17

The migration only expands schema.  It does not backfill or move source files:
all existing objects remain ``active`` through the server default, while new
delete requests create an auditable TrashEntry plus worker operations.
"""

from alembic import op
import sqlalchemy as sa


revision = "20260825_18"
down_revision = "20260825_17"
branch_labels = None
depends_on = None


_LIFECYCLE_TABLES = (
    "knowledge_resources",
    "datasets",
    "dataset_folders",
    "data_bundles",
    "composite_analysis_plans",
    "analysis_plans",
)


def _columns(table: str) -> set[str]:
    return {item["name"] for item in sa.inspect(op.get_bind()).get_columns(table)}


def _indexes(table: str) -> set[str]:
    return {item["name"] for item in sa.inspect(op.get_bind()).get_indexes(table)}


def _index(name: str, table: str, columns: list[str]) -> None:
    if name not in _indexes(table):
        op.create_index(name, table, columns)


def upgrade() -> None:
    for table in _LIFECYCLE_TABLES:
        columns = _columns(table)
        if "lifecycle_state" not in columns:
            op.add_column(table, sa.Column("lifecycle_state", sa.String(length=24), nullable=False, server_default="active"))
        if "trashed_at" not in columns:
            op.add_column(table, sa.Column("trashed_at", sa.DateTime(timezone=True), nullable=True))
        _index(f"ix_{table}_lifecycle_state", table, ["lifecycle_state"])

    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "trash_entries" not in tables:
        op.create_table(
            "trash_entries",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("object_type", sa.String(length=48), nullable=False),
            sa.Column("object_id", sa.String(length=64), nullable=False),
            sa.Column("display_name", sa.String(length=255), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="trashed"),
            sa.Column("reason", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("original_location_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("storage_manifest_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("dependency_summary_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("metadata_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("purge_after", sa.DateTime(timezone=True), nullable=True),
            sa.Column("restored_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("purged_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name, columns in (
        ("ix_trash_entries_project_id", ["project_id"]),
        ("ix_trash_entries_object_type", ["object_type"]),
        ("ix_trash_entries_object_id", ["object_id"]),
        ("ix_trash_entries_status", ["status"]),
        ("ix_trash_entries_purge_after", ["purge_after"]),
    ):
        _index(name, "trash_entries", columns)

    if "trash_operations" not in tables:
        op.create_table(
            "trash_operations",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("trash_entry_id", sa.String(length=36), sa.ForeignKey("trash_entries.id", ondelete="CASCADE"), nullable=False),
            sa.Column("object_type", sa.String(length=48), nullable=False),
            sa.Column("object_id", sa.String(length=64), nullable=False),
            sa.Column("operation", sa.String(length=32), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="queued"),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("payload_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
            sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("trash_entry_id", "operation", "status", name="uq_trash_operation_entry_status"),
        )
    for name, columns in (
        ("ix_trash_operations_project_id", ["project_id"]),
        ("ix_trash_operations_trash_entry_id", ["trash_entry_id"]),
        ("ix_trash_operations_object_type", ["object_type"]),
        ("ix_trash_operations_object_id", ["object_id"]),
        ("ix_trash_operations_status", ["status"]),
    ):
        _index(name, "trash_operations", columns)


def downgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "trash_operations" in tables:
        op.drop_table("trash_operations")
    if "trash_entries" in tables:
        op.drop_table("trash_entries")
    for table in _LIFECYCLE_TABLES:
        columns = _columns(table)
        if "trashed_at" in columns:
            op.drop_column(table, "trashed_at")
        if "lifecycle_state" in columns:
            op.drop_column(table, "lifecycle_state")
