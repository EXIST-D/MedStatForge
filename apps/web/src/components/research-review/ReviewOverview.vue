<script setup lang="ts">
import AppIcon from '@/components/AppIcon.vue'
import type { ResearchReviewState, ReviewStage } from '@/types/research-review'

defineProps<{ review: ResearchReviewState; completedCount: number; activeStage?: ReviewStage }>()
const emit = defineEmits<{ startWorkflow: []; openWorkflow: []; openHitl: []; openArtifacts: []; openEvidence: [] }>()
</script>

<template>
  <section class="review-overview">
    <article class="review-hero-card">
      <span class="review-hero-icon"><AppIcon name="workflow" :size="22" variant="bulk" /></span>
      <div><span class="panel-eyebrow">CURRENT RESEARCH TASK</span><h3>{{ activeStage?.title || review.routeLabel || '等待研究任务' }}</h3><p>{{ activeStage?.detail || activeStage?.description || '复杂研究任务启动后，流程、证据和制品会在这里可审阅地呈现。' }}</p></div>
      <button type="button" class="review-text-button" @click="review.workflowId ? emit('openWorkflow') : emit('startWorkflow')">{{ review.workflowId ? '查看流程' : '发起流程' }}</button>
    </article>

    <div class="review-kpi-grid">
      <article><span>工作流</span><strong>{{ completedCount }}/11</strong><small>阶段已完成</small></article>
      <article><span>研究制品</span><strong>{{ review.artifacts.length }}</strong><small>结构化版本</small></article>
      <article><span>审阅状态</span><strong :class="{ warning: review.pendingHitl }">{{ review.pendingHitl ? '待处理' : '正常' }}</strong><small>{{ review.pendingHitl ? '需要研究者决定' : '尚未进入执行确认' }}</small></article>
    </div>

    <article v-if="review.pendingHitl" class="review-attention-card">
      <span><AppIcon name="warning" :size="19" /></span>
      <div><strong>需要你的审阅</strong><p>{{ review.pendingHitl.prompt || '研究工作流已暂停，等待你的决定。' }}</p></div>
      <button type="button" @click="emit('openHitl')">处理</button>
    </article>

    <article v-if="!review.workflowId" class="review-start-card">
      <span><AppIcon name="route" :size="19" /></span>
      <div><strong>让 Forge 编排一项研究任务</strong><p>选择项目文献与数据集后，按阶段生成可审阅的研究制品。</p></div>
      <button type="button" @click="emit('startWorkflow')">开始</button>
    </article>

    <div class="review-shortcuts">
      <button type="button" @click="emit('openArtifacts')"><AppIcon name="version" :size="18" /><span><strong>研究制品</strong><small>版本、哈希与变更</small></span></button>
      <button type="button" @click="emit('openEvidence')"><AppIcon name="evidence" :size="18" /><span><strong>证据来源</strong><small>引用与知识库跳转</small></span></button>
    </div>
  </section>
</template>
