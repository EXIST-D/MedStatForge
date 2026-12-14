<script setup lang="ts">
import { computed, ref } from 'vue'
import { useWorkspaceStore } from '@/stores/workspace'
import { useChatStore } from '@/stores/chat'
import type { ResearchSession } from '@/types/workspace'
import AppIcon from './AppIcon.vue'
const workspace = useWorkspaceStore()
const chat = useChatStore()
const emit = defineEmits<{ close: [] }>()
const query = ref('')
const sessions = computed(() =>
  chat.sessions.filter((item) =>
    (item.title || '未命名会话').toLowerCase().includes(query.value.trim().toLowerCase()),
  ),
)
async function open(item?: ResearchSession) {
  if (!workspace.selected || chat.streaming || chat.opening) return
  try {
    if (!item) return await chat.loadSessions(workspace.selected.id)
    emit('close')
    workspace.active = 'assistant'
    await chat.openSession(workspace.selected.id, item)
  } catch {
    workspace.notice = '无法读取历史会话，请重试'
  }
}
function stamp(value?: string) {
  return (
    value && new Date(value).toLocaleDateString('zh-CN', { month: 'short', day: 'numeric', year: 'numeric' })
  )
}
</script>
<template>
  <section class="history-sidebar" aria-label="历史会话">
    <header class="review-dock-header">
      <h2>历史会话</h2>
      <button class="icon-button" aria-label="刷新会话" @click="open()">
        <AppIcon name="refresh" :size="16" />
      </button>
      <button class="icon-button" aria-label="收起历史会话" @click="emit('close')">
        <AppIcon name="close" :size="18" />
      </button>
    </header>
    <label class="search-field"
      ><AppIcon name="search" :size="16" /><input
        v-model="query"
        placeholder="搜索会话"
        aria-label="搜索会话"
        type="search"
    /></label>
    <div v-if="!sessions.length" class="zero">
      <AppIcon name="history" :size="30" />
      <h3>{{ query ? '没有匹配的会话' : '暂无历史会话' }}</h3>
    </div>
    <div v-else class="history-list">
      <button
        v-for="item in sessions"
        :key="item.id"
        :disabled="chat.streaming || chat.opening"
        :class="{ active: item.id === chat.activeSession?.id }"
        @click="open(item)"
      >
        <strong>{{ item.title || '未命名会话' }}</strong
        ><small>{{ stamp(item.updated_at) }}</small>
      </button>
    </div>
  </section>
</template>
