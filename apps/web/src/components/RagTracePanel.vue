<script setup lang="ts">
import { computed } from 'vue'
import { useChatStore } from '@/stores/chat'

const emit = defineEmits<{ openSource: [resourceId: string] }>()
const chat = useChatStore()
const latestAssistant = computed(() => [...chat.messages].reverse().find((item) => item.role === 'assistant'))
const trace = computed<Record<string, any> | null>(() => chat.ragTrace || latestAssistant.value?.metadata?.rag_trace || null)
const sources = computed<any[]>(() => latestAssistant.value?.metadata?.sources || trace.value?.retrieved_chunks || [])
const running = computed(() => chat.streaming)
const status = computed(() => running.value ? '运行中' : chat.pendingHitl ? '待补充' : latestAssistant.value ? '已完成' : '待命')
const confidence = computed<number | null>(() => {
  const raw = trace.value?.evidence_confidence
  if (raw === undefined || raw === null || Number.isNaN(Number(raw))) return null
  const value = Number(raw) <= 1 ? Number(raw) * 100 : Number(raw)
  return Math.max(0, Math.min(100, Math.round(value)))
})
const steps = computed(() => {
  const events = chat.events.filter((event) => event.type !== 'token' && event.type !== 'content').slice(-5)
  if (events.length) return events.map((event, index) => ({ key: `${event.type}-${index}`, label: event.label || event.name || event.stage || 'Agent 处理', detail: event.status || '' }))
  if (!trace.value) return []
  const items = [{ key: 'intent', label: '意图与复杂度判断', detail: trace.value.complexity === 'complex' ? '复杂问题 · 多步处理' : '研究问题已理解' }]
  if (trace.value.tool_used || trace.value.retrieval_mode) items.push({ key: 'retrieve', label: '知识库检索', detail: trace.value.retrieval_mode || 'Dense + BM25 混合召回' })
  if (trace.value.rerank_applied || trace.value.rerank_status) items.push({ key: 'rerank', label: '证据精排', detail: trace.value.rerank_status || '已完成' })
  items.push({ key: 'synthesis', label: '证据合成', detail: `${sources.value.length} 个来源已对齐` })
  return items
})
function sourceName(source: any) { return source.filename || source.resource_name || source.name || '知识库片段' }
function sourcePlace(source: any, index: number) { const page = source.page_number || source.citation?.page; return `${page ? `第 ${page} 页 · ` : ''}RRF #${source.rrf_rank || index + 1}` }
function open(source: any) { if (source.resource_id) emit('openSource', source.resource_id) }
</script>

<template>
  <aside class="knowledge-context">
    <div class="context-header"><div><span class="panel-eyebrow">LIVE EVIDENCE</span><h2>知识脉络</h2></div><span :class="['context-status', { running }]">{{ running ? '◌' : '●' }} {{ status }}</span></div>
    <div v-if="!latestAssistant && !running" class="context-empty"><span class="context-empty-icon">✦</span><h3>等待一次提问</h3><p>检索步骤、证据置信度和引用来源会实时出现在这里。</p></div>
    <template v-else>
      <section class="context-card run-card"><div class="context-card-heading"><div><strong>本次 Agent 运行</strong><small>{{ (chat.activeSession?.id || '本地会话').slice(-8) }}</small></div><span v-if="trace?.elapsed_ms">{{ trace.elapsed_ms }}ms</span></div><div class="run-timeline"><div v-for="(step, index) in steps" :key="step.key" class="run-step"><span :class="['run-step-dot', { active: running && index === steps.length - 1 }]">{{ running && index === steps.length - 1 ? '…' : '✓' }}</span><span class="run-step-copy"><strong>{{ step.label }}</strong><small v-if="step.detail">{{ step.detail }}</small></span></div></div></section>
      <section class="context-card confidence-card"><div class="confidence-ring" :style="{ '--confidence': `${confidence ?? 0}%` }"><strong>{{ confidence === null ? '—' : `${confidence}%` }}</strong></div><div><strong>证据置信度</strong><p>{{ confidence === null ? (sources.length ? '已找到引用来源，等待证据评分。' : '等待证据评分。') : confidence >= 70 ? '证据相关性较高，可继续查看原始引用。' : '建议进一步核验原始引用。' }}</p></div></section>
      <div class="context-section-heading"><strong>引用来源</strong><span>{{ sources.length ? `${sources.length} 个片段` : '暂无引用' }}</span></div><div v-if="sources.length" class="context-sources"><button v-for="(source, index) in sources.slice(0, 5)" :key="`${sourceName(source)}-${index}`" type="button" class="context-source-card" @click="open(source)"><span class="context-file-icon">▤</span><span class="context-source-copy"><strong>{{ sourceName(source) }}</strong><small>{{ sourcePlace(source, index) }}</small></span><span class="context-source-score">{{ source.rerank_score == null ? '—' : Number(source.rerank_score).toFixed(2) }}</span></button></div>
      <div v-else class="context-no-sources">⌁ {{ trace?.tool_used === false ? '本次直接回答，未调用知识库。' : '正在等待可引用证据。' }}</div>
    </template>
  </aside>
</template>
