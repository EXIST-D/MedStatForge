<script setup lang="ts">
import EvidenceReferences from './EvidenceReferences.vue'
import type { ResearchMessage } from '@/types/workspace'
defineProps<{ message: ResearchMessage }>()
const emit = defineEmits<{ openSource: [resourceId: string] }>()
</script>

<template>
  <article :class="['chat-message', message.role]">
    <div v-if="message.role === 'assistant'" class="assistant-identity"><span class="assistant-avatar">M</span><span><strong>MedStatForge 研究助手</strong><small>证据优先 · 不替代人工确认</small></span></div>
    <div class="message-bubble"><p>{{ message.content }}</p><EvidenceReferences :sources="message.metadata?.sources" @open="emit('openSource', $event)" /></div>
  </article>
</template>
