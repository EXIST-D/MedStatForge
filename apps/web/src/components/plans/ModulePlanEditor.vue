<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import ModuleField from '@/components/plans/ModuleField.vue'
import {
  addModule,
  createModuleFormState,
  getPathValue,
  moduleFormSummary,
  removeModule,
  setPathValue,
  validateModuleFormLocally,
  type ModuleFormState,
} from '@/components/plans/analysisModuleForm'
import type {
  AnalysisModule,
  AnalysisModuleCatalogue,
  Dataset,
  ModuleField as ModuleFieldType,
  Plan,
} from '@/types/workspace'

const props = defineProps<{
  plan: Plan
  dataset: Dataset
  datasets: Dataset[]
  catalogue: AnalysisModuleCatalogue
  saving?: boolean
}>()
const emit = defineEmits<{
  save: [payload: ModuleFormState & { dataset_id: string }]
  changeDataset: [datasetId: string]
}>()

const selectedModuleId = ref('')
const form = ref<ModuleFormState>(createModuleFormState([]))
const coreFields: ModuleFieldType[] = [
  { path: 'id', label: '研究对象 ID', kind: 'variable', helper: '重复测量、GEE 或混合模型时通常需要。' },
  {
    path: 'primary_outcome',
    label: '主要结局',
    kind: 'variable',
    helper: '对于描述性、量表或网络模块可暂不选择。',
  },
  { path: 'secondary_outcomes', label: '次要结局', kind: 'variables' },
  { path: 'exposures', label: '暴露 / 主要自变量', kind: 'variables' },
  {
    path: 'covariates',
    label: '预先指定协变量',
    kind: 'variables',
    helper: '请依据临床与因果知识选择，而非仅按 P 值筛选。',
  },
  { path: 'categorical', label: '分类变量', kind: 'variables' },
  { path: 'grouping', label: '分组变量', kind: 'variables' },
  { path: 'time', label: '时间 / 随访变量', kind: 'variable' },
  { path: 'event', label: '事件变量', kind: 'variable' },
  { path: 'reference_levels', label: '全局分类参照水平', kind: 'reference-levels' },
]
const dataHandlingFields: ModuleFieldType[] = [
  {
    path: 'missing_strategy',
    label: '缺失值策略',
    kind: 'select',
    options: [
      { value: 'module_complete_case', label: '模块内完整案例' },
      { value: 'multiple_imputation', label: '多重插补（需加入缺失数据模块）' },
      { value: 'report_only', label: '仅报告缺失，不进行推断处理' },
      { value: 'undecided', label: '尚未确认' },
    ],
    required: true,
  },
  {
    path: 'multiple_testing_method',
    label: '多重检验校正',
    kind: 'select',
    options: [
      { value: 'holm', label: 'Holm' },
      { value: 'bonferroni', label: 'Bonferroni' },
      { value: 'fdr', label: 'FDR' },
      { value: 'none', label: '不校正' },
    ],
  },
  {
    path: 'family_definition',
    label: '检验家族定义',
    kind: 'text',
    helper: '说明哪些检验共享同一校正范围。',
  },
]

const design = computed({
  get: () => (form.value.research.design === 'unknown' ? '' : form.value.research.design),
  set: (value: string) => {
    form.value.research.design = value || 'unknown'
  },
})
const availableVariables = computed(
  () => props.catalogue.dataset?.variables || props.dataset.profile.variables || [],
)
const modulesByGroup = computed(() => {
  const groups = new Map<string, AnalysisModule[]>()
  for (const module of props.catalogue.modules)
    groups.set(module.group, [...(groups.get(module.group) || []), module])
  return [...groups.entries()]
})
const selectedModules = computed(() =>
  form.value.selected_modules
    .map((id) => props.catalogue.modules.find((module) => module.id === id))
    .filter((item): item is AnalysisModule => Boolean(item)),
)
const activeModule = computed(
  () =>
    selectedModules.value.find((module) => module.id === selectedModuleId.value) ||
    selectedModules.value[0] ||
    null,
)
const localValidation = computed(() => validateModuleFormLocally(form.value, props.catalogue.modules))
const persistedValidation = computed(
  () =>
    props.plan.config?.module_form_validation as
      | { valid?: boolean; errors?: string[]; warnings?: string[] }
      | undefined,
)
const summary = computed(() => moduleFormSummary(form.value, props.catalogue.modules))

