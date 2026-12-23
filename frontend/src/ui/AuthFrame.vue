<script setup lang="ts">
import { APP } from '../app.config'

defineProps<{ heading: string; working: boolean; step: string }>()
</script>

<template>
  <main class="auth">
    <div class="side">
      <p class="title">{{ APP.name }}</p>
      <svg class="art" viewBox="0 0 200 160" aria-hidden="true">
        <path d="M20 30C90 30 90 80 100 80S110 30 180 30M20 80H180M20 130C90 130 90 80 100 80S110 130 180 130" />
        <circle v-for="y in [30, 80, 130]" :key="'a' + y" cx="20" :cy="y" r="7" />
        <circle v-for="y in [30, 80, 130]" :key="'b' + y" cx="180" :cy="y" r="7" />
        <circle class="hub" cx="100" cy="80" r="14" />
      </svg>
    </div>
    <section class="card" :aria-label="heading">
      <h1>{{ heading }}</h1>
      <!-- The form folds away but stays mounted, so a failure brings it back as it was. -->
      <div class="fold" :class="{ closed: working }" :inert="working || undefined">
        <div><slot /></div>
      </div>
      <div v-if="working" class="working" role="status">
        <span class="dots" aria-hidden="true"><i /><i /><i /></span>
        <p>{{ step }}</p>
      </div>
    </section>
  </main>
</template>

<style scoped>
.auth { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); grid-template-rows: minmax(0, 1fr); gap: 32px; align-items: safe center; height: var(--view-height); overflow: auto; padding: 16px; }
.card { grid-column: 1; grid-row: 1; justify-self: center; display: grid; gap: 16px; width: 100%; max-width: 400px; padding: 32px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--panel); }
.card h1 { margin: 0; font-size: 32px; line-height: 1.2; }
.side { grid-column: 2; grid-row: 1; display: grid; justify-items: end; gap: 16px; min-width: 0; }
.title { font-size: min(64px, 7vw); font-weight: 600; line-height: 1.1; }
.art { width: 100%; max-height: 50vh; fill: var(--surface); stroke: var(--accent); stroke-width: 2; pointer-events: none; }
.art path { fill: none; }
.hub { animation: pulse 3s ease-in-out infinite; }
@keyframes pulse { 50% { opacity: .4; } }
.fold { display: grid; grid-template-rows: 1fr; transition: grid-template-rows .3s, opacity .3s; }
.fold > div { min-height: 0; overflow: hidden; padding: 4px; margin: -4px; }
.fold.closed { grid-template-rows: 0fr; opacity: 0; }
.working { display: grid; justify-items: center; gap: 8px; }
.dots { display: flex; gap: 8px; }
.dots i { width: 8px; height: 8px; border-radius: 50%; background: var(--accent); animation: bounce 1s ease-in-out infinite; }
.dots i:nth-child(2) { animation-delay: .15s; }
.dots i:nth-child(3) { animation-delay: .3s; }
@keyframes bounce { 50% { transform: translateY(-8px); } }

@media (max-width: 767px) {
  .auth { grid-template-columns: minmax(0, 1fr); grid-template-rows: auto auto; align-content: safe center; gap: 16px; }
  .side { grid-column: 1; grid-row: 1; justify-items: center; }
  .title { font-size: 14vw; }
  .card { grid-row: 2; padding: 16px; background: color-mix(in srgb, var(--panel) 78%, transparent); backdrop-filter: blur(4px); position: relative; z-index: 1; }
  .art { position: fixed; inset: 16px; width: calc(100% - 32px); height: calc(100% - 32px); max-height: none; opacity: .4; }
}
@media (max-height: 560px) and (min-width: 768px) {
  .auth { grid-template-columns: minmax(0, 1fr); }
  .side { display: none; }
  .card { gap: 8px; padding: 16px; }
}
</style>

<!-- The slotted form is the page's, so these cannot be scoped. -->
<style>
.auth-form { display: grid; gap: 12px; }
.auth-form > label, .auth-field { display: grid; gap: 4px; }
.auth-form input { width: 100%; padding: 10px 12px; font-size: 16px; }
.auth-form .primary { margin-top: 8px; min-height: 44px; }
</style>
