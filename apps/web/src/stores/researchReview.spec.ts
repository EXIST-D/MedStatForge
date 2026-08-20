import { describe, expect, it } from 'vitest'
import {
  applyReviewEvent,
  createReviewState,
  orderedWorkflowStages,
} from './researchReview'

describe('research review workflow state', () => {
  it('keeps the medical-research workflow in its safe, auditable order', () => {
    expect(orderedWorkflowStages.map((stage) => stage.id)).toEqual([
      'routing',
      'methodology',
      'data_exploration',
      'method_synthesis',
      'reproduction_mapping',
      'analysis_planning',
      'validation',
      'hitl',
      'execution',
      'interpretation',
      'writing',
    ])
  })

  it('projects streaming agent, artifact and HITL events without storing response text', () => {
    let state = createReviewState()
    state = applyReviewEvent(state, {
      event_id: 'evt-route', event_type: 'route.selected', sequence_no: 1,
      payload: { route: 'research_workflow', label: '医学研究工作流' },
    })
    state = applyReviewEvent(state, {
      event_id: 'evt-method', event_type: 'agent.started', sequence_no: 2,
      agent_type: 'methodology', payload: { label: '正在提取 3 篇文献的方法' },
    })
    state = applyReviewEvent(state, {
      event_id: 'evt-artifact', event_type: 'artifact.created', sequence_no: 3,
      payload: { artifact_type: 'method_synthesis', artifact_id: 'synthesis-1', version: 1, title: '多篇方法综合' },
    })
    state = applyReviewEvent(state, {
      event_id: 'evt-hitl', event_type: 'hitl.required', sequence_no: 4,
      payload: { kind: 'plan_confirmation', prompt: '请审阅统计方案', plan_id: 'plan-1' },
    })

    expect(state.routeLabel).toBe('医学研究工作流')
    expect(state.stages.methodology.status).toBe('running')
    expect(state.artifacts).toEqual([expect.objectContaining({ artifactId: 'synthesis-1', version: 1 })])
    expect(state.pendingHitl).toEqual(expect.objectContaining({ kind: 'plan_confirmation', plan_id: 'plan-1' }))
    expect(JSON.stringify(state)).not.toContain('response.delta')
  })

  it('is idempotent for replayed SSE events and keeps the highest artifact version', () => {
    const event = {
      event_id: 'evt-version-2', event_type: 'artifact.created', sequence_no: 9,
      payload: { artifact_type: 'analysis_plan', artifact_id: 'plan-1', version: 2, title: '统计方案' },
    }
    let state = applyReviewEvent(createReviewState(), event)
    state = applyReviewEvent(state, event)
    state = applyReviewEvent(state, {
      event_id: 'evt-version-1', event_type: 'artifact.created', sequence_no: 8,
      payload: { artifact_type: 'analysis_plan', artifact_id: 'plan-1', version: 1, title: '统计方案' },
    })

    expect(state.artifacts).toHaveLength(1)
    expect(state.artifacts[0]).toEqual(expect.objectContaining({ version: 2 }))
    expect(state.lastSequence).toBe(9)
  })
})
