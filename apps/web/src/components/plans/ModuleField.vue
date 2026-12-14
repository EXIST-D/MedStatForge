<script setup lang="ts">
import { computed, ref } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import type { ModuleField } from '@/types/workspace'

type VariableOption = { name: string; dtype?: string; missing_rate?: number; possible_role?: string[] }
const props = defineProps<{ field: ModuleField; modelValue: unknown; variables: VariableOption[] }>()
const emit = defineEmits<{ 'update:modelValue': [value: unknown] }>()
const groupDraft = ref('')

const stringValue = computed(() => (props.modelValue == null ? '' : String(props.modelValue)))
const selectedValues = computed(() => (Array.isArray(props.modelValue) ? props.modelValue.map(String) : []))
const mapValue = computed<Record<string, unknown>>(() =>
  props.modelValue && typeof props.modelValue === 'object' && !Array.isArray(props.modelValue)
    ? (props.modelValue as Record<string, unknown>)
    : {},
)
const mapEntries = computed(() => Object.entries(mapValue.value))
const edges = computed<string[][]>(() =>
  Array.isArray(props.modelValue)
    ? props.modelValue.filter((item): item is string[] => Array.isArray(item)).map((item) => item.map(String))
    : [],
)
const isVariableList = computed(() => ['variables', 'multiselect'].includes(props.field.kind))
const isMap = computed(() =>
  ['reference-levels', 'threshold-map', 'scale-map', 'variable-map'].includes(props.field.kind),
)
const variableNames = computed(() => props.variables.map((item) => item.name))

function emitValue(value: unknown) {
  emit('update:modelValue', value)
}
function inputValue(event: Event) {
  emitValue((event.target as HTMLInputElement).value)
}
function numericValue(event: Event) {
  const raw = (event.target as HTMLInputElement).value
  emitValue(raw === '' ? null : Number(raw))
}
function toggleVariable(name: string) {
  const next = selectedValues.value.includes(name)
    ? selectedValues.value.filter((item) => item !== name)
    : [...selectedValues.value, name]
  emitValue(next)
}
function updateMap(key: string, value: unknown) {
  emitValue({ ...mapValue.value, [key]: value })
}
function removeMap(key: string) {
  const next = { ...mapValue.value }
  delete next[key]
  emitValue(next)
}
function renameMap(oldKey: string, newKey: string) {
  const clean = newKey.trim()
  if (!clean || clean === oldKey || Object.prototype.hasOwnProperty.call(mapValue.value, clean)) return
  const next = { ...mapValue.value }
  const value = next[oldKey]
  delete next[oldKey]
  next[clean] = value
  emitValue(next)
}
function addMapEntry() {
  const label =
    groupDraft.value.trim() ||
    (props.field.kind === 'scale-map'
      ? `量表 ${mapEntries.value.length + 1}`
      : props.field.kind === 'variable-map'
        ? `社区 ${mapEntries.value.length + 1}`
        : variableNames.value.find((name) => !Object.prototype.hasOwnProperty.call(mapValue.value, name)) ||
          '')
  if (!label || Object.prototype.hasOwnProperty.call(mapValue.value, label)) return
  const initial =
    props.field.kind === 'reference-levels' ? '' : props.field.kind === 'threshold-map' ? null : []
  emitValue({ ...mapValue.value, [label]: initial })
  groupDraft.value = ''
}
function toggleMapVariable(key: string, name: string) {
  const current = Array.isArray(mapValue.value[key]) ? (mapValue.value[key] as unknown[]).map(String) : []
  updateMap(key, current.includes(name) ? current.filter((item) => item !== name) : [...current, name])
}
function addEdge() {
  if (variableNames.value.length >= 2)
    emitValue([...edges.value, [variableNames.value[0], variableNames.value[1]]])
}
function updateEdge(index: number, position: 0 | 1, name: string) {
  const next = edges.value.map((edge) => [...edge])
  next[index][position] = name
  emitValue(next)
}
function removeEdge(index: number) {
  emitValue(edges.value.filter((_, current) => current !== index))
}
function setBoolean() {
  emitValue(!Boolean(props.modelValue))
}
</script>

