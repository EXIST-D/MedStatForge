import { defineStore } from 'pinia'
import { api, request } from '@/utils/api'
import type { AgentEvent, ResearchMessage, ResearchSession, SessionState } from '@/types/workspace'
import { useResearchReviewStore } from '@/stores/researchReview'

function sseFrames(buffer: string) {
  const frames = buffer.split('\n\n')
  return { complete: frames.slice(0, -1), rest: frames.at(-1) || '' }
}

export const useChatStore = defineStore('researchChat', {
  state: () => ({
    sessions: [] as ResearchSession[], activeSession: null as ResearchSession | null,
    messages: [] as ResearchMessage[], events: [] as AgentEvent[], streaming: false,
    pendingHitl: null as Record<string, any> | null, ragTrace: null as Record<string, any> | null,
    pendingSources: [] as any[],
    sessionState: null as SessionState | null,
  }),
  actions: {
    async loadSessions(projectId: string) {
      this.sessions = (await request<{ sessions: ResearchSession[] }>(`/api/projects/${projectId}/sessions`)).sessions
      if (this.sessions[0]) await this.openSession(projectId, this.sessions[0])
      else this.startNew()
    },
    async openSession(projectId: string, item: ResearchSession) {
      const [detail, state] = await Promise.all([
        request<ResearchSession & { messages: ResearchMessage[] }>(`/api/projects/${projectId}/sessions/${item.id}`),
        request<{ state: SessionState }>(`/api/projects/${projectId}/sessions/${item.id}/state`),
      ])
      this.activeSession = detail; this.messages = detail.messages || []
      this.pendingHitl = detail.pending_hitl && Object.keys(detail.pending_hitl).length ? detail.pending_hitl : null
      this.sessionState = state.state; this.events = []; this.ragTrace = null
      await useResearchReviewStore().hydrate(projectId, item.id, state.state)
    },
    startNew() { this.activeSession = null; this.messages = []; this.events = []; this.pendingHitl = null; this.ragTrace = null; this.pendingSources = []; this.sessionState = null; useResearchReviewStore().reset() },
    async ensureSession(projectId: string, opening: string) {
      if (this.activeSession) return this.activeSession
      const created = await request<ResearchSession>(`/api/projects/${projectId}/sessions`, { method: 'POST', body: JSON.stringify({ title: opening.slice(0, 38) }) })
      this.sessions = [created, ...this.sessions]; this.activeSession = created
      return created
    },
    async send(projectId: string, text: string) {
      if (!text.trim() || this.streaming) return
      const message = text.trim(); const session = await this.ensureSession(projectId, message)
      this.messages.push({ role: 'user', content: message }); this.events = []; this.pendingSources = []; this.streaming = true
      this.messages.push({ id: 'streaming', role: 'assistant', content: '', isThinking: true, thinkingStartedAt: Date.now(), ragSteps: [] })
      let streamed = ''
      try {
        const response = await fetch(`${api}/api/projects/${projectId}/sessions/${session.id}/chat/stream`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ message }),
        })
        if (!response.ok || !response.body) throw new Error((await response.json().catch(() => ({}))).detail || '研究助手连接失败')
        const reader = response.body.getReader(); const decoder = new TextDecoder(); let buffer = ''
        while (true) {
          const { done, value } = await reader.read()
          buffer += decoder.decode(value || new Uint8Array(), { stream: !done })
          const parsed = sseFrames(buffer); buffer = parsed.rest
          for (const frame of parsed.complete) {
            const raw = frame.split('\n').find((line) => line.startsWith('data:'))?.slice(5).trim()
            if (!raw || raw === '[DONE]') continue
            const event = JSON.parse(raw) as AgentEvent; this.events.push(event); useResearchReviewStore().consume(event)
            const active = this.messages.at(-1)
            const eventType = event.event_type || event.type
            if ((eventType === 'rag.progress' || event.type === 'rag_step') && event.step && active?.id === 'streaming') {
              active.ragSteps = [...(active.ragSteps || []), event.step]
            }
            if ((eventType === 'response.delta' || event.type === 'token') && event.content) {
              streamed += event.content; this.paintStream(streamed)
            }
            else if (event.type === 'content' && event.content) { streamed += event.content; this.paintStream(streamed) }
            if (event.type === 'trace' && event.rag_trace) this.ragTrace = event.rag_trace
            if (event.type === 'sources' && event.sources) this.pendingSources = event.sources
            if (event.type === 'hitl_request' && event.hitl) this.pendingHitl = event.hitl
          }
          if (done) break
        }
        await this.openSession(projectId, session)
        this.sessions = (await request<{ sessions: ResearchSession[] }>(`/api/projects/${projectId}/sessions`)).sessions
      } finally { this.streaming = false }
    },
    paintStream(content: string) {
      const latest = this.messages.at(-1)
      if (latest?.role === 'assistant' && latest.id === 'streaming') {
        latest.content = content; latest.isThinking = false
      } else this.messages.push({ id: 'streaming', role: 'assistant', content, isThinking: false, metadata: { sources: this.pendingSources } })
    },
  },
})
