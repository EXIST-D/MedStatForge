<script setup lang="ts">
import { ref, watch } from 'vue'
import { request } from '@/utils/api'
import type { Resource } from '@/types/workspace'
const props = defineProps<{ resources: Resource[]; focusedId?: string }>()
const opened = ref(''); const chunks = ref<any[]>([]); const loading = ref(false)
async function inspect(resource: Resource) { if (opened.value === resource.id) { opened.value = ''; return }; opened.value = resource.id; loading.value = true; try { chunks.value = (await request<{ chunks: any[] }>(`/api/resources/${resource.id}/chunks`)).chunks } finally { loading.value = false } }
watch(() => props.focusedId, (id) => { const item = props.resources.find((resource) => resource.id === id); if (item) void inspect(item) }, { immediate: true })
</script>

<template>
  <section class="resource-list"><div class="section-heading"><div><p class="panel-eyebrow">PROJECT KNOWLEDGE</p><h3>已入库资源</h3></div><span>{{ resources.length }} 份</span></div><div v-if="!resources.length" class="blank-library">还没有知识资源。上传文献、代码或量表说明后，可在研究对话中被检索和引用。</div><article v-for="resource in resources" :key="resource.id" :class="['resource-row', { focused: resource.id === focusedId }]"><button type="button" class="resource-main" @click="inspect(resource)"><span class="file-type">{{ resource.resource_type === 'paper' ? 'PDF' : 'DOC' }}</span><span><strong>{{ resource.name }}</strong><small>{{ resource.page_count || 0 }} 页 · L1 {{ resource.chunk_counts?.l1 || 0 }} / L2 {{ resource.chunk_counts?.l2 || 0 }} / L3 {{ resource.chunk_counts?.l3 || 0 }}</small></span><em>{{ resource.index_status === 'indexed' ? 'Hybrid 已索引' : '等待索引' }}</em><b>{{ opened === resource.id ? '⌃' : '⌄' }}</b></button><div v-if="opened === resource.id" class="chunk-preview"><p v-if="loading">正在读取可引用的分层块…</p><article v-for="chunk in chunks.filter((item) => item.chunk_level === 3).slice(0, 4)" :key="chunk.id"><span>页 {{ chunk.page_number || '—' }} · {{ chunk.section }}</span><p>{{ chunk.text }}</p></article><p v-if="!loading && !chunks.length">此资源暂无可展示文本块。</p></div></article></section>
</template>
