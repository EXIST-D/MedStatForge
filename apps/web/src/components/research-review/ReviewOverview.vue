<script setup lang="ts">
import AppIcon from '@/components/AppIcon.vue'
import type { ResearchReviewState, ReviewStage } from '@/types/research-review'

defineProps<{
  review: ResearchReviewState
  completedCount: number
  total: number
  activeStage?: ReviewStage
}>()
const emit = defineEmits<{
  startWorkflow: []
  openWorkflow: []
  openHitl: []
  openArtifacts: []
  openEvidence: []
}>()
</script>

<template>
  <section class="review-overview">
    <div v-if="!review.workflowId && !review.pendingHitl" class="review-empty">
      <AppIcon name="workflow" :size="32" />
      <h3>开始一项研究</h3>
      <p>关联文献和数据集，逐步审阅研究方案与证据。</p>
      <button class="primary" @click="emit('startWorkflow')">发起研究流程</button>
    </div>
    <article v-else class="review-hero-card">
      <h3>{{ activeStage?.title || review.routeLabel || '研究进度' }}</h3>
      <p>{{ activeStage?.detail || activeStage?.description }}</p>
      <progress :value="completedCount" :max="total" aria-label="研究进度"></progress>
      <div class="section-heading">
        <small>已完成 {{ completedCount }} / {{ total }} 个阶段</small
        ><button class="text-action" @click="emit('openWorkflow')">查看流程</button>
      </div>
    </article>
    <article v-if="review.pendingHitl" class="review-attention-card">
      <span><AppIcon name="warning" :size="19" /></span>
      <div>
        <strong>需要你的审阅</strong>
        <p>{{ review.pendingHitl.prompt || '研究工作流已暂停，等待你的决定。' }}</p>
      </div>
      <button type="button" @click="emit('openHitl')">处理</button>
    </article>

    <div v-if="review.workflowId || review.artifacts.length" class="review-shortcuts">
      <button type="button" @click="emit('openArtifacts')">
        <AppIcon name="version" :size="18" /><span
          ><strong>研究产物</strong><small>版本、哈希与变更</small></span
        >
      </button>
      <button type="button" @click="emit('openEvidence')">
        <AppIcon name="evidence" :size="18" /><span
          ><strong>证据来源</strong><small>引用与知识库跳转</small></span
        >
      </button>
    </div>
  </section>
</template>
