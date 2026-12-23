<script setup lang="ts">
import { ref } from 'vue'
import CopyButton from './CopyButton.vue'
import Icon from './Icon.vue'

/** One field that shows its unit, the fixed start of its value, or a button, so nobody has to type or guess them.
 * Attributes such as `id` and `inputmode` go to the input. */
defineOptions({ inheritAttrs: false })
const props = defineProps<{
  before?: string
  after?: string
  icon?: string
  action?: 'clear' | 'copy'
  /** What the copy button copies. Without it, the value alone. */
  getText?: () => string
}>()
const value = defineModel<string>({ required: true })
const input = ref<HTMLInputElement>()
const text = () => props.getText?.() ?? value.value
function clear() {
  value.value = ''
  input.value?.focus()
}
</script>

<template>
  <div class="input-group">
    <span v-if="icon" class="lead"><Icon :name="icon" /></span>
    <span v-if="before" class="before">{{ before }}</span>
    <input v-bind="$attrs" ref="input" v-model="value">
    <button v-if="action === 'clear'" v-show="value" class="icon-button" type="button" aria-label="Clear" title="Clear" @click="clear"><Icon name="close" /></button>
    <CopyButton v-else-if="action === 'copy'" :get-text="text" />
    <span v-if="after" class="after">{{ after }}</span>
  </div>
</template>
