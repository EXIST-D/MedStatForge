<script setup lang="ts">
import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkspaceStore } from '@/stores/workspace'
import { useKnowledgeStore } from '@/stores/knowledge'
import { request } from '@/utils/api'
import KnowledgeUploadPanel from './KnowledgeUploadPanel.vue'
import DocumentItem from './DocumentItem.vue'
import SheetDialog from '../SheetDialog.vue'
import ResourceDetail from './ResourceDetail.vue'
import IndexVersionPanel from './IndexVersionPanel.vue'
import AppIcon from '@/components/AppIcon.vue'
import type { Resource } from '@/types/workspace'
const workspace = useWorkspaceStore()
const knowledge = useKnowledgeStore()
const { selected, resources } = storeToRefs(workspace)
const query = ref('')
const versionsOpen = ref(false)
const refreshing = ref(false)
const inspected = computed(() => resources.value.find((item) => item.id === knowledge.focusedResourceId))
async function refresh() {
  refreshing.value = true
  try {
    await workspace.refreshCurrentProject()
  } catch {
    workspace.notice = '无法刷新知识库'
  } finally {
    refreshing.value = false
  }
}
const filtered = computed(() =>
  resources.value.filter((resource) =>
    resource.name.toLowerCase().includes(query.value.trim().toLowerCase()),
  ),
)
const totalChunks = computed(() =>
  resources.value.reduce((total, resource) => total + (resource.chunk_counts?.l3 || 0), 0),
)
async function upload() {
  if (!selected.value) return
  try {
    await knowledge.upload(selected.value.id)
  } catch (error) {
    workspace.notice = error instanceof Error ? error.message : '入库失败'
  }
}
async function remove(resource: Resource) {
  if (
    !selected.value ||
    !window.confirm(
      `将“${resource.name}”移入项目回收站？它会立即退出知识检索与 Agent 范围，之后可在“回收站”恢复。`,
    )
  )
    return
  try {
    await request(`/api/projects/${selected.value.id}/resources/${resource.id}`, { method: 'DELETE' })
    await workspace.refreshCurrentProject()
    workspace.notice = '已移入回收站'
  } catch (error) {
    workspace.notice = error instanceof Error ? error.message : '移入回收站失败'
  }
}
</script>
<template>
  <section class="content-workspace">
    <header class="page-actions">
      <button
        class="icon-button"
        aria-label="刷新知识库"
        title="刷新知识库"
        :disabled="refreshing"
        @click="refresh"
      >
        <AppIcon name="refresh" :class="{ spin: refreshing }" :size="17" />
      </button>
      <button class="secondary" @click="versionsOpen = true">
        <AppIcon name="version" :size="16" />索引版本
      </button>
      <button class="primary" @click="workspace.showUpload = true">
        <AppIcon
          :name="knowledge.isUploading ? 'running' : 'upload'"
          :class="{ spin: knowledge.isUploading }"
          :size="17"
        />{{ knowledge.isUploading ? '查看进度' : '上传资料' }}
      </button>
    </header>
    <button
      v-if="knowledge.activeJob?.status === 'failed'"
      class="danger"
      @click="workspace.showUpload = true"
    >
      {{ knowledge.activeJob.message || '入库失败' }} · 查看详情
    </button>
    <div v-if="resources.length" class="section-heading">
      <p>{{ resources.length }} 份资料 · {{ totalChunks.toLocaleString() }} 个片段</p>
      <label class="search-field"
        ><AppIcon name="search" :size="16" /><input
          v-model="query"
          type="search"
          aria-label="搜索资料"
          placeholder="搜索资料名称"
      /></label>
    </div>
    <div v-if="filtered.length" class="documents">
      <DocumentItem
        v-for="item in filtered"
        :key="item.id"
        :resource="item"
        @inspect="knowledge.focusedResourceId = $event.id"
        @remove="remove"
      />
    </div>
    <div v-else-if="resources.length" class="empty-documents">
      没有匹配的资料<button class="text-action" @click="query = ''">清除搜索</button>
    </div>
    <div v-else class="blank-library">
      <AppIcon name="library" :size="34" />
      <h3>添加第一份资料</h3>
      <p>上传论文、量表或笔记后，研究助手就能检索并引用它们。</p>
    </div>
    <SheetDialog v-if="workspace.showUpload" title="上传资料" @close="workspace.showUpload = false">
      <KnowledgeUploadPanel @upload="upload" />
    </SheetDialog>
    <SheetDialog v-if="versionsOpen" title="索引版本" @close="versionsOpen = false"
      ><IndexVersionPanel
    /></SheetDialog>
    <SheetDialog
      v-if="inspected"
      :key="inspected.id"
      class="wide-sheet"
      :title="inspected.name"
      @close="knowledge.focusedResourceId = ''"
    >
      <ResourceDetail :resource="inspected" />
    </SheetDialog>
  </section>
</template>
