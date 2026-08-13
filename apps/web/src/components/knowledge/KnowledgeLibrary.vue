<script setup lang="ts">
import { ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkspaceStore } from '@/stores/workspace'
import { useKnowledgeStore } from '@/stores/knowledge'
import KnowledgeUpload from './KnowledgeUpload.vue'
import IngestionProgress from './IngestionProgress.vue'
import ResourceList from './ResourceList.vue'

const workspace = useWorkspaceStore(); const knowledge = useKnowledgeStore(); const { selected, resources } = storeToRefs(workspace); const search = ref('')
async function upload() { if (!selected.value) return; try { await knowledge.upload(selected.value.id); await workspace.refreshCurrentProject(); workspace.notice = '知识资源已完成分块、MethodProfile 与 Hybrid 索引。' } catch (error) { workspace.notice = error instanceof Error ? error.message : '入库失败' } }
async function runSearch() { if (!selected.value || !search.value.trim()) return; await knowledge.search(selected.value.id, search.value) }
</script>

<template>
  <section class="knowledge-workspace"><header class="knowledge-intro"><div><p class="panel-eyebrow">PRIVATE KNOWLEDGE BASE</p><h3>知识库 <span>项目私有</span></h3><p>文献、代码、问卷量表与研究规范会被解析为可追溯的分层证据，供 RAG 和研究助手使用。</p></div><div class="knowledge-stats"><span><b>{{ resources.length }}</b>资源</span><span><b>{{ resources.reduce((sum, item) => sum + (item.chunk_counts?.l3 || 0), 0) }}</b>L3 叶块</span></div></header><KnowledgeUpload :disabled="!selected" @upload="upload" /><IngestionProgress :job="knowledge.activeJob" /><section class="library-search"><input v-model="search" placeholder="在当前知识库检索统计方法、变量定义或章节证据" @keyup.enter="runSearch"><button type="button" :disabled="!search.trim()" @click="runSearch">检索</button></section><section v-if="knowledge.evidence" class="library-evidence"><p><strong>检索结果</strong><span>{{ knowledge.evidence.results?.length || 0 }} 条命中 · {{ knowledge.evidence.retrieval_mode }}</span></p><button v-for="result in knowledge.evidence.results?.slice(0, 4)" :key="result.chunk_id" type="button" @click="knowledge.focusedResourceId = result.resource_id"><b>{{ result.resource_name }}</b><span>{{ result.citation?.section }} · 页 {{ result.citation?.page || '—' }}</span><small>{{ result.excerpt }}</small></button></section><ResourceList :resources="resources" :focused-id="knowledge.focusedResourceId" /></section>
</template>
