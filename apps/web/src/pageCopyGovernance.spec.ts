import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'

const retiredIntroCopy = [
  ['components/plans/AnalysisPlans.vue', 'STATISTICAL PLAN AGENT'],
  ['components/runs/RunHistory.vue', 'AUDITABLE WORKER PIPELINE'],
  ['components/results/ResultsDelivery.vue', 'VALIDATED RESULTS & DELIVERY'],
  ['components/data/DataBundleWorkspace.vue', 'MULTI-FILE RESEARCH SCOPE'],
]

describe('workspace page copy governance', () => {
  it('does not restore retired explanatory headers above primary work areas', () => {
    for (const [relativePath, retiredCopy] of retiredIntroCopy) {
      const source = readFileSync(new URL(`./${relativePath}`, import.meta.url), 'utf8')
      expect(source).not.toContain(retiredCopy)
    }
  })
})
