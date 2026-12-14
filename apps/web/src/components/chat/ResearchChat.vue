<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { useWorkspaceStore } from '@/stores/workspace'
import { useChatStore } from '@/stores/chat'
import ChatMessage from './ChatMessage.vue'
import ChatComposer from './ChatComposer.vue'
import AppIcon from '@/components/AppIcon.vue'

const emit = defineEmits<{ openKnowledge: [resourceId: string]; workflow: [question: string] }>()
const workspace = useWorkspaceStore()
const chat = useChatStore()
const scrollbox = ref<HTMLElement>()
const composer = ref<InstanceType<typeof ChatComposer>>()
const follow = ref(true)
const starters = [
  {
    icon: 'knowledge',
    title: '文献解读',
    text: '请总结项目文献的研究设计、主要发现与局限，并标注证据来源。',
  },
  { icon: 'dataExplorer', title: '数据探索', text: '请根据已有数据的变量和缺失情况，建议适合的探索性分析。' },
  { icon: 'plan', title: '设计统计方案', text: '请帮我设计一份统计分析方案，我的研究问题是：' },
  { icon: 'report', title: '结果解读', text: '请结合已完成的统计结果，解释主要效应、置信区间与研究局限。' },
] as const

async function send(text: string) {
  if (!workspace.selected || chat.streaming || chat.opening) return
  follow.value = true
  try {
    await chat.send(workspace.selected.id, text)
  } catch (err) {
    workspace.notice = err instanceof Error ? err.message : '消息发送失败，请重试'
    composer.value?.fill(text)
  }
}
function trackScroll() {
  const box = scrollbox.value
  if (box) follow.value = box.scrollHeight - box.scrollTop - box.clientHeight < 96
}
function reset() {
  composer.value?.clear()
  composer.value?.fill('')
}
defineExpose({ reset, clear: () => composer.value?.clear() })
watch(
  () => chat.activeSession?.id,
  (id, old) => {
    follow.value = true
    if (id !== old && !chat.streaming) composer.value?.clear()
  },
)
watch(
  () => [chat.messages.at(-1)?.content, chat.messages.length, chat.activeSession?.id, workspace.active],
  async () => {
    if (!follow.value || workspace.active !== 'assistant') return
    await nextTick()
    if (scrollbox.value) scrollbox.value.scrollTop = scrollbox.value.scrollHeight
  },
)
</script>

<template>
  <section class="chat-workspace" :class="{ welcome: !chat.messages.length }">
    <div v-if="!chat.messages.length" class="greeting">
      <img class="signal" src="@/assets/research-wave.webp" alt="" fetchpriority="high" />
      <h1>{{ chat.opening ? '正在打开对话…' : '今天想研究什么？' }}</h1>
    </div>
    <div v-else ref="scrollbox" class="thread" role="log" aria-label="研究对话" @scroll="trackScroll">
      <div class="transcript">
        <ChatMessage
          v-for="(message, index) in chat.messages"
          :key="message.id || index"
          :message="message"
          :message-index="index"
          @open-source="emit('openKnowledge', $event)"
        />
      </div>
    </div>
    <ChatComposer
      ref="composer"
      :disabled="chat.streaming || chat.opening"
      :pending-prompt="chat.pendingHitl?.prompt"
      @send="send"
      @workflow="emit('workflow', $event)"
    />
    <div v-if="!chat.messages.length" class="starter-row" aria-label="问题模板">
      <button
        v-for="item in starters"
        :key="item.title"
        type="button"
        :disabled="chat.opening"
        @click="composer?.fill(item.text)"
      >
        <AppIcon :name="item.icon" :size="17" />{{ item.title }}
      </button>
    </div>
    <p class="disclaimer">AI 生成的内容仅供研究参考，请核对关键结论。</p>
  </section>
</template>
