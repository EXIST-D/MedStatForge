<script setup lang="ts">
import SheetDialog from '../SheetDialog.vue'
import { ref } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import { useWorkspaceStore } from '@/stores/workspace'
import { useResearchReviewStore } from '@/stores/researchReview'
import type { PendingReview } from '@/types/research-review'

const props = defineProps<{ pending: PendingReview }>()
const emit = defineEmits<{ close: []; openPlan: [] }>()
const workspace = useWorkspaceStore()
const review = useResearchReviewStore()
const failure = ref('')
const comment = ref('')
const choice = ref('')
const busy = ref(false)
async function decide(decision: 'approve' | 'revise' | 'cancel') {
  if (!workspace.selected) return
  busy.value = true
  failure.value = ''
  try {
    await review.resume(
      workspace.selected.id,
      decision,
      [choice.value, comment.value].filter(Boolean).join('\n'),
    )
    workspace.notice =
      decision === 'approve'
        ? '研究工作流已恢复；统计执行仍需在「运行与审阅」单独确认。'
        : decision === 'revise'
          ? '已提交修订意见，工作流将按新范围继续。'
          : '研究工作流已取消，未创建执行任务。'
    void workspace.refreshCurrentProject().catch(() => {
      workspace.notice = '请刷新项目查看最新方案'
    })
    if (decision === 'approve' && props.pending.kind.includes('plan')) emit('openPlan')
    emit('close')
  } catch (error) {
    failure.value = error instanceof Error ? error.message : '恢复工作流失败'
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <SheetDialog class="hitl-drawer" title="需要你的决定" :busy="busy" @close="emit('close')"
    ><p class="hitl-intro">{{ pending.prompt || '研究工作流已暂停，等待你的审阅。' }}</p>
    <fieldset v-if="pending.options?.length" class="hitl-options">
      <legend>请选择研究范围</legend>
      <label v-for="option in pending.options" :key="option.value"
        ><input v-model="choice" type="radio" :value="option.value" /><span
          ><strong>{{ option.label }}</strong
          ><small v-if="option.description">{{ option.description }}</small></span
        ></label
      >
    </fieldset>
    <label class="hitl-comment"
      >补充说明<textarea
        v-model="comment"
        rows="4"
        placeholder="可选：记录修改理由或需要补充的信息"
      ></textarea>
    </label>
    <div class="hitl-safety">
      <AppIcon name="validation" :size="17" /><span
        >此操作只恢复或修订研究工作流；不会直接启动医学统计执行。</span
      >
    </div>
    <p v-if="failure" role="alert">{{ failure }}</p>
    <footer>
      <button type="button" class="review-secondary-button" :disabled="busy" @click="decide('cancel')">
        取消工作流</button
      ><button type="button" class="review-secondary-button" :disabled="busy" @click="decide('revise')">
        返回修订</button
      ><button type="button" class="review-primary-button" :disabled="busy" @click="decide('approve')">
        {{ busy ? '正在保存…' : '保存并恢复工作流' }}
      </button>
    </footer></SheetDialog
  >
</template>
