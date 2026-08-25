<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { request } from '@/utils/api'
import { useWorkspaceStore } from '@/stores/workspace'
import AppIcon from '@/components/AppIcon.vue'
import ModulePlanEditor from '@/components/plans/ModulePlanEditor.vue'
import type { AnalysisModuleCatalogue, Dataset, Plan } from '@/types/workspace'
import type { ModuleFormState } from '@/components/plans/analysisModuleForm'

const workspace = useWorkspaceStore()
const { selected, plans, datasets } = storeToRefs(workspace)
const question = ref('')
const selectedDatasetId = ref('')
const reviewed = ref<Plan | null>(null)
const catalogue = ref<AnalysisModuleCatalogue>({ schema_version: 'analysis-module-catalog/v1', modules: [] })
const loadingCatalogue = ref(false)
const saving = ref(false)

const activeDataset = computed<Dataset | null>(() => {
  const preferred = selectedDatasetId.value || reviewed.value?.dataset_id
  return datasets.value.find((dataset) => dataset.id === preferred) || datasets.value[0] || null
})
const title = computed(() => reviewed.value ? `方案 · ${reviewed.value.id.slice(0, 8)}` : '新建专业方案')

async function loadCatalogue() {
  if (!selected.value || !activeDataset.value) { catalogue.value = { schema_version: 'analysis-module-catalog/v1', modules: [] }; return }
  loadingCatalogue.value = true
  try {
    catalogue.value = await request<AnalysisModuleCatalogue>(`/api/projects/${selected.value.id}/analysis-modules?dataset_id=${encodeURIComponent(activeDataset.value.id)}`)
  } catch (error) {
    workspace.notice = error instanceof Error ? error.message : '无法加载统计模块目录。'
  } finally { loadingCatalogue.value = false }
}

function edit(plan: Plan) {
  reviewed.value = plan
  selectedDatasetId.value = plan.dataset_id || selectedDatasetId.value || datasets.value[0]?.id || ''
}

async function create() {
  if (!selected.value || question.value.trim().length < 5) { workspace.notice = '请填写至少 5 个字符的研究问题。'; return }
  if (!selectedDatasetId.value) { workspace.notice = '请先在数据盘点页面上传并选择一个研究数据集。'; return }
  try {
    const plan = await request<Plan>(`/api/projects/${selected.value.id}/plans`, {
      method: 'POST', body: JSON.stringify({ research_question: question.value.trim(), dataset_id: selectedDatasetId.value }),
    })
    question.value = ''; reviewed.value = plan
    await workspace.refreshCurrentProject()
    const refreshed = workspace.plans.find((item) => item.id === plan.id)
    if (refreshed) reviewed.value = refreshed
    workspace.notice = '方案草案已创建。请从模块目录选择统计方法并完成专用表单。'
  } catch (error) { workspace.notice = error instanceof Error ? error.message : '创建方案草案失败。' }
}

async function saveModuleForm(payload: ModuleFormState & { dataset_id: string }) {
  if (!selected.value || !reviewed.value) return
  saving.value = true
  try {
    const saved = await request<Plan>(`/api/projects/${selected.value.id}/plans/${reviewed.value.id}/module-form`, { method: 'PUT', body: JSON.stringify(payload) })
    reviewed.value = saved
    selectedDatasetId.value = saved.dataset_id || payload.dataset_id
    await workspace.refreshCurrentProject()
    const refreshed = workspace.plans.find((item) => item.id === saved.id)
    if (refreshed) reviewed.value = { ...refreshed, ...saved }
    const validation = saved.config?.module_form_validation
    workspace.notice = validation?.valid ? '专业统计方案已保存，可进入确定性校验与人工确认。' : '方案已保存；请根据待补充项继续完成审阅。'
  } catch (error) { workspace.notice = error instanceof Error ? error.message : '保存专业方案失败。' }
  finally { saving.value = false }
}

