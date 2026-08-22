<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useWorkspaceStore } from '@/stores/workspace'
import { request } from '@/utils/api'
import AppIcon from '@/components/AppIcon.vue'

type IndexVersion = { id: string; status: string; collection_name: string; chunk_count: number; validation: Record<string, unknown>; error_message?: string | null; created_at?: string; activated_at?: string | null }
const workspace = useWorkspaceStore()
const { selected } = storeToRefs(workspace)
const versions = ref<IndexVersion[]>([])
const loading = ref(false)
const rebuilding = ref(false)
const error = ref('')

async function load() {
  if (!selected.value) return
  loading.value = true; error.value = ''
  try { versions.value = (await request<{ index_versions: IndexVersion[] }>(`/api/projects/${selected.value.id}/knowledge/index-versions`)).index_versions } catch (caught) { error.value = caught instanceof Error ? caught.message : '无法读取索引版本' } finally { loading.value = false }
}
async function rebuild() {
  if (!selected.value || rebuilding.value) return
  rebuilding.value = true; error.value = ''
  try {
    const result = await request<{ status: string; leaf_chunks_indexed?: number; error?: string }>(`/api/projects/${selected.value.id}/knowledge/reindex`, { method: 'POST' })
    await load()
    workspace.notice = result.status === 'active' ? `已原子切换到新的 Hybrid 索引（${result.leaf_chunks_indexed || 0} 个 L3 叶块）。` : `候选索引未激活：${result.error || '请检查服务后重试。'}`
  } catch (caught) { error.value = caught instanceof Error ? caught.message : '索引重建失败' } finally { rebuilding.value = false }
}
watch(() => selected.value?.id, () => { void load() })
onMounted(() => { void load() })
</script>

<template>
  <section class="index-version-panel">
    <div><span class="panel-eyebrow">VERSIONED HYBRID INDEX</span><h3>索引版本</h3><p>候选集合完成向量计数校验后才会原子切换；查询不会进入构建中的集合。</p></div>
    <button type="button" class="index-rebuild" :disabled="rebuilding" @click="rebuild"><AppIcon :name="rebuilding ? 'running' : 'refresh'" :size="16" />{{ rebuilding ? '正在构建候选索引…' : '重建索引' }}</button>
    <p v-if="error" class="index-error">{{ error }}</p>
    <ol v-if="versions.length" class="index-version-list"><li v-for="version in versions" :key="version.id"><span :class="['index-state', version.status]"></span><div><strong>{{ version.status === 'active' ? '当前检索版本' : version.status === 'building' ? '候选构建中' : version.status === 'failed' ? '构建失败（可重试）' : '保留的历史版本' }}</strong><small>{{ version.chunk_count.toLocaleString() }} 个 L3 叶块 · {{ version.collection_name }}</small><small v-if="version.validation?.indexed_vectors">已校验 {{ version.validation.indexed_vectors }} 个向量</small><small v-if="version.error_message" class="index-error">{{ version.error_message }}</small></div></li></ol>
    <p v-else-if="!loading" class="index-empty">尚未建立版本化索引。首次重建会创建候选集合并在校验后切换。</p>
  </section>
</template>
