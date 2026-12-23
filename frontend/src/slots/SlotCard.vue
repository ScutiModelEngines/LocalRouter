<script setup lang="ts">
import { computed } from 'vue'
import type { Connection, Slot } from '../api/api'
import Icon from '../ui/Icon.vue'
import { backendName, kindOf, slotTitle } from './kinds'

const props = defineProps<{ slotRow: Slot; connections?: Connection[] }>()
const emit = defineEmits<{ edit: []; test: []; clear: [] }>()

const title = computed(() => slotTitle(props.slotRow.name))
const kind = computed(() => kindOf(props.slotRow.name))
const filled = computed(() => !!props.slotRow.model || props.slotRow.backends.length > 0)
const state = computed(() => !filled.value ? { tone: 'idle', text: 'Empty' }
  : props.slotRow.active ? { tone: 'ok', text: 'Active' } : { tone: 'fail', text: 'Inactive' })
const testable = computed(() => props.slotRow.model && props.slotRow.active && !['video', 'music'].includes(props.slotRow.name))
const build = computed(() => [props.slotRow.quant, props.slotRow.engine].filter(Boolean).join(' / ') || 'Set by the backend')
const backends = computed(() => props.slotRow.backends.map((backend) => backendName(backend, props.connections)).join(', then '))
</script>

<template>
  <article class="card" :data-tone="state.tone">
    <header>
      <span class="mark" aria-hidden="true"><Icon :name="kind.icon" /></span>
      <div class="titles">
        <h3><button class="row-open" type="button" aria-haspopup="dialog" :aria-label="`Configure ${title}`" @click="emit('edit')">{{ title }}</button></h3>
        <p class="state">{{ state.text }}</p>
      </div>
      <button v-if="testable" class="icon-button" type="button" aria-haspopup="dialog" :aria-label="`Test ${title}`" title="Test" @click="emit('test')"><Icon name="pulse" /></button>
      <button v-if="filled" class="icon-button error" type="button" aria-haspopup="dialog" :aria-label="`Clear ${title}`" title="Clear" @click="emit('clear')"><Icon name="trash" /></button>
    </header>
    <dl v-if="filled">
      <div><dt>Model</dt><dd :title="slotRow.model ?? undefined">{{ slotRow.model ?? 'None' }}</dd></div>
      <div><dt>Build</dt><dd class="mono" :title="build">{{ build }}</dd></div>
      <div><dt>Backends</dt><dd :title="backends">{{ backends || 'None' }}</dd></div>
    </dl>
    <div v-else class="empty">
      <p class="muted">{{ kind.note }}</p>
      <p class="small choose"><Icon name="plus" />Choose a model</p>
    </div>
  </article>
</template>

<style scoped>
.empty { display: grid; gap: 12px; }
.choose { display: flex; align-items: center; gap: 6px; color: var(--accent); font-weight: 600; }
.choose .icon { width: 14px; height: 14px; }
</style>
