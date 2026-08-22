import { defineStore } from 'pinia'
import { request } from '@/utils/api'
import type { Dataset, DatasetFolder, Plan, Project, Resource, Run, View } from '@/types/workspace'

export const useWorkspaceStore = defineStore('workspace', {
  state: () => ({
    projects: [] as Project[], selected: null as Project | null, resources: [] as Resource[], datasets: [] as Dataset[], datasetFolders: [] as DatasetFolder[],
    plans: [] as Plan[], runs: [] as Run[], active: 'assistant' as View, notice: '', theme: 'light' as 'light' | 'dark', historyOpen: false,
  }),
  getters: {
    projectMeta: (state) => state.selected ? `${state.resources.length} 份资源 · ${state.datasets.length} 个数据集 · 项目私有` : '创建项目以开始',
    latestRun: (state) => state.runs[0] || null,
    activePlan: (state) => state.plans.find((plan) => plan.status === 'confirmed') || state.plans[0] || null,
  },
  actions: {
    async loadProjects() { this.projects = (await request<{ projects: Project[] }>('/api/projects')).projects; if (!this.selected && this.projects[0]) await this.selectProject(this.projects[0]) },
    async selectProject(project: Project) {
      this.selected = project
      const [resources, datasets, folders, plans, runs] = await Promise.all([
        request<{ resources: Resource[] }>(`/api/projects/${project.id}/resources`), request<{ datasets: Dataset[] }>(`/api/projects/${project.id}/datasets`),
        request<{ folders: DatasetFolder[] }>(`/api/projects/${project.id}/dataset-folders`),
        request<{ plans: Plan[] }>(`/api/projects/${project.id}/plans`), request<{ runs: Run[] }>(`/api/projects/${project.id}/runs`),
      ])
      this.resources = resources.resources; this.datasets = datasets.datasets; this.datasetFolders = folders.folders; this.plans = plans.plans; this.runs = runs.runs
    },
    async createProject(name: string) { const project = await request<Project>('/api/projects', { method: 'POST', body: JSON.stringify({ name }) }); await this.loadProjects(); await this.selectProject(project); this.notice = '研究项目已创建。' },
    async refreshCurrentProject() { if (this.selected) await this.selectProject(this.selected) },
    toggleTheme() { this.theme = this.theme === 'light' ? 'dark' : 'light' },
  },
})
