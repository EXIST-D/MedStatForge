export type View = 'assistant' | 'knowledge' | 'data' | 'plan' | 'runs'

export type Project = { id: string; name: string; created_at?: string }
export type Dataset = { id: string; name: string; profile: { rows: number; columns: number } }
export type Plan = { id: string; research_question: string; status: string; dataset_id?: string; config: Record<string, any> }
export type Run = { id: string; status: string; message: string; job_type: string; artifacts?: { path: string }[]; results?: Record<string, any>; created_at?: string }
export type Resource = {
  id: string; name: string; resource_type: string; mime_type?: string; created_at: string
  page_count?: number; chunk_counts?: { l1: number; l2: number; l3: number }
  index_status?: 'pending' | 'indexed'; method_profile_status?: 'not_generated' | 'completed'
}
export type ResearchSession = { id: string; title: string; persistent_note: string; pending_hitl?: Record<string, any>; message_count?: number; created_at?: string; updated_at?: string }
export type RagStep = { icon?: string; label: string; detail?: string; elapsed_ms?: number; stage_elapsed_ms?: number; group?: string | null; group_label?: string | null }
export type ResearchMessage = {
  id?: string; role: 'user' | 'assistant'; content: string; metadata?: Record<string, any>
  isThinking?: boolean; thinkingStartedAt?: number; ragSteps?: RagStep[]
}
export type AgentEvent = { type: string; label?: string; stage?: string; name?: string; status?: string; content?: string; step?: RagStep; rag_trace?: Record<string, any>; hitl?: Record<string, any>; sources?: any[] }
export type IngestionStep = { key: string; label: string; percent: number; status: 'pending' | 'running' | 'completed' | 'failed'; message: string }
export type IngestionJob = { job_id: string; filename: string; status: 'queued' | 'running' | 'completed' | 'failed'; message: string; steps: IngestionStep[]; resource_id?: string; error_message?: string; updated_at?: string }