function replaceForm() {
  const persisted = props.plan.config?.module_form as Partial<ModuleFormState> | undefined
  const initialModules =
    persisted?.selected_modules || props.plan.config?.skill_config?.analysis?.modules || []
  form.value = createModuleFormState(props.catalogue.modules, initialModules, persisted)
  form.value.research.primary_question ||= props.plan.research_question
  form.value.research.title ||= props.plan.research_question
  selectedModuleId.value = form.value.selected_modules[0] || ''
}
function add(module: AnalysisModule) {
  addModule(form.value, module)
  selectedModuleId.value = module.id
}
function remove(moduleId: string) {
  removeModule(form.value, moduleId)
  if (selectedModuleId.value === moduleId) selectedModuleId.value = form.value.selected_modules[0] || ''
}
function coreValue(field: ModuleFieldType) {
  return getPathValue(form.value.variables as Record<string, any>, field.path)
}
function setCore(field: ModuleFieldType, value: unknown) {
  setPathValue(form.value.variables as Record<string, any>, field.path, value)
}
function handlingValue(field: ModuleFieldType) {
  return getPathValue(form.value.data_handling as Record<string, any>, field.path)
}
function setHandling(field: ModuleFieldType, value: unknown) {
  setPathValue(form.value.data_handling as Record<string, any>, field.path, value)
}
function moduleValue(module: AnalysisModule, field: ModuleFieldType) {
  return getPathValue(form.value.module_parameters[module.id] || {}, field.path)
}
function setModuleValue(module: AnalysisModule, field: ModuleFieldType, value: unknown) {
  setPathValue(form.value.module_parameters[module.id], field.path, value)
}
function save() {
  emit('save', { ...form.value, dataset_id: props.dataset.id })
}

watch(() => [props.plan.id, props.catalogue.schema_version, props.dataset.id], replaceForm, {
  immediate: true,
})
</script>

