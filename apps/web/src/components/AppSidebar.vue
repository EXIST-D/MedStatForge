<script setup lang="ts">
import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkspaceStore } from '@/stores/workspace'
import { useChatStore } from '@/stores/chat'
import type { ResearchSession } from '@/types/workspace'
import AppIcon from '@/components/AppIcon.vue'

const workspace = useWorkspaceStore()
const chat = useChatStore()
const { active, selected, theme, projectMeta } = storeToRefs(workspace)
const recents = computed(() => chat.sessions.slice(0, 5))
function openSession(item: ResearchSession) {
  if (!selected.value) return
  void chat.openSession(selected.value.id, item)
  active.value = 'assistant'
  workspace.historyOpen = false
}
</script>

<template>
  <aside class="sidebar">
    <div class="sidebar-header"><div class="logo-mark">M</div><div class="brand-copy"><h1>MedStatForge</h1><span>KNOWLEDGE COPILOT</span></div></div>
    <button class="workspace-switcher" type="button" title="当前研究项目"><span class="workspace-orb"></span><span class="workspace-copy"><strong>{{ selected?.name || 'MedStatForge 知识空间' }}</strong><small>{{ projectMeta }}</small></span><AppIcon class="chevron" name="expand" :size="15" /></button>
    <nav class="sidebar-nav" aria-label="主导航"><button type="button" :class="['nav-btn', { active: active === 'assistant' && !workspace.historyOpen }]" @click="active = 'assistant'; workspace.historyOpen = false"><AppIcon name="assistant" :size="20" /><span>智能对话</span></button><button type="button" :class="['nav-btn', { active: workspace.historyOpen }]" @click="workspace.historyOpen = !workspace.historyOpen"><AppIcon name="history" :size="20" /><span>历史会话</span><small v-if="recents.length" class="nav-count">{{ recents.length }}</small></button><button type="button" :class="['nav-btn', { active: active === 'knowledge' }]" @click="active = 'knowledge'; workspace.historyOpen = false"><AppIcon name="knowledge" :size="20" /><span>知识库</span></button><button type="button" :class="['nav-btn', { active: active === 'data' }]" @click="active = 'data'; workspace.historyOpen = false"><AppIcon name="data" :size="20" /><span>数据盘点</span></button><button type="button" :class="['nav-btn', { active: active === 'plan' }]" @click="active = 'plan'; workspace.historyOpen = false"><AppIcon name="plan" :size="20" /><span>统计方案</span></button><button type="button" :class="['nav-btn', { active: active === 'runs' }]" @click="active = 'runs'; workspace.historyOpen = false"><AppIcon name="runs" :size="20" /><span>运行与审阅</span></button><button type="button" :class="['nav-btn', { active: active === 'results' }]" @click="active = 'results'; workspace.historyOpen = false"><AppIcon name="interpretation" :size="20" /><span>结果与交付</span></button></nav>
    <div class="sidebar-section-label">最近会话</div>
    <div class="sidebar-recents"><button v-for="session in recents" :key="session.id" type="button" :class="['recent-project', { active: chat.activeSession?.id === session.id }]" @click="openSession(session)"><span class="recent-dot"></span><span class="recent-copy"><strong>{{ session.title || '未命名会话' }}</strong><small>{{ session.message_count || 0 }} 条消息 · {{ session.updated_at ? new Date(session.updated_at).toLocaleDateString('zh-CN') : '刚刚' }}</small></span></button><p v-if="!recents.length" class="recent-empty">开始一段新对话后，研究助手会在这里保存上下文。</p></div>
    <div class="sidebar-bottom"><button class="theme-control" type="button" @click="workspace.toggleTheme"><span><AppIcon name="settings" :size="16" />　{{ theme === 'light' ? '浅色模式' : '深色模式' }}</span><b :class="['theme-toggle', theme]"><i class="theme-sun"><AppIcon name="sun" :size="14" /></i><i class="theme-moon"><AppIcon name="moon" :size="14" /></i><i class="theme-toggle-thumb"></i></b></button><div class="local-panel"><span class="local-avatar">MS</span><span><strong>本地研究者</strong><small>本地部署</small></span><em><b title="本地资料"><AppIcon name="project" :size="17" /></b><b title="研究会话"><AppIcon name="history" :size="17" /></b></em></div></div>
  </aside>
</template>
