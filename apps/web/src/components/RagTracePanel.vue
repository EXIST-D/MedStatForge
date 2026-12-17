<script setup lang="ts">
import { sourcePosition } from '@/utils/evidence'
import { computed } from 'vue'
import { useChatStore } from '@/stores/chat'
import AppIcon from '@/components/AppIcon.vue'
const emit = defineEmits<{ openSource: [resourceId: string] }>()
const chat = useChatStore()
const latest = computed(() => [...chat.messages].reverse().find((item) => item.role === 'assistant'))
const trace = computed(() => chat.ragTrace || latest.value?.metadata?.rag_trace || null)
const steps = computed(() => latest.value?.ragSteps || [])
const sources = computed<any[]>(() => latest.value?.metadata?.sources || trace.value?.retrieved_chunks || [])
const confidence = computed(() =>
  trace.value?.evidence_confidence == null
    ? null
    : Math.round(
        Number(trace.value.evidence_confidence) <= 1
          ? Number(trace.value.evidence_confidence) * 100
          : Number(trace.value.evidence_confidence),
      ),
)
function open(source: any) {
  if (source.resource_id) emit('openSource', source.resource_id)
}
</script>
<template>
  <aside class="knowledge-context">
    <div class="context-header">
      <div><h2>知识脉络</h2></div>
      <span :class="['context-status', { running: chat.streaming }]"
        ><AppIcon :name="chat.streaming ? 'running' : latest ? 'success' : 'pending'" :size="13" />{{
          chat.streaming ? '运行中' : latest ? '已完成' : '待命'
        }}</span
      >
    </div>
    <div v-if="!latest && !chat.streaming" class="context-empty">
      <span class="context-empty-icon"><AppIcon name="evidence" :size="22" /></span>
      <h3>等待一次提问</h3>
      <p>检索步骤、证据置信度和引用来源会实时出现在这里。</p>
    </div>
    <template v-else
      ><section class="context-card run-card">
        <div class="context-card-heading">
          <div>
            <strong>检索过程</strong><small>{{ (chat.activeSession?.id || 'local').slice(-8) }}</small>
          </div>
        </div>
        <div class="run-timeline">
          <div v-for="(step, index) in steps.slice(-7)" :key="index" class="run-step">
            <span
              :class="['run-step-dot', { active: chat.streaming && index === steps.slice(-7).length - 1 }]"
              ><AppIcon
                :name="chat.streaming && index === steps.slice(-7).length - 1 ? 'running' : 'success'"
                :size="12" /></span
            ><span class="run-step-copy"
              ><strong>{{ step.label }}</strong
              ><small v-if="step.detail">{{ step.detail }}</small></span
            ><time v-if="step.elapsed_ms != null">{{ (step.elapsed_ms / 1000).toFixed(1) }}s</time>
          </div>
        </div>
      </section>
      <section class="context-card confidence-card">
        <div class="confidence-ring" :style="{ '--confidence': `${confidence || 0}%` }">
          <strong>{{ confidence == null ? '—' : `${confidence}%` }}</strong>
        </div>
        <div>
          <strong>证据置信度</strong>
          <p>
            {{
              confidence == null
                ? sources.length
                  ? '已找到引用来源，等待证据评分。'
                  : '正在等待可引用证据。'
                : confidence >= 70
                  ? '来源相关性较高，建议同时查看原始引用。'
                  : '证据支撑有限，请核验原始引用。'
            }}
          </p>
        </div>
      </section>
      <div class="context-section-heading">
        <strong>引用来源</strong><span>{{ sources.length }} 个片段</span>
      </div>
      <div class="context-sources">
        <button
          v-for="(source, index) in sources.slice(0, 8)"
          :key="index"
          type="button"
          class="context-source-card"
          @click="open(source)"
        >
          <span class="context-file-icon"><AppIcon name="document" :size="17" /></span
          ><span class="context-source-copy"
            ><strong>{{ source.filename || '知识库片段' }}</strong
            ><small
              >{{ sourcePosition(source) }}RRF #{{
                source.rrf_rank || index + 1
              }}</small
            ></span
          ><span class="context-source-score">{{
            source.rerank_score == null ? '—' : Number(source.rerank_score).toFixed(2)
          }}</span>
        </button>
      </div></template
    >
  </aside>
</template>
