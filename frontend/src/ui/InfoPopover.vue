<script setup lang="ts">
import { ref, useId } from 'vue'
import Icon from './Icon.vue'
import MenuPopover from './MenuPopover.vue'

/** An icon button that opens a short text. For a list of actions use MenuPopover. */
withDefaults(defineProps<{ label: string; icon?: string }>(), { icon: 'info' })
const id = useId()
const button = ref<HTMLButtonElement>()
const open = ref(false)
</script>

<template>
  <button ref="button" class="icon-button" type="button" :popovertarget="id" :aria-expanded="open" :aria-label="label" :title="label"><Icon :name="icon" /></button>
  <MenuPopover :id="id" :anchor="button" :aria-label="label" @toggle="open = $event"><div class="info"><slot /></div></MenuPopover>
</template>

<style scoped>
.info { max-width: 280px; padding: 6px 8px; }
</style>
