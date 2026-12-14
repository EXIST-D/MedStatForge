<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useWorkspaceStore, type Appearance } from '@/stores/workspace'
import { useChatStore } from '@/stores/chat'
import { useKnowledgeStore } from '@/stores/knowledge'
import { useResearchReviewStore } from '@/stores/researchReview'
import { pages } from '@/utils/navigation'
import type { View } from '@/types/workspace'
import AppSidebar from '@/components/AppSidebar.vue'
import ProjectPicker from '@/components/ProjectPicker.vue'
import SheetDialog from '@/components/SheetDialog.vue'
import ResearchChat from '@/components/chat/ResearchChat.vue'
import KnowledgeLibrary from '@/components/knowledge/KnowledgeLibrary.vue'
import DataInventory from '@/components/data/DataInventory.vue'
import AnalysisPlans from '@/components/plans/AnalysisPlans.vue'
import RunHistory from '@/components/runs/RunHistory.vue'
import ResultsDelivery from '@/components/results/ResultsDelivery.vue'
import MemoryLibrary from '@/components/memory/MemoryLibrary.vue'
import TrashCenter from '@/components/trash/TrashCenter.vue'
import ResearchReviewDock from '@/components/research-review/ResearchReviewDock.vue'
import AppIcon from '@/components/AppIcon.vue'

