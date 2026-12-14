<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref } from 'vue'
import { useWorkspaceStore } from '@/stores/workspace'
import AppIcon from '@/components/AppIcon.vue'
const props = defineProps<{ disabled?: boolean; pendingPrompt?: string }>()
const emit = defineEmits<{ send: [text: string]; workflow: [text: string] }>()
const workspace = useWorkspaceStore()
const text = ref('')
const textarea = ref<HTMLTextAreaElement>()
const root = ref<HTMLElement>()
const menu = ref<'add' | 'mode' | null>(null)
const workflow = ref(false)
function resize() {
  const target = textarea.value
  if (!target) return
  target.style.height = 'auto'
  target.style.height = Math.min(target.scrollHeight, 160) + 'px'
}
function fill(value: string) {
  text.value = value
  nextTick(() => {
    resize()
    textarea.value?.focus()
    textarea.value?.setSelectionRange(value.length, value.length)
  })
}
function clear() {
  text.value = ''
  workflow.value = false
  menu.value = null
  nextTick(resize)
}
defineExpose({ fill, clear })
function submit() {
  if (props.disabled) return
  menu.value = null
  if (workflow.value) {
    emit('workflow', text.value.trim())
  } else if (text.value.trim()) {
    emit('send', text.value.trim())
    clear()
  }
}
function keydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault()
    submit()
  }
}
function outside(event: Event) {
  if (!root.value?.contains(event.target as Node)) menu.value = null
}
function go(page: 'knowledge' | 'data') {
  menu.value = null
  workspace.showUpload = page === 'knowledge'
  workspace.active = page
}
onMounted(() => document.addEventListener('pointerdown', outside))
onUnmounted(() => document.removeEventListener('pointerdown', outside))
function closeMenu(event: KeyboardEvent) {
  if (menu.value) event.stopPropagation()
  menu.value = null
}
function setMode(useWorkflow: boolean) {
  workflow.value = useWorkflow
  menu.value = null
}
</script>
<template>
  <div ref="root" class="composer-wrap" @keydown.esc="closeMenu">
    <p v-if="pendingPrompt" class="hitl-panel"><AppIcon name="warning" :size="17" />{{ pendingPrompt }}</p>
    <form class="composer" @submit.prevent="submit">
      <textarea
        ref="textarea"
        v-model="text"
        rows="2"
        :disabled="disabled"
        aria-label="研究问题"
        :placeholder="
          pendingPrompt
            ? '补充研究信息…'
            : workflow
              ? '描述你的研究目标…'
              : '输入研究问题，或描述你的分析需求…'
        "
        @keydown="keydown"
        @focus="menu = null"
        @input="resize"
      ></textarea>
      <div class="composer-bar">
        <div class="popover-anchor">
          <button
            class="add-button"
            type="button"
            :aria-expanded="menu === 'add'"
            title="添加项目资料"
            aria-label="添加项目资料"
            @click="menu = menu === 'add' ? null : 'add'"
          >
            <AppIcon name="add" :size="20" />
          </button>
          <div v-if="menu === 'add'" class="popover">
            <button type="button" @click="go('knowledge')">
              <AppIcon name="knowledge" :size="17" />上传知识资料
            </button>
            <button type="button" @click="go('data')"><AppIcon name="data" :size="17" />管理研究数据</button>
          </div>
        </div>
        <div class="popover-anchor">
          <button
            class="mode-select"
            aria-label="选择研究模式"
            :aria-expanded="menu === 'mode'"
            :disabled="disabled || !!pendingPrompt"
            type="button"
            @click="menu = menu === 'mode' ? null : 'mode'"
          >
            <AppIcon :name="workflow ? 'workflow' : 'spark'" :size="17" />{{
              workflow ? '研究流程' : '智能对话'
            }}<AppIcon name="down" :size="14" />
          </button>
          <div v-if="menu === 'mode'" class="popover">
            <button type="button" @click="setMode(false)">
              <AppIcon name="spark" :size="17" />智能对话<AppIcon v-if="!workflow" name="check" :size="15" />
            </button>
            <button type="button" @click="setMode(true)">
              <AppIcon name="workflow" :size="17" />研究流程<AppIcon
                v-if="workflow"
                name="check"
                :size="15"
              />
            </button>
          </div>
        </div>
        <button
          class="send-button"
          type="submit"
          :aria-label="workflow ? '配置研究流程' : '发送'"
          :title="workflow ? '配置研究流程' : '发送 (Enter)'"
          :disabled="disabled || (!workflow && !text.trim())"
        >
          <AppIcon
            :name="disabled ? 'running' : workflow ? 'arrow' : 'send'"
            :class="{ spin: disabled }"
            :size="22"
          />
        </button>
      </div>
    </form>
  </div>
</template>
