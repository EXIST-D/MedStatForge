<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useWorkspaceStore } from '@/stores/workspace'
import { request } from '@/utils/api'
import AppIcon from '@/components/AppIcon.vue'
import type { ReviewArtifact } from '@/types/research-review'

const props = defineProps<{ artifacts: ReviewArtifact[] }>()
const workspace = useWorkspaceStore()
const selected = ref<ReviewArtifact | null>(null)
const versions = ref<any[]>([])
const loading = ref(false)
const name = (artifact: ReviewArtifact) => artifact.title || artifact.artifactType.replaceAll('_', ' ')
const ordered = computed(() => [...props.artifacts].sort((left, right) => right.version - left.version))

let inspection = 0
async function inspect(artifact: ReviewArtifact) {
  const id = ++inspection
  selected.value = artifact
  versions.value = []
  if (!workspace.selected) return
  loading.value = true
  try {
    const result = await request<{ versions: any[] }>(
      `/api/projects/${workspace.selected.id}/artifacts/${artifact.artifactType}/${artifact.artifactId}/versions`,
    )
    if (id === inspection) versions.value = result.versions || []
  } catch (error) {
    if (id === inspection) workspace.notice = error instanceof Error ? error.message : '无法读取制品版本'
  } finally {
    if (id === inspection) loading.value = false
  }
}
watch(
  () => props.artifacts,
  (items) => {
    if (!selected.value && items[0]) void inspect(items[0])
  },
  { immediate: true },
)
</script>

<template>
  <section class="artifact-panel">
    <div v-if="!ordered.length" class="review-empty">
      <AppIcon name="version" :size="25" />
      <h3>暂无研究产物</h3>
      <p>各阶段的产物和历史版本将在这里显示。</p>
    </div>
    <template v-else>
      <div class="artifact-list" role="list" aria-label="研究制品">
        <button
          v-for="artifact in ordered"
          :key="`${artifact.artifactType}-${artifact.artifactId}`"
          :class="[
            'artifact-row',
            {
              active:
                selected?.artifactId === artifact.artifactId &&
                selected?.artifactType === artifact.artifactType,
            },
          ]"
          type="button"
          @click="inspect(artifact)"
        >
          <span><AppIcon name="document" :size="19" /></span
          ><span
            ><strong>{{ name(artifact) }}</strong
            ><small>{{ artifact.artifactType }}</small></span
          ><em>v{{ artifact.version }}</em>
        </button>
      </div>
      <article v-if="selected" class="artifact-detail">
        <div class="artifact-detail-heading">
          <div>
            <h3>{{ name(selected) }}</h3>
          </div>
          <span class="artifact-hash">{{
            selected.sha256 ? `${selected.sha256.slice(0, 10)}…` : '已登记'
          }}</span>
        </div>
        <p v-if="selected.reason" class="artifact-reason">{{ selected.reason }}</p>
        <div v-if="loading" class="artifact-loading">正在加载版本记录…</div>
        <ol v-else-if="versions.length" class="artifact-versions">
          <li v-for="version in versions" :key="version.id || version.version">
            <span><AppIcon name="version" :size="15" /></span>
            <div>
              <strong>v{{ version.version }}</strong
              ><small
                >{{ version.reason || '追加版本' }} ·
                {{ version.created_at?.replace('T', ' ').slice(0, 16) || '刚刚' }}</small
              >
            </div>
            <em>{{ version.content_sha256?.slice(0, 8) || '—' }}</em>
          </li>
        </ol>
        <p v-else class="artifact-loading">当前版本已在审计索引中登记。</p>
      </article>
    </template>
  </section>
</template>
