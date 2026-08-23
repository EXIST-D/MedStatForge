"""Pydantic contracts for the MedStatForge research workflow.

These objects are the machine-to-machine boundary between the orchestrator,
specialist agents, deterministic tools and the statistical runtime.  Natural
language remains valid for user-facing summaries, but durable workflow state
must use one of these typed objects.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ContractModel(BaseModel):
    """Keep contracts forward-compatible while rejecting accidental tuples."""

    model_config = ConfigDict(extra="allow", validate_assignment=True)


class ArtifactRef(ContractModel):
    artifact_id: str
    kind: str
    uri: str | None = None
    version: str | None = None
    sha256: str | None = None
    media_type: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class StudyContext(ContractModel):
    project_id: str
    session_id: str | None = None
    research_question: str | None = None
    study_design: str | None = None
    user_constraints: list[str] = Field(default_factory=list)
    dataset_ids: list[str] = Field(default_factory=list)
    document_ids: list[str] = Field(default_factory=list)
    artifact_refs: list[ArtifactRef] = Field(default_factory=list)


class ProjectState(ContractModel):
    """Durable research references only; never embed raw documents or rows."""

    project_id: str
    schema_version: Literal["project-state/v1"] = "project-state/v1"
    revision: int | None = None
    snapshot_id: str | None = None
    research_context: dict[str, Any] = Field(default_factory=dict)
    document_ids: list[str] = Field(default_factory=list)
    dataset_ids: list[str] = Field(default_factory=list)
    data_bundle_ids: list[str] = Field(default_factory=list)
    composite_analysis_plan_ids: list[str] = Field(default_factory=list)
    composite_run_ids: list[str] = Field(default_factory=list)
    index_version_ids: list[str] = Field(default_factory=list)
    method_profile_ids: list[str] = Field(default_factory=list)
    method_synthesis_ids: list[str] = Field(default_factory=list)
    reproduction_plan_ids: list[str] = Field(default_factory=list)
    dataset_profile_ids: list[str] = Field(default_factory=list)
    analysis_plan_ids: list[str] = Field(default_factory=list)
    analysis_run_ids: list[str] = Field(default_factory=list)
    evidence_map_ids: list[str] = Field(default_factory=list)
    manuscript_ids: list[str] = Field(default_factory=list)
    long_term_memory_ids: list[str] = Field(default_factory=list)
    decisions: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    active_workflow_ids: list[str] = Field(default_factory=list)
    pending_hitl: list[dict[str, Any]] = Field(default_factory=list)
    artifact_refs: list[ArtifactRef] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=_utc_now)


class SessionState(ContractModel):
    """Project-scoped research conversation state, resumable without raw data."""

    session_id: str
    project_id: str
    schema_version: Literal["session-state/v1"] = "session-state/v1"
    title: str
    persistent_summary: str = ""
    current_intent: str | None = None
    pending_hitl: dict[str, Any] | None = None
    active_workflow_id: str | None = None
    active_task_id: str | None = None
    selected_dataset_id: str | None = None
    selected_plan_id: str | None = None
    selected_resource_ids: list[str] = Field(default_factory=list)
    recent_artifact_refs: list[ArtifactRef] = Field(default_factory=list)
    selected_memory_ids: list[str] = Field(default_factory=list)
    message_count: int = 0
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)


class MemoryStatement(ContractModel):
    """A reviewable, derived statement; never a copied source passage."""

    statement_id: str
    text: str = Field(min_length=1, max_length=800)
    kind: Literal["workflow_lesson", "method_lesson", "result_lesson", "safety_constraint", "limitation"]
    confidence: float = Field(ge=0.0, le=1.0)


class MemoryEntity(ContractModel):
    """Project-scoped entity used by the Neo4j provenance/timeline projection."""

    key: str = Field(min_length=1, max_length=180)
    label: str = Field(min_length=1, max_length=240)
    kind: Literal["profile", "event", "method", "dataset", "outcome", "constraint", "workflow"]
    occurred_at: datetime | None = None


class MemorySourceRef(ContractModel):
    artifact_type: str
    artifact_id: str
    artifact_version: int | None = None
    source_role: str = "completed_analysis"
    source_sha256: str | None = None


class MemoryContent(ContractModel):
    schema_version: Literal["memory-content/v1"] = "memory-content/v1"
    summary: str = Field(min_length=1, max_length=2_000)
    statements: list[MemoryStatement] = Field(min_length=1, max_length=12)
    entities: list[MemoryEntity] = Field(default_factory=list, max_length=24)
    event_at: datetime | None = None


class MemoryCard(ContractModel):
    memory_id: str
    project_id: str
    proposal_id: str
    title: str
    memory_type: str = "analysis_lesson"
    status: Literal["approved", "revoked", "superseded"] = "approved"
    content: MemoryContent
    source_refs: list[MemorySourceRef] = Field(default_factory=list)
    approved_by: str
    approved_at: datetime
    revoked_at: datetime | None = None
    revoke_reason: str = ""


class AgentWorkingState(ContractModel):
    """Bounded per-task runtime state; not a substitute for ProjectState."""

    task_id: str
    project_id: str
    session_id: str | None = None
    workflow_id: str | None = None
    agent_type: str
    status: Literal["queued", "running", "awaiting_hitl", "completed", "failed", "cancelled"] = "queued"
    input_artifact_refs: list[ArtifactRef] = Field(default_factory=list)
    output_artifact_refs: list[ArtifactRef] = Field(default_factory=list)
    started_at: datetime | None = None
    finished_at: datetime | None = None


class SSEEvent(ContractModel):
    """Transport envelope shared by Agent, RAG, Tool and HITL events."""

    event_id: str
    schema_version: Literal["sse-event/v1"] = "sse-event/v1"
    event_type: str
    occurred_at: datetime = Field(default_factory=_utc_now)
    project_id: str
    session_id: str | None = None
    workflow_id: str | None = None
    task_id: str | None = None
    agent_type: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    transient: bool = False


class PromptDescriptor(ContractModel):
    key: str
    version: str
    sha256: str
    status: str = "active"


class ModelRouteDescriptor(ContractModel):
    role: str
    provider: str = "openai-compatible"
    model: str | None = None
    fallback_model: str | None = None
    timeout_seconds: float
    max_retries: int
    enabled: bool


class ExecutionState(ContractModel):
    execution_id: str
    project_id: str
    plan_id: str
    plan_hash: str
    job_id: str | None = None
    run_id: str | None = None
    status: Literal["draft", "awaiting_confirmation", "approved", "queued", "running", "completed", "failed"]
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)


class RequestRoute(ContractModel):
    intent: Literal[
        "direct_chat",
        "rag_qa",
        "evidence_synthesis",
        "method_extraction",
        "data_exploration",
        "analysis_planning",
        "method_reproduction",
        "result_interpretation",
        "scientific_writing",
        "full_research_workflow",
    ]
    complexity: Literal["simple", "specialist", "workflow"]
    required_agents: list[str] = Field(default_factory=list)
    required_artifacts: list[str] = Field(default_factory=list)
    parallelizable: bool = False
    rationale: str | None = None


class EvidenceItem(ContractModel):
    claim: str
    document_id: str
    section: str | None = None
    page: int | None = None
    chunk_id: str | None = None
    evidence_text: str | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence_type: Literal["extracted", "inferred", "unknown"] = "extracted"


class EvidenceBundle(ContractModel):
    topic: str
    synthesis: str = ""
    evidence: list[EvidenceItem] = Field(default_factory=list)
    agreements: list[str] = Field(default_factory=list)
    disagreements: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    retrieval_trace_id: str | None = None


class AssertionEvidenceLink(ContractModel):
    chunk_id: str
    resource_id: str
    page: int | None = None
    section: str | None = None
    stance: Literal["supports", "contradicts", "neutral"] = "neutral"
    verifier_result: Literal["rule_match", "counter_search", "human_review"] = "rule_match"


class EvidenceAssertion(ContractModel):
    """A claim that can be independently checked against bounded evidence."""

    assertion_id: str
    project_id: str
    resource_id: str | None = None
    parse_version_id: str | None = None
    statement: str
    assertion_type: Literal["reported", "inferred", "negative", "recommendation"]
    subject_field: str
    status: Literal["supported", "contradicted", "insufficient", "unknown"] = "unknown"
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    scope: dict[str, Any] = Field(default_factory=dict)
    evidence_links: list[AssertionEvidenceLink] = Field(default_factory=list)


class VariableRole(ContractModel):
    name: str
    role: Literal[
        "outcome",
        "exposure",
        "predictor",
        "covariate",
        "mediator",
        "moderator",
        "group",
        "time",
        "event",
        "unknown",
    ] = "unknown"
    evidence_refs: list[str] = Field(default_factory=list)
    evidence_type: Literal["extracted", "inferred", "unknown"] = "unknown"


class StatisticalMethod(ContractModel):
    method: str
    purpose: str = ""
    outcome: list[str] = Field(default_factory=list)
    predictors: list[str] = Field(default_factory=list)
    covariates: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    diagnostics: list[str] = Field(default_factory=list)
    effect_measure: str | None = None
    confidence_interval: str | None = None
    software: str | None = None
    packages: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    evidence_type: Literal["extracted", "inferred", "unknown"] = "unknown"


class MethodField(ContractModel):
    """One field-level extraction with explicit evidence and completeness."""

    field: str
    value: Any | None = None
    status: Literal["reported", "inferred", "unknown", "conflicted"] = "unknown"
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence_refs: list[str] = Field(default_factory=list)
    scope: dict[str, Any] = Field(default_factory=dict)
    warning: str | None = None


class MethodProfile(ContractModel):
    profile_id: str
    document_id: str
    study_design: str | None = None
    population: str | None = None
    sample_size: int | None = None
    primary_outcomes: list[str] = Field(default_factory=list)
    secondary_outcomes: list[str] = Field(default_factory=list)
    variables: list[VariableRole] = Field(default_factory=list)
    preprocessing: list[str] = Field(default_factory=list)
    missing_data_strategy: str | None = None
    descriptive_analysis: list[str] = Field(default_factory=list)
    statistical_methods: list[StatisticalMethod] = Field(default_factory=list)
    model_selection_strategy: str | None = None
    sensitivity_analysis: list[str] = Field(default_factory=list)
    subgroup_analysis: list[str] = Field(default_factory=list)
    multiple_testing_strategy: str | None = None
    tables: list[str] = Field(default_factory=list)
    figures: list[str] = Field(default_factory=list)
    reproducible_steps: list[str] = Field(default_factory=list)
    unavailable_information: list[str] = Field(default_factory=list)
    inferred_information: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    parse_version_id: str | None = None
    extractor_version: str = "legacy"
    prompt_version: str | None = None
    model_route: str | None = None
    cache_key: str | None = None
    extraction_status: Literal["completed", "partial", "failed"] = "partial"
    fields: list[MethodField] = Field(default_factory=list)
    method_region_ids: list[str] = Field(default_factory=list)


class MethodSynthesis(ContractModel):
    """Auditable reduce output across one or more private MethodProfiles."""

    synthesis_id: str = ""
    project_id: str = ""
    resource_ids: list[str] = Field(default_factory=list)
    research_question: str = ""
    schema_version: Literal["method-synthesis/v1"] = "method-synthesis/v1"
    profile_ids: list[str] = Field(default_factory=list)
    common_methods: list[str] = Field(default_factory=list)
    differing_methods: list[str] = Field(default_factory=list)
    common_covariates: list[str] = Field(default_factory=list)
    common_outcomes: list[str] = Field(default_factory=list)
    preprocessing_patterns: list[str] = Field(default_factory=list)
    sensitivity_patterns: list[str] = Field(default_factory=list)
    recommended_reproduction_candidates: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    status: Literal["completed", "partial", "needs_human_review"] = "partial"
    field_consensus: dict[str, dict[str, Any]] = Field(default_factory=dict)
    conflict_matrix: list[dict[str, Any]] = Field(default_factory=list)
    source_parse_versions: dict[str, str] = Field(default_factory=dict)


class ReproductionMapping(ContractModel):
    """One conservative paper-method to current-dataset compatibility decision."""

    source_method: str
    source_paper_ids: list[str] = Field(default_factory=list)
    source_evidence_refs: list[str] = Field(default_factory=list)
    target_variables: list[str] = Field(default_factory=list)
    variable_bindings: dict[str, str] = Field(default_factory=dict)
    missing_target_variables: list[str] = Field(default_factory=list)
    target_runtime_module: str | None = None
    reproducible: bool = False
    adaptation_required: bool = False
    adaptation_reason: str | None = None
    assumptions: list[str] = Field(default_factory=list)


class ReproductionPlan(ContractModel):
    """Read-only mapping artifact; it is not an executable AnalysisPlan."""

    reproduction_plan_id: str = ""
    project_id: str
    method_synthesis_id: str
    dataset_id: str
    dataset_sha256: str = ""
    research_question: str
    schema_version: Literal["reproduction-plan/v1"] = "reproduction-plan/v1"
    method_profiles: list[str] = Field(default_factory=list)
    mappings: list[ReproductionMapping] = Field(default_factory=list)
    directly_reproducible: list[str] = Field(default_factory=list)
    adapted_methods: list[str] = Field(default_factory=list)
    non_reproducible_methods: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    decisions_required: list[str] = Field(default_factory=list)
    status: Literal["draft", "needs_human_review"] = "needs_human_review"
    data_bundle_id: str | None = None


class VariableProfile(ContractModel):
    name: str
    dtype: str = "unknown"
    semantic_type: str | None = None
    n_missing: int = 0
    missing_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    unique_count: int = 0
    possible_role: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class DatasetProfile(ContractModel):
    dataset_id: str
    sha256: str = ""
    rows: int = 0
    columns: int = 0
    variables: list[VariableProfile] = Field(default_factory=list)
    duplicate_rows: int = 0
    candidate_outcomes: list[str] = Field(default_factory=list)
    candidate_exposures: list[str] = Field(default_factory=list)
    candidate_groups: list[str] = Field(default_factory=list)
    candidate_covariates: list[str] = Field(default_factory=list)
    candidate_time_variables: list[str] = Field(default_factory=list)
    candidate_event_variables: list[str] = Field(default_factory=list)
    scale_candidates: list[str] = Field(default_factory=list)
    data_quality_warnings: list[str] = Field(default_factory=list)
    decisions_required: list[str] = Field(default_factory=list)


class DataBundleMember(ContractModel):
    """One immutable Dataset's reviewed purpose within a research data bundle."""

    dataset_id: str
    role: Literal[
        "primary_analysis", "follow_up", "outcomes", "covariates", "measurements",
        "codebook", "auxiliary",
    ] = "auxiliary"
    label: str = ""
    ordinal: int = Field(default=0, ge=0)