async function trashPlan() {
  if (!selected.value || !reviewed.value || saving.value) return
  const plan = reviewed.value
  if (!window.confirm(`将此统计方案移入回收站？它会立即退出审阅与 Worker 执行范围，之后可以恢复。`)) return
  saving.value = true
  try {
    await request(`/api/projects/${selected.value.id}/plans/${plan.id}`, { method: 'DELETE' })
    reviewed.value = null
    await workspace.refreshCurrentProject()
    if (workspace.plans[0]) edit(workspace.plans[0])
    workspace.notice = '统计方案已移入回收站。'
  } catch (error) { workspace.notice = error instanceof Error ? error.message : '移入回收站失败。' }
  finally { saving.value = false }
}

watch([selected, datasets, activeDataset], loadCatalogue, { immediate: true })
watch(plans, (items) => { if (!reviewed.value && items[0]) edit(items[0]) }, { immediate: true })
</script>

<template>
  <section class="content-workspace plans-workspace">
    <div class="plan-module-toolbar"><span class="module-count-chip"><AppIcon name="workflow" :size="15" />{{ catalogue.modules.length || '—' }} 个就绪模块</span></div>

    <section class="plan-create">
      <input v-model="question" placeholder="例如：评估治疗与 30 天再入院的调整后关联" @keyup.enter="create">
      <select v-model="selectedDatasetId" :disabled="!datasets.length"><option value="" disabled>选择已盘点数据集</option><option v-for="dataset in datasets" :key="dataset.id" :value="dataset.id">{{ dataset.name }} · {{ dataset.profile.rows }} 行</option></select>
      <button type="button" :disabled="!datasets.length" @click="create"><AppIcon name="add" :size="16" />创建专业方案</button>
    </section>

    <div v-if="!datasets.length" class="plan-prerequisite"><AppIcon name="data" :size="20" /><div><strong>先上传研究数据</strong><p>模块化表单只展示数据盘点的聚合变量名称；请前往“数据盘点”上传私有研究数据。</p></div></div>

    <div v-else class="plan-layout module-plan-layout">
      <aside class="plan-list"><div class="plan-list-heading"><span>方案草案</span><small>{{ plans.length }}</small></div><button v-for="plan in plans" :key="plan.id" :class="{ active: reviewed?.id === plan.id }" type="button" @click="edit(plan)"><strong>{{ plan.research_question }}</strong><span><small><AppIcon :name="plan.status === 'confirmed' ? 'success' : plan.config?.module_form_validation?.valid ? 'review' : 'validation'" :size="13" />{{ plan.status === 'confirmed' ? '已确认' : plan.config?.module_form_validation?.valid ? '待确认' : '待补充' }}</small><em>{{ plan.config?.module_form?.selected_modules?.length || 0 }} 模块</em></span></button><p v-if="!plans.length">创建研究问题后，会生成一个可审阅方案草案。</p></aside>

      <section class="plan-review module-review"><div v-if="loadingCatalogue" class="module-catalog-loading"><AppIcon name="running" :size="19" />正在读取医学统计 Skill 模块目录…</div><div v-else-if="!reviewed" class="module-editor-empty"><AppIcon name="review" :size="24" /><h4>{{ title }}</h4><p>在上方填写研究问题并关联数据集，即可进入模块化方案编排。</p></div><template v-else><div class="plan-lifecycle-actions"><span>此方案的运行记录与版本审计会保留在项目内。</span><button type="button" class="secondary danger-action" :disabled="saving" @click="trashPlan"><AppIcon name="delete" :size="15" />移入回收站</button></div><ModulePlanEditor v-if="activeDataset && catalogue.modules.length" :key="`${reviewed.id}-${activeDataset.id}`" :plan="reviewed" :dataset="activeDataset" :datasets="datasets" :catalogue="catalogue" :saving="saving" @save="saveModuleForm" @change-dataset="selectedDatasetId = $event" /></template></section>
    </div>
  </section>
</template>
