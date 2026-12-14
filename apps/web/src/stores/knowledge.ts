import { defineStore } from 'pinia'
import { api, request } from '@/utils/api'
import type { IngestionJob } from '@/types/workspace'

export const useKnowledgeStore = defineStore('knowledge', {
  state: () => ({
    selectedFile: null as File | null,
    activeJob: null as IngestionJob | null,
    isUploading: false,
    focusedResourceId: '' as string,
    pollTimer: 0,
  }),
  actions: {
    clearProject() {
      if (this.pollTimer) window.clearTimeout(this.pollTimer)
      this.$reset()
    },
    jobStorageKey(projectId: string) {
      return `medstatforge:knowledge-job:${projectId}`
    },
    selectFile(file: File) {
      this.selectedFile = file
      // This preview is replaced by the server job after the upload.
      this.activeJob = {
        job_id: '',
        filename: file.name,
        status: 'queued',
        message: '上传进度',
        steps: [
          { key: 'upload', label: '文件上传', percent: 0, status: 'pending', message: '' },
          { key: 'cleanup', label: '清理旧版本', percent: 0, status: 'pending', message: '' },
          { key: 'parse', label: '解析与分块', percent: 0, status: 'pending', message: '' },
          { key: 'parent_store', label: '父级分块入库', percent: 0, status: 'pending', message: '' },
          { key: 'hybrid_index', label: '向量化入库', percent: 0, status: 'pending', message: '' },
          { key: 'multimodal', label: '图片证据与隐私检查', percent: 0, status: 'pending', message: '' },
        ],
      }
    },
    failUpload(message: string) {
      this.isUploading = false
      if (!this.activeJob) return
      this.activeJob.status = 'failed'
      this.activeJob.message = message
      const upload = this.activeJob.steps.find((item) => item.key === 'upload')
      if (upload) {
        upload.status = 'failed'
        upload.message = message
      }
    },
    async upload(projectId: string) {
      if (this.isUploading) return
      if (!this.selectedFile) throw new Error('请先选择文件')
      this.isUploading = true
      const file = this.selectedFile
      const body = await new Promise<IngestionJob>((resolve, reject) => {
        const form = new FormData()
        form.append('file', file)
        const xhr = new XMLHttpRequest()
        xhr.open('POST', `${api}/api/projects/${projectId}/knowledge/upload-jobs?resource_type=paper`)
        // fetch does not expose request-body upload progress. XMLHttpRequest
        // does, so this first bar reflects real bytes leaving the browser.
        xhr.upload.onprogress = (event) => {
          if (!event.lengthComputable || !this.activeJob) return
          const step = this.activeJob.steps.find((item) => item.key === 'upload')
          if (!step) return
          step.status = 'running'
          step.percent = Math.min(95, Math.round((event.loaded / event.total) * 100))
          step.message = `已传输 ${(event.loaded / 1024 / 1024).toFixed(1)} / ${(event.total / 1024 / 1024).toFixed(1)} MB`
        }
        xhr.onerror = () => reject(new Error('上传连接失败：请确认 MedStatForge 服务正在运行。'))
        xhr.onload = () => {
          let payload: IngestionJob | { detail?: string } = {}
          try {
            payload = JSON.parse(xhr.responseText)
          } catch {
            /* API response remains invalid below. */
          }
          if (xhr.status === 413) {
            reject(new Error('文件超过服务器上传大小限制。'))
            return
          }
          if (xhr.status < 200 || xhr.status >= 300) {
            reject(new Error((payload as { detail?: string }).detail || `上传失败（HTTP ${xhr.status}）`))
            return
          }
          resolve(payload as IngestionJob)
        }
        xhr.send(form)
      }).catch((error) => {
        const message = error instanceof Error ? error.message : '上传失败'
        this.failUpload(message)
        throw error
      })
      this.activeJob = body
      window.localStorage.setItem(this.jobStorageKey(projectId), body.job_id)
      await this.poll(projectId, body.job_id)
    },
    async resume(projectId: string) {
      const jobId = window.localStorage.getItem(this.jobStorageKey(projectId))
      if (!jobId) return
      this.isUploading = true
      await this.poll(projectId, jobId, true)
    },
    async poll(projectId: string, jobId: string, resuming = false) {
      try {
        const job = await request<IngestionJob>(`/api/projects/${projectId}/knowledge/upload-jobs/${jobId}`)
        if (!resuming && jobId !== this.activeJob?.job_id) return
        this.activeJob = job
        this.isUploading = job.status === 'queued' || job.status === 'running'
        if (this.isUploading) this.pollTimer = window.setTimeout(() => void this.poll(projectId, jobId), 900)
        else {
          this.pollTimer = 0
          window.localStorage.removeItem(this.jobStorageKey(projectId))
          if (job.status === 'completed') this.selectedFile = null
        }
      } catch {
        if (resuming || jobId === this.activeJob?.job_id) {
          this.isUploading = false
          this.activeJob = {
            job_id: jobId,
            filename: this.activeJob?.filename || '',
            steps: this.activeJob?.steps || [],
            status: 'failed',
            message: '暂时无法查询任务状态，请刷新页面重试。',
          }
        }
      }
    },
  },
})
