<script setup lang="ts">
import { computed, ref } from 'vue'
import { useApi } from '../api/api'
import type { Slot } from '../api/api'
import { change, useData } from '../lib/data'
import SlotCard from '../slots/SlotCard.vue'
import SlotDialog from '../slots/SlotDialog.vue'
import TestDialog from '../slots/TestDialog.vue'
import { slotTitle } from '../slots/kinds'
import ConfirmDialog from '../ui/ConfirmDialog.vue'
import RetryButton from '../ui/RetryButton.vue'

const api = useApi()
const { data: slots, error, restart } = useData('slots')
const { data: connections } = useData('connections')
const active = computed(() => slots.value?.filter((slot) => slot.active).length)

const target = ref<Slot>()
const editing = ref(false)
const testing = ref(false)
const clearing = ref(false)
function edit(slot: Slot) { target.value = slot; editing.value = true }
function test(slot: Slot) { target.value = slot; testing.value = true }
function ask(slot: Slot) { target.value = slot; clearing.value = true }

async function clear() {
  const { name } = target.value!
  await api.clearSlot(name)
  await change(api, 'slots', (all) => all.map((slot) => slot.name === name
    ? { name, model: null, quant: null, engine: null, backends: [], active: false } : slot))
}
</script>

<template>
  <div class="page">
    <h2 class="sr-only">Slots</h2>
    <section class="panel head">
      <div>
        <h3>Slots</h3>
        <p class="small muted">One slot for each kind of model. A request goes to the slot of its kind, which answers with the model you choose.</p>
      </div>
      <p class="number" role="status"><template v-if="slots"><strong class="count">{{ active }}</strong> <span class="muted">of {{ slots.length }} active</span></template></p>
    </section>
    <p v-if="error" class="error" role="alert">{{ slots ? 'Refresh failed, showing older data.' : '' }} {{ error }} <RetryButton :retry="restart" /></p>
    <div class="grid cards">
      <SlotCard v-for="slot in slots" :key="slot.name" :slot-row="slot" :connections="connections" @edit="edit(slot)" @test="test(slot)" @clear="ask(slot)" />
      <template v-if="!slots && !error">
        <div v-for="n in 11" :key="n" class="skeleton" />
        <p class="sr-only" role="status">Loading slots…</p>
      </template>
    </div>
    <SlotDialog v-model:open="editing" :slot-row="target" />
    <TestDialog v-model:open="testing" :slot-row="target" />
    <ConfirmDialog v-model:open="clearing" title="Clear this slot?" action="Clear" :work="clear">
      {{ target && slotTitle(target.name) }} stops answering, and its local model is unloaded. Downloaded files stay.
    </ConfirmDialog>
  </div>
</template>

<style scoped>
.panel.head { display: flex; }
.count { font-size: 20px; }
.cards { grid-auto-rows: minmax(140px, auto); }
</style>
