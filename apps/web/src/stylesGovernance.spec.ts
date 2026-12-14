import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'

const entry = readFileSync(new URL('./styles.css', import.meta.url), 'utf8')
const stylesheet = [...entry.matchAll(/@import ['"](.+?)['"]/g)]
  .map(([, path]) => readFileSync(new URL(path, import.meta.url), 'utf8'))
  .join('\n')

/**
 * These selectors belonged to superseded UI compositions: the first sidebar
 * with recent-project cards, the former inline evidence cards, and the first
 * history overlay.  Their replacement is now the componentised navigation,
 * references-details, and ResearchReviewDock.
 *
 * Keeping this list makes stylesheet clean-up repeatable: a future feature
 * must introduce a new, owned selector instead of accidentally reviving a
 * detached presentation fragment.
 */
const supersededSelectors = [
  'nav-count',
  'sidebar-section-label',
  'sidebar-recents',
  'recent-project',
  'recent-dot',
  'recent-copy',
  'recent-empty',
  'recent-session',
  'new-project',
  'agent-activity',
  'activity-title',
  'activity-list',
  'pulse',
  'message-sources',
  'message-sources-head',
  'evidence-cards',
  'evidence-card',
  'evidence-rank',
  'evidence-source-link',
  'context-no-sources',
  'history-backdrop',
  'form-grid',
  'data-upload',
  'format-catalog',
  'dataset-card',
]

describe('stylesheet governance', () => {
  it('does not retain selectors from superseded workbench layouts', () => {
    for (const selector of supersededSelectors) {
      expect(stylesheet).not.toContain(`.${selector}`)
    }
  })

  it('retains the current component-owned layout anchors', () => {
    for (const selector of [
      'sidebar',
      'chat-workspace',
      'references-details',
      'research-review-dock',
      'module-plan-editor',
      'delivery-workspace',
    ]) {
      expect(stylesheet).toContain(`.${selector}`)
    }
  })

  it('does not expose the retired reference-project branding in the stylesheet', () => {
    expect(stylesheet).not.toMatch(/SuperMew/i)
  })
})
