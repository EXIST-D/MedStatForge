export type View = 'assistant' | 'knowledge' | 'data' | 'plan' | 'runs' | 'results' | 'memory' | 'trash'

export type Project = { id: string; name: string; created_at?: string }
export type DatasetProfileSummary = {
  rows: number
  columns: number
  source_format?: string
  source_name?: string
  variables?: Array<{ name: string; missing_n: number; missing_pct: number; dtype?: string; possible_role?: string[] }>
}
export type Dataset = { id: string; name: string; folder_id?: string | null; profile: DatasetProfileSummary }
export type DatasetFolder = { id: string; project_id: string; name: string; dataset_count: number; created_at?: string; updated_at?: string }
export type DataBundleMemberRole = 'primary_analysis' | 'follow_up' | 'outcomes' | 'covariates' | 'measurements' | 'codebook' | 'auxiliary'
export type DataBundleMember = { dataset_id: string; role: DataBundleMemberRole; label: string; ordinal: number }
export type DataBundleLink = {
  link_id?: string; left_dataset_id: string; right_dataset_id: string; left_key: string; right_key: string
  cardinality: 'one_to_one' | 'one_to_many' | 'many_to_one' | 'many_to_many'; join_type: 'inner' | 'left' | 'right' | 'full'
  time_alignment?: string | null; notes: string
}
export type VariableConcept = { concept_id?: string; name: string; description: string; bindings: Array<{ dataset_id: string; column: string; role?: string | null }> }
export type BundleValidationReport = {
  report_id: string; version: number; status: string; member_count: number; warnings: string[]; decisions_required: string[]
  links: Array<{ link_id: string; left_dataset_id: string; right_dataset_id: string; left_rows: number; right_rows: number; left_coverage_rate: number; right_coverage_rate: number; left_duplicate_keys: number; right_duplicate_keys: number; matched_rows: number; cardinality_valid: boolean; warnings: string[] }>
}
export type DataBundle = {
  data_bundle_id: string; project_id: string; name: string; research_question: string; status: string; content_sha256: string
  members: DataBundleMember[]; links: DataBundleLink[]; variable_concepts: VariableConcept[]; validation_report_id?: string | null
  confirmation: Record<string, unknown>; validation_report?: BundleValidationReport; created_at?: string; updated_at?: string
}
export type CompositePlanItem = { item_id?: string; analysis_plan_id: string; input_mode: 'single_dataset' | 'linked_bundle' | 'parallel_bundle' | 'longitudinal_bundle'; required_roles: string[]; depends_on_item_ids: string[]; label: string; ordinal: number }
export type CompositeAnalysisPlan = { composite_plan_id: string; project_id: string; data_bundle_id: string; research_question: string; status: string; content_sha256: string; items: CompositePlanItem[]; confirmation: Record<string, unknown> }
export type CompositeRun = { composite_run_id: string; composite_plan_id: string; project_id: string; status: string; message: string; items: Array<{ item_id: string; analysis_plan_id: string; analysis_run_id?: string | null; status: string; message: string }>; comparability_limitations: string[]; warnings: string[] }
export type Plan = { id: string; research_question: string; status: string; dataset_id?: string; config: Record<string, any> }
export type ModuleFieldKind = 'variable' | 'variables' | 'multiselect' | 'select' | 'boolean' | 'integer' | 'number' | 'text' | 'textarea' | 'model-syntax' | 'reference-levels' | 'threshold-map' | 'scale-map' | 'variable-map' | 'edge-list'
export type ModuleField = {
  path: string; label: string; kind: ModuleFieldKind; required?: boolean; helper?: string
  options?: Array<{ value: string; label: string }>; minimum?: number; maximum?: number; step?: number
  visible_when?: { path: string; equals: unknown }
}
export type AnalysisModule = {
  id: string; name_zh: string; version: string; status: string; group: string; description: string; clinical_note: string
  methods: string[]; required_config: string[]; outputs: { tables?: string[]; figures?: string[]; model_objects?: string[] }
  form: { defaults: Record<string, unknown>; sections: Array<{ id: string; title: string; description: string; fields: ModuleField[] }> }
}
export type AnalysisModuleCatalogue = {
  schema_version: 'analysis-module-catalog/v1'; modules: AnalysisModule[]
  dataset?: { id: string; rows: number; columns: number; variables: Array<{ name: string; dtype?: string; semantic_type?: string | null; missing_rate?: number; possible_role?: string[]; warnings?: string[] }>; suggestions: Record<string, string[]>; warnings: string[] }
}
export type Run = { id: string; plan_id?: string; status: string; message: string; job_type: string; artifacts?: { path: string }[]; results?: Record<string, any>; created_at?: string; started_at?: string; finished_at?: string }
export type Resource = {
  id: string; project_id?: string; name: string; resource_type: string; mime_type?: string; created_at: string; active_parse_version_id?: string | null
  page_count?: number; chunk_counts?: { l1: number; l2: number; l3: number }
  index_status?: 'pending' | 'indexed' | 'retrying'; method_profile_status?: 'not_generated' | 'completed' | 'partial' | 'failed'
  parse_status?: string; parse_quality?: { section_link_count?: number; mean_quality_score?: number; ocr_status?: string; ocr_required_pages?: number[] }
}
export type TrashOperation = { operation: 'deindex' | 'reindex' | 'purge'; status: 'queued' | 'retrying' | 'deferred' | 'completed' | 'failed'; attempts: number; error_message?: string | null }
export type TrashEntry = {
  id: string; project_id: string; object_type: 'knowledge_resource' | 'dataset' | 'dataset_folder' | 'data_bundle' | 'composite_analysis_plan' | 'analysis_plan'
  object_id: string; display_name: string; status: 'trashed' | 'restoring' | 'restored' | 'purging' | 'purged'; reason?: string
  dependencies: Record<string, number>; storage: { managed_files: number }; deleted_at: string; purge_after?: string | null; restored_at?: string | null; purged_at?: string | null; operations: TrashOperation[]
}
export type TrashPolicy = { permanent_confirmation: string; auto_purge_days: number; automatic_purge_enabled: boolean }
export type ArtifactRef = { artifact_id: string; kind: string; uri?: string; version?: string; sha256?: string; media_type?: string; metadata?: Record<string, any> }
export type ProjectState = {
  project_id: string; schema_version: 'project-state/v1'; revision?: number; snapshot_id?: string
  document_ids: string[]; dataset_ids: string[]; data_bundle_ids?: string[]; composite_analysis_plan_ids?: string[]; composite_run_ids?: string[]; index_version_ids?: string[]; method_profile_ids: string[]; dataset_profile_ids: string[]
  analysis_plan_ids: string[]; analysis_run_ids: string[]; evidence_map_ids: string[]; manuscript_ids: string[]; long_term_memory_ids?: string[]
  artifact_refs: ArtifactRef[]; warnings: string[]; pending_hitl: Record<string, any>[]
}
export type SessionState = {
  session_id: string; project_id: string; schema_version: 'session-state/v1'; title: string; persistent_summary: string
  pending_hitl?: Record<string, any>; active_workflow_id?: string; active_task_id?: string
  selected_dataset_id?: string; selected_plan_id?: string; selected_resource_ids: string[]; selected_memory_ids?: string[]
  recent_artifact_refs: ArtifactRef[]; message_count: number
}
export type ResearchSession = {
  id: string; title: string; persistent_note: string; pending_hitl?: Record<string, any>; message_count?: number
  active_workflow_id?: string; active_task_id?: string; selected_dataset_id?: string; selected_plan_id?: string
  selected_resource_ids?: string[]; created_at?: string; updated_at?: string
}
export type RagStep = { icon?: string; label: string; detail?: string; elapsed_ms?: number; stage_elapsed_ms?: number; group?: string | null; group_label?: string | null }
export type ResearchMessage = {
  id?: string; role: 'user' | 'assistant'; content: string; metadata?: Record<string, any>
  isThinking?: boolean; thinkingStartedAt?: number; ragSteps?: RagStep[]
}
export type AgentEvent = {
  type: string; event_id?: string; schema_version?: 'sse-event/v1'; event_type?: string; occurred_at?: string
  project_id?: string; session_id?: string | null; workflow_id?: string | null; task_id?: string | null; agent_type?: string | null
  transient?: boolean; payload?: Record<string, any>; label?: string; stage?: string; name?: string; status?: string
  content?: string; step?: RagStep; rag_trace?: Record<string, any>; hitl?: Record<string, any>; sources?: any[]
}
export type IngestionStep = { key: string; label: string; percent: number; status: 'pending' | 'running' | 'completed' | 'failed'; message: string }
export type IngestionJob = { job_id: string; filename: string; status: 'queued' | 'running' | 'completed' | 'failed'; message: string; steps: IngestionStep[]; resource_id?: string; error_message?: string; updated_at?: string }
