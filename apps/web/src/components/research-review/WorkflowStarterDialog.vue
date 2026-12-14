<script setup lang="ts">
import SheetDialog from '../SheetDialog.vue'
import { computed, ref, watch } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import type { Dataset, Resource } from '@/types/workspace'

const props = defineProps<{
  initialQuestion?: string
  resources: Resource[]
  datasets: Dataset[]
  busy?: boolean
  error?: string
}>()
const emit = defineEmits<{
  close: []
  start: [payload: { message: string; datasetId?: string; resourceIds: string[] }]
}>()

const message = ref(props.initialQuestion || '')
const datasetId = ref('')
const resourceIds = ref(props.resources.slice(0, 12).map((item) => item.id))
const canSubmit = computed(() => message.value.trim().length >= 2 && !props.busy)

watch(
  () => props.resources,
  (resources) => {
    resourceIds.value = resourceIds.value.filter((id) => resources.some((item) => item.id === id))
  },
)

function toggleResource(resourceId: string) {
  if (resourceIds.value.includes(resourceId))
    resourceIds.value = resourceIds.value.filter((id) => id !== resourceId)
  else if (resourceIds.value.length < 12) resourceIds.value = [...resourceIds.value, resourceId]
}

function submit() {
  if (!canSubmit.value) return
  emit('start', {
    message: message.value.trim(),
    datasetId: datasetId.value || undefined,
    resourceIds: resourceIds.value,
  })
}
</script>

<template>
  <SheetDialog class="workflow-starter" title="发起研究流程" :busy="busy" @close="emit('close')">
    <div class="workflow-starter-body">
      <p class="workflow-starter-intro">选择要参考的资料和数据集，助手将在关键步骤暂停，等待你审阅。</p>
      <label class="workflow-field"
        ><span>研究问题 <em>必填</em></span
        ><textarea
          v-model="message"
          rows="4"
          :disabled="busy"
          placeholder="描述研究对象、方法和预期结果…"
        ></textarea>
      </label>
      <label class="workflow-field"
        ><span>关联数据集 <em>可选</em></span
        ><select v-model="datasetId" :disabled="busy">
          <option value="">暂不关联数据集（仅方法与证据路径）</option>
          <option v-for="dataset in datasets" :key="dataset.id" :value="dataset.id">
            {{ dataset.name }} · {{ dataset.profile?.rows || 0 }} 行
          </option>
        </select></label
      >
      <fieldset class="workflow-resource-picker">
        <legend>
          参考资料 <small>{{ resourceIds.length }} / 12</small>
        </legend>
        <p v-if="!resources.length">暂无可选资料。</p>
        <div v-else class="workflow-resource-list">
          <label v-for="resource in resources" :key="resource.id"
            ><input
              :checked="resourceIds.includes(resource.id)"
              :disabled="busy || (!resourceIds.includes(resource.id) && resourceIds.length >= 12)"
              type="checkbox"
              @change="toggleResource(resource.id)"
            /><span><AppIcon name="document" :size="15" /></span><strong>{{ resource.name }}</strong
            ><small>{{ resource.chunk_counts?.l3 || 0 }} 片段</small></label
          >
        </div>
      </fieldset>
      <div class="workflow-starter-safety">
        <AppIcon name="validation" :size="17" /><span
          >此流程只生成待审阅内容。提交统计执行需在「运行与审阅」单独确认。</span
        >
      </div>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <footer>
      <button type="button" class="review-secondary-button" :disabled="busy" @click="emit('close')">
        取消</button
      ><button type="button" class="review-primary-button" :disabled="!canSubmit" @click="submit">
        <AppIcon name="workflow" :size="16" />{{ busy ? '正在编排…' : '开始研究' }}
      </button>
    </footer>
  </SheetDialog>
</template>
