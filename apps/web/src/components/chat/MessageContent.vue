<script setup lang="ts">
import { computed } from 'vue'
import { escapeHtml, parseMarkdown } from '@/utils/markdown'

const props = defineProps<{ text: string; isUser: boolean; messageIndex: number }>()
const emit = defineEmits<{ citeClick: [messageIndex: number, chunkIndex: number] }>()
const html = computed(() => props.isUser ? escapeHtml(props.text) : parseMarkdown(props.text, props.messageIndex))
function click(event: MouseEvent) {
  const target = (event.target as HTMLElement).closest<HTMLElement>('.cite-ref')
  if (!target) return
  emit('citeClick', Number(target.dataset.messageIndex), Number(target.dataset.chunkIndex))
}
</script>

<template><div class="message-content" v-html="html" @click="click" /></template>
