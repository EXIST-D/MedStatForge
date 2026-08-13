<script setup lang="ts">
import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkspaceStore } from '@/stores/workspace'
import type { Project, View } from '@/types/workspace'

const emit = defineEmits<{ select: [project: Project] }>()
const workspace = useWorkspaceStore(); const { active, projects, selected, theme, projectMeta, runs } = storeToRefs(workspace)
const name = ref('')
const nav: { id: View; icon: string; label: string }[] = [
  { id: 'assistant', icon: '◌', label: '智能对话' }, { id: 'knowledge', icon: '▱', label: '知识库' },
  { id: 'data', icon: '◫', label: '数据盘点' }, { id: 'plan', icon: '⌁', label: '分析方案' }, { id: 'runs', icon: '◷', label: '运行记录' },
]
const recents = computed(() => projects.value.slice(0, 5))
async function create() { if (!name.value.trim()) return; await workspace.createProject(name.value.trim()); name.value = ''; if (workspace.selected) emit('select', workspace.selected) }
async function choose(project: Project) { await workspace.selectProject(project); emit('select', project) }
</script>

<template>
  <aside class="sidebar supermew-sidebar">
    <div class="sidebar-header"><div class="logo-mark">M</div><div class="brand-copy"><h1>MedStatForge</h1><span>Knowledge Copilot</span></div></div>
    <button class="workspace-switcher" type="button" @click="active = 'assistant'"><span class="workspace-orb"></span><span class="workspace-copy"><strong>{{ selected?.name || 'MedStatForge 知识空间' }}</strong><small>{{ projectMeta }}</small></span><span class="chevron">⌄</span></button>
    <nav class="sidebar-nav" aria-label="主导航"><button type="button" :class="['nav-btn', { active: active === 'assistant' && !workspace.historyOpen }]" @click="active = 'assistant'; workspace.historyOpen = false"><i>◌</i><span>智能对话</span></button><button type="button" :class="['nav-btn', { active: workspace.historyOpen }]" @click="workspace.historyOpen = !workspace.historyOpen"><i>◷</i><span>历史会话</span><small v-if="recents.length" class="nav-count">{{ recents.length }}</small></button><button v-for="item in nav.slice(1)" :key="item.id" type="button" :class="['nav-btn', { active: active === item.id }]" @click="active = item.id; workspace.historyOpen = false"><i>{{ item.icon }}</i><span>{{ item.label }}</span><small v-if="item.id === 'runs' && runs.length" class="nav-count">{{ runs.length }}</small></button></nav>
    <div class="sidebar-section-label">最近研究档案</div>
    <div class="sidebar-recents"><button v-for="project in recents" :key="project.id" type="button" :class="['recent-project', { active: project.id === selected?.id }]" @click="choose(project)"><span class="recent-dot"></span><span class="recent-copy"><strong>{{ project.name }}</strong><small>{{ project.id === selected?.id ? projectMeta : '本地私有项目' }}</small></span></button><p v-if="!projects.length" class="recent-empty">创建项目后，文献、数据与运行记录会被隔离保存。</p></div>
    <form class="new-project" @submit.prevent="create"><input v-model="name" aria-label="新项目名称" placeholder="新研究项目"><button type="submit">＋ 新建</button></form>
    <div class="sidebar-bottom"><button class="theme-control" type="button" @click="workspace.toggleTheme"><span>{{ theme === 'dark' ? '深色模式' : '浅色模式' }}</span><b :class="['theme-toggle', theme]"><i></i></b></button><div class="local-panel"><span class="local-avatar">MS</span><span><strong>本地研究者</strong><small>项目私有 · 审阅优先</small></span><em>●</em></div></div>
  </aside>
</template>
