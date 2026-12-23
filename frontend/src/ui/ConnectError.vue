<script setup lang="ts">
import RetryButton from './RetryButton.vue'

/** Takes the place of the app when its first request or a page file does not arrive. */
defineProps<{ message: string; retry: () => Promise<boolean> }>()
</script>

<template>
  <main class="connect-error">
    <section class="panel" role="alert">
      <h1>Could not connect</h1>
      <p class="muted">{{ message }}</p>
      <RetryButton :retry="retry" />
    </section>
  </main>
</template>

<style scoped>
.connect-error { display: grid; place-items: center; min-height: min(100%, var(--view-height)); padding: 16px; }
.panel { justify-items: center; width: 100%; max-width: 400px; padding: 32px; background: var(--panel); text-align: center; }
h1 { margin: 0; font-size: 22px; }
</style>