<template>
  <section class="module-plan-editor">
    <header class="plan-studio-header">
      <div>
        <h3>方案设置</h3>
        <p>保存后请前往「运行与审阅」核对并确认执行。</p>
      </div>
      <div class="plan-studio-data">
        <span><AppIcon name="data" :size="15" />数据集</span
        ><select
          aria-label="关联的数据集"
          :disabled="saving"
          :value="dataset.id"
          @change="emit('changeDataset', ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="item in datasets" :key="item.id" :value="item.id">
            {{ item.name }} · {{ item.profile.rows }} 行
          </option>
        </select>
      </div>
    </header>

    <section class="plan-core-card">
      <h5>研究问题</h5>
      <div class="core-grid">
        <label class="core-wide"
          >主要研究问题<textarea
            v-model="form.research.primary_question"
            rows="2"
            placeholder="明确研究对象、暴露/干预、结局和目标效应"
          ></textarea></label
        ><label>研究标题<input v-model="form.research.title" placeholder="例如：治疗与临床结局研究" /></label
        ><label>研究设计<input v-model="design" placeholder="例如，回顾性队列研究" /></label
        ><label
          >主要目标<input
            v-model="form.research.primary_objective"
            placeholder="例如：估计调整后关联" /></label
        ><label
          >目标效应量<input v-model="form.research.estimand_or_target" placeholder="例如，调整后的比值比"
        /></label>
      </div>
      <details>
        <summary>全局变量与参照水平</summary>
        <div class="module-field-grid core-variable-grid">
          <ModuleField
            v-for="field in coreFields"
            :key="field.path"
            :field="field"
            :model-value="coreValue(field)"
            :variables="availableVariables"
            @update:model-value="setCore(field, $event)"
          />
        </div>
      </details>
      <details>
        <summary>缺失值与多重检验</summary>
        <div class="module-field-grid handling-grid">
          <ModuleField
            v-for="field in dataHandlingFields"
            :key="field.path"
            :field="field"
            :model-value="handlingValue(field)"
            :variables="availableVariables"
            @update:model-value="setHandling(field, $event)"
          />
        </div>
      </details>
    </section>

    <section class="module-builder">
      <aside class="module-palette" aria-label="统计模块目录">
        <div class="module-palette-head">
          <div><h5>选择统计模块</h5></div>
          <span>{{ selectedModules.length }} 已选</span>
        </div>
        <section v-for="[group, modules] in modulesByGroup" :key="group" class="module-group">
          <h6>{{ group }}</h6>
          <button
            :title="module.methods.join(' · ')"
            :aria-pressed="form.selected_modules.includes(module.id)"
            v-for="module in modules"
            :key="module.id"
            type="button"
            :class="{ selected: form.selected_modules.includes(module.id) }"
            @click="form.selected_modules.includes(module.id) ? (selectedModuleId = module.id) : add(module)"
          >
            <AppIcon :name="form.selected_modules.includes(module.id) ? 'success' : 'add'" :size="15" /><span
              ><strong>{{ module.name_zh }}</strong></span
            >
          </button>
        </section>
      </aside>

      <section class="module-workbench">
        <div v-if="!selectedModules.length" class="module-empty">
          <AppIcon name="workflow" :size="25" />
          <h5>选择一个统计模块开始配置</h5>
          <p>每个模块会加载对应的变量、模型、诊断和输出设置。</p>
        </div>
        <template v-else>
          <nav class="selected-module-tabs" aria-label="已选择统计模块">
            <div
              v-for="module in selectedModules"
              :key="module.id"
              :class="{ active: activeModule?.id === module.id }"
            >
              <button :aria-pressed="activeModule?.id === module.id" @click="selectedModuleId = module.id">
                {{ module.name_zh }}</button
              ><button @click="remove(module.id)" :aria-label="'移除 ' + module.name_zh">
                <AppIcon name="close" :size="14" />
              </button>
            </div>
          </nav>
          <article v-if="activeModule" class="active-module-form">
            <header>
              <div>
                <div class="active-module-kicker">
                  <span>{{ activeModule.group }}</span
                  ><small>v{{ activeModule.version }}</small>
                </div>
                <h5>{{ activeModule.name_zh }}</h5>
                <p>{{ activeModule.description }}</p>
              </div>
              <aside>
                <AppIcon name="validation" :size="16" /><span>{{ activeModule.clinical_note }}</span>
              </aside>
            </header>
            <section
              v-for="section in activeModule.form.sections"
              :key="section.id"
              class="module-form-section"
            >
              <div class="section-title">
                <h6>{{ section.title }}</h6>
                <p>{{ section.description }}</p>
              </div>
              <div class="module-field-grid">
                <ModuleField
                  v-for="field in section.fields"
                  :key="field.path"
                  :field="field"
                  :model-value="moduleValue(activeModule, field)"
                  :variables="availableVariables"
                  @update:model-value="setModuleValue(activeModule, field, $event)"
                />
              </div>
            </section>
            <footer class="module-output-footer">
              <div>
                <span>预期产物</span
                ><small>{{
                  [...(activeModule.outputs.tables || []), ...(activeModule.outputs.figures || [])].join(
                    ' · ',
                  ) || '结构化统计产物'
                }}</small>
              </div>
              <button type="button" class="secondary-plan-button" @click="remove(activeModule.id)">
                <AppIcon name="close" :size="14" />移除模块
              </button>
            </footer>
          </article>
        </template>
      </section>
    </section>

    <section class="plan-review-summary">
      <div>
        <h5>执行前审阅</h5>
        <p>{{ summary }}</p>
      </div>
      <div
        class="review-validation"
        :class="{ invalid: !localValidation.valid || persistedValidation?.valid === false }"
      >
        <AppIcon :name="localValidation.valid ? 'success' : 'validation'" :size="18" />
        <div>
          <strong>{{
            localValidation.valid ? '表单字段已完整' : `仍有 ${localValidation.errors.length} 项待补充`
          }}</strong
          ><small v-for="error in localValidation.errors.slice(0, 3)" :key="error">{{ error }}</small
          ><small v-for="error in persistedValidation?.errors?.slice(0, 3) || []" :key="`server-${error}`">{{
            error
          }}</small>
        </div>
      </div>
      <button
        type="button"
        class="save-module-plan"
        :disabled="saving || !selectedModules.length"
        @click="save"
      >
        <AppIcon name="success" :size="16" />{{ saving ? '正在保存配置…' : '保存方案' }}
      </button>
    </section>
  </section>
</template>