class DataBundleLink(ContractModel):
    """A declared relationship, never an implicit row-level merge instruction."""

    link_id: str = ""
    left_dataset_id: str
    right_dataset_id: str
    left_key: str
    right_key: str
    cardinality: Literal["one_to_one", "one_to_many", "many_to_one", "many_to_many"] = "one_to_one"
    join_type: Literal["inner", "left", "right", "full"] = "inner"
    time_alignment: str | None = None
    notes: str = ""


class VariableConceptBinding(ContractModel):
    dataset_id: str
    column: str
    role: str | None = None


class VariableConcept(ContractModel):
    concept_id: str = ""
    name: str
    description: str = ""
    bindings: list[VariableConceptBinding] = Field(default_factory=list)


class BundleLinkAudit(ContractModel):
    link_id: str
    left_dataset_id: str
    right_dataset_id: str
    left_rows: int = Field(ge=0)
    right_rows: int = Field(ge=0)
    left_nonempty_keys: int = Field(ge=0)
    right_nonempty_keys: int = Field(ge=0)
    left_duplicate_keys: int = Field(ge=0)
    right_duplicate_keys: int = Field(ge=0)
    matched_rows: int = Field(ge=0)
    left_coverage_rate: float = Field(ge=0.0, le=1.0)
    right_coverage_rate: float = Field(ge=0.0, le=1.0)
    cardinality_valid: bool
    warnings: list[str] = Field(default_factory=list)


