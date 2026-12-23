<script setup lang="ts">
import "./dialog-motion"
import {ref, watch, onMounted} from "vue"

// An absent boolean prop is false in Vue, so the default must be stated.
const props = withDefaults(defineProps<{
  open?: boolean
  title?: string
  labelledby?: string
  label?: string
  dismissible?: boolean
}>(), {dismissible: true})

const emit = defineEmits<{
  (e: "update:open", value: boolean): void
  (e: "close"): void
}>()

const dialog = ref<HTMLDialogElement>()

function syncOpen(isOpen?: boolean) {
  if (!dialog.value) return
  if (isOpen && !dialog.value.open) {
    dialog.value.showModal()
    dialog.value.querySelector<HTMLElement>("[autofocus]")?.focus()
  } else if (!isOpen && dialog.value.open) dialog.value.close()
}
watch(() => props.open, syncOpen, {flush: "post"})
onMounted(() => syncOpen(props.open))

function canDismiss() {
  return props.dismissible && !dialog.value?.querySelector("[data-close]:disabled, [data-dismiss]:disabled")
}

let backdropPress = false
function outside(event: MouseEvent) {
  const rect = dialog.value?.getBoundingClientRect()
  return rect && (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom)
}
function onPointerDown(event: PointerEvent) {
  backdropPress = event.target === dialog.value && !!outside(event)
}
function onClick(event: MouseEvent) {
  if (backdropPress && event.target === dialog.value && outside(event) && canDismiss()) dialog.value?.close()
  backdropPress = false
}

function onCancel(event: Event) {
  event.preventDefault()
  if (canDismiss()) dialog.value?.close()
}

function onClose() {
  if (!dialog.value?.open) emit("update:open", false)
  emit("close")
}
</script>

<template>
  <dialog ref="dialog" :aria-labelledby="labelledby" :aria-label="label" :closedby="dismissible ? undefined : 'none'" @pointerdown="onPointerDown" @click="onClick" @cancel="onCancel" @close="onClose">
    <h2 v-if="title">{{ title }}</h2>
    <slot />
  </dialog>
</template>
