import type { AnalysisModule, ModuleField } from '@/types/workspace'

export type ModuleFormState = {
  schema_version: 'analysis-module-form/v1'
  research: { title: string; primary_question: string; design: string; primary_objective: string; estimand_or_target: string; background: string; keywords: string[] }
  variables: { id: string | null; primary_outcome: string | null; secondary_outcomes: string[]; exposures: string[]; covariates: string[]; categorical: string[]; grouping: string[]; time: string | null; event: string | null; reference_levels: Record<string, string> }
  data_handling: { missing_strategy: string; multiple_testing_method: string; family_definition: string; duplicate_strategy: string; outlier_strategy: string }
  selected_modules: string[]
  module_parameters: Record<string, Record<string, any>>
}

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T

const emptyState = (): ModuleFormState => ({
  schema_version: 'analysis-module-form/v1',
  research: { title: '', primary_question: '', design: 'unknown', primary_objective: '', estimand_or_target: '', background: '', keywords: [] },
  variables: { id: null, primary_outcome: null, secondary_outcomes: [], exposures: [], covariates: [], categorical: [], grouping: [], time: null, event: null, reference_levels: {} },
  data_handling: { missing_strategy: 'module_complete_case', multiple_testing_method: 'holm', family_definition: 'within_each_confirmed_analysis_family', duplicate_strategy: 'report_only', outlier_strategy: 'report_only' },
  selected_modules: [], module_parameters: {},
})

export function getPathValue(source: Record<string, any>, path: string): unknown {
  return path.split('.').reduce<unknown>((current, part) => current && typeof current === 'object' ? (current as Record<string, unknown>)[part] : undefined, source)
}

export function setPathValue(source: Record<string, any>, path: string, value: unknown): void {
  const parts = path.split('.')
  const last = parts.pop()
  if (!last) return
  let target = source
  for (const part of parts) {
    if (!target[part] || typeof target[part] !== 'object' || Array.isArray(target[part])) target[part] = {}
    target = target[part] as Record<string, any>
  }
  target[last] = value
}

export function createModuleFormState(catalogue: Array<Pick<AnalysisModule, 'id' | 'form'>>, selectedModules: string[] = [], persisted?: Partial<ModuleFormState>): ModuleFormState {
  const state = { ...emptyState(), ...(persisted ? clone(persisted) : {}) } as ModuleFormState
  state.research = { ...emptyState().research, ...(persisted?.research || {}) }
  state.variables = { ...emptyState().variables, ...(persisted?.variables || {}) }
  state.data_handling = { ...emptyState().data_handling, ...(persisted?.data_handling || {}) }
  const chosen = selectedModules.length ? selectedModules : (persisted?.selected_modules || [])
  state.selected_modules = [...new Set(chosen.filter((id) => catalogue.some((module) => module.id === id)))]
  state.module_parameters = clone(persisted?.module_parameters || {})
  for (const moduleId of state.selected_modules) {
    const module = catalogue.find((item) => item.id === moduleId)
    if (module && !state.module_parameters[moduleId]) state.module_parameters[moduleId] = clone(module.form.defaults)
  }
  for (const moduleId of Object.keys(state.module_parameters)) {
    if (!state.selected_modules.includes(moduleId)) delete state.module_parameters[moduleId]
  }
  return state
}

export function addModule(state: ModuleFormState, module: Pick<AnalysisModule, 'id' | 'form'>): void {
  if (state.selected_modules.includes(module.id)) return
  state.selected_modules.push(module.id)
  state.module_parameters[module.id] = clone(module.form.defaults)
}

export function removeModule(state: ModuleFormState, moduleId: string): void {
  state.selected_modules = state.selected_modules.filter((id) => id !== moduleId)
  delete state.module_parameters[moduleId]
}

function fieldVisible(field: ModuleField, values: Record<string, any>): boolean {
  return !field.visible_when || getPathValue(values, field.visible_when.path) === field.visible_when.equals
}

const isEmpty = (value: unknown) => value === null || value === undefined || value === '' || (Array.isArray(value) && !value.length) || (typeof value === 'object' && value !== null && !Array.isArray(value) && !Object.keys(value as object).length)

export function validateModuleFormLocally(state: ModuleFormState, catalogue: Array<Pick<AnalysisModule, 'id' | 'name_zh' | 'form'>>): { valid: boolean; errors: string[] } {
  const errors: string[] = []
  if (state.research.primary_question.trim().length < 5) errors.push('请填写至少 5 个字符的主要研究问题。')
  if (!state.selected_modules.length) errors.push('请至少选择一个统计模块。')
  for (const moduleId of state.selected_modules) {
    const module = catalogue.find((item) => item.id === moduleId)
    const values = state.module_parameters[moduleId] || {}
    if (!module) { errors.push(`模块 ${moduleId} 不可用。`); continue }
    for (const section of module.form.sections || []) {
      for (const field of section.fields || []) {
        if (field.required && fieldVisible(field, values) && isEmpty(getPathValue(values, field.path))) errors.push(`${module.name_zh}：请填写“${field.label}”。`)
      }
    }
    if (moduleId === 'correlation' && (values.variables || []).length < 2) errors.push('相关性分析至少需要两个变量。')
    if (moduleId === 'logistic-regression' && (!values.outcome || !values.event_level || !(values.predictors || []).length)) errors.push('Logistic 回归需要结局、事件水平和至少一个预测因子。')
    if (moduleId === 'reliability-validity' && (!Object.keys(values.scales || {}).length || Object.values(values.scales || {}).some((items) => !Array.isArray(items) || items.length < 3))) errors.push('信度与效度分析的每个量表至少需要三个条目。')
    if (moduleId === 'factor-analysis' && !values.efa?.enabled && !values.cfa?.enabled) errors.push('因子分析至少应启用 EFA 或 CFA。')
  }
  return { valid: !errors.length, errors: [...new Set(errors)] }
}

export function moduleFormSummary(state: ModuleFormState, catalogue: Array<Pick<AnalysisModule, 'id' | 'name_zh'>>): string {
  const names = state.selected_modules.map((id) => catalogue.find((module) => module.id === id)?.name_zh || id)
  const outcome = state.variables.primary_outcome || '未指定主要结局'
  return `主要结局：${outcome}；已选择 ${names.length} 个模块：${names.join('、') || '未选择'}。`
}
