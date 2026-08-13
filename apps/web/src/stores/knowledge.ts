import { defineStore } from 'pinia'
import { api, request } from '@/utils/api'
import type { IngestionJob } from '@/types/workspace'

export const useKnowledgeStore = defineStore('knowledge', {
  state: () => ({ selectedFile: null as File | null, activeJob: null as IngestionJob | null, isUploading: false, evidence: null as any, focusedResourceId: '' as string, pollTimer: 0 as number | 0 }),
  actions: {
    selectFile(file: File) { this.selectedFile = file; this.activeJob = null },
    async upload(projectId: string) {
      if (!this.selectedFile) throw new Error('请先选择文件')
      this.isUploading = true
      const form = new FormData(); form.append('file', this.selectedFile)
      const response = await fetch(`${api}/api/projects/${projectId}/knowledge/upload-jobs?resource_type=paper`, { method: 'POST', body: form })
      const body = await response.json(); if (!response.ok) { this.isUploading = false; throw new Error(body.detail || '上传失败') }
      this.activeJob = body; await this.poll(projectId, body.job_id)
    },
    async poll(projectId: string, jobId: string) {
      const pollOnce = async () => {
        const job = await request<IngestionJob>(`/api/projects/${projectId}/knowledge/upload-jobs/${jobId}`); this.activeJob = job
        if (job.status === 'completed' || job.status === 'failed') { if (this.pollTimer) window.clearInterval(this.pollTimer); this.pollTimer = 0; this.isUploading = false; if (job.status === 'completed') this.selectedFile = null }
      }
      await pollOnce(); if (this.activeJob?.status === 'running') this.pollTimer = window.setInterval(() => { void pollOnce() }, 550)
    },
    async search(projectId: string, question: string) { this.evidence = await request(`/api/projects/${projectId}/rag/query`, { method: 'POST', body: JSON.stringify({ question, top_k: 8 }) }); return this.evidence },
  },
})
