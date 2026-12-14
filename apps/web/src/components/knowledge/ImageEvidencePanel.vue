<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { api, request } from '@/utils/api'
import type { Resource } from '@/types/workspace'

const props = defineProps<{ resource: Resource }>()
const images = ref<any[]>([])
const loading = ref(false)
const error = ref('')
const reviewing = ref('')

async function load() {
  if (!props.resource.project_id) return
  loading.value = true
  error.value = ''
  try {
    images.value = (
      await request<{ images: any[] }>(
        `/api/projects/${props.resource.project_id}/resources/${props.resource.id}/images`,
      )
    ).images
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '无法读取图片证据'
  } finally {
    loading.value = false
  }
}
async function review(
  image: any,
  decision: 'quarantine' | 'allow_private_processing' | 'approve_private_retrieval',
) {
  const reviewedBy = window.prompt('请输入审阅者姓名或代号：')?.trim()
  if (!reviewedBy || !props.resource.project_id) return
  const comment = window.prompt('可选：记录审阅说明') || ''
  reviewing.value = image.id
  error.value = ''
  try {
    await request(`/api/projects/${props.resource.project_id}/images/${image.id}/privacy-review`, {
      method: 'POST',
      body: JSON.stringify({ reviewed_by: reviewedBy, decision, comment }),
    })
    await load()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '隐私审阅未完成'
  } finally {
    reviewing.value = ''
  }
}
function preview(image: any) {
  if (props.resource.project_id)
    window.open(
      `${api}/api/projects/${props.resource.project_id}/images/${image.id}/preview`,
      '_blank',
      'noopener,noreferrer',
    )
}
watch(
  () => props.resource.id,
  () => {
    void load()
  },
)
onMounted(() => {
  void load()
})
const privacyLabels: Record<string, string> = {
  low_risk: '低风险',
  requires_review: '需隐私审阅',
  approved_local: '仅本地已准许',
  quarantined: '已隔离',
  pending: '待检查',
}
const evidenceLabels: Record<string, string> = {
  caption: '描述',
  ocr: 'OCR',
  object_tag: '物体',
  scene_tag: '场景',
}
</script>

<template>
  <section class="image-evidence-panel">
    <header>
      <div>
        <strong>图片证据</strong
        ><small>原图仅保留在项目私有存储；通过隐私门控的 OCR、描述和标签才可检索。</small>
      </div>
      <span>{{ images.length }} 项</span>
    </header>
    <p v-if="loading" class="image-state">正在读取版本绑定的图片证据…</p>
    <p v-else-if="!images.length" class="image-state">
      此版本未发现符合质量阈值的图片，或图片仍在本地 Worker 队列中。
    </p>
    <p v-if="error" class="evidence-error">{{ error }}</p>
    <article v-for="image in images" :key="image.id" class="image-evidence-row">
      <div class="image-evidence-head">
        <span>页 {{ image.source.page || '—' }} · {{ image.source.kind }}</span
        ><strong>{{ image.technical.width }} × {{ image.technical.height }}</strong
        ><em :class="image.privacy.status">{{
          privacyLabels[image.privacy.status] || image.privacy.status
        }}</em>
      </div>
      <p class="image-provenance">
        {{
          image.processing.status === 'completed'
            ? '本地视觉处理完成'
            : `处理状态：${image.processing.status}`
        }}
        · 质量 {{ Math.round(image.technical.quality.quality_score || 0) }}
      </p>
      <div v-if="image.evidence.length" class="image-evidence-tags">
        <span v-for="evidence in image.evidence" :key="evidence.id"
          ><b>{{ evidenceLabels[evidence.kind] || evidence.kind }}</b
          >{{ evidence.text }}</span
        >
      </div>
      <p v-if="image.privacy.reasons?.length" class="image-risk">
        触发原因：{{ image.privacy.reasons.join('、') }}
      </p>
      <footer>
        <button v-if="image.processing.preview_allowed" type="button" @click="preview(image)">
          查看项目内原图
        </button>
        <template v-if="image.privacy.status === 'requires_review'"
          ><button type="button" :disabled="!!reviewing" @click="review(image, 'allow_private_processing')">
            允许本地处理</button
          ><button type="button" class="danger" :disabled="!!reviewing" @click="review(image, 'quarantine')">
            隔离图像
          </button></template
        >
        <button
          v-if="image.privacy.status === 'approved_local' && image.evidence.length"
          type="button"
          :disabled="!!reviewing"
          @click="review(image, 'approve_private_retrieval')"
        >
          批准用于检索
        </button>
      </footer>
    </article>
  </section>
</template>
