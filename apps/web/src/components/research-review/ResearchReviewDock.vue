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
import { transitionRightSidebar, type RightSidebarIntent, type RightSidebarPanel } from '@/components/right-sidebar/rightSidebarModel'
import type { ReviewTab } from '@/types/research-review'

const emit = defineEmits<{ openSource: [resourceId: string] }>()
const workspace = useWorkspaceStore(); const chat = useChatStore(); const review = useResearchReviewStore()
const { review: reviewState, isOpen, activeTab, loading } = storeToRefs(review)
const showHitl = ref(false)
const showStarter = ref(false)
const startingWorkflow = ref(false)
const activePanel = ref<RightSidebarPanel>('review')
const tabs: Array<{ id: ReviewTab; label: string; icon: any }> = [
  { id: 'overview', label: '概览', icon: 'workflow' }, { id: 'workflow', label: '流程', icon: 'route' },
  { id: 'artifacts', label: '制品', icon: 'version' }, { id: 'evidence', label: '证据', icon: 'evidence' },
  { id: 'trace', label: '追踪', icon: 'trace' },
]
const activeStage = computed(() => review.activeStage)
const statusText = computed(() => reviewState.value.pendingHitl ? '等待审阅' : activeStage.value?.status === 'running' ? '正在运行' : reviewState.value.workflowId ? '已同步' : '待命')
watch(() => reviewState.value.pendingHitl, (pending) => {
  if (pending) { activePanel.value = 'review'; review.isOpen = true; workspace.historyOpen = false; showHitl.value = true }
})
watch(() => workspace.historyOpen, (historyOpen) => {
  if (historyOpen) { activePanel.value = 'history'; review.isOpen = true }
}, { immediate: true })
function applyPanel(intent: RightSidebarIntent) {
  const next = transitionRightSidebar({ panel: activePanel.value, open: review.isOpen }, intent)
  activePanel.value = next.panel; review.isOpen = next.open; workspace.historyOpen = next.historyOpen
}
function open(tab: ReviewTab) { activePanel.value = 'review'; workspace.historyOpen = false; review.activeTab = tab; review.isOpen = true }
function openPlan() { workspace.active = 'plan'; applyPanel('collapse') }
function selectWorkflow() { open('workflow') }
async function startWorkflow(payload: { message: string; datasetId?: string; resourceIds: string[] }) {
  if (!workspace.selected || startingWorkflow.value) return
  startingWorkflow.value = true
  try {
    const session = await chat.ensureSession(workspace.selected.id, payload.message)
    const result = await request<{ workflow_id: string; status: string; route?: Record<string, unknown> }>(`/api/projects/${workspace.selected.id}/workflows/research`, {
      method: 'POST',
      body: JSON.stringify({ message: payload.message, session_id: session.id, dataset_id: payload.datasetId || null, resource_ids: payload.resourceIds }),
    })
    await chat.openSession(workspace.selected.id, session)
    review.applyWorkflow({ id: result.workflow_id, status: result.status, route: result.route || {} })
    activePanel.value = 'review'; workspace.historyOpen = false; review.isOpen = true
    review.activeTab = result.status === 'awaiting_confirmation' ? 'overview' : 'workflow'
    workspace.notice = result.status === 'awaiting_confirmation' ? '研究工作流已生成可审阅方案，等待你的研究者决定。' : '研究工作流已完成，可在审阅面板查看过程与制品。'
    showStarter.value = false
  } catch (error) {
    workspace.notice = error instanceof Error ? error.message : '无法发起研究工作流'
  } finally { startingWorkflow.value = false }
}
</script>

<template>
  <aside :class="['research-review-dock', { open: isOpen, 'history-active': activePanel === 'history' }]" aria-label="研究审阅与历史会话">
    <nav class="right-sidebar-rail" aria-label="右侧工作区"><button type="button" :class="['review-rail', { active: activePanel === 'review' && isOpen }]" :aria-label="activePanel === 'review' && isOpen ? '收起研究审阅面板' : '展开研究审阅面板'" title="研究审阅" @click="activePanel === 'review' && isOpen ? applyPanel('collapse') : applyPanel('review')"><AppIcon name="workflow" :size="20" :variant="activePanel === 'review' && isOpen ? 'bulk' : 'linear'" /><span v-if="reviewState.pendingHitl" class="review-rail-badge"></span></button><button type="button" :class="['review-rail', { active: activePanel === 'history' && isOpen }]" :aria-label="activePanel === 'history' && isOpen ? '收起历史会话' : '展开历史会话'" title="历史会话" @click="activePanel === 'history' && isOpen ? applyPanel('collapse') : applyPanel('history')"><AppIcon name="history" :size="20" /></button></nav>
    <section class="review-dock-content">
      <HistorySidebar v-if="activePanel === 'history'" @close="applyPanel('collapse')" />
      <template v-else>
      <header class="review-dock-header"><div><span class="panel-eyebrow">RESEARCH DOSSIER</span><h2>研究审阅</h2><p><i :class="{ running: activeStage?.status === 'running', warning: reviewState.pendingHitl }"></i>{{ statusText }}<template v-if="reviewState.workflowId"> · {{ reviewState.workflowId.slice(-8) }}</template></p></div><button type="button" class="review-icon-button" aria-label="收起研究审阅面板" @click="applyPanel('collapse')"><AppIcon name="collapse" :size="18" /></button></header>
      <nav class="review-tabs" aria-label="研究审阅标签"><button v-for="tab in tabs" :key="tab.id" :class="{ active: activeTab === tab.id }" type="button" @click="open(tab.id)"><AppIcon :name="tab.icon" :size="17" /><span>{{ tab.label }}</span></button></nav>
      <div class="review-dock-scroll">
        <div v-if="loading" class="review-loading"><span></span>正在恢复可审阅状态…</div>
        <ReviewOverview v-else-if="activeTab === 'overview'" :review="reviewState" :completed-count="review.completedCount" :active-stage="activeStage" @start-workflow="showStarter = true" @open-workflow="selectWorkflow" @open-hitl="showHitl = true" @open-artifacts="open('artifacts')" @open-evidence="open('evidence')" />
        <WorkflowTimeline v-else-if="activeTab === 'workflow'" :stages="review.stageList" @select="selectWorkflow" />
        <ArtifactVersionPanel v-else-if="activeTab === 'artifacts'" :artifacts="reviewState.artifacts" />
        <RagTracePanel v-else-if="activeTab === 'evidence'" class="review-evidence-panel" @open-source="emit('openSource', $event)" />
        <TraceTimeline v-else :trace="reviewState.trace" />
      </div>
      </template>
    </section>
  </aside>
  <HitlReviewDrawer v-if="showHitl && reviewState.pendingHitl" :pending="reviewState.pendingHitl" @close="showHitl = false" @open-plan="openPlan" />
  <WorkflowStarterDialog v-if="showStarter" :resources="workspace.resources" :datasets="workspace.datasets" :busy="startingWorkflow" @close="showStarter = false" @start="startWorkflow" />
</template>
