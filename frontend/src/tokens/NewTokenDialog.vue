<script setup lang="ts">
import { ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import { change } from '../lib/data'
import { errorText } from '../lib/format'
import AppDialog from '../ui/AppDialog.vue'
import InputGroup from '../ui/InputGroup.vue'
import { press } from '../ui/usePress'

/** Makes a token, then shows it once. */
const open = defineModel<boolean>('open', { required: true })
const api = useApi()
const id = useId()
const name = ref('')
const nameError = ref('')
const error = ref('')
const busy = ref(false)
const secret = ref('')
const submit = ref<HTMLButtonElement>()
const done = ref<HTMLButtonElement>()

watch(open, (now) => { if (now) name.value = nameError.value = error.value = secret.value = '' })
// autofocus only acts when the dialog opens.
watch(secret, () => done.value?.focus(), { flush: 'post' })

async function create() {
  if (busy.value) return
  nameError.value = name.value.trim() ? '' : 'Enter a name.'
  error.value = ''
  if (nameError.value) return
  busy.value = true
  const result = await press(submit.value!, async () => {
    const { token, ...row } = await api.createToken(name.value.trim())
    void change(api, 'tokens', (all) => [...all.filter(({ id }) => id !== row.id), row])
    secret.value = token
  }, { lazy: true, loading: 'Creating', done: 'Created' })
  if (result && !result.ok) error.value = errorText(result.error)
  busy.value = false
}
</script>

<template>
  <!-- A press outside must not lose the token: nobody can show it again. -->
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" :dismissible="!secret && !busy">
    <template v-if="secret">
      <h2 :id="`${id}-title`">Copy the new token</h2>
      <p>It shows only now. Keep it in a safe place.</p>
      <InputGroup v-model="secret" class="mono" action="copy" readonly aria-label="New token" />
      <div class="dialog-actions"><button ref="done" class="primary" type="button" @click="open = false">Done</button></div>
    </template>
    <form v-else novalidate @submit.prevent="create">
      <h2 :id="`${id}-title`">New token</h2>
      <div class="field">
        <label :for="`${id}-name`">Name</label>
        <input :id="`${id}-name`" v-model="name" autofocus autocomplete="off" placeholder="Claude Code" :aria-invalid="!!nameError" :aria-describedby="`${id}-name-error`">
        <p :id="`${id}-name-error`" class="field-error">{{ nameError }}</p>
      </div>
      <p class="field-error" role="alert">{{ error }}</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" data-close :disabled="busy" @click="open = false">Cancel</button>
        <button ref="submit" class="primary" type="submit" :data-widest="'Creating...\nFailed'">Create token</button>
      </div>
    </form>
  </AppDialog>
</template>
