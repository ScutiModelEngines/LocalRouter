<script setup lang="ts">
import { reactive, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { OptionField } from '../api/api'
import { errorText } from '../lib/format'
import AppDialog from '../ui/AppDialog.vue'
import Icon from '../ui/Icon.vue'
import InfoPopover from '../ui/InfoPopover.vue'
import RetryButton from '../ui/RetryButton.vue'
import { press } from '../ui/usePress'

const props = defineProps<{ target?: { model: string; title: string; engine: string } }>()
const open = defineModel<boolean>('open', { required: true })

const api = useApi()
const id = useId()
const fields = ref<OptionField[]>()
const values = reactive<Record<string, string>>({})
const errors = reactive<Record<string, string>>({})
const loadError = ref('')
const error = ref('')
const busy = ref(false)
const submit = ref<HTMLButtonElement>()
let controller: AbortController | undefined

async function load() {
  controller?.abort()
  const { signal } = controller = new AbortController()
  const { model, engine } = props.target!
  try {
    const options = await api.getOptions(model, engine, signal)
    if (signal.aborted) return false
    for (const { key } of options.fields) values[key] = String(options.values[key] ?? '')
    fields.value = options.fields
    loadError.value = ''
    return true
  } catch (caught) {
    if (!signal.aborted) loadError.value = errorText(caught)
    return false
  }
}

watch(open, (now) => {
  controller?.abort()
  if (!now) return
  fields.value = undefined
  loadError.value = error.value = ''
  for (const key of Object.keys(errors)) delete errors[key]
  void load()
})

function check({ key, min, max }: OptionField) {
  const text = values[key].trim()
  const right = !text || (/^\d+$/.test(text) && Number(text) >= min && Number(text) <= max)
  errors[key] = right ? '' : `Enter a whole number from ${min} to ${max}, or leave it empty.`
  return right
}

async function save() {
  if (busy.value || !fields.value) return
  error.value = ''
  if (!fields.value.map(check).every(Boolean)) return
  busy.value = true
  const chosen = Object.fromEntries(fields.value.flatMap(({ key }) => values[key].trim() ? [[key, Number(values[key])]] : []))
  const { model, engine } = props.target!
  const result = await press(submit.value!, () => api.saveOptions(model, engine, chosen), { lazy: true, loading: 'Saving', done: 'Saved' })
  if (result?.ok) open.value = false
  else if (result) error.value = errorText(result.error)
  busy.value = false
}
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" data-size="medium" :dismissible="!busy">
    <form novalidate @submit.prevent="save">
      <div class="row">
        <h2 :id="`${id}-title`" class="grow">Speed settings of {{ target?.title }}</h2>
        <button class="icon-button modal-close" type="button" data-close aria-label="Close" title="Close" :disabled="busy" @click="open = false"><Icon name="close" /></button>
      </div>
      <p class="hint">For every build that runs on {{ target?.engine }}. They apply the next time the slot loads.</p>
      <div class="dialog-body">
        <div v-for="field in fields" :key="field.key" class="field">
          <div class="row name"><label :for="`${id}-${field.key}`">{{ field.label }}</label><InfoPopover v-if="field.help" :label="`About ${field.label}`">{{ field.help }}</InfoPopover></div>
          <input :id="`${id}-${field.key}`" v-model="values[field.key]" inputmode="numeric" autocomplete="off" placeholder="Default" :aria-invalid="!!errors[field.key]" :aria-describedby="`${id}-${field.key}-error`">
          <p :id="`${id}-${field.key}-error`" class="field-error">{{ errors[field.key] }}</p>
        </div>
        <p v-if="loadError" class="error" role="alert">{{ loadError }} <RetryButton :retry="load" /></p>
        <template v-else-if="!fields">
          <div v-for="n in 4" :key="n" class="skeleton" />
          <p class="sr-only" role="status">Loading settings…</p>
        </template>
      </div>
      <p class="field-error" role="alert">{{ error }}</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" :disabled="busy" @click="open = false">Cancel</button>
        <button ref="submit" class="primary" type="submit" :disabled="!fields?.length" :data-widest="'Saving...\nFailed'">Save</button>
      </div>
    </form>
  </AppDialog>
</template>

<style scoped>
.dialog-body { margin-block-start: 16px; }
.name { gap: 2px; }
.name > label { font-size: 12px; font-weight: 600; }
.skeleton { height: 76px; }
.dialog-actions { margin-top: 8px; }
</style>
