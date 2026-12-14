import { defineStore } from 'pinia'
import { request } from '@/utils/api'
import type {
  PendingReview,
  ResearchReviewState,
  ReviewArtifact,
  ReviewEvent,
  ReviewStage,
  ReviewStageDefinition,
  ReviewStageId,
} from '@/types/research-review'
import type { SessionState } from '@/types/workspace'

export const orderedWorkflowStages: ReviewStageDefinition[] = [
  { id: 'routing', title: '研究问题路由', description: '识别研究场景与安全边界', icon: 'route' },
  {
    id: 'methodology',
    title: '方法学提取',
    description: '从项目文献提取结构化方法',
    icon: 'methodology',
    parallel: true,
  },
  {
    id: 'data_exploration',
    title: '数据探索',
    description: '读取变量、质量与聚合盘点',
    icon: 'dataExplorer',
    parallel: true,
  },
  {
    id: 'method_synthesis',
    title: '多篇方法综合',
    description: '汇总各篇论文的方法共识与差异',
    icon: 'synthesis',
  },
  {
    id: 'reproduction_mapping',
    title: '方法复现映射',
    description: '保守映射方法需求与数据变量',
    icon: 'reproduction',
  },
  { id: 'analysis_planning', title: '统计方案生成', description: '生成可审阅的结构化分析方案', icon: 'plan' },
  { id: 'validation', title: '确定性校验', description: '验证变量、方案与运行时兼容性', icon: 'validation' },
  { id: 'hitl', title: '研究者审阅', description: '等待范围澄清或方案确认', icon: 'review' },
  { id: 'execution', title: '受控统计执行', description: '提交已确认的统计任务', icon: 'execution' },
  { id: 'interpretation', title: '结果解释', description: '根据已验证的结果解读', icon: 'interpretation' },
  { id: 'writing', title: '科学写作', description: '根据已核对的证据生成草稿', icon: 'writing' },
]

const agentStage: Record<string, ReviewStageId> = {
  methodology: 'methodology',
  methodology_agent: 'methodology',
  data_explorer: 'data_exploration',
  data_exploration: 'data_exploration',
  statistical_planner: 'analysis_planning',
  statistical_planning: 'analysis_planning',
  result_interpreter: 'interpretation',
  result_interpretation: 'interpretation',
  scientific_writer: 'writing',
  scientific_writing: 'writing',
}

const artifactStage: Record<string, ReviewStageId> = {
  method_profile: 'methodology',
  dataset_profile: 'data_exploration',
  method_synthesis: 'method_synthesis',
  reproduction_plan: 'reproduction_mapping',
  analysis_plan: 'analysis_planning',
  analysis_result_bundle: 'execution',
  evidence_map: 'interpretation',
  scientific_draft: 'writing',
}

function stages(): Record<ReviewStageId, ReviewStage> {
  return Object.fromEntries(
    orderedWorkflowStages.map((stage) => [stage.id, { ...stage, status: 'pending', artifactCount: 0 }]),
  ) as Record<ReviewStageId, ReviewStage>
}

export function createReviewState(): ResearchReviewState {
  return { lastSequence: 0, seenEventIds: [], stages: stages(), artifacts: [], trace: [], pendingHitl: null }
}

function clone(state: ResearchReviewState): ResearchReviewState {
  return {
    ...state,
    seenEventIds: [...state.seenEventIds],
    stages: Object.fromEntries(
      Object.entries(state.stages).map(([id, stage]) => [id, { ...stage }]),
    ) as Record<ReviewStageId, ReviewStage>,
    artifacts: state.artifacts.map((artifact) => ({ ...artifact })),
    trace: state.trace.map((item) => ({ ...item })),
    pendingHitl: state.pendingHitl
      ? { ...state.pendingHitl, options: state.pendingHitl.options?.map((option) => ({ ...option })) }
      : null,
  }
}

function labelFor(event: ReviewEvent, type: string): string {
  const payload = event.payload || {}
  return String(payload.label || payload.title || payload.message || event.agent_type || type)
}

function stageForEvent(event: ReviewEvent, type: string): ReviewStageId | undefined {
  if (event.agent_type && agentStage[event.agent_type]) return agentStage[event.agent_type]
  const payload = event.payload || {}
  const artifactType = String(payload.artifact_type || payload.artifactType || '')
  if (artifactType && artifactStage[artifactType]) return artifactStage[artifactType]
  if (type.startsWith('retrieval.')) return 'methodology'
  if (type.startsWith('plan.')) return 'validation'
  if (type.startsWith('hitl.')) return 'hitl'
  if (type.startsWith('execution.')) return 'execution'
  if (type.startsWith('qa.')) return 'interpretation'
  if (type === 'route.selected') return 'routing'
  return undefined
}

