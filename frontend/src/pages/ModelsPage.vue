<script setup lang="ts">
import { computed, ref } from 'vue'
import { useApi } from '../api/api'
import type { Build, Model } from '../api/api'
import { change, refresh, useData } from '../lib/data'
import { errorText } from '../lib/format'
import { megabytes } from '../lib/size'
import DownloadPanel from '../models/DownloadPanel.vue'
import ModelRow from '../models/ModelRow.vue'
import SpeedDialog from '../models/SpeedDialog.vue'
import { useDownload } from '../models/useDownload'
import { slotTitle } from '../slots/kinds'
import ConfirmDialog from '../ui/ConfirmDialog.vue'
import RetryButton from '../ui/RetryButton.vue'
import SelectMenu from '../ui/SelectMenu.vue'

const api = useApi()
const { data: catalog, error, restart } = useData('models')
const { progress, busy, starting, seen, lost, start } = useDownload(() => { refresh(api, 'models').catch(() => {}) })

const facts = computed(() => {
  const hardware = catalog.value?.hardware
  if (!hardware) return []
  return [
    ['Processor', [hardware.cpu_cores != null && `${hardware.cpu_cores} cores`, hardware.arch].filter(Boolean).join(', ')],
    ['Memory', hardware.ram_total_mb != null && megabytes(hardware.ram_total_mb)],
    ['Free disk', hardware.disk_free_mb != null && megabytes(hardware.disk_free_mb)],
    ['Graphics', hardware.gpu ? `${hardware.gpu.name}, ${megabytes(hardware.gpu.vram_total_mb)}` : 'No NVIDIA GPU'],
  ].map(([name, value]) => ({ name: String(name), value: value || 'Unknown' }))
})

const search = ref('')
const kind = ref('')
const have = ref(false)
const kinds = computed(() => [{ value: '', label: 'Every slot' },
  ...[...new Set(catalog.value?.models.map(({ slot }) => slot))].sort().map((slot) => ({ value: slot, label: slotTitle(slot), group: 1 }))])
const shown = computed(() => {
  const text = search.value.trim().toLowerCase()
  return catalog.value?.models.filter((model) => (!kind.value || model.slot === kind.value)
    && (!have.value || model.builds.some(({ downloaded }) => downloaded))
    && `${model.title} ${model.name}`.toLowerCase().includes(text))
})

const failure = ref('')
/** The build whose button was pressed; it shows a spinner until the download ends. */
const pressed = ref<{ model: string; build: Build }>()
async function download(model: Model, build: Build) {
  failure.value = ''
  pressed.value = { model: model.name, build }
  try {
    await start(model.name, build, `${model.title} ${build.quant}`)
  } catch (caught) {
    failure.value = errorText(caught)
  }
}

const target = ref<{ model: Model; build: Build }>()
const deleting = ref(false)
const tuning = ref(false)
const speed = computed(() => target.value && { model: target.value.model.name, title: target.value.model.title, engine: target.value.build.engine })
function ask(model: Model, build: Build) { target.value = { model, build }; deleting.value = true }
function tune(model: Model, build: Build) { target.value = { model, build }; tuning.value = true }

async function remove() {
  const { model, build } = target.value!
  await api.deleteBuild(model.name, build)
  const gone = (one: Build) => one.quant === build.quant && one.engine === build.engine ? { ...one, downloaded: false } : one
  await change(api, 'models', (all) => ({ ...all, models: all.models.map((one) => one.name === model.name ? { ...one, builds: one.builds.map(gone) } : one) }))
  // Free disk and what fits on it changed too.
  refresh(api, 'models').catch(() => {})
}
</script>

<template>
  <div class="page">
    <h2 class="sr-only">Models</h2>
    <section class="panel" aria-label="This device">
      <p v-if="catalog && !facts.length" class="muted">Hardware data is not available.</p>
      <dl v-else class="device">
        <template v-if="catalog"><div v-for="fact in facts" :key="fact.name"><dt>{{ fact.name }}</dt><dd>{{ fact.value }}</dd></div></template>
        <template v-else><div v-for="name in ['Processor', 'Memory', 'Free disk', 'Graphics']" :key="name"><dt>{{ name }}</dt><dd><template v-if="error">Unknown</template><span v-else class="skeleton-value wide" /></dd></div></template>
      </dl>
    </section>
    <div class="download"><DownloadPanel :progress="progress" :starting="starting" :seen="seen" :lost="lost" :refused="failure" /></div>
    <div class="tools">
      <input v-model="search" class="search" type="search" aria-label="Search models" placeholder="Search by name" autocomplete="off">
      <SelectMenu v-model:value="kind" class="filter" label="Slot" :options="kinds" />
      <button class="chip" type="button" :aria-pressed="have" @click="have = !have">Downloaded only</button>
    </div>
    <p v-if="error" class="error" role="alert">{{ catalog ? 'Refresh failed, showing older data.' : '' }} {{ error }} <RetryButton :retry="restart" /></p>
    <div class="models">
      <ModelRow v-for="model in shown" :key="model.name" :model="model" :busy="busy" :loading="busy && pressed?.model === model.name ? pressed.build : undefined" @download="download(model, $event)" @remove="ask(model, $event)" @speed="tune(model, $event)" />
      <p v-if="shown && !shown.length" class="muted">{{ catalog?.models.length ? 'No model matches this filter.' : 'The catalog has no models.' }}</p>
      <template v-if="!catalog && !error">
        <div v-for="n in 8" :key="n" class="skeleton" />
        <p class="sr-only" role="status">Loading models…</p>
      </template>
    </div>
    <SpeedDialog v-model:open="tuning" :target="speed" />
    <ConfirmDialog v-model:open="deleting" title="Delete these files?" action="Delete" :work="remove">
      {{ target?.model.title }} ({{ target?.build.quant }} / {{ target?.build.engine }}) is deleted from this device. You can download it again.
    </ConfirmDialog>
  </div>
</template>

<style scoped>
.device { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 180px), 1fr)); gap: 12px 24px; margin: 0; }
.device dt { color: var(--muted); font-size: 12px; }
.device dd { margin: 0; font-size: 15px; font-weight: 600; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.download { position: sticky; inset-block-start: 8px; z-index: 2; display: grid; gap: 8px; }
.download:not(:has(> *)) { display: none; }
.tools { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; }
.search { flex: 1 1 220px; min-width: 0; min-height: 40px; }
.filter { flex: 0 1 200px; }
.filter :deep(.dropdown-button), .chip { min-height: 40px; }
.models { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
.skeleton { height: 46px; }
@media (max-width: 767px) {
  .search, .filter { flex: 1 1 100%; }
  .search, .filter :deep(.dropdown-button), .chip { min-height: 44px; }
}
</style>
