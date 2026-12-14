<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api, request } from '@/utils/api'
import AppIcon from '@/components/AppIcon.vue'

type CompositionMode = 'academic_llm' | 'deterministic'
type ScientificDraft = {
  draft_id: string
  title: string
  sections: Record<string, string>
  warnings: string[]
  status: string
}
type DraftRecord = {
  id: string
  run_id: string
  requirements: { composition_mode?: CompositionMode }
  draft: ScientificDraft
  quality: { passed: boolean; warnings?: string[] }
  created_at: string
}
type AgentMetadata = {
  model_applied?: boolean
  model?: string | null
  model_error?: string | null
  composition_mode?: CompositionMode
}

const props = defineProps<{ projectId: string; runId: string }>()
const draft = ref<ScientificDraft | null>(null)
const draftRecord = ref<DraftRecord | null>(null)
const metadata = ref<AgentMetadata | null>(null)
const compositionMode = ref<CompositionMode>('academic_llm')
const loading = ref(false)
const error = ref('')

const sectionLabels: Record<string, string> = {
  methods: '方法',
  results: '结果',
  discussion: '讨论',
  conclusion: '结论',
}
const sections = computed(() =>
  Object.entries(draft.value?.sections || {}).filter(([, value]) => Boolean(value?.trim())),
)
const modelStatus = computed(() => {
  if (metadata.value?.model_applied) return `已由 ${metadata.value.model || '已配置模型'} 润色，并通过证据门`
  if (draftRecord.value?.requirements?.composition_mode === 'academic_llm')
    return '模型不可用或未通过证据门：已保留受约束的确定性报告'
  return '当前为确定性证据报告模式'
})

function splitParagraphs(text: string) {
  return text
    .split(/\n{2,}/)
    .map((item) => item.trim())
    .filter(Boolean)
}

async function load() {
  if (!props.projectId || !props.runId) return
  error.value = ''
  try {
    const response = await request<{ drafts: DraftRecord[] }>(
      `/api/projects/${props.projectId}/writing/drafts`,
    )
    const latest = response.drafts.find((item) => item.run_id === props.runId)
    draftRecord.value = latest || null
    draft.value = latest?.draft || null
    compositionMode.value = latest?.requirements?.composition_mode || 'academic_llm'
    metadata.value = null
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '无法读取学术报告草稿'
  }
}

async function createDraft() {
  if (!props.projectId || !props.runId || loading.value) return
  loading.value = true
  error.value = ''
  try {
    // Prefer a previously persisted interpretation. Creating a new one is a
    // safe fallback, but avoiding it prevents a UI refresh from appending a
    // redundant ArtifactVersion.
    try {
      await request(`/api/projects/${props.projectId}/runs/${props.runId}/interpretation`)
    } catch {
      await request(`/api/projects/${props.projectId}/runs/${props.runId}/interpretation`, { method: 'POST' })
    }
    const response = await request<{ draft: ScientificDraft; agent: { metadata?: AgentMetadata } }>(
      `/api/projects/${props.projectId}/writing/drafts`,
      {
        method: 'POST',
        body: JSON.stringify({
          run_id: props.runId,
          requirements: {
            language: 'zh',
            sections: ['methods', 'results', 'discussion', 'conclusion'],
            audience: '医学科研论文式结果报告',
            style_constraints: ['仅使用 EvidenceMap 声明', '保留推断边界', '所有实质句保留 claim 引用'],
            composition_mode: compositionMode.value,
          },
        }),
      },
    )
    draft.value = response.draft
    metadata.value = response.agent?.metadata || null
    draftRecord.value = null
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '生成论文式报告失败'
  } finally {
    loading.value = false
  }
}

function download() {
  if (!draft.value) return
  window.open(
    `${api}/api/projects/${props.projectId}/writing/drafts/${draft.value.draft_id}/download`,
    '_blank',
    'noopener',
  )
}

watch(
  () => [props.projectId, props.runId],
  () => {
    void load()
  },
  { immediate: true },
)
</script>

<template>
  <section class="delivery-card academic-draft-card">
    <header class="delivery-card-heading academic-draft-heading">
      <div>
        <h4>论文式结果报告</h4>
        <p>仅使用已验证的结果和已确认的方案，不读取患者级数据。</p>
      </div>
      <div class="academic-draft-actions">
        <label
          >生成模式
          <select v-model="compositionMode" :disabled="loading">
            <option value="academic_llm">模型学术润色</option>
            <option value="deterministic">确定性证据报告</option>
          </select>
        </label>
        <button type="button" class="secondary" :disabled="loading" @click="createDraft">
          <AppIcon name="writing" :size="16" />{{
            loading ? '正在生成…' : draft ? '重新生成' : '生成论文式报告'
          }}
        </button>
        <button v-if="draft" type="button" class="secondary" @click="download">
          <AppIcon name="document" :size="16" />下载 Markdown
        </button>
      </div>
    </header>
    <p v-if="error" class="delivery-error">{{ error }}</p>
    <template v-if="draft">
      <div class="academic-draft-status">
        <AppIcon name="validation" :size="15" /><span>{{ modelStatus }}</span
        ><small>版本 {{ draft.draft_id.slice(0, 8) }}</small>
      </div>
      <article class="academic-report-document" aria-label="论文式结果报告预览">
        <h3>{{ draft.title }}</h3>
        <section v-for="[section, content] in sections" :key="section">
          <h5>{{ sectionLabels[section] || section }}</h5>
          <p v-for="paragraph in splitParagraphs(content)" :key="paragraph">{{ paragraph }}</p>
        </section>
        <aside v-if="draft.warnings?.length">
          <strong>审阅边界</strong>
          <p v-for="item in draft.warnings" :key="item">{{ item }}</p>
        </aside>
      </article>
    </template>
    <p v-else class="delivery-placeholder">模型不可用或未通过校验时，将自动生成确定性证据报告。</p>
  </section>
</template>
