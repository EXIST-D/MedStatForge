<script setup lang="ts">
import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useChatStore } from '@/stores/chat'
import { useWorkspaceStore } from '@/stores/workspace'
import { useResearchReviewStore } from '@/stores/researchReview'
import AppIcon from '@/components/AppIcon.vue'
import RagTracePanel from '@/components/RagTracePanel.vue'
import ReviewOverview from './ReviewOverview.vue'
import WorkflowTimeline from './WorkflowTimeline.vue'
import ArtifactVersionPanel from './ArtifactVersionPanel.vue'
import TraceTimeline from './TraceTimeline.vue'
import HitlReviewDrawer from './HitlReviewDrawer.vue'
import type { ReviewTab } from '@/types/research-review'

const emit = defineEmits<{ openSource: [resourceId: string] }>()
const workspace = useWorkspaceStore(); const chat = useChatStore(); const review = useResearchReviewStore()
const { review: reviewState, isOpen, activeTab, loading } = storeToRefs(review)
const showHitl = ref(false)
const tabs: Array<{ id: ReviewTab; label: string; icon: any }> = [
  { id: 'overview', label: '概览', icon: 'workflow' }, { id: 'workflow', label: '流程', icon: 'route' },
  { id: 'artifacts', label: '制品', icon: 'version' }, { id: 'evidence', label: '证据', icon: 'evidence' },
  { id: 'trace', label: '追踪', icon: 'trace' },
]
const activeStage = computed(() => review.activeStage)
const statusText = computed(() => reviewState.value.pendingHitl ? '等待审阅' : activeStage.value?.status === 'running' ? '正在运行' : reviewState.value.workflowId ? '已同步' : '待命')
function open(tab: ReviewTab) { review.activeTab = tab; review.isOpen = true }
function openPlan() { workspace.active = 'plan'; review.isOpen = false }
function selectWorkflow() { open('workflow') }
</script>

<template>
  <aside :class="['research-review-dock', { open: isOpen }]" aria-label="研究过程审阅">
    <button type="button" class="review-rail" :aria-label="isOpen ? '收起研究审阅面板' : '展开研究审阅面板'" @click="isOpen = !isOpen"><AppIcon name="workflow" :size="20" :variant="isOpen ? 'bulk' : 'linear'" /><span v-if="reviewState.pendingHitl" class="review-rail-badge"></span></button>
    <section class="review-dock-content">
      <header class="review-dock-header"><div><span class="panel-eyebrow">RESEARCH DOSSIER</span><h2>研究审阅</h2><p><i :class="{ running: activeStage?.status === 'running', warning: reviewState.pendingHitl }"></i>{{ statusText }}<template v-if="reviewState.workflowId"> · {{ reviewState.workflowId.slice(-8) }}</template></p></div><button type="button" class="review-icon-button" aria-label="收起研究审阅面板" @click="isOpen = false"><AppIcon name="collapse" :size="18" /></button></header>
      <nav class="review-tabs" aria-label="研究审阅标签"><button v-for="tab in tabs" :key="tab.id" :class="{ active: activeTab === tab.id }" type="button" @click="open(tab.id)"><AppIcon :name="tab.icon" :size="17" /><span>{{ tab.label }}</span></button></nav>
      <div class="review-dock-scroll">
        <div v-if="loading" class="review-loading"><span></span>正在恢复可审阅状态…</div>
        <ReviewOverview v-else-if="activeTab === 'overview'" :review="reviewState" :completed-count="review.completedCount" :active-stage="activeStage" @open-workflow="selectWorkflow" @open-hitl="showHitl = true" @open-artifacts="open('artifacts')" @open-evidence="open('evidence')" />
        <WorkflowTimeline v-else-if="activeTab === 'workflow'" :stages="review.stageList" @select="selectWorkflow" />
        <ArtifactVersionPanel v-else-if="activeTab === 'artifacts'" :artifacts="reviewState.artifacts" />
        <RagTracePanel v-else-if="activeTab === 'evidence'" class="review-evidence-panel" @open-source="emit('openSource', $event)" />
        <TraceTimeline v-else :trace="reviewState.trace" />
      </div>
    </section>
  </aside>
  <HitlReviewDrawer v-if="showHitl && reviewState.pendingHitl" :pending="reviewState.pendingHitl" @close="showHitl = false" @open-plan="openPlan" />
</template>
