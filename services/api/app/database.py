"""Durable storage models for MedStatForge's private local workspaces.

PostgreSQL is used in Docker.  SQLite is intentionally supported for hermetic API
tests and local diagnostics; both backends share the same repository contract.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class ProjectRecord(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ResourceRecord(Base):
    __tablename__ = "knowledge_resources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(40), nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    storage_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    extracted_text: Mapped[str] = mapped_column(Text, nullable=False)
    active_parse_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # The source row remains authoritative while in the recycle bin.  Query
    # paths must always require ``active`` before returning source-derived
    # text, evidence or a file path.
    lifecycle_state: Mapped[str] = mapped_column(String(24), nullable=False, default="active", index=True)
    trashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ChunkRecord(Base):
    __tablename__ = "knowledge_chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    resource_id: Mapped[str] = mapped_column(ForeignKey("knowledge_resources.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    section: Mapped[str] = mapped_column(String(160), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    file_type: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    chunk_level: Mapped[int] = mapped_column(Integer, nullable=False, default=3, index=True)
    chunk_idx: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    parent_chunk_id: Mapped[str] = mapped_column(String(512), nullable=False, default="", index=True)
    root_chunk_id: Mapped[str] = mapped_column(String(512), nullable=False, default="", index=True)
    parse_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)


class ResourceParseVersionRecord(Base):
    """Metadata-only record for one deterministic resource parser/OCR pass."""

    __tablename__ = "resource_parse_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    resource_id: Mapped[str] = mapped_column(ForeignKey("knowledge_resources.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed")
    parser_version: Mapped[str] = mapped_column(String(64), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    quality_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class MethodRegionRecord(Base):
    """A bounded page/section range selected for method extraction."""

    __tablename__ = "method_regions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    resource_id: Mapped[str] = mapped_column(ForeignKey("knowledge_resources.id", ondelete="CASCADE"), index=True)
    parse_version_id: Mapped[str] = mapped_column(ForeignKey("resource_parse_versions.id", ondelete="CASCADE"), index=True)
    heading: Mapped[str] = mapped_column(String(255), nullable=False)
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    chunk_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="candidate")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class MethodProfileRecord(Base):
    __tablename__ = "method_profiles"

    resource_id: Mapped[str] = mapped_column(ForeignKey("knowledge_resources.id", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="completed")
    profile_json: Mapped[str] = mapped_column(Text, nullable=False)
    parse_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    extractor_version: Mapped[str] = mapped_column(String(64), nullable=False, default="legacy")
    prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model_route: Mapped[str | None] = mapped_column(String(120), nullable=True)
    cache_key: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class MethodExtractionCacheRecord(Base):
    """Project-scoped cache metadata; the active MethodProfile remains canonical."""

    __tablename__ = "method_extraction_cache"
    __table_args__ = (UniqueConstraint("project_id", "cache_key", name="uq_method_extraction_cache_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    resource_id: Mapped[str] = mapped_column(ForeignKey("knowledge_resources.id", ondelete="CASCADE"), index=True)
    parse_version_id: Mapped[str] = mapped_column(ForeignKey("resource_parse_versions.id", ondelete="CASCADE"), index=True)
    cache_key: Mapped[str] = mapped_column(String(64), nullable=False)
    profile_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class EvidenceAssertionRecord(Base):
    """Evidence verdict metadata; source text stays exclusively in chunks."""

    __tablename__ = "evidence_assertions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    resource_id: Mapped[str | None] = mapped_column(ForeignKey("knowledge_resources.id", ondelete="CASCADE"), nullable=True, index=True)
    parse_version_id: Mapped[str | None] = mapped_column(ForeignKey("resource_parse_versions.id", ondelete="CASCADE"), nullable=True, index=True)
    assertion_type: Mapped[str] = mapped_column(String(24), nullable=False)
    subject_field: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="unknown", index=True)
    confidence: Mapped[float] = mapped_column(nullable=False, default=0.0)
    scope_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class AssertionEvidenceLinkRecord(Base):
    __tablename__ = "assertion_evidence_links"
    __table_args__ = (UniqueConstraint("assertion_id", "chunk_id", "stance", name="uq_assertion_evidence_link"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    assertion_id: Mapped[str] = mapped_column(ForeignKey("evidence_assertions.id", ondelete="CASCADE"), index=True)
    chunk_id: Mapped[str] = mapped_column(ForeignKey("knowledge_chunks.id", ondelete="CASCADE"), index=True)
    resource_id: Mapped[str] = mapped_column(ForeignKey("knowledge_resources.id", ondelete="CASCADE"), index=True)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section: Mapped[str | None] = mapped_column(String(160), nullable=True)
    stance: Mapped[str] = mapped_column(String(16), nullable=False)
    verifier_result: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ProjectIndexVersionRecord(Base):
    """One blue/green project knowledge index snapshot."""

    __tablename__ = "project_index_versions"
    __table_args__ = (UniqueConstraint("project_id", "collection_name", name="uq_project_index_collection"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    collection_name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="building", index=True)
    config_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    validation_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ResourceRelationshipRecord(Base):
    """Explicit duplicate/version relationship; resources are never merged silently."""

    __tablename__ = "resource_relationships"
    __table_args__ = (UniqueConstraint("project_id", "source_resource_id", "target_resource_id", "relationship_type", name="uq_resource_relationship"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    source_resource_id: Mapped[str] = mapped_column(ForeignKey("knowledge_resources.id", ondelete="CASCADE"), index=True)
    target_resource_id: Mapped[str] = mapped_column(ForeignKey("knowledge_resources.id", ondelete="CASCADE"), index=True)
    relationship_type: Mapped[str] = mapped_column(String(32), nullable=False)
    similarity_score: Mapped[float | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class DatasetFolderRecord(Base):
    """A project-local organizing label; it never relocates private source files."""

    __tablename__ = "dataset_folders"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_dataset_folder_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    lifecycle_state: Mapped[str] = mapped_column(String(24), nullable=False, default="active", index=True)
    trashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class DatasetRecord(Base):
    __tablename__ = "datasets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    profile_json: Mapped[str] = mapped_column(Text, nullable=False)
    # Intentionally a plain reference rather than a database FK: the frozen
    # legacy baseline creates ``datasets`` before later optional organizer
    # tables. Ownership is verified by every assignment endpoint.
    folder_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    lifecycle_state: Mapped[str] = mapped_column(String(24), nullable=False, default="active", index=True)
    trashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class DataBundleRecord(Base):
    """A project-private declaration of how multiple immutable datasets relate."""

    __tablename__ = "data_bundles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    research_question: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="needs_validation", index=True)
    validation_report_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    confirmation_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    lifecycle_state: Mapped[str] = mapped_column(String(24), nullable=False, default="active", index=True)
    trashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class DataBundleMemberRecord(Base):
    __tablename__ = "data_bundle_members"
    __table_args__ = (UniqueConstraint("data_bundle_id", "dataset_id", name="uq_data_bundle_member_dataset"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    data_bundle_id: Mapped[str] = mapped_column(ForeignKey("data_bundles.id", ondelete="CASCADE"), index=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id", ondelete="RESTRICT"), index=True)
    role: Mapped[str] = mapped_column(String(40), nullable=False)
    label: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class DataBundleLinkRecord(Base):
    __tablename__ = "data_bundle_links"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    data_bundle_id: Mapped[str] = mapped_column(ForeignKey("data_bundles.id", ondelete="CASCADE"), index=True)
    left_dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id", ondelete="RESTRICT"), index=True)
    right_dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id", ondelete="RESTRICT"), index=True)
    left_key: Mapped[str] = mapped_column(String(255), nullable=False)
    right_key: Mapped[str] = mapped_column(String(255), nullable=False)
    cardinality: Mapped[str] = mapped_column(String(24), nullable=False)
    join_type: Mapped[str] = mapped_column(String(16), nullable=False)
    time_alignment: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")


class VariableConceptRecord(Base):
    __tablename__ = "variable_concepts"
    __table_args__ = (UniqueConstraint("data_bundle_id", "name", name="uq_variable_concept_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    data_bundle_id: Mapped[str] = mapped_column(ForeignKey("data_bundles.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    bindings_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")


class BundleValidationReportRecord(Base):
    """Sanitized cross-file audit output.  It never contains identifiers or rows."""

    __tablename__ = "bundle_validation_reports"
    __table_args__ = (UniqueConstraint("data_bundle_id", "version", name="uq_bundle_validation_report_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    data_bundle_id: Mapped[str] = mapped_column(ForeignKey("data_bundles.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="needs_human_review")
    report_json: Mapped[str] = mapped_column(Text, nullable=False)
    input_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class CompositeAnalysisPlanRecord(Base):
    """Parent plan that orchestrates already-reviewed child analysis plans."""

    __tablename__ = "composite_analysis_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    data_bundle_id: Mapped[str] = mapped_column(ForeignKey("data_bundles.id", ondelete="RESTRICT"), index=True)
    research_question: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft", index=True)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    confirmation_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    lifecycle_state: Mapped[str] = mapped_column(String(24), nullable=False, default="active", index=True)
    trashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class CompositePlanItemRecord(Base):
    __tablename__ = "composite_plan_items"
    __table_args__ = (UniqueConstraint("composite_plan_id", "ordinal", name="uq_composite_plan_item_ordinal"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    composite_plan_id: Mapped[str] = mapped_column(ForeignKey("composite_analysis_plans.id", ondelete="CASCADE"), index=True)
    analysis_plan_id: Mapped[str] = mapped_column(ForeignKey("analysis_plans.id", ondelete="RESTRICT"), index=True)
    input_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="single_dataset")
    required_roles_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    depends_on_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    label: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class CompositeRunRecord(Base):
    __tablename__ = "composite_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    composite_plan_id: Mapped[str] = mapped_column(ForeignKey("composite_analysis_plans.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="等待 Redis Worker 编排")
    result_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CompositeRunItemRecord(Base):
    __tablename__ = "composite_run_items"
    __table_args__ = (UniqueConstraint("composite_run_id", "composite_plan_item_id", name="uq_composite_run_item"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    composite_run_id: Mapped[str] = mapped_column(ForeignKey("composite_runs.id", ondelete="CASCADE"), index=True)
    composite_plan_item_id: Mapped[str] = mapped_column(ForeignKey("composite_plan_items.id", ondelete="RESTRICT"), index=True)
    analysis_run_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class PlanRecord(Base):
    __tablename__ = "analysis_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    research_question: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    dataset_id: Mapped[str | None] = mapped_column(ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True)
    config_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    validation_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    approval_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    plan_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lifecycle_state: Mapped[str] = mapped_column(String(24), nullable=False, default="active", index=True)
    trashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class RunRecord(Base):
    __tablename__ = "analysis_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("analysis_plans.id", ondelete="CASCADE"), index=True)
    job_type: Mapped[str] = mapped_column(String(24), nullable=False, default="execute")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    output_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    artifacts_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    results_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ResultInterpretationRecord(Base):
    """A reviewable interpretation of one validated execution result."""
    __tablename__ = "result_interpretations"

    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    interpretation_json: Mapped[str] = mapped_column(Text, nullable=False)
    quality_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class ResultExportRecord(Base):
    """One private, manifest-backed delivery archive for a completed run.

    The archive contains only the API's allow-listed research deliverables;
    source files and patient-level working data are deliberately excluded.
    """

    __tablename__ = "result_exports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="completed")
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    manifest_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class EvidenceMapRecord(Base):
    """Scientific claims and their bounded evidence references."""
    __tablename__ = "evidence_maps"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True, index=True)
    map_json: Mapped[str] = mapped_column(Text, nullable=False)
    quality_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ScientificDraftRecord(Base):
    """Versioned manuscript fragment generated from an EvidenceMap."""
    __tablename__ = "scientific_drafts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"), index=True)
    evidence_map_id: Mapped[str] = mapped_column(ForeignKey("evidence_maps.id", ondelete="RESTRICT"), index=True)
    requirements_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    draft_json: Mapped[str] = mapped_column(Text, nullable=False)
    quality_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class AgentTraceRecord(Base):
    """Sanitized Agent lifecycle trace; token and document content are excluded."""
    __tablename__ = "agent_traces"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[str | None] = mapped_column(ForeignKey("research_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    workflow_id: Mapped[str | None] = mapped_column(ForeignKey("research_workflows.id", ondelete="SET NULL"), nullable=True, index=True)
    trace_kind: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="completed")
    events_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    summary_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class WorkflowReplayRecord(Base):
    """A deterministic validation replay, never a re-execution of an Agent graph."""
    __tablename__ = "workflow_replays"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(ForeignKey("research_workflows.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    replay_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class EvaluationRunRecord(Base):
    """Versioned local Agent regression suite report for one private project."""
    __tablename__ = "agent_evaluations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    suite_version: Mapped[str] = mapped_column(String(40), nullable=False)
    suite_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    run_kind: Mapped[str] = mapped_column(String(48), nullable=False, default="agent_regression", index=True)
    report_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class MethodSynthesisRecord(Base):
    """Immutable-input, project-scoped reduce artifact for multiple papers."""
    __tablename__ = "method_syntheses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    research_question: Mapped[str] = mapped_column(Text, nullable=False)
    resource_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    profile_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    synthesis_json: Mapped[str] = mapped_column(Text, nullable=False)
    input_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="completed")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class ReproductionPlanRecord(Base):
    """Conservative method-to-dataset mapping; separate from executable plans."""
    __tablename__ = "reproduction_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    method_synthesis_id: Mapped[str] = mapped_column(ForeignKey("method_syntheses.id", ondelete="CASCADE"), index=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    research_question: Mapped[str] = mapped_column(Text, nullable=False)
    profile_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    plan_json: Mapped[str] = mapped_column(Text, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="needs_human_review")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class MemoryProposalRecord(Base):
    """A researcher-reviewable draft for one reusable, aggregate-only lesson.

    Proposals deliberately point to a completed analysis run rather than a
    conversational prompt.  This prevents a model from turning unverified
    dialogue, raw rows, or an unconfirmed plan into durable project memory.
    """

    __tablename__ = "memory_proposals"
    __table_args__ = (UniqueConstraint("project_id", "canonical_sha256", "status", name="uq_memory_proposal_canonical_status"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    source_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id", ondelete="RESTRICT"), index=True)
    source_artifact_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    content_json: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    semantic_candidates_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft", index=True)
    # A plain reference avoids a cyclic DDL dependency with ``memory_cards``;
    # project ownership is enforced by the memory service before assignment.
    duplicate_of_memory_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    created_by: Mapped[str] = mapped_column(String(40), nullable=False, default="researcher")
    model_metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    review_comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reviewed_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class MemoryCardRecord(Base):
    """Approved long-term project memory; all text is researcher-reviewable."""

    __tablename__ = "memory_cards"
    __table_args__ = (UniqueConstraint("project_id", "canonical_sha256", name="uq_memory_card_canonical"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    proposal_id: Mapped[str] = mapped_column(ForeignKey("memory_proposals.id", ondelete="RESTRICT"), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    memory_type: Mapped[str] = mapped_column(String(40), nullable=False, default="analysis_lesson", index=True)
    content_json: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="approved", index=True)
    approved_by: Mapped[str] = mapped_column(String(120), nullable=False)
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    revoked_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoke_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class MemorySourceRecord(Base):
    """Provenance references for a MemoryCard; raw source body stays elsewhere."""

    __tablename__ = "memory_sources"
    __table_args__ = (UniqueConstraint("memory_id", "artifact_type", "artifact_id", "artifact_version", name="uq_memory_source_artifact"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    memory_id: Mapped[str] = mapped_column(ForeignKey("memory_cards.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    artifact_type: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_id: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_role: Mapped[str] = mapped_column(String(40), nullable=False, default="completed_analysis")
    source_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class MemoryGraphSyncRecord(Base):
    """Durable outbox for the rebuildable Neo4j projection of approved memory."""

    __tablename__ = "memory_graph_syncs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    memory_id: Mapped[str] = mapped_column(ForeignKey("memory_cards.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    operation: Mapped[str] = mapped_column(String(24), nullable=False, default="upsert")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued", index=True)
    projection_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class MemoryIndexSyncRecord(Base):
    """Durable outbox for the separate Milvus long-memory retrieval index."""

    __tablename__ = "memory_index_syncs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    memory_id: Mapped[str] = mapped_column(ForeignKey("memory_cards.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    operation: Mapped[str] = mapped_column(String(24), nullable=False, default="upsert")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued", index=True)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class MemoryRetrievalAuditRecord(Base):
    """Query-hash-only audit of long-memory retrieval; prompts are not copied."""

    __tablename__ = "memory_retrieval_audits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[str | None] = mapped_column(ForeignKey("research_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    query_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    strategy: Mapped[str] = mapped_column(String(64), nullable=False)
    memory_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    result_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ImageAssetRecord(Base):
    """One version-bound, project-private visual occurrence in a resource.

    The original binary stays under ``STORAGE_ROOT``.  This row carries only
    source location, quality and privacy status so retrieval, audit and Agent
    layers can enforce the visual evidence boundary without treating images as
    ordinary text chunks.
    """

    __tablename__ = "image_assets"
    __table_args__ = (
        UniqueConstraint("parse_version_id", "anchor", "ordinal", name="uq_image_asset_parse_anchor"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    resource_id: Mapped[str] = mapped_column(ForeignKey("knowledge_resources.id", ondelete="CASCADE"), index=True)
    parse_version_id: Mapped[str] = mapped_column(ForeignKey("resource_parse_versions.id", ondelete="CASCADE"), index=True)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    source_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    anchor: Mapped[str] = mapped_column(String(255), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False, default="image/png")
    width: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    height: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    bbox_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    quality_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    privacy_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    privacy_reasons_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    processing_status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class ImageEvidenceRecord(Base):
    """A sanitized, cited OCR/caption/tag result; never a raw image payload."""

    __tablename__ = "image_evidence"
    __table_args__ = (UniqueConstraint("image_asset_id", "evidence_kind", "text", name="uq_image_evidence_asset_kind_text"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    image_asset_id: Mapped[str] = mapped_column(ForeignKey("image_assets.id", ondelete="CASCADE"), index=True)
    evidence_kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(nullable=False, default=0.0)
    processor_name: Mapped[str] = mapped_column(String(120), nullable=False)
    processor_version: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed", index=True)
    review_status: Mapped[str] = mapped_column(String(32), nullable=False, default="eligible", index=True)
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class ImageProcessingOutboxRecord(Base):
    """Durable local-vision work queue; API requests never process images."""

    __tablename__ = "image_processing_outbox"
    __table_args__ = (UniqueConstraint("image_asset_id", "operation", "status", name="uq_image_outbox_asset_operation_status"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    image_asset_id: Mapped[str] = mapped_column(ForeignKey("image_assets.id", ondelete="CASCADE"), index=True)
    ingestion_job_id: Mapped[str | None] = mapped_column(ForeignKey("knowledge_ingestion_jobs.id", ondelete="SET NULL"), nullable=True, index=True)
    operation: Mapped[str] = mapped_column(String(24), nullable=False, default="process")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class ImageEvidenceIndexSyncRecord(Base):
    """Separate index outbox so evidence persistence remains authoritative."""

    __tablename__ = "image_evidence_index_syncs"
    __table_args__ = (UniqueConstraint("image_evidence_id", "operation", "status", name="uq_image_index_evidence_operation_status"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    image_evidence_id: Mapped[str] = mapped_column(ForeignKey("image_evidence.id", ondelete="CASCADE"), index=True)
    operation: Mapped[str] = mapped_column(String(24), nullable=False, default="upsert")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class ImagePrivacyReviewRecord(Base):
    """Explicit local-researcher privacy decision for one visual asset."""

    __tablename__ = "image_privacy_reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    image_asset_id: Mapped[str] = mapped_column(ForeignKey("image_assets.id", ondelete="CASCADE"), index=True)
    decision: Mapped[str] = mapped_column(String(48), nullable=False)
    reviewed_by: Mapped[str] = mapped_column(String(120), nullable=False)
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    risk_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ArtifactVersionRecord(Base):
    """Append-only index for durable research artifacts and their revisions."""
    __tablename__ = "artifact_versions"
    __table_args__ = (UniqueConstraint("project_id", "artifact_type", "artifact_id", "version", name="uq_artifact_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    artifact_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    artifact_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_version_id: Mapped[str | None] = mapped_column(ForeignKey("artifact_versions.id", ondelete="SET NULL"), nullable=True)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    reason: Mapped[str] = mapped_column(String(80), nullable=False, default="unspecified")
    schema_version: Mapped[str] = mapped_column(String(40), nullable=False, default="artifact/v1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class TrashEntryRecord(Base):
    """Append-only lifecycle record for one recoverable project object.

    The entry contains only object references, file-location metadata and
    aggregate dependency counts.  It never duplicates source text, image
    pixels, patient rows or an artifact's sensitive content.
    """

    __tablename__ = "trash_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    object_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    object_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="trashed", index=True)
    reason: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    original_location_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    storage_manifest_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    dependency_summary_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    purge_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    restored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class TrashOperationRecord(Base):
    """Retryable projection/storage operation for a recycle-bin transition."""

    __tablename__ = "trash_operations"
    __table_args__ = (UniqueConstraint("trash_entry_id", "operation", "status", name="uq_trash_operation_entry_status"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    trash_entry_id: Mapped[str] = mapped_column(ForeignKey("trash_entries.id", ondelete="CASCADE"), index=True)
    object_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    object_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    operation: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class ProjectStateSnapshotRecord(Base):
    """Immutable reference-only materialization of one project's research state."""
    __tablename__ = "project_state_snapshots"
    __table_args__ = (UniqueConstraint("project_id", "revision", name="uq_project_state_snapshot_revision"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    state_json: Mapped[str] = mapped_column(Text, nullable=False)
    state_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class WorkflowEventRecord(Base):
    """Sanitized operational event used for SSE replay and audit timelines."""
    __tablename__ = "workflow_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[str | None] = mapped_column(ForeignKey("research_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    workflow_id: Mapped[str | None] = mapped_column(ForeignKey("research_workflows.id", ondelete="SET NULL"), nullable=True, index=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    agent_type: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    schema_version: Mapped[str] = mapped_column(String(40), nullable=False, default="sse-event/v1")
    payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    user_visible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class PromptDefinitionRecord(Base):
    """Auditable, code-owned prompt registry; prompt changes are explicit versions."""
    __tablename__ = "prompt_definitions"
    __table_args__ = (UniqueConstraint("prompt_key", "version", name="uq_prompt_definition_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    prompt_key: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ModelInvocationRecord(Base):
    """Provider-neutral model-call telemetry; no prompt inputs, tokens or secrets."""
    __tablename__ = "model_invocations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    session_id: Mapped[str | None] = mapped_column(ForeignKey("research_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    workflow_id: Mapped[str | None] = mapped_column(ForeignKey("research_workflows.id", ondelete="SET NULL"), nullable=True, index=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    role: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="openai-compatible")
    model_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    prompt_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    config_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ResearchWorkflowRecord(Base):
    """Durable Parent Graph state, storing references and contracts only."""
    __tablename__ = "research_workflows"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[str | None] = mapped_column(ForeignKey("research_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    request_message: Mapped[str] = mapped_column(Text, nullable=False)
    route_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    state_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class RagTraceRecord(Base):
    __tablename__ = "rag_traces"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed")
    trace_json: Mapped[str] = mapped_column(Text, nullable=False)
    result_chunk_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class ResearchSessionRecord(Base):
    """Durable project-scoped conversation state; never shared across projects."""
    __tablename__ = "research_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    persistent_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    pending_hitl_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    # A concise structured route, not a copy of the latest user message.
    # Message history remains in ``research_messages``; long-term facts remain
    # project artifacts rather than this session selection record.
    current_intent: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    active_workflow_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    active_task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    selected_dataset_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    selected_plan_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    selected_resource_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    # Retrieval references only. Long-memory prose remains in memory_cards;
    # keeping IDs here lets a restored session show what context was used.
    selected_memory_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    recent_artifact_refs_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class ResearchMessageRecord(Base):
    """One persisted user or agent turn with only structured, non-secret metadata."""
    __tablename__ = "research_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("research_sessions.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class KnowledgeIngestionJobRecord(Base):
    """Durable, project-private progress record for one uploaded knowledge file."""
    __tablename__ = "knowledge_ingestion_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(40), nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued")
    message: Mapped[str] = mapped_column(Text, nullable=False, default="等待上传")
    steps_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    resource_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


database_url = os.getenv("DATABASE_URL", "sqlite:////tmp/medstatforge.db")
engine = create_engine(
    database_url,
    future=True,
    connect_args={"check_same_thread": False} if database_url.startswith("sqlite") else {},
    pool_pre_ping=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_database() -> None:
    """Upgrade schema through Alembic; application startup never calls create_all."""
    from app.db_migrations import upgrade_database

    upgrade_database()
