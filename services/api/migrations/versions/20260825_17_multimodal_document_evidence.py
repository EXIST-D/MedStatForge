"""Add privacy-gated, version-bound multimodal document evidence.

Revision ID: 20260825_17
Revises: 20260823_16

The relational records deliberately carry provenance, quality and sanitized
evidence only. Original visual binaries remain inside the project-private
storage volume and are never copied into artifact-version records or indexes.
"""

from alembic import op
import sqlalchemy as sa


revision = "20260825_17"
down_revision = "20260823_16"
branch_labels = None
depends_on = None


def _index(name: str, table: str, columns: list[str]) -> None:
    if name not in {item["name"] for item in sa.inspect(op.get_bind()).get_indexes(table)}:
        op.create_index(name, table, columns)


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "image_assets" not in tables:
        op.create_table(
            "image_assets",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("resource_id", sa.String(length=36), sa.ForeignKey("knowledge_resources.id", ondelete="CASCADE"), nullable=False),
            sa.Column("parse_version_id", sa.String(length=36), sa.ForeignKey("resource_parse_versions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("content_sha256", sa.String(length=64), nullable=False),
            sa.Column("storage_path", sa.Text(), nullable=False),
            sa.Column("source_kind", sa.String(length=32), nullable=False),
            sa.Column("page_number", sa.Integer(), nullable=True),
            sa.Column("anchor", sa.String(length=255), nullable=False),
            sa.Column("ordinal", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("mime_type", sa.String(length=120), nullable=False, server_default="image/png"),
            sa.Column("width", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("height", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("byte_size", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("bbox_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("quality_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("privacy_status", sa.String(length=32), nullable=False, server_default="pending"),
            sa.Column("privacy_reasons_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("processing_status", sa.String(length=32), nullable=False, server_default="queued"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("parse_version_id", "anchor", "ordinal", name="uq_image_asset_parse_anchor"),
        )
    for name, columns in (
        ("ix_image_assets_project_id", ["project_id"]), ("ix_image_assets_resource_id", ["resource_id"]),
        ("ix_image_assets_parse_version_id", ["parse_version_id"]), ("ix_image_assets_content_sha256", ["content_sha256"]),
        ("ix_image_assets_privacy_status", ["privacy_status"]), ("ix_image_assets_processing_status", ["processing_status"]),
    ):
        _index(name, "image_assets", columns)

    if "image_evidence" not in tables:
        op.create_table(
            "image_evidence",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("image_asset_id", sa.String(length=36), sa.ForeignKey("image_assets.id", ondelete="CASCADE"), nullable=False),
            sa.Column("evidence_kind", sa.String(length=32), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("confidence", sa.Float(), nullable=False, server_default="0"),
            sa.Column("processor_name", sa.String(length=120), nullable=False),
            sa.Column("processor_version", sa.String(length=80), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="completed"),
            sa.Column("review_status", sa.String(length=32), nullable=False, server_default="eligible"),
            sa.Column("metadata_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("image_asset_id", "evidence_kind", "text", name="uq_image_evidence_asset_kind_text"),
        )
    for name, columns in (
        ("ix_image_evidence_project_id", ["project_id"]), ("ix_image_evidence_image_asset_id", ["image_asset_id"]),
        ("ix_image_evidence_evidence_kind", ["evidence_kind"]), ("ix_image_evidence_status", ["status"]),
        ("ix_image_evidence_review_status", ["review_status"]),
    ):
        _index(name, "image_evidence", columns)

    if "image_processing_outbox" not in tables:
        op.create_table(
            "image_processing_outbox",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("image_asset_id", sa.String(length=36), sa.ForeignKey("image_assets.id", ondelete="CASCADE"), nullable=False),
            sa.Column("ingestion_job_id", sa.String(length=36), sa.ForeignKey("knowledge_ingestion_jobs.id", ondelete="SET NULL"), nullable=True),
            sa.Column("operation", sa.String(length=24), nullable=False, server_default="process"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="queued"),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
            sa.Column("payload_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("image_asset_id", "operation", "status", name="uq_image_outbox_asset_operation_status"),
        )
    for name, columns in (
        ("ix_image_processing_outbox_project_id", ["project_id"]), ("ix_image_processing_outbox_image_asset_id", ["image_asset_id"]),
        ("ix_image_processing_outbox_ingestion_job_id", ["ingestion_job_id"]), ("ix_image_processing_outbox_status", ["status"]),
    ):
        _index(name, "image_processing_outbox", columns)

    if "image_evidence_index_syncs" not in tables:
        op.create_table(
            "image_evidence_index_syncs",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("image_evidence_id", sa.String(length=36), sa.ForeignKey("image_evidence.id", ondelete="CASCADE"), nullable=False),
            sa.Column("operation", sa.String(length=24), nullable=False, server_default="upsert"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="queued"),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
            sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("image_evidence_id", "operation", "status", name="uq_image_index_evidence_operation_status"),
        )
    for name, columns in (
        ("ix_image_evidence_index_syncs_project_id", ["project_id"]), ("ix_image_evidence_index_syncs_image_evidence_id", ["image_evidence_id"]), ("ix_image_evidence_index_syncs_status", ["status"]),
    ):
        _index(name, "image_evidence_index_syncs", columns)

    if "image_privacy_reviews" not in tables:
        op.create_table(
            "image_privacy_reviews",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("image_asset_id", sa.String(length=36), sa.ForeignKey("image_assets.id", ondelete="CASCADE"), nullable=False),
            sa.Column("decision", sa.String(length=48), nullable=False),
            sa.Column("reviewed_by", sa.String(length=120), nullable=False),
            sa.Column("comment", sa.Text(), nullable=False, server_default=""),
            sa.Column("risk_snapshot_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name, columns in (("ix_image_privacy_reviews_project_id", ["project_id"]), ("ix_image_privacy_reviews_image_asset_id", ["image_asset_id"])):
        _index(name, "image_privacy_reviews", columns)


def downgrade() -> None:
    # Forward corrective migrations are the production rollback path.  This
    # path is retained for clean local development only.
    for table in ("image_privacy_reviews", "image_evidence_index_syncs", "image_processing_outbox", "image_evidence", "image_assets"):
        if table in set(sa.inspect(op.get_bind()).get_table_names()):
            op.drop_table(table)
