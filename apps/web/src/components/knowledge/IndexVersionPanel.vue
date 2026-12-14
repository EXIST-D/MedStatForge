<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkspaceStore } from '@/stores/workspace'
import { request } from '@/utils/api'
import AppIcon from '@/components/AppIcon.vue'

type IndexVersion = {
  id: string
  status: string
  collection_name: string
  chunk_count: number
  validation: Record<string, unknown>
  error_message?: string | null
  created_at?: string
  activated_at?: string | null
}
const workspace = useWorkspaceStore()
const { selected } = storeToRefs(workspace)
const versions = ref<IndexVersion[]>([])
const loading = ref(false)
const rebuilding = ref(false)
const error = ref('')
const notice = ref('')

async function load() {
  if (!selected.value) return
  loading.value = true
  error.value = ''
  try {
    versions.value = (
      await request<{ index_versions: IndexVersion[] }>(
        `/api/projects/${selected.value.id}/knowledge/index-versions`,
      )
    ).index_versions
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '无法读取索引版本'
  } finally {
    loading.value = false
  }
}
async function rebuild() {
  if (!selected.value || rebuilding.value) return
  rebuilding.value = true
  error.value = ''
  notice.value = ''
  try {
    const result = await request<{ status: string; leaf_chunks_indexed?: number; error?: string }>(
      `/api/projects/${selected.value.id}/knowledge/reindex`,
      { method: 'POST' },
    )
    await load()
    notice.value =
      result.status === 'active'
        ? `已启用新索引（${result.leaf_chunks_indexed || 0} 个片段）。`
        : `候选索引未激活：${result.error || '请检查服务后重试。'}`
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '索引重建失败'
  } finally {
    rebuilding.value = false
  }
}
watch(
  () => selected.value?.id,
  () => {
    void load()
  },
)
onMounted(() => {
  void load()
})
</script>

<template>
  <section class="index-version-panel">
    <p>新索引通过校验前，检索将继续使用当前版本。</p>
    <button type="button" class="index-rebuild" :disabled="rebuilding" @click="rebuild">
      <AppIcon :name="rebuilding ? 'running' : 'refresh'" :size="16" />{{
        rebuilding ? '正在构建候选索引…' : '重建索引'
      }}
    </button>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="loading">正在读取索引…</p>
    <p v-if="error" class="index-error">{{ error }}</p>
    <ol v-if="versions.length" class="index-version-list">
      <li v-for="version in versions" :key="version.id">
        <span :class="['index-state', version.status]"></span>
        <div>
          <strong>{{
            version.status === 'active'
              ? '当前检索版本'
              : version.status === 'building'
                ? '候选构建中'
                : version.status === 'failed'
                  ? '构建失败（可重试）'
                  : '保留的历史版本'
          }}</strong
          ><small>{{ version.chunk_count.toLocaleString() }} 个片段 · {{ version.collection_name }}</small
          ><small v-if="version.validation?.indexed_vectors"
            >已校验 {{ version.validation.indexed_vectors }} 个向量</small
          ><small v-if="version.error_message" class="index-error">{{ version.error_message }}</small>
        </div>
      </li>
    </ol>
    <p v-else-if="!loading" class="index-empty">还没有索引版本。</p>
  </section>
</template>
