<script setup lang="ts">
import { ref } from 'vue'
const props = defineProps<{ disabled?: boolean; pendingPrompt?: string }>()
const emit = defineEmits<{ send: [text: string]; createPlan: [text: string] }>()
const text = ref('')
function submit() { if (!text.value.trim() || props.disabled) return; emit('send', text.value); text.value = '' }
</script>

<template>
  <div class="chat-composer"><p v-if="pendingPrompt" class="hitl-inline">需要补充：{{ pendingPrompt }}</p><textarea v-model="text" rows="3" :disabled="disabled" placeholder="描述研究问题、数据和希望参考的方法；助手会按需检索知识库。" @keydown.enter.exact.prevent="submit"></textarea><div class="composer-actions"><span>Enter 发送 · Shift + Enter 换行</span><button type="button" class="secondary" :disabled="disabled || !text.trim()" @click="emit('createPlan', text)">生成方案草案</button><button type="button" :disabled="disabled || !text.trim()" @click="submit">{{ disabled ? '正在处理…' : '发送' }} <b>↑</b></button></div></div>
</template>
