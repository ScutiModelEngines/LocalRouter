<script setup lang="ts">
import { ref } from 'vue'
import { useApi } from '../api/api'
import type { Connection } from '../api/api'
import ConnectionDialog from '../connections/ConnectionDialog.vue'
import { change, useData } from '../lib/data'
import ConfirmDialog from '../ui/ConfirmDialog.vue'
import Icon from '../ui/Icon.vue'
import RetryButton from '../ui/RetryButton.vue'

const api = useApi()
const { data: connections, error, restart } = useData('connections')
const target = ref<Connection>()
const editing = ref(false)
const removing = ref(false)
function edit(connection?: Connection) { target.value = connection; editing.value = true }
function ask(connection: Connection) { target.value = connection; removing.value = true }
async function remove() {
  const { id } = target.value!
  await api.removeConnection(id)
  await change(api, 'connections', (all) => all.filter((connection) => connection.id !== id))
}
</script>

<template>
  <div class="page">
    <h2 class="sr-only">Connections</h2>
    <p v-if="error" class="error" role="alert">{{ connections ? 'Refresh failed, showing older data.' : '' }} {{ error }} <RetryButton :retry="restart" /></p>
    <div class="grid cards">
      <button class="new-tile" type="button" aria-haspopup="dialog" @click="edit()">
        <span class="plus"><Icon name="plus" /></span><strong>New connection</strong><span class="small muted">A model server a slot can use as a backend.</span>
      </button>
      <article v-for="connection in connections" :key="connection.id" class="card">
        <header>
          <span class="mark" aria-hidden="true"><Icon name="plug" /></span>
          <div class="titles"><h3><button class="row-open" type="button" aria-haspopup="dialog" :aria-label="`Edit ${connection.name}`" :title="connection.name" @click="edit(connection)">{{ connection.name }}</button></h3></div>
          <button class="icon-button error" type="button" aria-haspopup="dialog" :aria-label="`Delete ${connection.name}`" title="Delete" @click="ask(connection)"><Icon name="trash" /></button>
        </header>
        <dl>
          <div><dt>Address</dt><dd class="mono" :title="connection.url">{{ connection.url }}</dd></div>
          <div><dt>Token</dt><dd>{{ connection.has_token ? 'Saved' : 'None' }}</dd></div>
        </dl>
      </article>
      <template v-if="!connections && !error"><div v-for="n in 3" :key="n" class="skeleton" /><p class="sr-only" role="status">Loading connections…</p></template>
    </div>
    <ConnectionDialog v-model:open="editing" :connection="target" />
    <ConfirmDialog v-model:open="removing" title="Delete this connection?" action="Delete" :work="remove">
      The address and token of “{{ target?.name }}” are deleted. This cannot be undone.
    </ConfirmDialog>
  </div>
</template>

<style scoped>
.cards { grid-auto-rows: minmax(170px, auto); }
</style>
