<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { Slot } from '../api/api'
import { refresh, useData } from '../lib/data'
import { errorText } from '../lib/format'
import AppDialog from '../ui/AppDialog.vue'
import Icon from '../ui/Icon.vue'
import RetryButton from '../ui/RetryButton.vue'
import SelectMenu from '../ui/SelectMenu.vue'
import { press } from '../ui/usePress'
import BackendList from './BackendList.vue'
import { buildNotes, choicesOf, draftOf, hasLocal, keepUsable, slotFields } from './draft'
import type { SlotDraft } from './draft'
import { slotTitle } from './kinds'

const props = defineProps<{ slotRow?: Slot }>()
const open = defineModel<boolean>('open', { required: true })

const api = useApi()
const id = useId()
const { data: catalog, error: catalogError, restart: loadCatalog } = useData('models')
const { data: connections, error: connectionsError, restart: loadConnections } = useData('connections')
const draft = ref<SlotDraft>()
const error = ref('')
const busy = ref(false)
const submit = ref<HTMLButtonElement>()

const models = computed(() => catalog.value?.models.filter(({ slot }) => slot === props.slotRow?.name) ?? [])
const loadError = computed(() => (!catalog.value && catalogError.value) || (!connections.value && connectionsError.value) || '')
const local = computed(() => !!draft.value && hasLocal(draft.value))
const choices = computed(() => draft.value ? choicesOf(draft.value, models.value) : { quants: [], engines: [] })
const notes = computed(() => draft.value && local.value ? buildNotes(draft.value.model, models.value) : [])
const same = (values: string[]) => values.map((value) => ({ value, label: value }))

watch([open, () => !!catalog.value && !!connections.value], ([now, ready], [before]) => {
  if (!now) return
  if (!before) {
    draft.value = undefined
    error.value = ''
  }
  if (ready && !draft.value) draft.value = draftOf(props.slotRow!, models.value)
})

// Without a local backend the model needs a typed name; start from the chosen one.
watch(local, (now) => { if (!now && draft.value) draft.value.remoteName ||= draft.value.model })

const choose = (fields: Partial<SlotDraft>) => { draft.value = keepUsable({ ...draft.value!, ...fields }, models.value) }

async function retry() {
  const results = await Promise.all([loadCatalog(), loadConnections()])
  return results.every(Boolean)
}

async function save() {
  if (busy.value || !draft.value) return
  const fields = slotFields(draft.value)
  error.value = typeof fields === 'string' ? fields : ''
  if (typeof fields === 'string') return
  busy.value = true
  const { name } = props.slotRow!
  const result = await press(submit.value!, async () => {
    try {
      await api.saveSlot(name, fields)
    } finally {
      // A model that does not load can still leave the new choice saved.
      await refresh(api, 'slots').catch(() => {})
    }
  }, { lazy: true, loading: 'Loading model', done: 'Saved' })
  if (result?.ok) open.value = false
  else if (result) error.value = errorText(result.error)
  busy.value = false
}
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" data-size="medium" :dismissible="!busy">
    <form novalidate @submit.prevent="save">
      <div class="row">
        <h2 :id="`${id}-title`" class="grow">{{ slotRow && slotTitle(slotRow.name) }} slot</h2>
        <button class="icon-button modal-close" type="button" data-close aria-label="Close" title="Close" :disabled="busy" @click="open = false"><Icon name="close" /></button>
      </div>
      <div class="dialog-body">
        <template v-if="draft">
          <template v-if="local">
            <div class="field">
              <span class="label">Model</span>
              <SelectMenu :value="draft.model" label="Choose a model" :options="models.map(({ name, title }) => ({ value: name, label: title }))" @update:value="choose({ model: $event, quant: '', engine: '' })" />
            </div>
            <div class="field-row">
              <div class="field">
                <span class="label">Build</span>
                <SelectMenu :value="draft.quant" :label="draft.model && !choices.quants.length ? 'No build is ready' : 'Choose a build'" :options="same(choices.quants)" :disabled="!choices.quants.length" @update:value="choose({ quant: $event, engine: '' })" />
              </div>
              <div class="field">
                <span class="label">Engine</span>
                <SelectMenu :value="draft.engine" label="Choose an engine" :options="same(choices.engines)" :disabled="!choices.engines.length" @update:value="choose({ engine: $event })" />
              </div>
            </div>
            <details v-if="notes.length" :open="!choices.quants.length">
              <summary>Notes on {{ notes.length }} {{ notes.length === 1 ? 'build' : 'builds' }}</summary>
              <ul class="notes"><li v-for="note in notes" :key="note.name"><span class="mono">{{ note.name }}</span><span class="muted">{{ note.text }}</span></li></ul>
            </details>
          </template>
          <div v-else class="field">
            <label :for="`${id}-name`">Model name</label>
            <input :id="`${id}-name`" v-model="draft.remoteName" autocomplete="off" spellcheck="false" placeholder="Model name callers will use">
            <p v-if="!models.length" class="hint">The catalog has no model for this slot, so it needs a connection.</p>
          </div>
          <BackendList v-model="draft.backends" :connections="connections!" :can-local="models.length > 0" />
        </template>
        <p v-else-if="loadError" class="error" role="alert">{{ loadError }} <RetryButton :retry="retry" /></p>
        <template v-else>
          <div v-for="n in 3" :key="n" class="skeleton" />
          <p class="sr-only" role="status">Loading models and connections…</p>
        </template>
      </div>
      <p class="field-error" role="alert">{{ error }}</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" :disabled="busy" @click="open = false">Cancel</button>
        <button ref="submit" class="primary" type="submit" autofocus :disabled="!draft" :data-widest="'Loading model...\nFailed'">Save</button>
      </div>
    </form>
  </AppDialog>
</template>

<style scoped>
.skeleton { height: 64px; }
.notes { display: grid; gap: 8px; padding: 0; list-style: none; }
.notes li { display: grid; overflow-wrap: anywhere; }
.dialog-actions { margin-top: 8px; }
</style>