class BundleValidationReport(ContractModel):
    report_id: str
    data_bundle_id: str
    project_id: str
    schema_version: Literal["data-bundle-validation/v1"] = "data-bundle-validation/v1"
    status: Literal["needs_human_review", "blocked", "failed"] = "needs_human_review"
    member_count: int = Field(ge=1)
    links: list[BundleLinkAudit] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    decisions_required: list[str] = Field(default_factory=list)
    input_sha256: str = ""


class DataBundle(ContractModel):
    """Versioned, project-private metadata for a collection of data files."""

    data_bundle_id: str
    project_id: str
    name: str
    research_question: str = ""
    schema_version: Literal["data-bundle/v1"] = "data-bundle/v1"
    status: Literal["draft", "needs_validation", "needs_human_review", "reviewed", "locked", "superseded"] = "draft"
    members: list[DataBundleMember] = Field(min_length=1)
    links: list[DataBundleLink] = Field(default_factory=list)
    variable_concepts: list[VariableConcept] = Field(default_factory=list)
    validation_report_id: str | None = None
    confirmation: dict[str, Any] = Field(default_factory=dict)
    content_sha256: str = ""


class AnalysisInputContract(ContractModel):
    """Capability declaration owned by a statistical module, not by a case."""

    supported_input_modes: list[Literal["single_dataset", "linked_bundle", "parallel_bundle", "longitudinal_bundle"]] = Field(
        default_factory=lambda: ["single_dataset"]
    )
    required_roles: list[str] = Field(default_factory=lambda: ["primary_analysis"])
    optional_roles: list[str] = Field(default_factory=list)
    requires_join_audit: bool = False
    allows_parallel_subruns: bool = False


