<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { api, request } from '@/utils/api'
import { useWorkspaceStore } from '@/stores/workspace'
import AppIcon from '@/components/AppIcon.vue'
import { artifactLabel, humanBytes, resultHighlights } from './deliveryModel'

type Artifact = { artifact_id: string; path: string; bytes: number; sha256: string; media_type: string }
type ResultBundle = { status: string; sample_summary: Record<string, unknown>; diagnostics: Array<Record<string, unknown>>; warnings: string[]; tables: string[]; figures: string[]; model_results?: Array<Record<string, unknown>>; effect_estimates?: Array<Record<string, unknown>> }
type Interpretation = { main_findings: string[]; effect_interpretations: string[]; diagnostic_findings: string[]; sensitivity_findings: string[]; limitations: string[]; prohibited_inferences: string[]; warnings: string[] }
type DeliveryExport = { id: string; filename: string; sha256: string; artifact_version?: number | null; created_at: string; manifest: { artifacts: unknown[]; contains_patient_level_data?: boolean } }

const workspace = useWorkspaceStore()
const { selected, runs } = storeToRefs(workspace)
const selectedRunId = ref('')
const bundle = ref<ResultBundle | null>(null)
const artifacts = ref<Artifact[]>([])
const excluded = ref<string[]>([])
const exports = ref<DeliveryExport[]>([])
const interpretation = ref<Interpretation | null>(null)
const loading = ref(false)
const interpreting = ref(false)
const exporting = ref(false)
const error = ref('')
const exportNotice = ref('')
const completedRuns = computed(() => runs.value.filter((run) => run.status === 'completed' && run.job_type === 'execute'))
const highlights = computed(() => bundle.value ? resultHighlights(bundle.value) : null)

async function loadRun(runId = selectedRunId.value) {
  if (!selected.value || !runId) return
  selectedRunId.value = runId; loading.value = true; error.value = ''; exportNotice.value = ''
  try {
    const [result, artifactList, exportHistory] = await Promise.all([
      request<{ result_bundle: ResultBundle }>(`/api/projects/${selected.value.id}/runs/${runId}/result-bundle`),
      request<{ artifacts: Artifact[]; excluded_patient_level_artifacts: string[] }>(`/api/projects/${selected.value.id}/runs/${runId}/artifacts`),
      request<{ exports: DeliveryExport[] }>(`/api/projects/${selected.value.id}/runs/${runId}/exports`),
    ])
    bundle.value = result.result_bundle; artifacts.value = artifactList.artifacts; excluded.value = artifactList.excluded_patient_level_artifacts; exports.value = exportHistory.exports
    try { interpretation.value = (await request<{ interpretation: Interpretation }>(`/api/projects/${selected.value.id}/runs/${runId}/interpretation`)).interpretation }
    catch { interpretation.value = null }
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '无法读取已验证结果' }
  finally { loading.value = false }
}
async function createInterpretation() {
  if (!selected.value || !selectedRunId.value || interpreting.value) return
  interpreting.value = true; error.value = ''
  try { interpretation.value = (await request<{ interpretation: Interpretation }>(`/api/projects/${selected.value.id}/runs/${selectedRunId.value}/interpretation`, { method: 'POST' })).interpretation }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '生成结果解读失败' }
  finally { interpreting.value = false }
}
async function createExport() {
  if (!selected.value || !selectedRunId.value || exporting.value) return
  exporting.value = true; error.value = ''; exportNotice.value = ''
  try {
    const response = await request<{ export: DeliveryExport }>(`/api/projects/${selected.value.id}/runs/${selectedRunId.value}/exports`, { method: 'POST', body: JSON.stringify({ include_runtime: true }) })
    exports.value = [response.export, ...exports.value.filter((item) => item.id !== response.export.id)]
    exportNotice.value = `已生成 ${response.export.manifest.artifacts.length} 个安全制品的交付包。`
    downloadExport(response.export)
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '生成交付包失败' }
  finally { exporting.value = false }
}
function download(artifact: Artifact) {
  if (!selected.value || !selectedRunId.value) return
  window.open(`${api}/api/projects/${selected.value.id}/runs/${selectedRunId.value}/artifacts/${artifact.artifact_id}/download`, '_blank', 'noopener')
}
function downloadExport(record: DeliveryExport) {
  if (!selected.value) return
  window.open(`${api}/api/projects/${selected.value.id}/exports/${record.id}/download`, '_blank', 'noopener')
}
watch(completedRuns, (items) => { if (!selectedRunId.value && items[0]) void loadRun(items[0].id) }, { immediate: true })
</script>

