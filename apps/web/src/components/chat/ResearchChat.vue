<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkspaceStore } from '@/stores/workspace'
import { useChatStore } from '@/stores/chat'
import ChatMessage from './ChatMessage.vue'
import ChatComposer from './ChatComposer.vue'
import AgentActivity from './AgentActivity.vue'

const emit = defineEmits<{ openKnowledge: [resourceId: string]; createPlan: [question: string] }>()
const workspace = useWorkspaceStore(); const chat = useChatStore(); const { selected } = storeToRefs(workspace)
const scrollbox = ref<HTMLElement | null>(null); const activeId = computed(() => chat.activeSession?.id)
async function send(text: string) { if (!selected.value) return; await chat.send(selected.value.id, text) }
function newSession() { chat.startNew() }
watch(() => [chat.messages.length, chat.streaming], async () => { await nextTick(); scrollbox.value?.scrollTo({ top: scrollbox.value.scrollHeight, behavior: 'smooth' }) })
</script>

<template>
  <section class="chat-workspace supermew-chat-workspace">
    <section class="chat-area"><header class="chat-header"><div class="header-info"><h1>{{ chat.activeSession?.title || '新对话' }}</h1><span class="header-status-line"><i></i><span>{{ chat.streaming ? 'MedStatForge 正在生成' : chat.pendingHitl ? '等待你的补充' : 'MedStatForge 在线' }}</span><span>·</span><span>上下文已同步</span></span></div><div class="chat-header-actions"><button type="button" title="新建对话" @click="newSession">＋</button><button type="button" title="历史会话" @click="workspace.historyOpen = true">◷</button></div></header>
    <div ref="scrollbox" class="chat-scroll chat-container"><div v-if="!chat.messages.length" class="chat-welcome"><span>✦</span><h4>从一个研究问题开始</h4><p>例如：我有一份队列数据，想参考已上传文献评估年龄与 30 天再入院的关系。</p><div><button type="button" @click="send('请基于知识库总结适合该研究的统计方法。')">总结文献方法</button><button type="button" @click="send('我有数据但尚未指定统计方法，请给出可审阅的分析路径。')">探索分析路径</button></div></div><ChatMessage v-for="(message, index) in chat.messages" :key="message.id || index" :message="message" @open-source="emit('openKnowledge', $event)" /><AgentActivity :events="chat.events" :streaming="chat.streaming" /></div>
    <ChatComposer :disabled="chat.streaming || !selected" :pending-prompt="chat.pendingHitl?.prompt" @send="send" @create-plan="emit('createPlan', $event)" />
    </section>
  </section>
</template>
