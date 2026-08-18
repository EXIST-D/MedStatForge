<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import type { ResearchMessage } from '@/types/workspace'
const props = defineProps<{ message: ResearchMessage }>()
const seconds = ref(0); let timer: ReturnType<typeof setInterval> | undefined
function refresh() { seconds.value = Math.max(0, Math.floor((Date.now() - (props.message.thinkingStartedAt || Date.now())) / 1000)) }
onMounted(() => { refresh(); timer = setInterval(refresh, 1000) }); onUnmounted(() => timer && clearInterval(timer))
const latest = computed(() => props.message.ragSteps?.at(-1)?.label || '正在思考中…')
const hint = computed(() => seconds.value >= 15 ? '模型或检索服务响应较慢；你可以继续等待。' : seconds.value >= 10 ? '仍在处理中，正在等待证据评估或回答生成。' : '')
</script>
<template>
  <div class="thinking-content"><div class="thinking-header"><span class="thinking-dots"><i></i><i></i><i></i></span><strong>{{ latest }}</strong><small>已等待 {{ seconds }} 秒</small></div><p v-if="hint" class="thinking-hint">{{ hint }}</p><div class="thinking-trace-lines"><div v-for="(step, index) in message.ragSteps" :key="index" class="thinking-trace-line"><span>{{ step.icon || '•' }}</span><strong>{{ step.label }}</strong><small v-if="step.detail">{{ step.detail }}</small><time v-if="step.elapsed_ms != null">{{ (step.elapsed_ms / 1000).toFixed(1) }}s</time></div></div></div>
</template>
