<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import type { Dataset, Resource } from '@/types/workspace'

const props = defineProps<{
  resources: Resource[]
  datasets: Dataset[]
  busy?: boolean
}>()
const emit = defineEmits<{
  close: []
  start: [payload: { message: string; datasetId?: string; resourceIds: string[] }]
}>()

const message = ref('')
const datasetId = ref('')
const resourceIds = ref<string[]>([])
const canSubmit = computed(() => message.value.trim().length >= 2 && !props.busy)

watch(() => props.resources, (resources) => {
  resourceIds.value = resources.slice(0, 12).map((resource) => resource.id)
}, { immediate: true })

function toggleResource(resourceId: string) {
  if (resourceIds.value.includes(resourceId)) resourceIds.value = resourceIds.value.filter((id) => id !== resourceId)
  else if (resourceIds.value.length < 12) resourceIds.value = [...resourceIds.value, resourceId]
}

function submit() {
  if (!canSubmit.value) return
  emit('start', { message: message.value.trim(), datasetId: datasetId.value || undefined, resourceIds: resourceIds.value })
}
</script>

<template>
  <div class="workflow-starter-backdrop" @click.self="emit('close')">
    <section class="workflow-starter" role="dialog" aria-modal="true" aria-labelledby="workflow-starter-title">
      <header>
        <span class="workflow-starter-icon"><AppIcon name="workflow" :size="22" variant="bulk" /></span>
        <div><span class="panel-eyebrow">ORCHESTRATED RESEARCH</span><h2 id="workflow-starter-title">发起完整研究工作流</h2></div>
        <button type="button" class="review-icon-button" aria-label="关闭研究工作流表单" :disabled="busy" @click="emit('close')"><AppIcon name="close" :size="18" /></button>
      </header>
      <div class="workflow-starter-body">
        <p class="workflow-starter-intro">Forge 会按可审阅流程路由问题、提取方法、盘点数据、生成方案并在关键节点停下来等待你的决定。</p>
        <label class="workflow-field"><span>研究问题 <em>必填</em></span><textarea v-model="message" rows="4" :disabled="busy" placeholder="例如：基于当前文献与数据，拟定肝移植受者核心症状群网络分析的可复现统计方案。"></textarea><small>仅保存为当前项目的工作流请求，不会直接执行统计分析。</small></label>
        <label class="workflow-field"><span>关联数据集 <em>可选</em></span><select v-model="datasetId" :disabled="busy"><option value="">暂不关联数据集（仅方法与证据路径）</option><option v-for="dataset in datasets" :key="dataset.id" :value="dataset.id">{{ dataset.name }} · {{ dataset.profile?.rows || 0 }} 行</option></select></label>
        <fieldset class="workflow-resource-picker"><legend>参与的方法资源 <small>{{ resourceIds.length }} / 12</small></legend><p v-if="!resources.length">当前项目还没有知识资源；工作流会先基于研究问题进行范围判断。</p><div v-else class="workflow-resource-list"><label v-for="resource in resources.slice(0, 12)" :key="resource.id"><input :checked="resourceIds.includes(resource.id)" :disabled="busy || (!resourceIds.includes(resource.id) && resourceIds.length >= 12)" type="checkbox" @change="toggleResource(resource.id)"><span><AppIcon name="document" :size="15" /></span><strong>{{ resource.name }}</strong><small>{{ resource.chunk_counts?.l3 || 0 }} 片段</small></label></div></fieldset>
        <div class="workflow-starter-safety"><AppIcon name="validation" :size="17" /><span>统计执行始终需要在“统计方案”页完成独立的人为确认；本工作流只创建审阅态的方案与制品。</span></div>
      </div>
      <footer><button type="button" class="review-secondary-button" :disabled="busy" @click="emit('close')">取消</button><button type="button" class="review-primary-button" :disabled="!canSubmit" @click="submit"><AppIcon name="workflow" :size="16" />{{ busy ? '正在编排…' : '开始可审阅工作流' }}</button></footer>
    </section>
  </div>
</template>
