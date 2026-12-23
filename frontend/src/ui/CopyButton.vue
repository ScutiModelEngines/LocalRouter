<script setup lang="ts">
import {ref} from "vue"
import Icon from "./Icon.vue"
import {copyText} from "./copy-text"
import {press} from "./usePress"

const props = defineProps<{
  getText: () => string | Promise<string>
  label?: string
}>()

const buttonRef = ref<HTMLElement>()
const copied = ref("")
let clear: ReturnType<typeof setTimeout> | undefined

async function handleClick() {
  const button = buttonRef.value
  if (!button) return
  const result = await press(button, async () => copyText(await props.getText(), button),
    {tip: "Copied", failTip: "Copy failed"})
  if (!result) return
  copied.value = result.ok ? "Copied" : "Copy failed"
  clearTimeout(clear)
  clear = setTimeout(() => { copied.value = "" }, 2000)
}
</script>

<template>
  <button ref="buttonRef" class="icon-button copy-corner" type="button"
    :aria-label="label || 'Copy'" :title="label || 'Copy'" @click="handleClick">
    <Icon name="copy" />
    <span class="sr-only" role="status">{{ copied }}</span>
  </button>
</template>
