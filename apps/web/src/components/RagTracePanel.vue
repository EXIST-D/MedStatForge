<script setup lang="ts">
import { computed } from 'vue'
import { useChatStore } from '@/stores/chat'
import { useKnowledgeStore } from '@/stores/knowledge'
const chat = useChatStore(); const knowledge = useKnowledgeStore(); const trace = computed(() => chat.ragTrace || knowledge.evidence?.trace)
const fields: [string, string][] = [['retrieval_mode', '检索策略'], ['candidate_k', '候选池'], ['leaf_retrieve_level', '召回层级'], ['rerank_status', '重排'], ['evidence_confidence', '证据置信度'], ['embedding_model', '嵌入模型'], ['elapsed_ms', '耗时']]
</script>

<template>
  <aside class="trace-panel"><div class="trace-head"><div><p class="panel-eyebrow">RAG CONTEXT</p><h3>上下文与检索详情</h3></div><span>实时</span></div><section v-if="trace" class="trace-card"><div v-for="[key, label] in fields" :key="key"><small>{{ label }}</small><strong>{{ trace[key] ?? '—' }}</strong></div></section><section v-else class="trace-empty"><span>⌘</span><p>检索文献或向研究助手提问后，这里会展示混合召回、重排、证据评分与耗时。</p></section><section v-if="knowledge.evidence?.results?.length" class="context-sources"><h4>当前检索来源</h4><button v-for="item in knowledge.evidence.results.slice(0, 5)" :key="item.chunk_id" type="button" @click="knowledge.focusedResourceId = item.resource_id"><b>{{ item.resource_name }}</b><span>{{ item.citation?.section }} · 页 {{ item.citation?.page || '—' }}</span></button></section></aside>
</template>