function setStage(
  state: ResearchReviewState,
  id: ReviewStageId | undefined,
  status: ReviewStage['status'],
  event: ReviewEvent,
  detail?: string,
) {
  if (!id) return
  const stage = state.stages[id]
  stage.status = status
  stage.detail = detail || stage.detail
  stage.agentType = event.agent_type || stage.agentType
  const elapsed = Number((event.payload || {}).elapsed_ms)
  if (Number.isFinite(elapsed) && elapsed > 0) stage.elapsedMs = elapsed
}

function upsertArtifact(state: ResearchReviewState, artifact: ReviewArtifact, stage?: ReviewStageId) {
  const existing = state.artifacts.findIndex(
    (item) => item.artifactId === artifact.artifactId && item.artifactType === artifact.artifactType,
  )
  if (existing >= 0) {
    if (state.artifacts[existing].version >= artifact.version) return
    state.artifacts.splice(existing, 1, artifact)
  } else state.artifacts.unshift(artifact)
  if (stage) state.stages[stage].artifactCount += 1
}

export function applyReviewEvent(previous: ResearchReviewState, event: ReviewEvent): ResearchReviewState {
  const type = event.event_type || event.type || 'workflow.event'
  if (type === 'response.delta' || type === 'token' || type === 'content') return previous
  if (event.event_id && previous.seenEventIds.includes(event.event_id)) return previous
  const sequence = Number(event.sequence_no || 0)
  if (sequence && sequence < previous.lastSequence) return previous
  const state = clone(previous)
  if (event.event_id) state.seenEventIds = [...state.seenEventIds.slice(-199), event.event_id]
  if (sequence) state.lastSequence = Math.max(state.lastSequence, sequence)
  state.workflowId = event.workflow_id || state.workflowId
  state.taskId = event.task_id || state.taskId
  const stage = stageForEvent(event, type)
  const payload = event.payload || {}
  if (type === 'route.selected') {
    state.routeLabel = String(payload.label || payload.route || payload.intent || '研究工作流')
    setStage(state, 'routing', 'completed', event, state.routeLabel)
  } else if (
    type === 'agent.started' ||
    type === 'retrieval.started' ||
    type === 'execution.started' ||
    type === 'qa.started'
  ) {
    setStage(state, stage, 'running', event, labelFor(event, type))
  } else if (
    type === 'agent.completed' ||
    type === 'retrieval.completed' ||
    type === 'qa.passed' ||
    type === 'hitl.approved'
  ) {
    setStage(state, stage, 'completed', event, labelFor(event, type))
    if (type === 'hitl.approved') state.pendingHitl = null
  } else if (
    type === 'agent.failed' ||
    type === 'execution.failed' ||
    type === 'qa.failed' ||
    type === 'plan.validation_failed'
  ) {
    setStage(state, stage, 'failed', event, labelFor(event, type))
  } else if (type === 'hitl.required') {
    const pending = payload as PendingReview
    state.pendingHitl = { ...pending, workflow_id: pending.workflow_id || state.workflowId }
    setStage(state, 'hitl', 'needs_review', event, pending.prompt || '需要你的审阅')
  } else if (type === 'execution.queued') {
    setStage(state, 'execution', 'pending', event, labelFor(event, type))
  } else if (type === 'execution.completed') {
    setStage(state, 'execution', 'completed', event, labelFor(event, type))
  } else if (type === 'artifact.created') {
    const artifactType = String(payload.artifact_type || payload.artifactType || 'artifact')
    const artifact = {
      artifactId: String(
        payload.artifact_id ||
          payload.artifactId ||
          `${artifactType}-${event.event_id || state.artifacts.length}`,
      ),
      artifactType,
      title: String(payload.title || payload.label || artifactType.replaceAll('_', ' ')),
      version: Number(payload.version || 1),
      sha256: typeof payload.sha256 === 'string' ? payload.sha256 : undefined,
      createdAt: event.occurred_at || event.timestamp,
      reason: typeof payload.reason === 'string' ? payload.reason : undefined,
    }
    const artifactStageId = artifactStage[artifactType]
    upsertArtifact(state, artifact, artifactStageId)
    setStage(state, artifactStageId, 'completed', event, artifact.title)
  }
  state.trace = [
    ...state.trace.slice(-149),
    {
      id: event.event_id || `${type}-${state.trace.length + 1}`,
      sequenceNo: sequence || undefined,
      type,
      label: labelFor(event, type),
      agentType: event.agent_type || undefined,
      status: event.status,
      occurredAt: event.occurred_at || event.timestamp,
    },
  ]
  return state
}

