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
const creating = ref(false)
const newDataset = ref('')
let catalogueRequest = 0
function switchPlan(event: Event) {
  const plan = plans.value.find((item) => item.id === (event.target as HTMLSelectElement).value)
  if (plan) edit(plan)
}

async function loadCatalogue() {
  const id = ++catalogueRequest
  catalogue.value.modules = []
  loadingCatalogue.value = false
  if (!selected.value || !activeDataset.value) {
    catalogue.value = { schema_version: 'analysis-module-catalog/v1', modules: [] }
    return
  }
  loadingCatalogue.value = true
  try {
    const result = await request<AnalysisModuleCatalogue>(
      `/api/projects/${selected.value.id}/analysis-modules?dataset_id=${encodeURIComponent(activeDataset.value.id)}`,
    )
    if (id === catalogueRequest) catalogue.value = result
  } catch (error) {
    if (id === catalogueRequest)
      workspace.notice = error instanceof Error ? error.message : '无法加载统计模块目录。'
  } finally {
    if (id === catalogueRequest) loadingCatalogue.value = false
  }
}

function edit(plan: Plan) {
  reviewed.value = plan
  selectedDatasetId.value = plan.dataset_id || selectedDatasetId.value || datasets.value[0]?.id || ''
}

async function create() {
  if (saving.value) return
  if (!selected.value || question.value.trim().length < 5) {
    workspace.notice = '请填写至少 5 个字符的研究问题。'
    return
  }
  if (!newDataset.value) {
    workspace.notice = '请先在数据盘点页面上传并选择一个研究数据集。'
    return
  }
  saving.value = true
  try {
    const plan = await request<Plan>(`/api/projects/${selected.value.id}/plans`, {
      method: 'POST',
      body: JSON.stringify({ research_question: question.value.trim(), dataset_id: newDataset.value }),
    })
    question.value = ''
    creating.value = false
    edit(plan)
    await workspace.refreshCurrentProject()
    const refreshed = workspace.plans.find((item) => item.id === plan.id)
    if (refreshed) reviewed.value = refreshed
    workspace.notice = '方案草案已创建。请从模块目录选择统计方法并完成专用表单。'
  } catch (error) {
    workspace.notice = error instanceof Error ? error.message : '创建方案草案失败。'
  } finally {
    saving.value = false
  }
}

async function saveModuleForm(payload: ModuleFormState & { dataset_id: string }) {
  if (!selected.value || !reviewed.value) return
  saving.value = true
  try {
    const saved = await request<Plan>(
      `/api/projects/${selected.value.id}/plans/${reviewed.value.id}/module-form`,
      { method: 'PUT', body: JSON.stringify(payload) },
    )
    reviewed.value = saved
    selectedDatasetId.value = saved.dataset_id || payload.dataset_id
    await workspace.refreshCurrentProject()
    const refreshed = workspace.plans.find((item) => item.id === saved.id)
    if (refreshed) reviewed.value = { ...refreshed, ...saved }
    const validation = saved.config?.module_form_validation
    workspace.notice = validation?.valid
      ? '专业统计方案已保存，可进入确定性校验与人工确认。'
      : '方案已保存；请根据待补充项继续完成审阅。'
  } catch (error) {
    workspace.notice = error instanceof Error ? error.message : '保存专业方案失败。'
  } finally {
    saving.value = false
  }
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
  } catch (error) {
    workspace.notice = error instanceof Error ? error.message : '移入回收站失败。'
  } finally {
    saving.value = false
  }
}

watch(
  datasets,
  (items) => {
    if (!items.some((d) => d.id === newDataset.value)) newDataset.value = items[0]?.id || ''
  },
  { immediate: true },
)
watch(
  plans,
  (items) => {
    if (!reviewed.value && items[0]) edit(items[0])
  },
  { immediate: true },
)
watch(
  () => [reviewed.value?.id, activeDataset.value?.id] as const,
  () => {
    if (reviewed.value) void loadCatalogue()
  },
  { immediate: true },
)
</script>
<template>
  <section class="content-workspace plans-workspace">
    <div v-if="!datasets.length" class="plan-prerequisite">
      <AppIcon name="data" :size="34" />
      <h3>先添加研究数据</h3>
      <p>盘点数据后，就能选择变量并设计统计方案。</p>
      <button class="primary" @click="workspace.active = 'data'">
        前往数据盘点<AppIcon name="arrow" :size="16" />
      </button>
    </div>
    <template v-else>
      <div v-if="plans.length" class="page-actions">
        <button class="secondary" :disabled="saving" @click="creating = !creating">
          <AppIcon :name="creating ? 'close' : 'add'" :size="16" />{{ creating ? '取消新建' : '新建方案' }}
        </button>
        <button v-if="reviewed" class="primary" @click="workspace.active = 'runs'">
          前往审阅<AppIcon name="arrow" :size="16" />
        </button>
      </div>
      <form v-if="!plans.length || creating" class="plan-create" @submit.prevent="create">
        <h3>新建统计方案</h3>
        <label
          >研究问题<input
            v-model="question"
            minlength="5"
            required
            placeholder="例如，评估治疗与 30 天再入院的关联"
        /></label>
        <label
          >研究数据<select v-model="newDataset" required>
            <option v-for="dataset in datasets" :key="dataset.id" :value="dataset.id">
              {{ dataset.name }} · {{ dataset.profile.rows }} 行
            </option>
          </select></label
        >
        <button :disabled="saving || question.trim().length < 5 || !newDataset">
          <AppIcon name="add" :size="16" />创建草案
        </button>
      </form>
      <template v-if="reviewed">
        <div class="plan-lifecycle-actions">
          <label
            >当前方案<select :value="reviewed.id" :disabled="saving" @change="switchPlan">
              <option v-for="item in plans" :key="item.id" :value="item.id">
                {{ item.research_question }} ·
                {{
                  item.status === 'confirmed'
                    ? '已确认'
                    : item.config?.module_form_validation?.valid
                      ? '待确认'
                      : '待补充'
                }}
                · {{ item.id.slice(0, 8) }}
              </option>
            </select></label
          >
          <button class="danger" :disabled="saving" @click="trashPlan">
            <AppIcon name="delete" :size="15" />移入回收站
          </button>
        </div>
        <p v-if="loadingCatalogue">正在读取统计模块…</p>
        <ModulePlanEditor
          v-else-if="activeDataset && catalogue.modules.length"
          :key="reviewed.id + '-' + activeDataset.id"
          :plan="reviewed"
          :dataset="activeDataset"
          :datasets="datasets"
          :catalogue="catalogue"
          :saving="saving"
          @save="saveModuleForm"
          @change-dataset="selectedDatasetId = $event"
        />
        <div v-else class="module-editor-empty">
          未能加载统计模块<button class="secondary" @click="loadCatalogue">重试</button>
        </div>
      </template>
    </template>
  </section>
</template>
