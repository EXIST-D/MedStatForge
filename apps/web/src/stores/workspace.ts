import { defineStore } from 'pinia'
import { request } from '@/utils/api'
import type { Dataset, DatasetFolder, Plan, Project, Resource, Run, View } from '@/types/workspace'

const preference = 'medstatforge:project'
export type Appearance = 'auto' | 'light' | 'dark'
export const useWorkspaceStore = defineStore('workspace', {
  state: () => ({
    projects: [] as Project[],
    selected: null as Project | null,
    resources: [] as Resource[],
    datasets: [] as Dataset[],
    datasetFolders: [] as DatasetFolder[],
    plans: [] as Plan[],
    runs: [] as Run[],
    active: 'assistant' as View,
    notice: '',
    theme: 'auto' as Appearance,
    historyOpen: false,
    loading: true,
    loadError: '',
    switching: false,
    requestId: 0,
    showUpload: false,
    resultId: '',
  }),
  actions: {
    async loadProjects() {
      this.loading = true
      this.loadError = ''
      try {
        const { projects } = await request<{ projects: Project[] }>('/api/projects')
        this.projects = projects
        const preferred = this.selected?.id || localStorage.getItem(preference)
        const project = projects.find((item) => item.id === preferred) || projects[0]
        if (project) await this.selectProject(project)
      } catch (error) {
        this.loadError = error instanceof Error ? error.message : '无法连接到工作台'
      } finally {
        this.loading = false
      }
    },
    async selectProject(project: Project) {
      const requestId = ++this.requestId
      this.switching = this.selected?.id !== project.id
      try {
        const base = `/api/projects/${project.id}`
        const [resources, datasets, folders, plans, runs] = await Promise.all([
          request<{ resources: Resource[] }>(base + '/resources'),
          request<{ datasets: Dataset[] }>(base + '/datasets'),
          request<{ folders: DatasetFolder[] }>(base + '/dataset-folders'),
          request<{ plans: Plan[] }>(base + '/plans'),
          request<{ runs: Run[] }>(base + '/runs'),
        ])
        if (requestId !== this.requestId) return
        if (this.selected?.id !== project.id) {
          this.active = 'assistant'
          this.showUpload = false
          this.historyOpen = false
          this.resultId = ''
          this.notice = ''
        }
        // Publish the project and all of its lists together.
        // Object-style patches would merge into the previous entry in projects.
        this.$patch((state) => {
          state.selected = project
          state.resources = resources.resources
          state.datasets = datasets.datasets
          state.datasetFolders = folders.folders
          state.plans = plans.plans
          state.runs = runs.runs
        })
        localStorage.setItem(preference, project.id)
      } finally {
        if (requestId === this.requestId) this.switching = false
      }
    },
    async createProject(name: string) {
      const project = await request<Project>('/api/projects', {
        method: 'POST',
        body: JSON.stringify({ name: name.trim() }),
      })
      this.projects.unshift(project)
      await this.selectProject(project)
      this.notice = '研究项目已创建'
    },
    async refreshCurrentProject() {
      if (this.selected && !this.switching) await this.selectProject(this.selected)
    },
  },
})
