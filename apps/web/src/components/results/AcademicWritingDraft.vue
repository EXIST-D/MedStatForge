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
type AgentMetadata = { model_applied?: boolean; model?: string | null; model_error?: string | null; composition_mode?: CompositionMode }

const props = defineProps<{ projectId: string; runId: string }>()
const draft = ref<ScientificDraft | null>(null)
const draftRecord = ref<DraftRecord | null>(null)
const metadata = ref<AgentMetadata | null>(null)
const compositionMode = ref<CompositionMode>('academic_llm')
const loading = ref(false)
const error = ref('')

const sectionLabels: Record<string, string> = { methods: '方法', results: '结果', discussion: '讨论', conclusion: '结论' }
const sections = computed(() => Object.entries(draft.value?.sections || {}).filter(([, value]) => Boolean(value?.trim())))
const modelStatus = computed(() => {
  if (metadata.value?.model_applied) return `已由 ${metadata.value.model || '已配置模型'} 润色，并通过证据门`
  if (draftRecord.value?.requirements?.composition_mode === 'academic_llm') return '模型不可用或未通过证据门：已保留受约束的确定性报告'
  return '当前为确定性证据报告模式'
})

function splitParagraphs(text: string) {
  return text.split(/\n{2,}/).map((item) => item.trim()).filter(Boolean)
}

async function load() {
  if (!props.projectId || !props.runId) return
  error.value = ''
  try {
    const response = await request<{ drafts: DraftRecord[] }>(`/api/projects/${props.projectId}/writing/drafts`)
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
  loading.value = true; error.value = ''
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

watch(() => [props.projectId, props.runId], () => { void load() }, { immediate: true })
</script>

<template>
  <section class="delivery-card academic-draft-card">
    <header class="delivery-card-heading academic-draft-heading">
      <div>
        <span class="panel-eyebrow">EVIDENCE-GROUNDED ACADEMIC REPORT</span>
        <h4>论文式结果报告</h4>
        <p>只使用已验证结果、已确认方案和 EvidenceMap；不会重新读取患者级数据或补造统计数值。</p>
      </div>
      <div class="academic-draft-actions">
        <label>生成模式
          <select v-model="compositionMode" :disabled="loading">
            <option value="academic_llm">模型学术润色</option>
            <option value="deterministic">确定性证据报告</option>
          </select>
        </label>
        <button type="button" class="secondary" :disabled="loading" @click="createDraft">
          <AppIcon name="writing" :size="16" />{{ loading ? '正在生成…' : draft ? '重新生成' : '生成论文式报告' }}
        </button>
        <button v-if="draft" type="button" class="secondary" @click="download"><AppIcon name="document" :size="16" />下载 Markdown</button>
      </div>
    </header>
    <p v-if="error" class="delivery-error">{{ error }}</p>
    <template v-if="draft">
      <div class="academic-draft-status"><AppIcon name="validation" :size="15" /><span>{{ modelStatus }}</span><small>Artifact {{ draft.draft_id.slice(0, 8) }}</small></div>
      <article class="academic-report-document" aria-label="论文式结果报告预览">
        <h3>{{ draft.title }}</h3>
        <section v-for="([section, content]) in sections" :key="section">
          <h5>{{ sectionLabels[section] || section }}</h5>
          <p v-for="paragraph in splitParagraphs(content)" :key="paragraph">{{ paragraph }}</p>
        </section>
        <aside v-if="draft.warnings?.length"><strong>审阅边界</strong><p v-for="item in draft.warnings" :key="item">{{ item }}</p></aside>
      </article>
    </template>
    <p v-else class="delivery-placeholder">先选择生成模式，再创建可审阅的论文式报告。模型模式不可用或未通过证据质量门时，会自动回退为详细的确定性报告。</p>
  </section>
</template>

<style scoped>
.academic-draft-card { margin-top:13px; }
.academic-draft-heading p { max-width:620px; margin-top:5px; color:var(--muted); font-size:11px; line-height:1.55; }
.academic-draft-actions { display:flex; flex:0 0 auto; align-items:end; gap:7px; }
.academic-draft-actions label { display:grid; gap:4px; color:var(--muted); font-size:9px; font-weight:720; }
.academic-draft-actions select { min-height:34px; padding:0 8px; border:1px solid var(--line); border-radius:8px; color:var(--text); background:#fff; font:inherit; font-size:11px; }
.academic-draft-status { display:flex; align-items:center; gap:7px; margin:12px 0 9px; padding:8px 10px; border:1px solid #dfe8e3; border-radius:8px; color:#202020; background:#f8fbf9; font-size:11px; line-height:1.45; }
.academic-draft-status :deep(svg) { color:#202020; }.academic-draft-status small { margin-left:auto; color:#4e4e4e; font-size:9px; }
.academic-report-document { margin-top:10px; padding:28px clamp(18px,4vw,48px); border:1px solid #d2d2d2; border-radius:4px; color:#000 !important; background:#fff; box-shadow:0 10px 30px rgba(18,24,27,.06); }
.academic-report-document * { color:#000 !important; }.academic-report-document h3 { margin:0 0 24px; color:#000; font-family:"Times New Roman","Noto Serif CJK SC","Songti SC",serif; font-size:20px; font-weight:700; text-align:center; letter-spacing:.01em; }
.academic-report-document section { margin-top:20px; }.academic-report-document h5 { margin:0 0 9px; color:#000; font-family:"Times New Roman","Noto Serif CJK SC","Songti SC",serif; font-size:15px; font-weight:700; }
.academic-report-document p { margin:7px 0; color:#000; font-family:"Times New Roman","Noto Serif CJK SC","Songti SC",serif; font-size:14px; line-height:1.9; text-align:justify; text-indent:2em; white-space:pre-wrap; }
.academic-report-document aside { margin-top:22px; padding-top:12px; border-top:1px solid #111; }.academic-report-document aside strong { display:block; font-size:12px; }.academic-report-document aside p { font-size:12px; line-height:1.7; }
@media (max-width:760px) { .academic-draft-heading,.academic-draft-actions { display:grid; align-items:stretch; }.academic-draft-actions button,.academic-draft-actions select { width:100%; }.academic-draft-status { align-items:flex-start; }.academic-draft-status small { margin-left:0; }.academic-report-document { padding:20px 16px; }.academic-report-document p { font-size:13px; } }
</style>
