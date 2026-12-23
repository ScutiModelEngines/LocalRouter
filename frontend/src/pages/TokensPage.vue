<script setup lang="ts">
import { ref } from 'vue'
import { useApi } from '../api/api'
import type { Token } from '../api/api'
import { change, useData } from '../lib/data'
import { relative, when } from '../lib/format'
import NewTokenDialog from '../tokens/NewTokenDialog.vue'
import ConfirmDialog from '../ui/ConfirmDialog.vue'
import Icon from '../ui/Icon.vue'
import RetryButton from '../ui/RetryButton.vue'

const api = useApi()
const { data: tokens, error, restart } = useData('tokens')
const adding = ref(false)
const revoking = ref(false)
const target = ref<Token>()
function ask(token: Token) { target.value = token; revoking.value = true }
async function revoke() {
  const { id } = target.value!
  await api.revokeToken(id)
  await change(api, 'tokens', (all) => all.filter((token) => token.id !== id))
}
</script>

<template>
  <div class="page">
    <h2 class="sr-only">Tokens</h2>
    <p v-if="error" class="error" role="alert">{{ tokens ? 'Refresh failed, showing older data.' : '' }} {{ error }} <RetryButton :retry="restart" /></p>
    <div class="grid cards">
      <button class="new-tile" type="button" aria-haspopup="dialog" @click="adding = true">
        <span class="plus"><Icon name="plus" /></span><strong>New token</strong><span class="small muted">For an app that calls the router.</span>
      </button>
      <article v-for="token in tokens" :key="token.id" class="card" :data-tone="token.last_used_at ? 'ok' : 'idle'">
        <header>
          <span class="mark" aria-hidden="true">{{ [...token.name][0]?.toUpperCase() }}</span>
          <div class="titles"><h3 :title="token.name">{{ token.name }}</h3><p class="state">{{ token.last_used_at ? 'Used' : 'Not used yet' }}</p></div>
          <button class="icon-button error" type="button" aria-haspopup="dialog" :aria-label="`Revoke ${token.name}`" title="Revoke" @click="ask(token)"><Icon name="trash" /></button>
        </header>
        <dl>
          <div><dt>Last used</dt><dd :title="token.last_used_at ? when(token.last_used_at) : undefined">{{ token.last_used_at ? relative(token.last_used_at) : 'Never' }}</dd></div>
          <div><dt>Created</dt><dd :title="when(token.created_at)">{{ when(token.created_at) }}</dd></div>
        </dl>
      </article>
      <template v-if="!tokens && !error"><div v-for="n in 3" :key="n" class="skeleton" /><p class="sr-only" role="status">Loading tokens…</p></template>
    </div>
    <NewTokenDialog v-model:open="adding" />
    <ConfirmDialog v-model:open="revoking" title="Revoke this token?" action="Revoke" :work="revoke">Apps that use “{{ target?.name }}” stop working at once. This cannot be undone.</ConfirmDialog>
  </div>
</template>

<style scoped>
.cards { grid-auto-rows: minmax(170px, auto); }
</style>
