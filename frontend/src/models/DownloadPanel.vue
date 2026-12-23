<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Progress } from '../api/api'
import { bytes } from '../lib/size'
import AlertBox from '../ui/AlertBox.vue'

/** Shows the running download, then how it ended. */
const props = defineProps<{ progress?: Progress; starting: string; seen: boolean; lost: string; refused: string }>()
const closed = ref(false)
const running = computed(() => !!props.starting || !!props.progress?.running)
const amount = computed(() => {
  const now = props.progress
  if (props.starting || !now?.done) return 'Starting…'
  return now.total ? `${bytes(now.done)} of ${bytes(now.total)}` : bytes(now.done)
})
watch(running, () => { closed.value = false })
watch(() => props.refused, () => { closed.value = false })
</script>

<template>
  <AlertBox v-if="lost" tone="warning">{{ lost }}</AlertBox>
  <section v-if="running" class="panel" aria-label="Download">
    <div class="head">
      <h3>Downloading {{ starting || progress?.label || 'model files' }}</h3>
      <p class="small muted number">{{ amount }}</p>
    </div>
    <progress class="progress" :max="progress?.total || 1" :value="!starting && progress?.total ? progress.done : undefined" aria-label="Download" />
  </section>
  <template v-else-if="!closed">
    <AlertBox v-if="refused || progress?.error" tone="error" title="Download failed" closable @close="closed = true">{{ refused || progress?.error }}</AlertBox>
    <AlertBox v-else-if="seen" tone="positive" closable @close="closed = true">Download complete.</AlertBox>
  </template>
</template>