<template>
  <section v-if="field.kind === 'boolean'" class="module-field module-toggle-field">
    <div class="module-field-heading">
      <div>
        <span>{{ field.label }}<b v-if="field.required">必填</b></span
        ><small v-if="field.helper">{{ field.helper }}</small>
      </div>
      <button
        type="button"
        class="toggle-switch"
        :aria-label="field.label"
        :class="{ on: Boolean(modelValue) }"
        :aria-pressed="Boolean(modelValue)"
        @click="setBoolean"
      >
        <i></i><em>{{ Boolean(modelValue) ? '已启用' : '未启用' }}</em>
      </button>
    </div>
  </section>

  <section v-else-if="field.kind === 'variable'" class="module-field">
    <label
      ><span>{{ field.label }}<b v-if="field.required">必填</b></span
      ><small v-if="field.helper">{{ field.helper }}</small
      ><select :value="stringValue" @change="inputValue">
        <option value="">未选择</option>
        <option v-for="variable in variables" :key="variable.name" :value="variable.name">
          {{ variable.name }}
        </option>
      </select></label
    >
  </section>

  <section v-else-if="isVariableList" class="module-field module-variable-list">
    <div class="module-field-heading">
      <div>
        <span>{{ field.label }}<b v-if="field.required">必填</b></span
        ><small v-if="field.helper">{{ field.helper }}</small>
      </div>
      <output>{{ selectedValues.length }} 项</output>
    </div>
    <div class="variable-chip-list">
      <button
        v-for="variable in variables"
        :key="variable.name"
        type="button"
        :class="{ selected: selectedValues.includes(variable.name) }"
        :aria-pressed="selectedValues.includes(variable.name)"
        @click="toggleVariable(variable.name)"
      >
        <AppIcon :name="selectedValues.includes(variable.name) ? 'success' : 'add'" :size="13" />{{
          variable.name
        }}<small v-if="variable.missing_rate">缺失 {{ Math.round(variable.missing_rate * 100) }}%</small>
      </button>
    </div>
  </section>

  <section v-else-if="field.kind === 'select'" class="module-field">
    <label
      ><span>{{ field.label }}<b v-if="field.required">必填</b></span
      ><small v-if="field.helper">{{ field.helper }}</small
      ><select :value="stringValue" @change="inputValue">
        <option value="">未选择</option>
        <option v-for="option in field.options || []" :key="option.value" :value="option.value">
          {{ option.label }}
        </option>
      </select></label
    >
  </section>

  <section v-else-if="field.kind === 'text'" class="module-field">
    <label
      ><span>{{ field.label }}<b v-if="field.required">必填</b></span
      ><small v-if="field.helper">{{ field.helper }}</small
      ><input :value="stringValue" type="text" @input="inputValue"
    /></label>
  </section>

  <section v-else-if="field.kind === 'textarea' || field.kind === 'model-syntax'" class="module-field">
    <label
      ><span>{{ field.label }}<b v-if="field.required">必填</b></span
      ><small v-if="field.helper">{{ field.helper }}</small
      ><textarea
        :class="{ 'syntax-textarea': field.kind === 'model-syntax' }"
        :value="stringValue"
        :placeholder="field.kind === 'model-syntax' ? '例如：latent =~ q1 + q2 + q3' : ''"
        :rows="field.kind === 'model-syntax' ? 7 : 3"
        @input="inputValue"
      ></textarea>
    </label>
  </section>

  <section
    v-else-if="field.kind === 'number' || field.kind === 'integer'"
    class="module-field module-number-field"
  >
    <label
      ><span>{{ field.label }}<b v-if="field.required">必填</b></span
      ><small v-if="field.helper">{{ field.helper }}</small
      ><input
        :value="modelValue ?? ''"
        type="number"
        :min="field.minimum"
        :max="field.maximum"
        :step="field.step || (field.kind === 'integer' ? 1 : 'any')"
        @input="numericValue"
    /></label>
  </section>

  <section v-else-if="field.kind === 'edge-list'" class="module-field structured-field">
    <div class="module-field-heading">
      <div>
        <span>{{ field.label }}<b v-if="field.required">必填</b></span
        ><small v-if="field.helper">{{ field.helper }}</small>
      </div>
      <button type="button" class="field-add-button" :disabled="variables.length < 2" @click="addEdge">
        <AppIcon name="add" :size="14" />添加变量对
      </button>
    </div>
    <div v-if="!edges.length" class="structured-empty">尚未设置约束；可保持为空。</div>
    <div v-for="(edge, index) in edges" :key="`${index}-${edge.join('-')}`" class="edge-row">
      <select
        :value="edge[0] || ''"
        @change="updateEdge(index, 0, ($event.target as HTMLSelectElement).value)"
      >
        <option v-for="variable in variables" :key="variable.name" :value="variable.name">
          {{ variable.name }}
        </option></select
      ><AppIcon name="collapse" :size="15" /><select
        :value="edge[1] || ''"
        @change="updateEdge(index, 1, ($event.target as HTMLSelectElement).value)"
      >
        <option v-for="variable in variables" :key="variable.name" :value="variable.name">
          {{ variable.name }}
        </option></select
      ><button type="button" aria-label="删除变量对" @click="removeEdge(index)">
        <AppIcon name="close" :size="15" />
      </button>
    </div>
  </section>

  <section v-else-if="isMap" class="module-field structured-field">
    <div class="module-field-heading">
      <div>
        <span>{{ field.label }}<b v-if="field.required">必填</b></span
        ><small v-if="field.helper">{{ field.helper }}</small>
      </div>
      <button type="button" class="field-add-button" @click="addMapEntry">
        <AppIcon name="add" :size="14" />添加{{
          field.kind === 'scale-map' ? '量表' : field.kind === 'variable-map' ? '社区' : '条目'
        }}
      </button>
    </div>
    <div v-if="field.kind === 'scale-map' || field.kind === 'variable-map'" class="structured-draft">
      <input
        v-model="groupDraft"
        :placeholder="field.kind === 'scale-map' ? '新量表名称（可选）' : '新社区名称（可选）'"
        @keyup.enter.prevent="addMapEntry"
      />
    </div>
    <div v-if="!mapEntries.length" class="structured-empty">尚未添加结构化条目。</div>
    <article v-for="[key, value] in mapEntries" :key="key" class="map-card">
      <header>
        <template v-if="field.kind === 'scale-map' || field.kind === 'variable-map'"
          ><input
            :value="key"
            aria-label="结构名称"
            @change="renameMap(key, ($event.target as HTMLInputElement).value)" /></template
        ><template v-else
          ><select :value="key" @change="renameMap(key, ($event.target as HTMLSelectElement).value)">
            <option v-for="variable in variables" :key="variable.name" :value="variable.name">
              {{ variable.name }}
            </option>
          </select></template
        ><button type="button" :aria-label="`删除 ${key}`" @click="removeMap(key)">
          <AppIcon name="close" :size="15" />
        </button>
      </header>
      <template v-if="field.kind === 'reference-levels'"
        ><input
          :value="String(value ?? '')"
          placeholder="参照编码，例如 0 或 F"
          @input="updateMap(key, ($event.target as HTMLInputElement).value)"
      /></template>
      <template v-else-if="field.kind === 'threshold-map'"
        ><input
          :value="value ?? ''"
          type="number"
          step="any"
          placeholder="阈值"
          @input="
            updateMap(
              key,
              ($event.target as HTMLInputElement).value === ''
                ? null
                : Number(($event.target as HTMLInputElement).value),
            )
          "
      /></template>
      <template v-else
        ><div class="variable-chip-list compact">
          <button
            v-for="variable in variables"
            :key="variable.name"
            type="button"
            :class="{ selected: Array.isArray(value) && value.includes(variable.name) }"
            :aria-pressed="Array.isArray(value) && value.includes(variable.name)"
            @click="toggleMapVariable(key, variable.name)"
          >
            <AppIcon
              :name="Array.isArray(value) && value.includes(variable.name) ? 'success' : 'add'"
              :size="12"
            />{{ variable.name }}
          </button>
        </div></template
      >
    </article>
  </section>
</template>
