<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkspaceStore } from '@/stores/workspace'
import { useChatStore } from '@/stores/chat'
import ChatMessage from './ChatMessage.vue'
import ChatComposer from './ChatComposer.vue'
import AppIcon from '@/components/AppIcon.vue'
import ResearchReviewDock from '@/components/research-review/ResearchReviewDock.vue'

const emit = defineEmits<{ openKnowledge: [resourceId: string]; createPlan: [question: string] }>()
const workspace = useWorkspaceStore(); const chat = useChatStore(); const { selected } = storeToRefs(workspace)
const scrollbox = ref<HTMLElement | null>(null)
async function send(text: string) { if (!selected.value) return; await chat.send(selected.value.id, text) }
function newSession() { chat.startNew() }
watch(() => [chat.messages.length, chat.streaming], async () => { await nextTick(); scrollbox.value?.scrollTo({ top: scrollbox.value.scrollHeight, behavior: 'smooth' }) })
</script>

<template>
  <section class="chat-workspace">
    <section class="chat-area"><header class="chat-header"><div class="header-info"><h1>{{ chat.activeSession?.title || '新对话' }}</h1><span class="header-status-line"><i></i><span>{{ chat.streaming ? 'MedStatForge 正在生成' : chat.pendingHitl ? '等待你的补充' : '研究助手在线' }}</span><span>·</span><span>上下文已同步</span></span></div><div class="chat-header-actions"><button type="button" title="新建对话" aria-label="新建对话" @click="newSession"><AppIcon name="add" :size="18" /></button><button type="button" title="历史会话" aria-label="历史会话" @click="workspace.historyOpen = true"><AppIcon name="history" :size="18" /></button></div></header>
    <div ref="scrollbox" class="chat-container"><section v-if="!chat.messages.length" class="welcome-screen"><div class="welcome-avatar" aria-hidden="true">M</div><span class="welcome-eyebrow">FORGE IS READY</span><h2>你好，我是 Forge。</h2><p>我会在回答时检索你的知识库、展示处理过程，并把统计建议与关键结论链接回原始证据。</p><div class="welcome-capabilities"><span><AppIcon name="search" :size="15" />混合检索</span><span><AppIcon name="workflow" :size="15" />专业 Agent</span><span><AppIcon name="evidence" :size="15" />可追溯引用</span></div></section><ChatMessage v-for="(message, index) in chat.messages" :key="message.id || index" :message="message" :message-index="index" @open-source="emit('openKnowledge', $event)" /></div>
    <ChatComposer :disabled="chat.streaming || !selected" :pending-prompt="chat.pendingHitl?.prompt" @send="send" @create-plan="emit('createPlan', $event)" />
    </section><ResearchReviewDock @open-source="emit('openKnowledge', $event)" />
  </section>
</template>