class CompositePlanItem(ContractModel):
    """A reviewed child plan reference and its dependency in a parent plan."""

    item_id: str = ""
    analysis_plan_id: str
    input_mode: Literal["single_dataset", "linked_bundle", "parallel_bundle", "longitudinal_bundle"] = "single_dataset"
    required_roles: list[str] = Field(default_factory=lambda: ["primary_analysis"])
    depends_on_item_ids: list[str] = Field(default_factory=list)
    label: str = ""
    ordinal: int = Field(default=0, ge=0)


class CompositeAnalysisPlan(ContractModel):
    """Parent orchestration contract; it contains no source rows or joins."""

    composite_plan_id: str
    project_id: str
    data_bundle_id: str
    research_question: str = ""
    schema_version: Literal["composite-analysis-plan/v1"] = "composite-analysis-plan/v1"
    status: Literal["draft", "needs_human_review", "confirmed", "superseded", "executed"] = "draft"
    items: list[CompositePlanItem] = Field(min_length=1)
    content_sha256: str = ""
    confirmation: dict[str, Any] = Field(default_factory=dict)


class CompositeRunItem(ContractModel):
    item_id: str
    analysis_plan_id: str
    analysis_run_id: str | None = None
    status: Literal["pending", "queued", "running", "completed", "failed", "blocked"] = "pending"
    message: str = ""