export const useResearchReviewStore = defineStore('researchReview', {
  state: () => ({
    review: createReviewState(),
    isOpen: false,
    activeTab: 'overview' as import('@/types/research-review').ReviewTab,
    loading: false,
  }),
  getters: {
    stageList: (state) => orderedWorkflowStages.map((definition) => state.review.stages[definition.id]),
    completedCount: (state) =>
      Object.values(state.review.stages).filter((stage) => stage.status === 'completed').length,
    activeStage: (state) =>
      Object.values(state.review.stages).find(
        (stage) => stage.status === 'running' || stage.status === 'needs_review',
      ),
  },
  actions: {
    reset(projectId?: string, sessionId?: string) {
      this.loading = false
      this.review = { ...createReviewState(), projectId, sessionId }
      this.activeTab = 'overview'
    },
    consume(event: ReviewEvent) {
      this.review = applyReviewEvent(this.review, event)
      if (!this.loading && event.event_type === 'hitl.required') this.isOpen = true
    },
    applyWorkflow(workflow: any) {
      if (!workflow) return
      this.review.workflowId = workflow.id || this.review.workflowId
      this.review.workflowStatus = workflow.status || this.review.workflowStatus
      this.review.routeLabel = workflow.route?.label || workflow.route?.intent || this.review.routeLabel
      const state = workflow.state || {}
      if (state.methodology_runs?.length) this.review.stages.methodology.status = 'completed'
      if (state.dataset_profile) this.review.stages.data_exploration.status = 'completed'
      if (state.method_synthesis) this.review.stages.method_synthesis.status = 'completed'
      if (state.reproduction_plan) this.review.stages.reproduction_mapping.status = 'completed'
      if (state.analysis_plan) this.review.stages.analysis_planning.status = 'completed'
      if (state.validation?.valid) this.review.stages.validation.status = 'completed'
      if (workflow.status === 'awaiting_confirmation') {
        this.review.pendingHitl = {
          kind: 'analysis_plan_review',
          workflow_id: workflow.id,
          plan_id: state.plan_id,
          prompt: '请审阅并决定是否继续该研究工作流。',
        }
        this.review.stages.hitl.status = 'needs_review'
      }
    },
    async hydrate(projectId: string, sessionId?: string, sessionState?: SessionState | null) {
      this.reset(projectId, sessionId)
      const isCurrent = () => this.review.projectId === projectId && this.review.sessionId === sessionId
      this.loading = true
      try {
        const activeWorkflowId = sessionState?.active_workflow_id
        if (activeWorkflowId) {
          const workflow = await request(`/api/projects/${projectId}/workflows/${activeWorkflowId}`)
          if (!isCurrent()) return
          this.applyWorkflow(workflow)
        }
        if (sessionId) {
          const result = await request<{ events: ReviewEvent[] }>(
            `/api/projects/${projectId}/sessions/${sessionId}/events`,
          )
          if (!isCurrent()) return
          for (const event of result.events || []) this.consume(event)
        }
        if (sessionState?.pending_hitl && Object.keys(sessionState.pending_hitl).length) {
          this.review.pendingHitl = sessionState.pending_hitl as PendingReview
          this.review.stages.hitl.status = 'needs_review'
          this.isOpen = true
        }
      } finally {
        if (isCurrent()) this.loading = false
      }
    },
    async resume(projectId: string, decision: 'approve' | 'revise' | 'cancel', comment: string) {
      const workflowId = this.review.pendingHitl?.workflow_id || this.review.workflowId
      if (!workflowId) throw new Error('未找到可恢复的研究工作流')
      const result = await request<any>(`/api/projects/${projectId}/workflows/${workflowId}/resume`, {
        method: 'POST',
        body: JSON.stringify({ decision, comment }),
      })
      this.applyWorkflow({ id: workflowId, ...result, state: { plan_id: result.plan_id } })
      this.review.pendingHitl = null
      this.review.stages.hitl.status = decision === 'cancel' ? 'cancelled' : 'completed'
      return result
    },
  },
})
