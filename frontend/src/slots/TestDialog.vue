<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { Slot } from '../api/api'
import { errorText } from '../lib/format'
import AppDialog from '../ui/AppDialog.vue'
import FileAttach from '../ui/FileAttach.vue'
import Icon from '../ui/Icon.vue'
import { press } from '../ui/usePress'
import { slotTitle } from './kinds'
import { blobOf, pretty, shapeOf } from './test-form'

/** Sends one sample call to a slot. Closing it stops the call. */
const props = defineProps<{ slotRow?: Slot }>()
const open = defineModel<boolean>('open', { required: true })

const api = useApi()
const id = useId()
const shape = computed(() => shapeOf(props.slotRow?.name ?? ''))
const form = reactive({ text: '', documents: '', voice: '' })
const files = ref<File[]>([])
const error = ref('')
const running = ref(false)
const answer = ref<{ backend: string; ms: number; text?: string; audio?: string; image?: string }>()
const submit = ref<HTMLButtonElement>()
let controller: AbortController | undefined

function forget() {
  for (const url of [answer.value?.audio, answer.value?.image]) if (url) URL.revokeObjectURL(url)
  answer.value = undefined
}
function stop() {
  controller?.abort()
  controller = undefined
  running.value = false
}
watch(open, (now) => {
  stop()
  if (!now) return
  forget()
  Object.assign(form, { text: '', documents: '', voice: '' })
  files.value = []
  error.value = ''
})
onBeforeUnmount(() => { stop(); forget() })

function problem() {
  const { text, documents, voice, accept } = shape.value
  if (accept && !files.value.length) return 'Choose a file.'
  if (text && !form.text.trim()) return `Fill in “${shape.value.label}”.`
  if (documents && !form.documents.trim()) return 'Enter at least one document.'
  if (voice && !form.voice.trim()) return 'Enter a voice.'
  return ''
}

async function run() {
  if (running.value) return
  error.value = problem()
  if (error.value) return
  forget()
  running.value = true
  const mine = controller = new AbortController()
  const data = new FormData()
  for (const [name, value] of Object.entries(form)) if (value) data.append(name, value)
  if (files.value[0]) data.append('file', files.value[0])
  const result = await press(submit.value!, async () => {
    try {
      const reply = await api.testSlot(props.slotRow!.name, data, mine.signal)
      if (mine.signal.aborted) return
      answer.value = {
        backend: reply.backend, ms: reply.ms,
        text: reply.text === null ? undefined : pretty(reply.text, reply.media_type),
        audio: reply.audio_base64 ? URL.createObjectURL(blobOf(reply.audio_base64, reply.media_type)) : undefined,
        image: reply.image_base64 ? URL.createObjectURL(blobOf(reply.image_base64, 'image/png')) : undefined,
      }
    } catch (caught) {
      if (!mine.signal.aborted) error.value = errorText(caught)
      throw caught
    }
  }, { lazy: true, loading: 'Testing', done: 'Answered' })
  if (controller === mine) running.value = false
  return result
}
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" data-size="medium">
    <form novalidate @submit.prevent="run">
      <div class="row">
        <h2 :id="`${id}-title`" class="grow">Test {{ slotRow && slotTitle(slotRow.name) }}</h2>
        <button class="icon-button modal-close" type="button" aria-label="Close" title="Close" @click="open = false"><Icon name="close" /></button>
      </div>
      <div class="dialog-body">
        <div v-if="shape.text" class="field">
          <label :for="`${id}-text`">{{ shape.label }}</label>
          <textarea :id="`${id}-text`" :key="slotRow?.name" v-model="form.text" autofocus rows="3" :placeholder="shape.text" :aria-describedby="`${id}-error`" />
        </div>
        <div v-if="shape.documents" class="field">
          <label :for="`${id}-documents`">Documents, one per line</label>
          <textarea :id="`${id}-documents`" v-model="form.documents" rows="4" placeholder="First document" :aria-describedby="`${id}-error`" />
        </div>
        <div v-if="shape.voice" class="field">
          <label :for="`${id}-voice`">Voice</label>
          <input :id="`${id}-voice`" v-model="form.voice" autocomplete="off" spellcheck="false" placeholder="A voice of this model" :aria-describedby="`${id}-error`">
        </div>
        <FileAttach v-if="shape.accept" v-model="files" :label="shape.accept === 'audio/*' ? 'Choose an audio file' : 'Choose an image'" :accept="shape.accept" :max="1" :max-size="24" />
        <section class="answer" aria-label="Answer" :aria-busy="running || undefined">
          <div v-if="running" class="skeleton" />
          <template v-else-if="answer">
            <p class="row wrap small muted" role="status"><span>Answered by <strong>{{ answer.backend }}</strong></span><span class="number">{{ answer.ms }} ms</span></p>
            <pre v-if="answer.text !== undefined" tabindex="0" aria-label="Answer text">{{ answer.text || '(empty text)' }}</pre>
            <audio v-if="answer.audio" controls :src="answer.audio" />
            <img v-if="answer.image" :src="answer.image" alt="Image the model answered with">
          </template>
          <p v-else class="muted">The answer shows here.</p>
        </section>
      </div>
      <p :id="`${id}-error`" class="field-error" role="alert">{{ error }}</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" @click="open = false">{{ running ? 'Stop' : 'Close' }}</button>
        <button ref="submit" class="primary" type="submit" :data-widest="'Testing...\nAnswered\nFailed'">Test</button>
      </div>
    </form>
  </AppDialog>
</template>

<style scoped>
.answer { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; align-content: start; min-height: 96px; padding: 12px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface); }
.answer .skeleton { height: 72px; background: var(--hover); }
.answer pre { white-space: pre-wrap; overflow-wrap: anywhere; }
.answer audio { width: 100%; }
.answer img { max-width: 100%; border-radius: var(--radius); }
.dialog-actions { margin-top: 8px; }
</style>
