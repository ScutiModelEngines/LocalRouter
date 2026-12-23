<script setup lang="ts">
import { computed, nextTick, ref, useId } from 'vue'
import type { Backend, Connection } from '../api/api'
import Icon from '../ui/Icon.vue'
import SelectMenu from '../ui/SelectMenu.vue'
import { localBackend } from './draft'
import { backendName } from './kinds'

/** The backends of a slot, tried from top to bottom. */
const props = defineProps<{ connections: Connection[]; canLocal: boolean }>()
const backends = defineModel<Backend[]>({ required: true })
const id = useId()
const list = ref<HTMLElement>()

const options = computed(() => [
  ...(props.canLocal && !backends.value.some(({ kind }) => kind === 'local') ? [{ value: 'local', label: 'Local' }] : []),
  ...props.connections.map(({ id, name }) => ({ value: String(id), label: name })),
])

function add(value: string) {
  backends.value = [...backends.value, value === 'local' ? localBackend() : { kind: 'connection', connection_id: Number(value), remote_model: '' }]
}

/** The rows are drawn again, so the focus goes back by hand. */
async function focusRow(index: number, action: string) {
  await nextTick()
  const row = list.value?.children[index]
  const button = row?.querySelector<HTMLElement>(`[data-action=${action}]:not(:disabled)`) ?? row?.querySelector<HTMLElement>('button:not(:disabled)')
  ;(button ?? list.value?.parentElement?.querySelector<HTMLElement>('.dropdown-button'))?.focus()
}
function move(index: number, step: number) {
  const next = [...backends.value]
  next.splice(index + step, 0, ...next.splice(index, 1))
  backends.value = next
  void focusRow(index + step, step < 0 ? 'up' : 'down')
}
function remove(index: number) {
  backends.value = backends.value.filter((_, at) => at !== index)
  void focusRow(Math.min(index, backends.value.length - 1), 'remove')
}
</script>

<template>
  <section class="backends" :aria-labelledby="`${id}-title`">
    <div>
      <h3 :id="`${id}-title`">Backends</h3>
      <p class="hint">Tried from top to bottom until one answers.</p>
    </div>
    <ol v-if="backends.length" ref="list" class="rows">
      <li v-for="(backend, index) in backends" :key="index">
        <span class="place number" aria-hidden="true">{{ index + 1 }}</span>
        <strong class="name">{{ backendName(backend, connections) }}</strong>
        <input v-if="backend.kind === 'connection'" v-model="backend.remote_model" class="grow" autocomplete="off" spellcheck="false"
          :aria-label="`Model name at ${backendName(backend, connections)} (optional)`" placeholder="Same model name">
        <span v-else class="grow muted">Runs on this device</span>
        <span class="actions">
          <button class="icon-button" type="button" data-action="up" :disabled="index === 0" :aria-label="`Move backend ${index + 1} up`" title="Move up" @click="move(index, -1)"><Icon name="up" /></button>
          <button class="icon-button" type="button" data-action="down" :disabled="index === backends.length - 1" :aria-label="`Move backend ${index + 1} down`" title="Move down" @click="move(index, 1)"><Icon name="lower" /></button>
          <button class="icon-button error" type="button" data-action="remove" :aria-label="`Remove backend ${index + 1}`" title="Remove" @click="remove(index)"><Icon name="trash" /></button>
        </span>
      </li>
    </ol>
    <SelectMenu value="" :label="options.length ? 'Add a backend' : 'No more backends to add'" :options="options" :disabled="!options.length" @update:value="add" />
  </section>
</template>

<style scoped>
.backends { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
.rows { margin: 0; padding: 0; border: 1px solid var(--line); border-radius: var(--radius); list-style: none; }
.rows > li { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; min-height: 48px; padding: 6px 8px 6px 12px; }
.rows > li + li { border-top: 1px solid var(--line); }
.actions { display: flex; margin-inline-start: auto; }
.place { color: var(--muted); }
.name { min-width: 96px; overflow-wrap: anywhere; }
.grow { min-width: 120px; }
input { min-height: 32px; }
</style>
