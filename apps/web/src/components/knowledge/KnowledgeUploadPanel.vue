<script setup lang="ts">
import { computed, ref } from 'vue'
import { useKnowledgeStore } from '@/stores/knowledge'
import AppIcon from '@/components/AppIcon.vue'
defineProps<{ disabled?: boolean }>()
const emit = defineEmits<{ upload: [] }>()
const knowledge = useKnowledgeStore()
const input = ref<HTMLInputElement | null>(null)
const collapsed = ref(false)
const completed = computed(
  () => knowledge.activeJob?.steps.filter((step) => step.status === 'completed').length || 0,
)
const activeStep = computed(() => knowledge.activeJob?.steps.find((step) => step.status === 'running'))
function select(file?: File) {
  if (file && !knowledge.isUploading) {
    knowledge.selectFile(file)
    collapsed.value = false
  }
  if (input.value) input.value.value = ''
}
function drop(event: DragEvent) {
  select(event.dataTransfer?.files?.[0])
}
function size(value?: number) {
  if (!value) return ''
  return value < 1024 * 1024
    ? `${Math.max(1, Math.round(value / 1024))} KB`
    : `${(value / 1024 / 1024).toFixed(1)} MB`
}
</script>

<template>
  <section class="upload-section">
    <input
      ref="input"
      hidden
      type="file"
      accept=".xml,.nxml,.pdf,.docx,.pptx,.xls,.xlsx,.html,.htm,.txt,.md,.csv,.py,.r,.png,.jpg,.jpeg,.webp"
      @change="select(($event.target as HTMLInputElement).files?.[0])"
    /><button
      type="button"
      v-if="!knowledge.isUploading"
      class="upload-dropzone"
      @click="input?.click()"
      @dragover.prevent
      @drop.prevent="drop"
    >
      <span class="dropzone-icon"><AppIcon name="upload" :size="23" /></span><strong>拖放文件到这里</strong
      ><span>或点击选择 PDF、JATS XML、Word、Excel 等文件</span>
    </button>
    <div v-if="knowledge.selectedFile" class="selected-file">
      <span class="selected-file-icon"><AppIcon name="document" :size="18" /></span
      ><span class="selected-file-copy"
        ><strong>{{ knowledge.selectedFile.name }}</strong
        ><small
          >{{ size(knowledge.selectedFile.size) }} ·
          {{
            knowledge.isUploading
              ? '正在处理'
              : knowledge.activeJob?.status === 'failed'
                ? '上传失败，请查看下方原因'
                : '等待上传'
          }}</small
        ></span
      ><button
        type="button"
        class="btn-primary"
        :disabled="disabled || knowledge.isUploading"
        @click="emit('upload')"
      >
        <AppIcon name="upload" :size="16" />{{ knowledge.isUploading ? '处理中' : '开始上传' }}
      </button>
    </div>
    <div
      v-if="knowledge.activeJob && (knowledge.isUploading || knowledge.activeJob.status !== 'queued')"
      aria-live="polite"
      :class="['upload-progress', { collapsed, failed: knowledge.activeJob.status === 'failed' }]"
      :key="`${knowledge.activeJob.job_id}-${knowledge.activeJob.updated_at || knowledge.activeJob.status}`"
    >
      <button type="button" class="upload-progress-header" @click="collapsed = !collapsed">
        <span
          ><strong>{{
            knowledge.activeJob.status === 'completed'
              ? `成功上传并处理 ${knowledge.activeJob.filename}`
              : knowledge.activeJob.error_message ||
                (knowledge.activeJob.status !== 'failed' && activeStep?.message) ||
                knowledge.activeJob.message ||
                '上传进度'
          }}</strong
          ><small>{{ completed }} / {{ knowledge.activeJob.steps.length }} 个阶段完成</small></span
        ><span class="upload-toggle"
          >{{ collapsed ? '展开' : '收起' }} <AppIcon :name="collapsed ? 'expand' : 'collapse'" :size="14"
        /></span>
      </button>
      <div v-show="!collapsed" class="upload-step-list">
        <div
          v-for="step in knowledge.activeJob.steps"
          :key="step.key"
          :class="['upload-step', `upload-step-${step.status}`]"
        >
          <div class="upload-step-header">
            <span class="upload-step-label"
              ><i
                ><AppIcon
                  :name="
                    step.status === 'completed'
                      ? 'success'
                      : step.status === 'running'
                        ? 'running'
                        : step.status === 'failed'
                          ? 'failure'
                          : 'pending'
                  "
                  :size="14" /></i
              >{{ step.label }}</span
            ><b class="upload-step-percent">{{ step.percent }}%</b>
          </div>
          <div class="upload-step-bar"><div :style="{ width: `${step.percent}%` }"></div></div>
          <small v-if="step.message" class="upload-step-message">{{ step.message }}</small>
        </div>
      </div>
    </div>
  </section>
</template>