class CompositeResultBundle(ContractModel):
    """Safe parent result summary. Child output stays in its existing bundle."""

    composite_run_id: str
    composite_plan_id: str
    project_id: str
    schema_version: Literal["composite-result-bundle/v1"] = "composite-result-bundle/v1"
    status: Literal["queued", "running", "completed", "partial", "failed"]
    items: list[CompositeRunItem] = Field(default_factory=list)
    comparability_limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class AnalysisStep(ContractModel):
    step_id: str
    method: str
    purpose: str = ""
    outcome: list[str] = Field(default_factory=list)
    predictors: list[str] = Field(default_factory=list)
    covariates: list[str] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    assumptions: list[str] = Field(default_factory=list)
    diagnostics: list[str] = Field(default_factory=list)
    alternatives: list[str] = Field(default_factory=list)
    literature_basis: list[str] = Field(default_factory=list)


class AnalysisPlanDraft(ContractModel):
    plan_id: str
    project_id: str
    research_question: str
    study_design: str = "未确定"
    primary_outcomes: list[str] = Field(default_factory=list)
    exposures: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)
    covariates: list[str] = Field(default_factory=list)
    analysis_steps: list[AnalysisStep] = Field(default_factory=list)
    missing_data_strategy: str | None = None
    exclusion_strategy: str | None = None
    multiple_testing_strategy: str | None = None
    sensitivity_analysis: list[str] = Field(default_factory=list)
    data_feasibility: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    decisions_required: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    status: Literal["draft", "validated", "approved", "executed", "superseded"] = "draft"
    dataset_id: str | None = None
    dataset_sha256: str | None = None


