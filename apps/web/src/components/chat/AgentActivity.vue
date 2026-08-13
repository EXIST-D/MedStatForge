<script setup lang="ts">
import type { AgentEvent } from '@/types/workspace'
defineProps<{ events: AgentEvent[]; streaming: boolean }>()
const labels: Record<string, string> = { tool_call: '工具调用', agent_step: '推理步骤', trace: '检索完成', hitl_request: '需要研究者补充' }
</script>

<template>
  <section v-if="events.length || streaming" class="agent-activity"><div class="activity-title"><span class="pulse"></span>研究助手过程</div><div class="activity-list"><span v-for="(event, index) in events.filter((x) => x.type !== 'token' && x.type !== 'content' && x.type !== 'done').slice(-6)" :key="`${event.type}-${index}`"><b>{{ labels[event.type] || event.type }}</b>{{ event.label || event.name || event.status || '已更新' }}</span><span v-if="streaming">正在生成可审阅回复…</span></div></section>
</template>