const workspace = useWorkspaceStore()
const chat = useChatStore()
const knowledge = useKnowledgeStore()
const review = useResearchReviewStore()
const content = {
  knowledge: KnowledgeLibrary,
  data: DataInventory,
  plan: AnalysisPlans,
  runs: RunHistory,
  results: ResultsDelivery,
  memory: MemoryLibrary,
  trash: TrashCenter,
}
const overlay = ref<'settings' | 'projects' | null>(null)
const dock = ref<InstanceType<typeof ResearchReviewDock>>()
const assistant = ref<InstanceType<typeof ResearchChat>>()
const compact = matchMedia('(max-width: 860px)')
const mobile = ref(compact.matches)
const overlaySize = matchMedia('(max-width: 1160px)')
const narrow = ref(overlaySize.matches)
const panelVisible = computed(() => narrow.value && review.isOpen)
const collapsed = ref(false)
const drawer = ref(false)
const menuVisible = computed(() => (mobile.value ? drawer.value : !collapsed.value))
const appearance = { auto: '跟随系统', light: '浅色', dark: '深色' } as const
const dark = matchMedia('(prefers-color-scheme: dark)')
const saved = localStorage.getItem('medstatforge:theme')
if (saved && Object.hasOwn(appearance, saved)) workspace.theme = saved as Appearance
function setTheme() {
  const theme = workspace.theme === 'auto' ? (dark.matches ? 'dark' : 'light') : workspace.theme
  document.documentElement.dataset.theme = theme
  document.documentElement.style.colorScheme = theme
  localStorage.setItem('medstatforge:theme', workspace.theme)
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute('content', theme === 'light' ? '#ffffff' : '#18191b')
}
function viewportChanged() {
  mobile.value = compact.matches
  narrow.value = overlaySize.matches
  drawer.value = false
}
function navigate(page: View) {
  drawer.value = false
  workspace.active = page
  dock.value?.closePanel()
}
function compose() {
  if (chat.streaming || !workspace.selected) return
  navigate('assistant')
  chat.startNew()
  assistant.value?.reset()
}
function openKnowledge(resourceId: string) {
  if (!workspace.resources.some((r) => r.id === resourceId)) {
    workspace.notice = '未找到引用的资料，请检查当前项目的知识库或回收站。'
    return
  }
  knowledge.focusedResourceId = resourceId
  navigate('knowledge')
}
function keyboard(event: KeyboardEvent) {
  if (overlay.value || document.querySelector('dialog[open]')) return
  if (event.key === 'Escape') {
    drawer.value = false
    dock.value?.closePanel()
  }
  if (event.altKey && event.code === 'KeyN') {
    event.preventDefault()
    compose()
  }
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    if (!workspace.loading && !chat.streaming && !knowledge.isUploading) {
      drawer.value = false
      dock.value?.closePanel()
      overlay.value = 'projects'
    }
  }
}
let timer: number
watch(
  () => workspace.notice,
  (message) => {
    clearTimeout(timer)
    if (message)
      timer = window.setTimeout(() => {
        workspace.notice = ''
      }, 6500)
  },
)
watch(() => workspace.theme, setTheme, { immediate: true })
watch(
  () => workspace.selected?.id,
  (id) => {
    chat.$reset()
    review.$reset()
    knowledge.clearProject()
    if (id) {
      void chat.loadSessions(id).catch(() => {
        if (id === workspace.selected?.id) workspace.notice = '暂时无法加载历史会话'
      })
      void knowledge.resume(id)
    }
  },
)
watch(
  () => knowledge.activeJob?.status,
  (status) => {
    if (status === 'completed')
      void workspace.refreshCurrentProject().catch(() => {
        workspace.notice = '请刷新知识库'
      })
  },
)
onMounted(() => {
  void workspace.loadProjects()
  overlaySize.addEventListener('change', viewportChanged)
  compact.addEventListener('change', viewportChanged)
  dark.addEventListener('change', setTheme)
  document.addEventListener('keydown', keyboard)
})
onUnmounted(() => {
  overlaySize.removeEventListener('change', viewportChanged)
  compact.removeEventListener('change', viewportChanged)
  dark.removeEventListener('change', setTheme)
  document.removeEventListener('keydown', keyboard)
  clearTimeout(timer)
})
function settings() {
  drawer.value = false
  overlay.value = 'settings'
}
</script>
<template>
  <div class="workbench">
    <button v-if="mobile && drawer" class="scrim" aria-label="关闭导航" @click="drawer = false" />
    <AppSidebar
      v-if="menuVisible"
      :inert="panelVisible"
      @navigate="navigate"
      @compose="compose"
      @settings="settings"
      @close="drawer = false"
    />
    <main class="main-content" :inert="(mobile && drawer) || panelVisible">
      <header class="toolbar">
        <button
          class="icon-button"
          :aria-label="menuVisible ? '隐藏侧栏' : '显示侧栏'"
          :aria-expanded="menuVisible"
          @click="mobile ? (drawer = !drawer) : (collapsed = !collapsed)"
        >
          <AppIcon :name="mobile ? 'menu' : 'panel'" :size="20" />
        </button>
        <span class="divider" />
        <button
          class="project-trigger"
          :disabled="workspace.loading || chat.streaming || knowledge.isUploading"
          aria-haspopup="dialog"
          :title="
            chat.streaming || knowledge.isUploading ? '当前任务结束后可切换项目' : '切换项目 (Ctrl / ⌘ K)'
          "
          @click="overlay = 'projects'"
        >
          <AppIcon name="project" :size="18" /><strong>{{ workspace.selected?.name || '选择项目' }}</strong
          ><AppIcon name="down" :size="15" />
        </button>
        <div v-if="workspace.selected" class="toolbar-actions">
          <button
            v-if="mobile"
            class="icon-button"
            aria-label="新建对话"
            :disabled="chat.streaming"
            @click="compose"
          >
            <AppIcon name="compose" :size="19" />
          </button>
          <button
            title="历史会话"
            aria-label="历史会话"
            :aria-expanded="review.isOpen && workspace.historyOpen"
            @click="dock?.togglePanel('history')"
          >
            <AppIcon name="history" :size="18" /><span>历史会话</span>
          </button>
          <button
            title="研究审阅"
            aria-label="研究审阅"
            :aria-expanded="review.isOpen && !workspace.historyOpen"
            @click="dock?.togglePanel('review')"
          >
            <AppIcon name="dock" :size="18" /><span>研究审阅</span
            ><i v-if="review.review.pendingHitl" class="status-dot" />
          </button>
        </div>
      </header>
      <div v-if="workspace.notice" class="notice" role="status">
        {{ workspace.notice }}
        <button aria-label="关闭提示" @click="workspace.notice = ''">
          <AppIcon name="close" :size="16" />
        </button>
      </div>
      <section v-if="workspace.loading" class="zero">
        <AppIcon name="running" class="spin" />正在打开工作台…
      </section>
      <section v-else-if="workspace.loadError" class="zero" role="alert">
        <AppIcon name="warning" :size="30" />
        <h2>无法打开工作台</h2>
        <p>{{ workspace.loadError }}</p>
        <button class="primary" @click="workspace.loadProjects()">重新连接</button>
      </section>
      <section v-else-if="!workspace.selected" class="zero">
        <img src="/favicon.svg" width="52" height="52" alt="" />
        <h1>开始第一项研究</h1>
        <button class="primary" @click="overlay = 'projects'">新建项目</button>
      </section>
      <template v-else>
        <ResearchChat
          v-show="workspace.active === 'assistant'"
          :key="workspace.selected.id"
          ref="assistant"
          @workflow="dock?.startFromChat($event)"
          @open-knowledge="openKnowledge"
        />
        <div
          v-if="workspace.active !== 'assistant'"
          :key="workspace.selected.id + workspace.active"
          class="page-scroll"
        >
          <section class="page">
            <h1>{{ pages[workspace.active].title }}</h1>
            <component :is="content[workspace.active]" />
          </section>
        </div>
      </template>
    </main>
    <ResearchReviewDock
      v-if="workspace.selected"
      :key="workspace.selected.id"
      ref="dock"
      @open-source="openKnowledge"
      @workflow-started="assistant?.clear()"
    />
    <ProjectPicker v-if="overlay === 'projects'" @close="overlay = null" />
    <SheetDialog v-if="overlay === 'settings'" title="工作台设置" @close="overlay = null">
      <div class="pref-row">
        <h3>外观</h3>
        <div class="segmented" role="group" aria-label="外观">
          <button
            v-for="(label, key) in appearance"
            :key="key"
            :aria-pressed="workspace.theme === key"
            @click="workspace.theme = key"
          >
            <AppIcon :name="key === 'auto' ? 'auto' : key === 'light' ? 'sun' : 'moon'" :size="16" />{{
              label
            }}
          </button>
        </div>
      </div>
      <div class="pref-row">切换项目<kbd>Ctrl / ⌘ K</kbd></div>
      <div class="pref-row">新建对话<kbd>Alt N</kbd></div>
      <div class="pref-row">换行<kbd>Shift Enter</kbd></div>
    </SheetDialog>
  </div>
</template>
