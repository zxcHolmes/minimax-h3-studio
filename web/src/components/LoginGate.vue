<script setup>
import { onMounted, ref } from 'vue'
import { api } from '../api'
import Logo from './Logo.vue'

const emit = defineEmits(['authenticated'])

const password = ref('')
const error = ref('')
const busy = ref(false)
const input = ref(null)

onMounted(() => {
  input.value?.focus()
})

async function submit() {
  if (!password.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await api.login(password.value)
    password.value = ''
    emit('authenticated')
  } catch (err) {
    error.value = err.message || 'Sign in failed.'
    input.value?.select()
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="auth-screen">
    <form class="auth-card" @submit.prevent="submit">
      <div class="auth-brand">
        <Logo :size="28" :live="false" />
        <span>MiniMax-H3 Studio</span>
      </div>
      <p class="auth-subtitle">Enter the server password to continue.</p>
      <label class="field">
        <span class="field-label">Password</span>
        <input
          ref="input"
          v-model="password"
          class="input"
          type="password"
          autocomplete="current-password"
          placeholder="Server password"
          :disabled="busy"
          required
        />
      </label>
      <p v-if="error" class="auth-error" role="alert">{{ error }}</p>
      <button class="btn primary auth-submit" type="submit" :disabled="busy || !password">
        {{ busy ? 'Signing in…' : 'Sign in' }}
      </button>
    </form>
  </main>
</template>

<style scoped>
.auth-screen {
  min-height: 100dvh;
  display: grid;
  place-items: center;
  padding: 24px;
  background: var(--bg);
}
.auth-card {
  width: 100%;
  max-width: 380px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 28px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--r-card);
  box-shadow: var(--shadow);
}
.auth-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 16px;
  font-weight: 650;
  letter-spacing: -.01em;
}
.auth-subtitle {
  margin: -6px 0 0;
  font-size: 13px;
  color: var(--text-2);
}
.auth-error {
  margin: 0;
  font-size: 13px;
  color: var(--live);
}
.auth-submit {
  width: 100%;
  padding: 9px 16px;
}
</style>
