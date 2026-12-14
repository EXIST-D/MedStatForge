<script setup lang="ts">
import { ref } from 'vue'
import { storeToRefs } from 'pinia'
import { request } from '@/utils/api'
import { useWorkspaceStore } from '@/stores/workspace'
import type { Plan } from '@/types/workspace'
import AppIcon from '@/components/AppIcon.vue'
import ResearcherReviewDialog from '@/components/plans/ResearcherReviewDialog.vue'

const workspace = useWorkspaceStore()
const { plans, runs, selected } = storeToRefs(workspace)
const busy = ref('')
const reviewing = ref<Plan | null>(null)
const states: Record<string, string> = {
  queued: '排队中',
  running: '进行中',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
  pending: '待处理',
}
async function refresh() {
  busy.value = 'refresh'
  try {
    await workspace.refreshCurrentProject()
  } catch {
    workspace.notice = '无法刷新运行记录'
  } finally {
    busy.value = ''
  }
}

async function recommend(plan: Plan) {
  try {
    busy.value = plan.id
    await request(`/api/plans/${plan.id}/recommend`, { method: 'POST' })
    await workspace.refreshCurrentProject()
    workspace.notice = '已提交数据盘点与方法建议任务。'
  } catch (error) {
    workspace.notice = error instanceof Error ? error.message : '任务提交失败'
  } finally {
    busy.value = ''
  }
}
async function submitConfirmed(plan: Plan) {
  // Confirmation already succeeded. Dismiss it before queueing to prevent a second submission.
  reviewing.value = null
  const projectId = selected.value?.id
  try {
    busy.value = plan.id
    await request(`/api/plans/${plan.id}/runs`, { method: 'POST' })
    if (selected.value?.id === projectId) workspace.notice = '审阅记录已锁定，统计任务已提交。'
  } catch (error) {
    if (selected.value?.id === projectId)
      workspace.notice = '方案已确认，请刷新核对任务状态。' + (error instanceof Error ? error.message : '')
  } finally {
    if (selected.value?.id === projectId) await refresh()
    busy.value = ''
  }
}
function openResult(id: string) {
  workspace.resultId = id
  workspace.active = 'results'
}
</script>

<template>
  <section class="content-workspace">
    <div class="page-actions">
      <button class="secondary" :disabled="!!busy" @click="refresh">
        <AppIcon name="refresh" :class="{ spin: busy === 'refresh' }" :size="16" />刷新
      </button>
    </div>
    <div v-if="!plans.length && !runs.length" class="plan-prerequisite">
      <AppIcon name="review" :size="34" />
      <h3>暂无可审阅的方案</h3>
      <p>创建统计方案后，在这里核对方法、风险与数据范围。</p>
      <button class="primary" @click="workspace.active = 'plan'">
        前往统计方案<AppIcon name="arrow" :size="16" />
      </button>
    </div>
    <section v-if="plans.length" class="run-actions">
      <h3>研究方案</h3>
      <article v-for="plan in plans" :key="plan.id">
        <div>
          <strong>{{ plan.research_question }}</strong
          ><small
            >{{ plan.id.slice(0, 8) }} ·
            <AppIcon :name="plan.status === 'confirmed' ? 'success' : 'review'" :size="14" />{{
              plan.status === 'confirmed' ? '已锁定确认' : '待研究者审阅'
            }}</small
          >
        </div>
        <div v-if="plan.status !== 'confirmed'" class="run-action-buttons">
          <button type="button" class="secondary" :disabled="!!busy" @click="recommend(plan)">
            <AppIcon name="dataExplorer" :size="16" />盘点并建议</button
          ><button type="button" :disabled="!!busy" @click="reviewing = plan">
            <AppIcon name="review" :size="16" />审阅方案
          </button>
        </div>
      </article>
    </section>
    <section v-if="runs.length" class="run-history">
      <h3>运行记录</h3>
      <article v-for="run in runs" :key="run.id" class="run-row">
        <span :class="['run-dot', run.status]"></span>
        <div>
          <strong>{{ run.job_type === 'recommend' ? '方法建议' : '统计执行' }}</strong>
          <p>{{ run.message.length > 180 ? `${run.message.slice(0, 180)}…` : run.message }}</p>
          <small
            >{{ run.id.slice(0, 8) }} · {{ run.created_at?.replace('T', ' ').slice(0, 16) }} ·
            {{ run.artifacts?.length || 0 }} 个审计产物</small
          >
        </div>
        <div class="run-row-state">
          <b>{{ states[run.status] || run.status }}</b
          ><button
            v-if="run.status === 'completed' && run.job_type === 'execute'"
            type="button"
            class="text-action"
            @click="openResult(run.id)"
          >
            查看结果
          </button>
        </div>
      </article>
    </section>
  </section>
  <ResearcherReviewDialog
    v-if="reviewing && selected"
    :project-id="selected.id"
    :plan="reviewing"
    @close="reviewing = null"
    @confirmed="submitConfirmed"
  />
</template>
