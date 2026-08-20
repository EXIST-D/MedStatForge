import { describe, expect, it } from 'vitest'
import {
  createModuleFormState,
  moduleFormSummary,
  setPathValue,
  validateModuleFormLocally,
} from './analysisModuleForm'

describe('Skill-driven analysis module form state', () => {
  const catalogue = [{
    id: 'logistic-regression', name_zh: 'Logistic 回归',
    form: { defaults: { outcome: null, predictors: [], event_level: null, calibration_method: 'apparent' }, sections: [] },
  }, {
    id: 'sem', name_zh: '结构方程模型',
    form: { defaults: { model: '', ordered: [], bootstrap_iterations: 0 }, sections: [] },
  }]

  it('creates module-specific defaults without leaking fields between modules', () => {
    const state = createModuleFormState(catalogue, ['logistic-regression'])
    expect(state.selected_modules).toEqual(['logistic-regression'])
    expect(state.module_parameters['logistic-regression']).toEqual(expect.objectContaining({ calibration_method: 'apparent', predictors: [] }))
    expect(state.module_parameters.sem).toBeUndefined()
  })

  it('updates nested schema paths and keeps structured operator input intact', () => {
    const state = createModuleFormState(catalogue, ['sem'])
    setPathValue(state.module_parameters.sem, 'bootstrap_iterations', 500)
    setPathValue(state.module_parameters.sem, 'model', 'latent =~ q1 + q2 + q3')
    expect(state.module_parameters.sem).toEqual(expect.objectContaining({ bootstrap_iterations: 500, model: 'latent =~ q1 + q2 + q3' }))
  })

  it('makes the review summary explicit and blocks missing module configuration', () => {
    const state = createModuleFormState(catalogue, ['logistic-regression'])
    state.research.primary_question = '治疗与二分类结局的关联'
    state.variables.primary_outcome = 'outcome'
    state.module_parameters['logistic-regression'].outcome = 'outcome'
    state.module_parameters['logistic-regression'].event_level = '1'
    state.module_parameters['logistic-regression'].predictors = ['treatment']
    expect(validateModuleFormLocally(state, catalogue).valid).toBe(true)
    expect(moduleFormSummary(state, catalogue)).toContain('Logistic 回归')
  })
})
