<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useChatStore } from '@/stores/chat'
import { useWorkspaceStore } from '@/stores/workspace'
import { useResearchReviewStore } from '@/stores/researchReview'
import { request } from '@/utils/api'
import AppIcon from '@/components/AppIcon.vue'
import RagTracePanel from '@/components/RagTracePanel.vue'
import ReviewOverview from './ReviewOverview.vue'
import WorkflowTimeline from './WorkflowTimeline.vue'
import ArtifactVersionPanel from './ArtifactVersionPanel.vue'
import TraceTimeline from './TraceTimeline.vue'
import HitlReviewDrawer from './HitlReviewDrawer.vue'
import WorkflowStarterDialog from './WorkflowStarterDialog.vue'
import HistorySidebar from '@/components/HistorySidebar.vue'
import {
  transitionRightSidebar,
  type RightSidebarIntent,
  type RightSidebarPanel,
} from '@/components/right-sidebar/rightSidebarModel'
import type { ReviewTab } from '@/types/research-review'

const emit = defineEmits<{ openSource: [resourceId: string]; workflowStarted: [] }>()
const workspace = useWorkspaceStore()
const chat = useChatStore()
const review = useResearchReviewStore()
const { review: reviewState, isOpen, activeTab, loading } = storeToRefs(review)
const showHitl = ref(false)
const showStarter = ref(false)
const startingWorkflow = ref(false)
const activePanel = ref<RightSidebarPanel>('review')
const tabs: Array<{ id: ReviewTab; label: string; icon: import('@/utils/icons').AppIconName }> = [
  { id: 'overview', label: '概览', icon: 'workflow' },
  { id: 'workflow', label: '流程', icon: 'route' },
  { id: 'artifacts', label: '产物', icon: 'version' },
  { id: 'evidence', label: '证据', icon: 'evidence' },
  { id: 'trace', label: '追踪', icon: 'trace' },
]
const activeStage = computed(() => review.activeStage)
const statusText = computed(() =>
  reviewState.value.pendingHitl
    ? '等待审阅'
    : activeStage.value?.status === 'running'
      ? '正在运行'
      : reviewState.value.workflowId
        ? '已同步'
        : '待命',
)
watch(
  () => !loading.value && reviewState.value.pendingHitl,
  (pending, previous) => {
    if (!pending) {
      showHitl.value = false
      return
    }
    if (!previous || previous.kind !== pending.kind || previous.workflow_id !== pending.workflow_id) {
      activePanel.value = 'review'
      review.isOpen = true
      workspace.historyOpen = false
      showHitl.value = true
    }
  },
)
function closePanel() {
  applyPanel('collapse')
}
function togglePanel(panel: RightSidebarPanel) {
  applyPanel(review.isOpen && activePanel.value === panel ? 'collapse' : panel)
}
const starterError = ref('')
const initialQuestion = ref('')
const fromComposer = ref(false)
function startFromChat(question?: string) {
  fromComposer.value = question !== undefined
  starterError.value = ''
  initialQuestion.value = question || ''
  showStarter.value = true
}
defineExpose({ togglePanel, closePanel, startFromChat })
function applyPanel(intent: RightSidebarIntent) {
  const next = transitionRightSidebar({ panel: activePanel.value, open: review.isOpen }, intent)
  activePanel.value = next.panel
  review.isOpen = next.open
  workspace.historyOpen = next.historyOpen
}
function open(tab: ReviewTab) {
  activePanel.value = 'review'
  workspace.historyOpen = false
  review.activeTab = tab
  review.isOpen = true
}
function openPlan() {
  workspace.active = 'plan'
  applyPanel('collapse')
}
function selectWorkflow() {
  open('workflow')
}
async function startWorkflow(payload: { message: string; datasetId?: string; resourceIds: string[] }) {
  if (!workspace.selected || startingWorkflow.value || chat.streaming || chat.opening) return
  starterError.value = ''
  startingWorkflow.value = true
  try {
    const session = await chat.ensureSession(workspace.selected.id, payload.message)
    const result = await request<{ workflow_id: string; status: string; route?: Record<string, unknown> }>(
      `/api/projects/${workspace.selected.id}/workflows/research`,
      {
        method: 'POST',
        body: JSON.stringify({
          message: payload.message,
          session_id: session.id,
          dataset_id: payload.datasetId || null,
          resource_ids: payload.resourceIds,
        }),
      },
    )
    await Promise.allSettled([
      chat.openSession(workspace.selected.id, session),
      workspace.refreshCurrentProject(),
    ])
    showStarter.value = false
    if (fromComposer.value) emit('workflowStarted')
    review.applyWorkflow({ id: result.workflow_id, status: result.status, route: result.route || {} })
    activePanel.value = 'review'
    workspace.historyOpen = false
    review.isOpen = true
    review.activeTab = result.status === 'awaiting_confirmation' ? 'overview' : 'workflow'
    workspace.notice =
      result.status === 'awaiting_confirmation'
        ? '方案已生成，请审阅。'
        : '研究流程已提交，可在审阅面板查看进度。'
  } catch (error) {
    starterError.value = error instanceof Error ? error.message : '无法发起研究工作流'
  } finally {
    startingWorkflow.value = false
  }
}
</script>