<template>
  <section class="content-workspace delivery-workspace">
    <header class="view-intro delivery-intro"><div><p class="panel-eyebrow">VALIDATED RESULTS & DELIVERY</p><h3>结果与交付</h3><p>仅展示已通过结果质量门的汇总结果和安全制品；原始数据及患者级清洁数据不会出现在此处或导出包中。</p></div><button type="button" class="delivery-export-button" :disabled="!selectedRunId || exporting" @click="createExport"><AppIcon name="document" :size="17" />{{ exporting ? '正在打包…' : '下载研究交付包' }}</button></header>

    <section v-if="completedRuns.length" class="delivery-run-picker"><label>选择已完成运行<select v-model="selectedRunId" @change="loadRun()"><option v-for="run in completedRuns" :key="run.id" :value="run.id">{{ run.id.slice(0, 8) }} · {{ run.created_at?.replace('T', ' ').slice(0, 16) || '已完成运行' }}</option></select></label><button type="button" class="secondary" :disabled="loading" @click="loadRun()"><AppIcon name="refresh" :size="16" />刷新结果</button></section>
    <section v-else class="delivery-empty"><AppIcon name="interpretation" :size="28" /><h4>尚无可交付结果</h4><p>在“统计方案”完成审阅并确认后，Worker 的已验证运行会自动出现在这里。</p></section>
    <p v-if="error" class="delivery-error">{{ error }}</p><p v-if="exportNotice" class="delivery-success"><AppIcon name="success" :size="16" />{{ exportNotice }}</p>

    <template v-if="bundle && !loading">
      <section class="delivery-kpis"><article><span>分析样本</span><strong>{{ highlights?.sample }}</strong></article><article><span>质量诊断</span><strong>{{ highlights?.diagnostics }}</strong></article><article><span>结果制品</span><strong>{{ highlights?.deliverables }}</strong></article><article><span>警告</span><strong :class="{ warning: highlights?.warningCount }">{{ highlights?.warningCount || '无' }}</strong></article></section>
      <section class="delivery-grid"><article class="delivery-card findings-card"><div class="delivery-card-heading"><div><span class="panel-eyebrow">RESULT INTERPRETATION</span><h4>结果解释</h4></div><button v-if="!interpretation" type="button" class="secondary" :disabled="interpreting" @click="createInterpretation"><AppIcon name="interpretation" :size="16" />{{ interpreting ? '正在生成…' : '生成受控解读' }}</button></div><template v-if="interpretation"><ul class="finding-list"><li v-for="item in [...interpretation.main_findings, ...interpretation.effect_interpretations]" :key="item">{{ item }}</li><li v-if="!(interpretation.main_findings.length || interpretation.effect_interpretations.length)">该结果包尚未提供可结构化效应估计；请审阅制品中的统计表。</li></ul><div class="interpretation-limits"><strong>解释边界</strong><p v-for="item in interpretation.limitations" :key="item">{{ item }}</p></div></template><p v-else class="delivery-placeholder">结果解释 Agent 只读取已验证 ResultBundle；点击后会生成带推断边界的研究性说明。</p></article>
        <article class="delivery-card artifacts-card"><div class="delivery-card-heading"><div><span class="panel-eyebrow">AUDITABLE ARTIFACTS</span><h4>制品与下载</h4></div><span>{{ artifacts.length }} 个安全制品</span></div><div class="artifact-download-list"><button v-for="artifact in artifacts" :key="artifact.artifact_id" type="button" @click="download(artifact)"><AppIcon :name="artifact.path.endsWith('.png') ? 'interpretation' : 'document'" :size="18" /><span><strong>{{ artifactLabel(artifact.path) }}</strong><small>{{ artifact.path }} · {{ humanBytes(artifact.bytes) }}</small></span><AppIcon name="expand" :size="16" /></button></div><p v-if="excluded.length" class="delivery-privacy"><AppIcon name="validation" :size="16" />已排除 {{ excluded.length }} 个患者级或模型二进制制品。</p></article>
      </section>
      <section class="delivery-card results-card"><div class="delivery-card-heading"><div><span class="panel-eyebrow">QUALITY & PROVENANCE</span><h4>诊断、表格与图形来源</h4></div><span>run {{ selectedRunId.slice(0, 8) }}</span></div><div class="delivery-provenance"><div><strong>诊断</strong><p v-for="item in bundle.diagnostics" :key="JSON.stringify(item)">{{ item.diagnostic || item.name || '模型诊断' }}：{{ item.status || item.value || '已导入' }}</p><p v-if="!bundle.diagnostics.length">未提供结构化诊断。</p></div><div><strong>结果引用</strong><p v-for="item in [...bundle.figures, ...bundle.tables]" :key="item">{{ item }}</p><p v-if="!(bundle.figures.length || bundle.tables.length)">请在制品列表中查看可用交付物。</p></div><div><strong>运行警告</strong><p v-for="item in bundle.warnings" :key="item">{{ item }}</p><p v-if="!bundle.warnings.length">未报告结构化警告。</p></div></div>
      </section>
      <section class="delivery-card export-history-card"><div class="delivery-card-heading"><div><span class="panel-eyebrow">PERSISTED DELIVERY ARCHIVES</span><h4>交付包与版本索引</h4></div><span>{{ exports.length }} 个交付包</span></div><p class="export-history-intro">每次导出均有独立 SHA-256 与 Artifact Version 记录；刷新或重开项目后仍可在此下载。</p><div v-if="exports.length" class="export-history-list"><button v-for="record in exports" :key="record.id" type="button" @click="downloadExport(record)"><AppIcon name="document" :size="18" /><span><strong>{{ record.filename }}</strong><small>{{ record.created_at?.replace('T', ' ').slice(0, 16) || '刚刚生成' }} · {{ record.manifest.artifacts.length }} 项制品 · {{ record.sha256.slice(0, 10) }}…</small></span><em>v{{ record.artifact_version || '—' }}</em><AppIcon name="expand" :size="16" /></button></div><p v-else class="delivery-placeholder">尚未生成交付包。交付包内包含 `EXPORT_MANIFEST.json`，并明确记录被排除的敏感制品。</p></section>
    </template>
  </section>
</template>
