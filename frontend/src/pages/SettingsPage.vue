<script setup lang="ts">
import { computed, reactive, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { Settings } from '../api/api'
import { change, refresh, useData } from '../lib/data'
import { errorText } from '../lib/format'
import Icon from '../ui/Icon.vue'
import RetryButton from '../ui/RetryButton.vue'
import SelectMenu from '../ui/SelectMenu.vue'
import { theme } from '../ui/theme'
import { press } from '../ui/usePress'

const WORKER = 'worker_url_'
const THEMES = [{ value: 'system', label: 'System' }, { value: 'light', label: 'Light' }, { value: 'dark', label: 'Dark' }]
const ENGINES: Record<string, string> = { ollama: 'Ollama', llamacpp: 'llama.cpp', worker: 'Workers' }

const api = useApi()
const id = useId()
const { data: settings, error, restart } = useData('settings')
const { data: engines, error: enginesError, restart: checkEngines } = useData('engines')
const form = reactive<Settings>({})
const failure = ref('')
const button = ref<HTMLButtonElement>()
const engineButton = ref<HTMLButtonElement>()
const typed = new Set<string>()
// New data never replaces what the user is typing.
watch(settings, (saved) => {
  for (const [key, value] of Object.entries(saved ?? {})) if (!typed.has(key)) form[key] = value
}, { immediate: true })

/** Workers with a saved address, and those the router knows. */
const workers = computed(() => [...new Set([
  ...Object.keys(settings.value ?? {}).filter((key) => key.startsWith(WORKER)).map((key) => key.slice(WORKER.length)),
  ...(engines.value ?? []).flatMap((engine) => engine.workers?.map(({ name }) => name) ?? []),
])].sort())

const statuses = computed(() => engines.value?.flatMap(({ name, healthy, workers }) => workers
  ? workers.map((worker) => ({ name: `Worker ${worker.name}`, healthy: worker.healthy, off: 'Not running' }))
  : [{ name: ENGINES[name] ?? name, healthy, off: 'Unavailable' }]))

async function save() {
  failure.value = ''
  const next = Object.fromEntries(['ollama_url', ...workers.value.map((name) => WORKER + name)].map((key) => [key, (form[key] ?? '').trim()]))
  const result = await press(button.value!, () => change(api, 'settings', (all) => ({ ...all, ...next }), () => api.saveSettings(next)), { lazy: true, loading: 'Saving', done: 'Saved' })
  if (!result) return
  if (!result.ok) { failure.value = errorText(result.error); return }
  for (const key of typed) if ((form[key] ?? '').trim() === next[key]) typed.delete(key)
  refresh(api, 'engines').catch(() => {})
}
const check = () => press(engineButton.value!, async () => { if (!await checkEngines()) throw new Error('Check failed') }, { lazy: true, tip: 'Checked' })
</script>

<template>
  <div class="page">
    <h2 class="sr-only">Settings</h2>
    <p v-if="error" class="error" role="alert">{{ settings ? 'Refresh failed, showing older settings.' : '' }} {{ error }} <RetryButton :retry="restart" /></p>
    <div class="grid wide">
      <form v-if="settings" class="panel" novalidate @submit.prevent="save">
        <h3>Engine addresses</h3>
        <div class="field">
          <label :for="`${id}-ollama`">Ollama</label>
          <input :id="`${id}-ollama`" v-model="form.ollama_url" type="url" autocomplete="off" spellcheck="false" placeholder="http://ollama:11434" @input="typed.add('ollama_url')">
        </div>
        <template v-if="workers.length">
          <p class="hint">Leave a worker empty to use its address in the Compose stack.</p>
          <div class="field-row">
            <div v-for="name in workers" :key="name" class="field">
              <label :for="`${id}-${name}`">Worker {{ name }}</label>
              <input :id="`${id}-${name}`" v-model="form[WORKER + name]" type="url" autocomplete="off" spellcheck="false" :placeholder="`http://worker-${name}:8000`" @input="typed.add(WORKER + name)">
            </div>
          </div>
        </template>
        <div class="row">
          <p class="field-error grow" role="alert">{{ failure }}</p>
          <button ref="button" class="primary" type="submit" :data-widest="'Saving...\nFailed'">Save</button>
        </div>
      </form>
      <div v-else-if="!error" class="skeleton"><p class="sr-only" role="status">Loading settings…</p></div>

      <div class="side">
        <section class="panel">
          <div class="head">
            <h3>Engine status</h3>
            <button ref="engineButton" class="icon-button" type="button" aria-label="Check the engines again" title="Check again" @click="check"><Icon name="refresh" /></button>
          </div>
          <p v-if="enginesError" class="error" role="alert">{{ enginesError }}</p>
          <ul v-if="statuses?.length" class="list-group">
            <li v-for="status in statuses" :key="status.name"><span class="grow">{{ status.name }}</span><span class="badge" :class="{ positive: status.healthy }">{{ status.healthy ? 'Healthy' : status.off }}</span></li>
          </ul>
          <p v-else-if="statuses" class="muted">No engines are set up.</p>
          <ul v-else-if="!enginesError" class="list-group" aria-label="Loading engines">
            <li v-for="n in 6" :key="n"><span class="skeleton-value wide" /></li>
          </ul>
        </section>
        <section class="panel">
          <h3>Appearance</h3>
          <div class="field">
            <span class="label">Theme</span>
            <SelectMenu v-model:value="theme" label="Theme" :options="THEMES" />
            <p class="hint">Changes at once, only in this browser. System follows your device.</p>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.side { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; }
.skeleton { height: 420px; }
</style>
