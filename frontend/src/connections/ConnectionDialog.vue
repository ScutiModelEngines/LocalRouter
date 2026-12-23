<script setup lang="ts">
import { reactive, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { Connection } from '../api/api'
import { refresh } from '../lib/data'
import { errorText } from '../lib/format'
import AppDialog from '../ui/AppDialog.vue'
import PasswordField from '../ui/PasswordField.vue'
import { press } from '../ui/usePress'

/** Without `connection` it adds a new one. */
const props = defineProps<{ connection?: Connection }>()
const open = defineModel<boolean>('open', { required: true })

const api = useApi()
const id = useId()
const form = reactive({ name: '', url: '', token: '' })
const errors = reactive({ name: '', url: '', server: '' })
const busy = ref(false)
const submit = ref<HTMLButtonElement>()
watch(open, (now) => {
  // The token never stays behind in a closed dialog.
  form.token = ''
  if (!now) return
  Object.assign(form, { name: props.connection?.name ?? '', url: props.connection?.url ?? '' })
  Object.assign(errors, { name: '', url: '', server: '' })
})

const isWebAddress = (text: string) => /^https?:$/.test(URL.parse(text)?.protocol ?? '')

async function save() {
  if (busy.value) return
  const fields = { name: form.name.trim(), url: form.url.trim(), ...(form.token && { token: form.token }) }
  errors.name = fields.name ? '' : 'Enter a name.'
  errors.url = isWebAddress(fields.url) ? '' : 'Enter an address that starts with http:// or https://.'
  errors.server = ''
  if (errors.name || errors.url) return
  busy.value = true
  const result = await press(submit.value!, async () => {
    await api.saveConnection(fields, props.connection?.id)
    await refresh(api, 'connections').catch(() => {}) // it is saved; the page shows its own load error
  }, { lazy: true, loading: 'Saving', done: 'Saved' })
  if (result?.ok) open.value = false
  else if (result) errors.server = errorText(result.error)
  busy.value = false
}
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" :dismissible="!busy">
    <form novalidate @submit.prevent="save">
      <h2 :id="`${id}-title`">{{ connection ? 'Edit connection' : 'New connection' }}</h2>
      <div class="field">
        <label :for="`${id}-name`">Name</label>
        <input :id="`${id}-name`" v-model="form.name" autofocus autocomplete="off" placeholder="Remote Ollama" :aria-invalid="!!errors.name" :aria-describedby="`${id}-name-error`">
        <p :id="`${id}-name-error`" class="field-error">{{ errors.name }}</p>
      </div>
      <div class="field">
        <label :for="`${id}-url`">Address</label>
        <input :id="`${id}-url`" v-model="form.url" type="url" autocomplete="off" spellcheck="false" placeholder="http://host:11434" :aria-invalid="!!errors.url" :aria-describedby="`${id}-url-error`">
        <p :id="`${id}-url-error`" class="field-error">{{ errors.url }}</p>
      </div>
      <div class="field">
        <label :for="`${id}-token`">Token (optional)</label>
        <PasswordField :id="`${id}-token`" v-model="form.token" secret="token" autocomplete="new-password" :placeholder="connection?.has_token ? 'Saved. Type to replace it.' : 'Bearer token'" />
      </div>
      <p class="field-error" role="alert">{{ errors.server }}</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" data-close :disabled="busy" @click="open = false">Cancel</button>
        <button ref="submit" class="primary" type="submit" :data-widest="'Saving...\nFailed'">Save</button>
      </div>
    </form>
  </AppDialog>
</template>
