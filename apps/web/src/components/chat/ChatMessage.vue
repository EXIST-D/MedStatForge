<script setup lang="ts">
import { sourcePosition } from '@/utils/evidence'
import { nextTick, ref } from 'vue'
import type { ResearchMessage } from '@/types/workspace'
import MessageContent from './MessageContent.vue'
import ThinkingTrace from './ThinkingTrace.vue'
import AppIcon from '@/components/AppIcon.vue'
import { normalizeEvidenceExcerpt } from '@/utils/evidence'

const props = defineProps<{ message: ResearchMessage; messageIndex: number }>()
const emit = defineEmits<{ openSource: [resourceId: string] }>()
const sourcesOpen = ref(false)
const sources = () =>
  (props.message.metadata?.sources || props.message.metadata?.rag_trace?.retrieved_chunks || []) as any[]
function sourceName(source: any) {
  return source.filename || source.resource_name || source.name || '知识库片段'
}
function sourceLocation(source: any, index: number) {
  return `${sourcePosition(source)}RRF #${source.rrf_rank || index + 1}`
}
function sourceExcerpt(source: any) {
  return normalizeEvidenceExcerpt(source.text)
}
async function cite(_messageIndex: number, chunkIndex: number) {
  sourcesOpen.value = true
  await nextTick()
  document.getElementById(`evidence-${props.messageIndex}-${chunkIndex}`)?.scrollIntoView({
    behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
    block: 'center',
  })
}
</script>

<template>
  <article :class="['chat-message', message.role]">
    <div v-if="message.role === 'assistant'" class="assistant-identity">
      <img src="/favicon.svg" alt="" width="26" height="26" /><strong>MedStatForge</strong>
    </div>
    <div class="message-bubble">
      <ThinkingTrace
        v-if="message.role === 'assistant' && message.isThinking && !message.content"
        :message="message"
      />
      <template v-else>
        <MessageContent
          :text="message.content"
          :is-user="message.role === 'user'"
          :message-index="messageIndex"
          @cite-click="cite"
        />
        <details
          v-if="message.role === 'assistant' && sources().length"
          :open="sourcesOpen"
          @toggle="sourcesOpen = ($event.target as HTMLDetailsElement).open"
          class="references-details"
        >
          <summary>
            <span><AppIcon name="evidence" :size="16" />引用来源</span
            ><small>{{ sources().length }} 个证据片段</small>
          </summary>
          <ol class="references-list">
            <li
              v-for="(source, index) in sources()"
              :id="`evidence-${messageIndex}-${index + 1}`"
              :key="`${sourceName(source)}-${index}`"
            >
              <button
                type="button"
                :disabled="!source.resource_id"
                :aria-label="'打开资料 ' + sourceName(source)"
                @click="emit('openSource', source.resource_id)"
              >
                {{ index + 1 }}
              </button>
              <div>
                <strong>{{ sourceName(source) }}</strong
                ><small>{{ sourceLocation(source, index) }}</small>
                <p v-if="sourceExcerpt(source)" :title="sourceExcerpt(source)">{{ sourceExcerpt(source) }}</p>
              </div>
            </li>
          </ol>
        </details>
        <details v-if="message.role === 'assistant' && message.metadata?.rag_trace" class="reasoning-details">
          <summary>检索过程</summary>
          <div class="reasoning-content">
            <p>工具：{{ message.metadata.rag_trace.tool_used || 'search_knowledge_base' }}</p>
            <p>检索状态：{{ message.metadata.rag_trace.retrieval_status || 'answer' }}</p>
            <p>
              证据评分：相关性 {{ message.metadata.rag_trace.evidence_relevance || '—' }} / 可回答性
              {{ message.metadata.rag_trace.evidence_answerability || '—'
              }}<template v-if="message.metadata.rag_trace.evidence_confidence != null">
                / 置信度 {{ Number(message.metadata.rag_trace.evidence_confidence).toFixed(2) }}</template
              >
            </p>
            <p v-if="message.metadata.rag_trace.complexity">
              问题复杂度：{{
                message.metadata.rag_trace.complexity === 'complex'
                  ? '复杂 · 子问题并行检索'
                  : '简单 · 标准检索流程'
              }}
            </p>
            <ol v-if="message.metadata.rag_trace.sub_questions?.length">
              <li v-for="question in message.metadata.rag_trace.sub_questions" :key="question">
                {{ question }}
              </li>
            </ol>
          </div>
        </details>
      </template>
    </div>
  </article>
</template>
