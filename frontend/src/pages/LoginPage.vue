<script setup lang="ts">
import { nextTick, onMounted, ref, useId } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useApi } from '../api/api'
import { errorText } from '../lib/format'
import { afterLogin } from '../router'
import AuthFrame from '../ui/AuthFrame.vue'
import PasswordField from '../ui/PasswordField.vue'

const api = useApi()
const route = useRoute()
const router = useRouter()
const id = useId()
const password = ref('')
const error = ref('')
const working = ref(false)
const field = ref<InstanceType<typeof PasswordField>>()
onMounted(() => field.value?.focus())

async function submit() {
  if (working.value) return
  error.value = password.value ? '' : 'Enter the password.'
  if (error.value) return
  working.value = true
  try {
    await api.signIn(password.value)
    await router.replace(afterLogin(router, route.query.next))
  } catch (caught) {
    error.value = errorText(caught)
    working.value = false
    await nextTick()
    field.value?.focus()
  }
}
</script>

<template>
  <AuthFrame heading="Log in" :working="working" step="Logging you in…">
    <form class="auth-form" novalidate @submit.prevent="submit">
      <div class="auth-field">
        <label :for="`${id}-password`">Password</label>
        <PasswordField :id="`${id}-password`" ref="field" v-model="password" autocomplete="current-password" placeholder="Your admin password"
          :aria-invalid="!!error" :aria-describedby="`${id}-error`" />
        <span :id="`${id}-error`" class="field-error" role="alert">{{ error }}</span>
      </div>
      <button class="primary" type="submit">Log in</button>
    </form>
  </AuthFrame>
</template>
