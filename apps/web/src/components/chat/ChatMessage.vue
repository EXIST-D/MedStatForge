<script setup lang="ts">
import EvidenceReferences from './EvidenceReferences.vue'
import type { ResearchMessage } from '@/types/workspace'
defineProps<{ message: ResearchMessage }>()
const emit = defineEmits<{ openSource: [resourceId: string] }>()
</script>

<template>
  <article :class="['chat-message', message.role]">
    <div v-if="message.role === 'assistant'" class="assistant-identity"><span class="assistant-avatar">M</span><span><strong>MedStatForge 研究助手</strong><small>证据优先 · 不替代人工确认</small></span></div>
    <div class="message-bubble"><p>{{ message.content }}</p><details v-if="message.role === 'assistant' && message.metadata?.rag_trace" class="reasoning-details"><summary>检索过程</summary><div class="reasoning-content"><span v-for="(value, key) in message.metadata.rag_trace" :key="String(key)" v-show="value !== null && value !== ''"><b>{{ key }}</b>{{ Array.isArray(value) ? value.join(' · ') : typeof value === 'object' ? '已记录' : value }}</span></div></details><EvidenceReferences :sources="message.metadata?.sources" @open="emit('openSource', $event)" /></div>
  </article>
</template>
