<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import Icon from './Icon.vue'

/** Collects files from a button or by drag and drop. Sending them is up to the page. */
const props = withDefaults(defineProps<{
  label?: string
  button?: 'label' | 'icon'
  drop?: boolean
  /** As on a file input: `image/*,.pdf`. Dropped files are checked too. */
  accept?: string
  /** With 1, a new file takes the place of the old one. */
  max?: number
  /** Per file, in MB. */
  maxSize?: number
}>(), { label: 'Choose files', button: 'label', drop: true, max: 10, maxSize: 10 })
const files = defineModel<File[]>({ required: true })

const input = ref<HTMLInputElement>()
const trigger = ref<HTMLButtonElement>()
const near = ref(false)
const over = ref(false)
const problems = ref<string[]>([])

const size = (bytes: number) => bytes < 1024 ? `${bytes} B` : bytes < 1024 ** 2 ? `${Math.round(bytes / 1024)} KB` : `${(bytes / 1024 ** 2).toFixed(1)} MB`
const same = (a: File, b: File) => a.name === b.name && a.size === b.size && a.lastModified === b.lastModified

function allowed({ name, type }: File) {
  const rules = props.accept?.toLowerCase().split(',').map((rule) => rule.trim()).filter(Boolean)
  return !rules?.length || rules.some((rule) => rule.startsWith('.') ? name.toLowerCase().endsWith(rule)
    : rule.endsWith('/*') ? type.startsWith(rule.slice(0, -1)) : type === rule)
}

function add(added: File[]) {
  problems.value = []
  const next = props.max === 1 ? [] : [...files.value]
  let left = 0
  for (const file of added) {
    if (!allowed(file)) problems.value.push(`“${file.name}” has a type that is not allowed.`)
    else if (file.size > props.maxSize * 1024 ** 2) problems.value.push(`“${file.name}” is larger than ${props.maxSize} MB.`)
    else if (next.some((other) => same(other, file))) continue
    else if (next.length >= props.max) left++
    else next.push(file)
  }
  if (left) problems.value.push(`Only ${props.max} ${props.max === 1 ? 'file fits' : 'files fit'}. Left out: ${left}.`)
  if (next.length) files.value = next
}
function remove(file: File) {
  files.value = files.value.filter((other) => other !== file)
  problems.value = []
  trigger.value?.focus()
}
function onPick() {
  add([...input.value!.files ?? []])
  input.value!.value = '' // the same file can be chosen again
}

const hasFiles = (event: DragEvent) => !!event.dataTransfer?.types.includes('Files')
function onOver(event: DragEvent) {
  if (!props.drop || !hasFiles(event)) return
  event.preventDefault()
  event.dataTransfer!.dropEffect = 'copy'
  over.value = true
}
function onLeave(event: DragEvent) {
  if (!(event.currentTarget as Element).contains(event.relatedTarget as Node | null)) over.value = false
}
function onDrop(event: DragEvent) {
  if (!props.drop || !hasFiles(event)) return
  event.preventDefault()
  near.value = over.value = false
  const items = [...event.dataTransfer!.items ?? []].filter(({ kind }) => kind === 'file')
  const dropped = [...event.dataTransfer!.files]
  const real = dropped.filter((_, index) => !items[index]?.webkitGetAsEntry?.()?.isDirectory)
  add(real)
  if (real.length < dropped.length) problems.value.push('Folders cannot be attached.')
}

// A file dropped beside the field would otherwise replace the whole page.
function onWindowOver(event: DragEvent) {
  if (!hasFiles(event)) return
  near.value = true
  if (event.defaultPrevented) return
  event.preventDefault()
  event.dataTransfer!.dropEffect = 'none'
}
const onWindowLeave = (event: DragEvent) => { if (!event.relatedTarget) near.value = over.value = false }
const onWindowDrop = (event: DragEvent) => { if (hasFiles(event)) event.preventDefault(); near.value = over.value = false }
onMounted(() => {
  addEventListener('dragover', onWindowOver)
  addEventListener('dragleave', onWindowLeave)
  addEventListener('drop', onWindowDrop)
})
onBeforeUnmount(() => {
  removeEventListener('dragover', onWindowOver)
  removeEventListener('dragleave', onWindowLeave)
  removeEventListener('drop', onWindowDrop)
})
</script>

<template>
  <div class="attach">
    <input ref="input" type="file" hidden :accept="accept" :multiple="max > 1" @change="onPick">
    <div class="place" :class="{ drop, compact: button === 'icon', near: drop && near, over }" @click="input!.click()" @dragenter="onOver" @dragover="onOver" @dragleave="onLeave" @drop="onDrop">
      <button v-if="button === 'icon'" ref="trigger" class="icon-button" type="button" :aria-label="label" :title="label"><Icon name="attach" /></button>
      <button v-else ref="trigger" class="secondary" type="button"><Icon name="attach" />{{ label }}</button>
      <span v-if="drop" class="hint">{{ over ? 'Let go to attach' : 'or drop files here' }}</span>
    </div>
    <ul v-if="files.length" class="files">
      <li v-for="file in files" :key="`${file.name} ${file.size} ${file.lastModified}`">
        <Icon name="file" /><span class="grow name">{{ file.name }}</span><span class="muted small number">{{ size(file.size) }}</span>
        <button class="icon-button remove" type="button" :aria-label="`Remove ${file.name}`" title="Remove" @click="remove(file)"><Icon name="close" /></button>
      </li>
    </ul>
    <p class="field-error" role="alert"><span v-for="problem in problems" :key="problem">{{ problem }} </span></p>
  </div>
</template>

<style scoped>
.attach { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
.place { display: flex; align-items: center; gap: 8px; }
.place:not(.drop) { justify-self: start; }
.place.drop { flex-direction: column; justify-content: center; min-height: 112px; padding: 16px; border: 1px dashed var(--edge); border-radius: var(--radius); cursor: pointer; transition: border-color .12s, background-color .12s; }
.place.drop.compact { flex-direction: row; justify-content: flex-start; min-height: 44px; padding: 4px 8px; }
.place.drop:hover { border-color: var(--muted); }
.place.near { border-color: var(--accent); }
.place.over { border-style: solid; background: var(--accent-soft); }
.place.over > * { pointer-events: none; }
.secondary { display: inline-flex; align-items: center; gap: 8px; }
.name { min-width: 0; overflow-wrap: anywhere; }
.files { margin: 0; padding: 0; border: 1px solid var(--line); border-radius: var(--radius); list-style: none; }
.files li { display: flex; align-items: center; gap: 10px; min-height: 44px; padding: 4px 8px 4px 12px; }
.files li + li { border-top: 1px solid var(--line); }
.remove { position: relative; width: 28px; height: 28px; }
.remove::before { content: ""; position: absolute; inset: -8px; }
</style>