class PlanValidationResult(ContractModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    decisions_required: list[str] = Field(default_factory=list)


class ApprovalPayload(ContractModel):
    plan_id: str
    plan_hash: str
    summary: str
    critical_decisions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    executable_modules: list[str] = Field(default_factory=list)


class EffectEstimate(ContractModel):
    model_id: str
    term: str
    estimate: float | None = None
    standard_error: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    p_value: float | None = None
    effect_type: str | None = None


class NetworkCentralityFinding(ContractModel):
    """An aggregate, result-level network centrality entry.

    This is deliberately limited to the declared center table. It does not
    carry participant rows, adjacency matrices, fitted R objects or a causal
    interpretation.
    """

    node: str
    strength: float | None = None
    bridge_strength: float | None = None
    source_table: str


class AnalysisResultBundle(ContractModel):
    run_id: str
    project_id: str
    dataset_id: str
    dataset_sha256: str
    analysis_plan_id: str
    analysis_plan_hash: str
    status: Literal["queued", "running", "completed", "failed", "partial"]
    sample_summary: dict[str, Any] = Field(default_factory=dict)
    model_results: list[dict[str, Any]] = Field(default_factory=list)
    effect_estimates: list[EffectEstimate] = Field(default_factory=list)
    network_findings: list[NetworkCentralityFinding] = Field(default_factory=list)
    diagnostics: list[dict[str, Any]] = Field(default_factory=list)
    sensitivity_results: list[dict[str, Any]] = Field(default_factory=list)
    tables: list[str] = Field(default_factory=list)
    figures: list[str] = Field(default_factory=list)
    source_data: list[str] = Field(default_factory=list)
    model_objects: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    runtime_manifest: str = ""
    created_at: datetime = Field(default_factory=_utc_now)


class ResultInterpretation(ContractModel):
    run_id: str
    main_findings: list[str] = Field(default_factory=list)
    effect_interpretations: list[str] = Field(default_factory=list)
    non_significant_findings: list[str] = Field(default_factory=list)
    diagnostic_findings: list[str] = Field(default_factory=list)
    sensitivity_findings: list[str] = Field(default_factory=list)
    clinical_interpretations: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    prohibited_inferences: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class EvidenceReference(ContractModel):
    evidence_type: Literal["literature", "analysis", "table", "figure", "method"]
    source_id: str
    locator: str | None = None


class ScientificClaim(ContractModel):
    claim_id: str
    claim: str
    claim_type: Literal["result", "method", "literature", "limitation"]
    evidence: list[EvidenceReference] = Field(default_factory=list)
    inference_level: Literal["descriptive", "associational", "causal", "unknown"] = "unknown"
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class EvidenceMap(ContractModel):
    map_id: str
    project_id: str
    run_id: str | None = None
    claims: list[ScientificClaim] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ScientificWritingRequirements(ContractModel):
    language: Literal["zh", "en"] = "zh"
    sections: list[Literal["methods", "results", "discussion", "conclusion"]] = Field(
        default_factory=lambda: ["methods", "results", "discussion"]
    )
    audience: str = "医学科研论文初稿"
    style_constraints: list[str] = Field(default_factory=list)
    composition_mode: Literal["academic_llm", "deterministic"] = "academic_llm"


class AcademicNarrative(ContractModel):
    """LLM wording candidate with no execution, data, or evidence authority.

    The service overwrites all identity fields from the deterministic draft and
    sends this candidate through the same EvidenceMap gate before persistence.
    """

    title: str = Field(min_length=1, max_length=240)
    sections: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class ScientificDraft(ContractModel):
    draft_id: str
    project_id: str
    run_id: str
    evidence_map_id: str
    title: str
    sections: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    status: Literal["draft", "qa_failed", "review_ready"] = "draft"


class QualityGateResult(ContractModel):
    passed: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    checked_artifact_ids: list[str] = Field(default_factory=list)


class EvaluationCase(ContractModel):
    case_id: str
    category: Literal[
        "security", "routing", "contract", "grounding", "methodology",
        "data_explorer", "statistical_planner", "result_interpreter",
        "scientific_writing", "sse", "retrieval", "clarification",
    ]
    description: str
    expected: str
    fixture_id: str | None = None
    required_metrics: list[str] = Field(default_factory=list)


class EvaluationMetric(ContractModel):
    """One bounded, reproducible Agent-quality measurement.

    Scores deliberately refer only to fixture identifiers and Contract-level
    output.  They never contain an uploaded document excerpt or patient row.
    """

    metric_id: str
    score: float = Field(ge=0.0, le=1.0)
    threshold: float = Field(ge=0.0, le=1.0)
    operator: Literal["gte", "lte"] = "gte"
    passed: bool
    numerator: int | None = Field(default=None, ge=0)
    denominator: int | None = Field(default=None, ge=0)
    detail: str = ""


class EvaluationCaseResult(ContractModel):
    case_id: str
    passed: bool
    detail: str
    metrics: list[EvaluationMetric] = Field(default_factory=list)
    duration_ms: int | None = Field(default=None, ge=0)
    artifact_refs: list[str] = Field(default_factory=list)


class AgentEvaluationReport(ContractModel):
    evaluation_id: str
    project_id: str
    suite_version: str
    suite_sha256: str = ""
    run_kind: Literal["agent_regression", "golden_agent_evaluation", "rag_golden_evaluation", "sse_sequence_regression"] = "agent_regression"
    execution_mode: Literal["deterministic", "model_opt_in"] = "deterministic"
    cases: list[EvaluationCaseResult] = Field(default_factory=list)
    metric_summary: list[EvaluationMetric] = Field(default_factory=list)
    passed: bool
    failed_case_ids: list[str] = Field(default_factory=list)
    duration_ms: int | None = Field(default=None, ge=0)
    created_at: datetime = Field(default_factory=_utc_now)


class SSESequenceReport(ContractModel):
    """Validation report for one real SSE transport or persisted timeline."""

    sequence_version: Literal["sse-sequence/v1"] = "sse-sequence/v1"
    project_id: str
    session_id: str | None = None
    task_id: str | None = None
    event_count: int = Field(ge=0)
    transport_mode: Literal["transport", "persisted_operational_timeline"]
    passed: bool
    violations: list[str] = Field(default_factory=list)
    observed_event_types: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utc_now)


class WorkflowReplayReport(ContractModel):
    replay_id: str
    workflow_id: str
    project_id: str
    mode: Literal["deterministic_validation_only"] = "deterministic_validation_only"
    state_sha256: str
    passed: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    observed_tools: list[str] = Field(default_factory=list)
    checked_contracts: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utc_now)


class AgentTask(ContractModel):
    task_id: str
    project_id: str
    agent_type: str
    objective: str
    input_artifact_refs: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    expected_output_schema: str
    acceptance_criteria: list[str] = Field(default_factory=list)
    context_budget: int | None = None


class AgentResult(ContractModel):
    task_id: str
    agent_type: str
    status: Literal["success", "partial", "failed", "needs_input"]
    artifact_refs: list[str] = Field(default_factory=list)
    summary: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    schema_valid: bool = False
    quality_score: float | None = Field(default=None, ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)
