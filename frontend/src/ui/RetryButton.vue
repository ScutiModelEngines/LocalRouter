<script setup lang="ts">
import { ref } from 'vue'
import { press } from './usePress'

/** Goes beside an error. `retry` answers whether the new try worked, as `restart` of usePoll does. */
const props = defineProps<{ retry: () => Promise<boolean> }>()
const button = ref<HTMLButtonElement>()
const run = () => press(button.value!, async () => { if (!await props.retry()) throw new Error() }, { lazy: true, loading: 'Loading', done: 'Loaded' })
</script>

<template>
  <button ref="button" class="secondary" type="button" :data-widest="'Loading...\nFailed'" @click="run">Retry</button>
</template>
