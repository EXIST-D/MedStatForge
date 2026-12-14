export type ReviewTab = 'overview' | 'workflow' | 'artifacts' | 'evidence' | 'trace'

export type ReviewStageId =
  | 'routing'
  | 'methodology'
  | 'data_exploration'
  | 'method_synthesis'
  | 'reproduction_mapping'
  | 'analysis_planning'
  | 'validation'
  | 'hitl'
  | 'execution'
  | 'interpretation'
  | 'writing'

export type ReviewStageStatus = 'pending' | 'running' | 'completed' | 'needs_review' | 'failed' | 'cancelled'

export type ReviewStageDefinition = {
  id: ReviewStageId
  title: string
  description: string
  icon: import('@/utils/icons').AppIconName
  parallel?: boolean
}

export type ReviewStage = ReviewStageDefinition & {
  status: ReviewStageStatus
  detail?: string
  agentType?: string
  elapsedMs?: number
  artifactCount: number
}

export type ReviewArtifact = {
  artifactId: string
  artifactType: string
  title: string
  version: number
  sha256?: string
  createdAt?: string
  reason?: string
}

export type ReviewTraceItem = {
  id: string
  sequenceNo?: number
  type: string
  label: string
  agentType?: string
  status?: string
  occurredAt?: string
}

export type PendingReview = {
  kind: string
  prompt?: string
  workflow_id?: string
  plan_id?: string
  options?: Array<{ value: string; label: string; description?: string }>
}

export type ReviewEvent = {
  event_id?: string
  event_type?: string
  type?: string
  sequence_no?: number
  occurred_at?: string
  timestamp?: string
  project_id?: string
  session_id?: string | null
  workflow_id?: string | null
  task_id?: string | null
  agent_type?: string | null
  status?: string
  payload?: Record<string, unknown>
}

export type ResearchReviewState = {
  projectId?: string
  sessionId?: string
  workflowId?: string
  workflowStatus?: string
  routeLabel?: string
  taskId?: string
  lastSequence: number
  seenEventIds: string[]
  stages: Record<ReviewStageId, ReviewStage>
  artifacts: ReviewArtifact[]
  trace: ReviewTraceItem[]
  pendingHitl: PendingReview | null
}
