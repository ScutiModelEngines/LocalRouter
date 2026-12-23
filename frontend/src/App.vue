<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useApi } from './api/api'
import { errorText } from './lib/format'
import { failed } from './router'
import AppShell from './shell/AppShell.vue'
import AppDialog from './ui/AppDialog.vue'
import ConnectError from './ui/ConnectError.vue'

const api = useApi()
const route = useRoute()
const router = useRouter()
const leaving = ref(false)
const stayed = ref(false)
const error = ref('')

async function leave() {
  if (leaving.value) return
  leaving.value = true
  stayed.value = false
  try {
    await api.signOut()
    await router.replace('/login')
  } catch (caught) {
    error.value = errorText(caught)
    stayed.value = true
  } finally {
    leaving.value = false
  }
}

async function retry() {
  const { path, query, hash } = router.resolve(failed.value!.to)
  await router.replace({ path, query, hash, force: true })
  return !failed.value
}
</script>

<template>
  <ConnectError v-if="failed" :message="failed.message" :retry="retry" />
  <!-- Nothing until the first page is known. -->
  <RouterView v-else-if="route.meta.bare" />
  <AppShell v-else-if="route.matched.length" :leaving="leaving" @sign-out="leave">
    <RouterView />
  </AppShell>
  <AppDialog v-model:open="stayed" title="Not signed out">
    <p>{{ error }}</p>
    <div class="dialog-actions">
      <button class="secondary" type="button" @click="stayed = false">Close</button>
      <button class="primary" type="button" autofocus @click="leave">Try again</button>
    </div>
  </AppDialog>
</template>
