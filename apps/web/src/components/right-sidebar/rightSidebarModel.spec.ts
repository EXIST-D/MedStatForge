import { describe, expect, it } from 'vitest'
import { transitionRightSidebar } from './rightSidebarModel'

describe('right sidebar layout state', () => {
  it('opens history inside the single right sidebar', () => {
    expect(transitionRightSidebar({ panel: 'review', open: false }, 'history')).toEqual({
      panel: 'history', open: true, historyOpen: true,
    })
  })

  it('switches from history to research review without keeping an overlay open', () => {
    expect(transitionRightSidebar({ panel: 'history', open: true }, 'review')).toEqual({
      panel: 'review', open: true, historyOpen: false,
    })
  })

  it('collapses the right sidebar and clears the history drawer state', () => {
    expect(transitionRightSidebar({ panel: 'history', open: true }, 'collapse')).toEqual({
      panel: 'history', open: false, historyOpen: false,
    })
  })
})