<template>
  <button v-if="isOpen" class="scrim panel-scrim" aria-label="收起侧面板" @click="closePanel" />
  <aside
    v-if="isOpen"
    :class="['research-review-dock', { open: isOpen, 'history-active': activePanel === 'history' }]"
    aria-label="研究审阅与历史会话"
  >
    <section class="review-dock-content">
      <HistorySidebar v-if="activePanel === 'history'" @close="applyPanel('collapse')" />
      <template v-else>
        <header class="review-dock-header">
          <div>
            <h2>研究审阅</h2>
            <p>
              <i :class="{ running: activeStage?.status === 'running', warning: reviewState.pendingHitl }"></i
              >{{ statusText
              }}<template v-if="reviewState.workflowId"> · {{ reviewState.workflowId.slice(-8) }}</template>
            </p>
          </div>
          <button
            type="button"
            class="review-icon-button"
            aria-label="收起研究审阅面板"
            @click="applyPanel('collapse')"
          >
            <AppIcon name="close" :size="18" />
          </button>
        </header>
        <nav class="review-tabs" aria-label="研究审阅标签">
          <button
            v-for="tab in tabs"
            :key="tab.id"
            :class="{ active: activeTab === tab.id }"
            :aria-pressed="activeTab === tab.id"
            type="button"
            @click="open(tab.id)"
          >
            <AppIcon :name="tab.icon" :size="17" /><span>{{ tab.label }}</span>
          </button>
        </nav>
        <div class="review-dock-scroll" :key="activeTab">
          <div v-if="loading" class="review-loading"><span></span>正在恢复可审阅状态…</div>
          <ReviewOverview
            v-else-if="activeTab === 'overview'"
            :review="reviewState"
            :completed-count="review.completedCount"
            :total="review.stageList.length"
            :active-stage="activeStage"
            @start-workflow="startFromChat()"
            @open-workflow="selectWorkflow"
            @open-hitl="showHitl = true"
            @open-artifacts="open('artifacts')"
            @open-evidence="open('evidence')"
          />
          <WorkflowTimeline v-else-if="activeTab === 'workflow'" :stages="review.stageList" />
          <ArtifactVersionPanel v-else-if="activeTab === 'artifacts'" :artifacts="reviewState.artifacts" />
          <RagTracePanel
            v-else-if="activeTab === 'evidence'"
            class="review-evidence-panel"
            @open-source="emit('openSource', $event)"
          />
          <TraceTimeline v-else :trace="reviewState.trace" />
        </div>
      </template>
    </section>
  </aside>
  <HitlReviewDrawer
    v-if="showHitl && reviewState.pendingHitl"
    :pending="reviewState.pendingHitl"
    @close="showHitl = false"
    @open-plan="openPlan"
  />
  <WorkflowStarterDialog
    v-if="showStarter"
    :initial-question="initialQuestion"
    :resources="workspace.resources"
    :datasets="workspace.datasets"
    :error="starterError"
    :busy="startingWorkflow || chat.streaming || chat.opening"
    @close="showStarter = false"
    @start="startWorkflow"
  />
</template>
