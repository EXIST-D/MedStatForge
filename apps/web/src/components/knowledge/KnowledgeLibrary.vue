<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkspaceStore } from '@/stores/workspace'
import { useKnowledgeStore } from '@/stores/knowledge'
import { request } from '@/utils/api'
import KnowledgeUploadPanel from './KnowledgeUploadPanel.vue'
import DocumentItem from './DocumentItem.vue'
import ResourceList from './ResourceList.vue'
import IndexVersionPanel from './IndexVersionPanel.vue'
import AppIcon from '@/components/AppIcon.vue'
import type { Resource } from '@/types/workspace'
const workspace = useWorkspaceStore(); const knowledge = useKnowledgeStore(); const { selected, resources } = storeToRefs(workspace); const query = ref(''); const inspected = ref<Resource | null>(null)
const filtered = computed(() => resources.value.filter((resource) => resource.name.toLowerCase().includes(query.value.trim().toLowerCase())))
const totalChunks = computed(() => resources.value.reduce((total, resource) => total + (resource.chunk_counts?.l3 || 0), 0))
async function upload() { if (!selected.value) return; try { await knowledge.upload(selected.value.id); await workspace.refreshCurrentProject(); workspace.notice = '知识资源已完成分块、MethodProfile 与 Hybrid 索引。' } catch (error) { workspace.notice = error instanceof Error ? error.message : '入库失败' } }
function inspect(resource: Resource) { inspected.value = inspected.value?.id === resource.id ? null : resource; knowledge.focusedResourceId = resource.id }
async function remove(resource: Resource) { if (!selected.value || !window.confirm(`将“${resource.name}”移入项目回收站？它会立即退出知识检索与 Agent 范围，之后可在“回收站”恢复。`)) return; try { await request(`/api/projects/${selected.value.id}/resources/${resource.id}`, { method: 'DELETE' }); if (inspected.value?.id === resource.id) inspected.value = null; await workspace.refreshCurrentProject(); workspace.notice = '知识资源已移入回收站；检索投影将由 Worker 异步移除。' } catch (error) { workspace.notice = error instanceof Error ? error.message : '移入回收站失败' } }
onMounted(() => { if (selected.value) { void workspace.refreshCurrentProject(); void knowledge.resume(selected.value.id) } })
</script>
<template><section class="settings-panel"><header class="settings-header"><div><span class="panel-eyebrow">MEDSTATFORGE MEMORY</span><h1>知识库</h1><p>管理当前项目私有的文献、代码、量表说明、分层块和混合索引。</p></div><button type="button" class="settings-refresh-btn" @click="workspace.refreshCurrentProject"><AppIcon name="refresh" :size="17" />刷新数据</button></header><section class="settings-stats"><article><span>文档总数</span><strong>{{ resources.length }}</strong><small>当前研究项目</small></article><article><span>可检索片段</span><strong>{{ totalChunks.toLocaleString() }}</strong><small>Milvus L3 叶子分块</small></article><article><span>索引状态</span><strong>{{ knowledge.isUploading ? '同步中' : '正常' }}</strong><small>{{ knowledge.activeJob?.message || '服务已连接' }}</small></article><article><span>支持格式</span><strong>10+</strong><small>PDF · Word · Excel · HTML</small></article></section><div class="settings-grid"><section class="documents-section"><div class="documents-section-head"><div><h2>全部文档</h2><p>{{ filtered.length }} 份资料可供研究助手检索</p></div><label class="document-search"><AppIcon name="search" :size="16" /><input v-model="query" type="search" placeholder="搜索文档名称…"></label></div><div class="document-table-head"><span>名称</span><span>片段</span><span>状态</span><span></span></div><div v-if="!filtered.length" class="empty-documents"><AppIcon name="knowledge" :size="28" /><h3>{{ query ? '没有匹配的文档' : '知识库还是空的' }}</h3><p>{{ query ? '换一个关键词试试。' : '从右侧上传第一份资料，让 MedStatForge 开始构建证据。' }}</p></div><div v-else class="documents-list"><DocumentItem v-for="resource in filtered" :key="resource.id" :resource="resource" @inspect="inspect" @remove="remove" /></div><ResourceList v-if="inspected" :resources="[inspected]" :focused-id="inspected.id" /></section><aside class="knowledge-operations"><KnowledgeUploadPanel :disabled="!selected" @upload="upload" /><IndexVersionPanel /></aside></div></section></template>
