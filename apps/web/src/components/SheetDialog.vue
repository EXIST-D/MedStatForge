<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from 'vue'
import AppIcon from './AppIcon.vue'
defineProps<{ title: string; busy?: boolean }>()
const emit = defineEmits<{ close: [] }>()
const sheet = ref<HTMLDialogElement>()
onMounted(() => sheet.value?.showModal())
onBeforeUnmount(() => sheet.value?.close())
</script>
<template>
  <dialog
    ref="sheet"
    class="sheet"
    :aria-label="title"
    @cancel.prevent="!busy && emit('close')"
    @click.self="!busy && emit('close')"
  >
    <div class="sheet-body">
      <header>
        <h2>{{ title }}</h2>
        <button class="icon-button" type="button" aria-label="关闭" :disabled="busy" @click="emit('close')">
          <AppIcon name="close" :size="19" />
        </button>
      </header>
      <slot />
    </div>
  </dialog>
</template>
