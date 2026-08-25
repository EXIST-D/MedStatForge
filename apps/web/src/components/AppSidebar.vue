<script setup lang="ts">
import { storeToRefs } from 'pinia'
import { useWorkspaceStore } from '@/stores/workspace'
import AppIcon from '@/components/AppIcon.vue'

const workspace = useWorkspaceStore()
const { active, selected, theme, projectMeta } = storeToRefs(workspace)
</script>

<template>
  <aside class="sidebar">
    <div class="sidebar-header"><div class="logo-mark">M</div><div class="brand-copy"><h1>MedStatForge</h1><span>KNOWLEDGE COPILOT</span></div></div>
    <button class="workspace-switcher" type="button" title="当前研究项目"><span class="workspace-orb"></span><span class="workspace-copy"><strong>{{ selected?.name || 'MedStatForge 知识空间' }}</strong><small>{{ projectMeta }}</small></span><AppIcon class="chevron" name="expand" :size="15" /></button>
    <nav class="sidebar-nav" aria-label="主导航"><button type="button" :class="['nav-btn', { active: active === 'assistant' }]" @click="active = 'assistant'; workspace.historyOpen = false"><AppIcon name="assistant" :size="20" /><span>智能对话</span></button><button type="button" :class="['nav-btn', { active: active === 'knowledge' }]" @click="active = 'knowledge'; workspace.historyOpen = false"><AppIcon name="knowledge" :size="20" /><span>知识库</span></button><button type="button" :class="['nav-btn', { active: active === 'data' }]" @click="active = 'data'; workspace.historyOpen = false"><AppIcon name="data" :size="20" /><span>数据盘点</span></button><button type="button" :class="['nav-btn', { active: active === 'plan' }]" @click="active = 'plan'; workspace.historyOpen = false"><AppIcon name="plan" :size="20" /><span>统计方案</span></button><button type="button" :class="['nav-btn', { active: active === 'runs' }]" @click="active = 'runs'; workspace.historyOpen = false"><AppIcon name="runs" :size="20" /><span>运行与审阅</span></button><button type="button" :class="['nav-btn', { active: active === 'results' }]" @click="active = 'results'; workspace.historyOpen = false"><AppIcon name="interpretation" :size="20" /><span>结果与交付</span></button><button type="button" :class="['nav-btn', { active: active === 'memory' }]" @click="active = 'memory'; workspace.historyOpen = false"><AppIcon name="memory" :size="20" /><span>记忆库</span></button><button type="button" :class="['nav-btn', { active: active === 'trash' }]" @click="active = 'trash'; workspace.historyOpen = false"><AppIcon name="delete" :size="20" /><span>回收站</span></button></nav>
    <div class="sidebar-bottom"><button class="theme-control" type="button" @click="workspace.toggleTheme"><span><AppIcon name="settings" :size="16" />　{{ theme === 'light' ? '浅色模式' : '深色模式' }}</span><b :class="['theme-toggle', theme]"><i class="theme-sun"><AppIcon name="sun" :size="14" /></i><i class="theme-moon"><AppIcon name="moon" :size="14" /></i><i class="theme-toggle-thumb"></i></b></button><div class="local-panel"><span class="local-avatar">MS</span><span><strong>本地研究者</strong><small>本地部署</small></span><em><b title="本地资料"><AppIcon name="project" :size="17" /></b><b title="研究会话"><AppIcon name="history" :size="17" /></b></em></div></div>
  </aside>
</template>
