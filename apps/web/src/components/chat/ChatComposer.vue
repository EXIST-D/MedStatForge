<script setup lang="ts">
import { nextTick, ref } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
const props = defineProps<{ disabled?: boolean; pendingPrompt?: string }>()
const emit = defineEmits<{ send: [text: string]; createPlan: [text: string] }>()
const text = ref('')
const textarea = ref<HTMLTextAreaElement | null>(null)
const composing = ref(false)
function submit() { if (!text.value.trim() || props.disabled || composing.value) return; emit('send', text.value.trim()); text.value = ''; void nextTick(() => { if (textarea.value) textarea.value.style.height = 'auto' }) }
function keydown(event: KeyboardEvent) { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); submit() } }
function resize() { if (!textarea.value) return; textarea.value.style.height = 'auto'; textarea.value.style.height = `${Math.min(textarea.value.scrollHeight, 140)}px` }
</script>

<template>
  <div class="input-area-wrapper"><div v-if="pendingPrompt" class="hitl-panel"><AppIcon name="warning" :size="18" /><span><strong>需要你补充一下</strong>{{ pendingPrompt }}</span></div><div :class="['input-area', { 'hitl-active': pendingPrompt }]"><button class="attach-btn" type="button" title="当前版本暂不支持聊天附件" aria-label="聊天附件暂不可用" disabled><AppIcon name="attachment" :size="20" /></button><textarea ref="textarea" v-model="text" class="chat-input-textarea" :disabled="disabled" rows="1" placeholder="和 Forge 说点什么吧… (Shift + Enter 换行)" @keydown="keydown" @input="resize" @compositionstart="composing = true" @compositionend="composing = false"></textarea><button class="send-btn" type="button" :disabled="disabled || !text.trim()" :title="disabled ? '正在处理' : '发送'" @click="submit"><AppIcon name="send" :size="19" /></button></div><div class="input-footer"><span>AI 生成内容可能有误，重要结论请结合引用复核。</span><span><kbd>Enter</kbd> 发送 · <kbd>Shift</kbd> + <kbd>Enter</kbd> 换行</span></div></div>
</template>
