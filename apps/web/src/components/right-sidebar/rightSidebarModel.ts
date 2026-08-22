export type RightSidebarPanel = 'review' | 'history'
export type RightSidebarIntent = RightSidebarPanel | 'collapse'

export function transitionRightSidebar(
  current: { panel: RightSidebarPanel; open: boolean },
  intent: RightSidebarIntent,
): { panel: RightSidebarPanel; open: boolean; historyOpen: boolean } {
  if (intent === 'collapse') return { panel: current.panel, open: false, historyOpen: false }
  return { panel: intent, open: true, historyOpen: intent === 'history' }
}
