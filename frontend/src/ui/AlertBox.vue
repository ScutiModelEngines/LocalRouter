<script setup lang="ts">
import Icon from './Icon.vue'

/** A message that stays in the page. `closable` adds a close button; the page removes the alert. */
withDefaults(defineProps<{ tone?: 'info' | 'positive' | 'warning' | 'error'; title?: string; closable?: boolean }>(), { tone: 'info' })
const emit = defineEmits<{ close: [] }>()
const ICONS = { info: 'info', positive: 'check', warning: 'warning', error: 'warning' }
</script>

<template>
  <div class="alert" :data-tone="tone" :role="tone === 'error' ? 'alert' : 'status'">
    <Icon :name="ICONS[tone]" />
    <div class="grow"><strong v-if="title">{{ title }}</strong><div><slot /></div></div>
    <button v-if="closable" class="icon-button" type="button" aria-label="Close message" title="Close" @click="emit('close')"><Icon name="close" /></button>
  </div>
</template>
