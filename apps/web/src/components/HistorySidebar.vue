<script setup lang="ts">
import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkspaceStore } from '@/stores/workspace'
import { useChatStore } from '@/stores/chat'
import AppIcon from '@/components/AppIcon.vue'
const workspace = useWorkspaceStore(); const chat = useChatStore(); const { selected } = storeToRefs(workspace)
const sessions = computed(() => chat.sessions)
async function open(id: string) { const session = sessions.value.find((item) => item.id === id); if (session && selected.value) { await chat.openSession(selected.value.id, session); workspace.historyOpen = false; workspace.active = 'assistant' } }
function stamp(value?: string) { if (!value) return '刚刚'; const diff = Date.now() - new Date(value).getTime(); if (diff < 60_000) return '刚刚'; if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`; return new Date(value).toLocaleDateString('zh-CN', { month: 'short', day: 'numeric' }) }
</script>
<template><div v-if="workspace.historyOpen" class="history-backdrop" @click.self="workspace.historyOpen = false"><aside class="history-sidebar"><header class="history-header"><div><span class="panel-eyebrow">CONVERSATION MEMORY</span><h2>历史会话</h2></div><button type="button" class="close-btn" aria-label="关闭历史会话" @click="workspace.historyOpen = false"><AppIcon name="close" :size="18" /></button></header><div class="history-summary"><span><strong>{{ sessions.length }}</strong> 个会话</span><button type="button" @click="selected && chat.loadSessions(selected.id)"><AppIcon name="refresh" :size="15" /> 刷新</button></div><div class="history-list"><div v-if="!sessions.length" class="empty-history"><AppIcon name="history" :size="25" /><h3>暂无历史记录</h3><p>开始新对话后，研究助手会在这里保存上下文。</p></div><article v-for="session in sessions" :key="session.id" :class="['history-item', { active: chat.activeSession?.id === session.id }]"><button type="button" class="session-body" @click="open(session.id)"><span class="session-state-dot"></span><span class="session-info"><strong>{{ session.title || '未命名会话' }}</strong><small>{{ stamp(session.updated_at) }}</small></span></button><button type="button" class="history-delete-btn" title="删除会话" disabled><AppIcon name="delete" :size="16" /></button></article></div></aside></div></template>
