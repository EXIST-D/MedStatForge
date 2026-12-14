<script setup lang="ts">
import SheetDialog from '../SheetDialog.vue'
import { computed, onMounted, ref } from 'vue'
import { request } from '@/utils/api'
import AppIcon from '@/components/AppIcon.vue'
import { buildConfirmationPayload, type ReviewAcknowledgements } from '@/components/results/deliveryModel'
import type { Plan } from '@/types/workspace'

const props = defineProps<{ projectId: string; plan: Plan }>()
const emit = defineEmits<{ close: []; confirmed: [plan: Plan] }>()

type ReviewPacket = {
  status: 'ready_for_researcher_review' | 'needs_revision'
  review_packet_hash: string
  plan_hash: string
  research_question: string
  data_scope: {
    dataset_name?: string
    dataset_sha256?: string
    rows?: number
    columns?: number
    variables?: Array<{ name: string; semantic_type?: string | null; missing_rate?: number }>
  }
  methods: {
    summary?: string
    executable_modules?: string[]
    analysis_plan?: { analysis_steps?: Array<{ method?: string; purpose?: string }> }
  }
  risks: { validation_errors?: string[]; warnings?: string[]; critical_decisions?: string[] }
}

const packet = ref<ReviewPacket | null>(null)
const error = ref('')
const loading = ref(true)
const saving = ref(false)
const reviewer = ref('local-researcher')
const comment = ref('')
const checks = ref<ReviewAcknowledgements>({ data_scope: false, methods: false, risks: false })
const canConfirm = computed(
  () =>
    packet.value?.status === 'ready_for_researcher_review' &&
    checks.value.data_scope &&
    checks.value.methods &&
    checks.value.risks &&
    !!reviewer.value.trim(),
)

async function load() {
  loading.value = true
  error.value = ''
  try {
    packet.value = await request<ReviewPacket>(
      `/api/projects/${props.projectId}/plans/${props.plan.id}/review-packet`,
    )
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '无法加载研究审阅包'
  } finally {
    loading.value = false
  }
}
async function confirm() {
  if (!packet.value || saving.value || !canConfirm.value) return
  saving.value = true
  error.value = ''
  try {
    const payload = buildConfirmationPayload({
      reviewedBy: reviewer.value,
      reviewPacketHash: packet.value.review_packet_hash,
      acknowledgements: checks.value,
      comment: comment.value,
    })
    const plan = await request<Plan>(
      `/api/projects/${props.projectId}/plans/${props.plan.id}/confirmations`,
      { method: 'POST', body: JSON.stringify(payload) },
    )
    emit('confirmed', plan)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '确认方案失败'
  } finally {
    saving.value = false
  }
}
onMounted(load)
</script>

<template>
  <SheetDialog
    class="researcher-review-dialog"
    title="确认研究执行方案"
    :busy="saving"
    @close="emit('close')"
  >
    <p>本次确认将绑定审阅包与方案哈希。修改方案后需重新确认。</p>
    <div v-if="loading" class="review-loading"><span></span>正在生成不含原始数据的审阅材料…</div>
    <p v-else-if="error && !packet" class="delivery-error">{{ error }}</p>
    <div v-else-if="packet" class="researcher-review-body">
      <p v-if="error" class="delivery-error">{{ error }}</p>
      <article class="review-packet-question">
        <span>研究问题</span><strong>{{ packet.research_question }}</strong
        ><small>方案哈希：{{ packet.plan_hash.slice(0, 12) }}…</small>
      </article>
      <section class="review-packet-section">
        <div class="review-packet-heading">
          <AppIcon name="data" :size="18" />
          <div>
            <h3>数据范围</h3>
            <p>
              {{ packet.data_scope.dataset_name || '未关联数据集' }} · {{ packet.data_scope.rows ?? '—' }} 行
              · {{ packet.data_scope.columns ?? '—' }} 列
            </p>
          </div>
        </div>
        <div class="review-variable-list">
          <span v-for="variable in packet.data_scope.variables?.slice(0, 12) || []" :key="variable.name"
            >{{ variable.name
            }}<small v-if="variable.missing_rate"
              >缺失 {{ Math.round(variable.missing_rate * 100) }}%</small
            ></span
          >
        </div>
        <label class="review-ack"
          ><input v-model="checks.data_scope" type="checkbox" /><span
            >我已确认数据集、样本范围及变量含义适用于本次研究。</span
          ></label
        >
      </section>
      <section class="review-packet-section">
        <div class="review-packet-heading">
          <AppIcon name="methodology" :size="18" />
          <div>
            <h3>方法与参数</h3>
            <p>{{ packet.methods.summary || '方法摘要待生成' }}</p>
          </div>
        </div>
        <ul>
          <li
            v-for="step in packet.methods.analysis_plan?.analysis_steps || []"
            :key="`${step.method}-${step.purpose}`"
          >
            <strong>{{ step.method || '待确定方法' }}</strong
            ><span>{{ step.purpose || '执行已确认分析步骤' }}</span>
          </li>
        </ul>
        <label class="review-ack"
          ><input v-model="checks.methods" type="checkbox" /><span
            >我已确认方法选择、参数和输出边界；系统不会将其视为唯一适用方法。</span
          ></label
        >
      </section>
      <section class="review-packet-section risks">
        <div class="review-packet-heading">
          <AppIcon name="warning" :size="18" />
          <div>
            <h3>风险、限制与待决定事项</h3>
            <p>
              {{
                packet.status === 'ready_for_researcher_review'
                  ? '确定性校验通过，仍请审阅以下限制。'
                  : '存在阻止执行的问题，请返回方案修订。'
              }}
            </p>
          </div>
        </div>
        <ul>
          <li
            v-for="item in [
              ...(packet.risks.validation_errors || []),
              ...(packet.risks.warnings || []),
              ...(packet.risks.critical_decisions || []),
            ]"
            :key="item"
          >
            {{ item }}
          </li>
          <li
            v-if="
              !(
                packet.risks.validation_errors?.length ||
                packet.risks.warnings?.length ||
                packet.risks.critical_decisions?.length
              )
            "
          >
            未发现额外结构化风险项；统计关联不能自动解释为因果效应。
          </li>
        </ul>
        <label class="review-ack"
          ><input v-model="checks.risks" type="checkbox" /><span
            >我已阅读风险、限制和待决定事项，并确认进入本地统计执行。</span
          ></label
        >
      </section>
      <label class="reviewer-field"
        >审阅人<input v-model="reviewer" maxlength="120" autocomplete="name" /></label
      ><label class="reviewer-field"
        >审阅说明（可选）<textarea
          v-model="comment"
          rows="3"
          maxlength="2000"
          placeholder="记录研究范围、参数选择或修改理由"
        ></textarea>
      </label>
    </div>
    <footer>
      <button type="button" class="review-secondary-button" :disabled="saving" @click="emit('close')">
        返回修订</button
      ><button type="button" class="review-primary-button" :disabled="!canConfirm || saving" @click="confirm">
        <AppIcon name="validation" :size="17" />{{ saving ? '正在锁定方案…' : '确认审阅并提交执行' }}
      </button>
    </footer>
  </SheetDialog>
</template>
