import { defineStore } from 'pinia'
import { api, request } from '@/utils/api'
import type { IngestionJob } from '@/types/workspace'

export const useKnowledgeStore = defineStore('knowledge', {
  state: () => ({ selectedFile: null as File | null, activeJob: null as IngestionJob | null, isUploading: false, evidence: null as any, focusedResourceId: '' as string, pollTimer: 0 as number | 0 }),
  actions: {
    jobStorageKey(projectId: string) { return `medstatforge:knowledge-job:${projectId}` },
    selectFile(file: File) {
      this.selectedFile = file
      // The SuperMew-style panel needs to be informative before the request
      // begins as well: this is an explicit local queue preview, not a fake
      // server status.  It is replaced by the durable job immediately after
      // the API accepts the file.
      this.activeJob = {
        job_id: '', filename: file.name, status: 'queued', message: '上传进度',
        steps: [
          { key: 'upload', label: '文件上传', percent: 0, status: 'pending', message: '' },
          { key: 'cleanup', label: '清理旧版本', percent: 0, status: 'pending', message: '' },
          { key: 'parse', label: '解析与分块', percent: 0, status: 'pending', message: '' },
          { key: 'parent_store', label: '父级分块入库', percent: 0, status: 'pending', message: '' },
          { key: 'hybrid_index', label: '向量化入库', percent: 0, status: 'pending', message: '' },
        ],
      }
    },
    async upload(projectId: string) {
      if (!this.selectedFile) throw new Error('请先选择文件')
      this.isUploading = true
      const form = new FormData(); form.append('file', this.selectedFile)
      const response = await fetch(`${api}/api/projects/${projectId}/knowledge/upload-jobs?resource_type=paper`, { method: 'POST', body: form })
      const body = await response.json(); if (!response.ok) { this.isUploading = false; throw new Error(body.detail || '上传失败') }
      this.activeJob = body
      window.localStorage.setItem(this.jobStorageKey(projectId), body.job_id)
      await this.poll(projectId, body.job_id)
    },
    async resume(projectId: string) {
      const jobId = window.localStorage.getItem(this.jobStorageKey(projectId))
      if (!jobId) return
      try {
        const job = await request<IngestionJob>(`/api/projects/${projectId}/knowledge/upload-jobs/${jobId}`)
        this.activeJob = job
        this.isUploading = job.status === 'queued' || job.status === 'running'
        if (this.isUploading) await this.poll(projectId, jobId)
      } catch {
        window.localStorage.removeItem(this.jobStorageKey(projectId))
      }
    },
    async poll(projectId: string, jobId: string) {
      const pollOnce = async () => {
        const job = await request<IngestionJob>(`/api/projects/${projectId}/knowledge/upload-jobs/${jobId}`); this.activeJob = job
        if (job.status === 'completed' || job.status === 'failed') { if (this.pollTimer) window.clearInterval(this.pollTimer); this.pollTimer = 0; this.isUploading = false }
      }
      await pollOnce(); if (this.activeJob?.status === 'running') this.pollTimer = window.setInterval(() => { void pollOnce() }, 550)
    },
    async search(projectId: string, question: string) { this.evidence = await request(`/api/projects/${projectId}/rag/query`, { method: 'POST', body: JSON.stringify({ question, top_k: 8 }) }); return this.evidence },
  },
})
