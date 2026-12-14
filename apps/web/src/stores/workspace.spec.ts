import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { request } from '@/utils/api'
import { navigation, pages } from '@/utils/navigation'
import { useWorkspaceStore } from './workspace'
import { useChatStore } from './chat'
import { useKnowledgeStore } from './knowledge'

vi.mock('@/utils/api', () => ({ request: vi.fn(), api: '' }))
const api = vi.mocked(request)
const first = { id: 'first', name: 'First' }
const next = { id: 'second', name: 'Second' }
const storage = new Map<string, string>()
function lists(url: string) {
  const id = url.split('/')[3]
  return { resources: [{ id }], datasets: [{ id }], folders: [{ id }], plans: [{ id }], runs: [{ id }] }
}
function deferred() {
  let release!: () => void
  const promise = new Promise<void>((resolve) => {
    release = resolve
  })
  return { release, promise }
}
beforeEach(() => {
  setActivePinia(createPinia())
  api.mockReset()
  storage.clear()
  const localStorage = {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, val: string) => storage.set(key, val),
    removeItem: (key: string) => storage.delete(key),
  }
  vi.stubGlobal('localStorage', localStorage)
  vi.stubGlobal('window', globalThis)
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('project navigation', () => {
  it('provides exactly one navigation entry per page including the trash shortcut', () => {
    const links = [...navigation.flatMap((group) => group.items), 'trash']
    expect(links.sort()).toEqual(Object.keys(pages).sort())
  })
  it('opens the saved project and keeps page state on refresh', async () => {
    const ws = useWorkspaceStore()
    storage.set('medstatforge:project', next.id)
    api.mockImplementation(async (url) =>
      url === '/api/projects' ? { projects: [first, next] } : lists(url),
    )
    await ws.loadProjects()
    expect(ws.selected).toEqual(next)
    ws.active = 'results'
    ws.resultId = 'current'
    await ws.refreshCurrentProject()
    expect([ws.active, ws.resultId]).toEqual(['results', 'current'])
    await ws.selectProject(first)
    expect([ws.active, ws.resultId]).toEqual(['assistant', ''])
    expect(storage.get('medstatforge:project')).toBe(first.id)
    expect(ws.projects.map((project) => project.id)).toEqual(['first', 'second'])
    expect(next.name).toBe('Second')
  })
  it('never publishes stale project lists when the earlier request finishes last', async () => {
    const ws = useWorkspaceStore(),
      gate = deferred()
    api.mockImplementation(async (url) => {
      if (url.includes('/first/')) await gate.promise
      return lists(url)
    })
    const slower = ws.selectProject(first)
    await ws.selectProject(next)
    gate.release()
    await slower
    for (const item of [
      ws.selected,
      ws.resources[0],
      ws.datasets[0],
      ws.datasetFolders[0],
      ws.runs[0],
      ws.plans[0],
    ])
      expect(item?.id).toBe(next.id)
  })
  it('does not interrupt a project switch to refresh the old project', async () => {
    const ws = useWorkspaceStore(),
      gate = deferred()
    api.mockImplementation(async (url) => {
      if (url.includes('/second/')) await gate.promise
      return lists(url)
    })
    await ws.selectProject(first)
    const selecting = ws.selectProject(next)
    await ws.refreshCurrentProject()
    gate.release()
    await selecting
    expect(ws.selected?.id).toBe(next.id)
  })
  it('keeps the previous project intact when a list fails to load', async () => {
    const ws = useWorkspaceStore()
    api.mockImplementation(async (url) => {
      if (url.endsWith('/second/runs')) throw new Error('offline')
      return lists(url)
    })
    await ws.selectProject(first)
    await expect(ws.selectProject(next)).rejects.toThrow('offline')
    expect(ws.selected).toEqual(first)
    expect(ws.datasets[0].id).toBe(first.id)
    expect(ws.switching).toBe(false)
  })
})
describe('conversation and ingestion', () => {
  it('leaves a new conversation empty when a history request resolves late', async () => {
    const chat = useChatStore()
    const gate = deferred()
    chat.projectId = first.id
    api.mockImplementation(async () => {
      await gate.promise
      return { messages: [{ content: 'old' }], state: {} }
    })
    const opening = chat.openSession(first.id, { id: 'old', title: 'Old', persistent_note: '' })
    chat.startNew()
    gate.release()
    await opening
    expect(chat.messages).toEqual([])
    expect(chat.activeSession).toBeNull()
    expect(chat.opening).toBe(false)
  })
  it('does not replace a newly created session with an older history response', async () => {
    const chat = useChatStore(),
      gate = deferred()
    api.mockImplementation(async (_, init) => {
      if (init?.method === 'POST') return { id: 'new' }
      await gate.promise
      return { sessions: [] }
    })
    const older = chat.loadSessions(first.id)
    await chat.ensureSession(first.id, 'hello')
    gate.release()
    await older
    expect(chat.sessions[0].id).toBe('new')
  })
  it('keeps polling queued and running jobs, and clears the recovery key on completion', async () => {
    vi.useFakeTimers()
    const kb = useKnowledgeStore()
    const key = kb.jobStorageKey(first.id)
    storage.set(key, 'job')
    for (const status of ['queued', 'running', 'completed'])
      api.mockResolvedValueOnce({ job_id: 'job', status, steps: [] })
    await kb.resume(first.id)
    expect(kb.isUploading).toBe(true)
    await vi.advanceTimersByTimeAsync(900)
    expect(kb.activeJob?.status).toBe('running')
    await vi.advanceTimersByTimeAsync(900)
    expect(kb.activeJob?.status).toBe('completed')
    expect(kb.isUploading).toBe(false)
    expect(storage.has(key)).toBe(false)
    expect(vi.getTimerCount()).toBe(0)
  })
  it('keeps the server job reference on transient connection loss', async () => {
    const kb = useKnowledgeStore()
    storage.set(kb.jobStorageKey(first.id), 'job')
    api.mockRejectedValueOnce(new Error('offline'))
    await kb.resume(first.id)
    expect(kb.isUploading).toBe(false)
    expect(storage.get(kb.jobStorageKey(first.id))).toBe('job')
  })
})
