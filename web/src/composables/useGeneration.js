import { inject, reactive, ref, watch } from 'vue'
import { api } from '../api'
import { voiceInputActive } from './useVoiceInput'

export const COMPACT_WORKSPACE = '(max-width: 960px)'
export const trackSubmission = Symbol('trackSubmission')

// Each model family owns its draft; migrate the original combined form once.
export function useDraft(kind, defaults, { migrateLegacy = true } = {}) {
  const key = `h3.form.${kind}`
  let saved = {}
  try { saved = JSON.parse(localStorage.getItem(key) || (migrateLegacy ? localStorage.getItem('h3.form.v2') : null)) || {} } catch { /* private mode */ }
  const draft = reactive(Object.fromEntries(Object.entries(defaults).map(([k, v]) => [k, saved[k] ?? v])))
  watch(draft, () => { try { localStorage.setItem(key, JSON.stringify(draft)) } catch { /* quota */ } })
  return draft
}

export async function fileFrom(url, name) {
  const response = await fetch(url)
  if (!response.ok) throw new Error('The source file is no longer available.')
  const blob = await response.blob()
  return new File([blob], name, { type: blob.type })
}

export function useJobSubmission(emit) {
  const track = inject(trackSubmission, null)
  const seed = ref('')
  const submitting = ref(false)
  const error = ref('')
  async function send(fields) {
    if (submitting.value || voiceInputActive.value) return
    const compact = window.matchMedia(COMPACT_WORKSPACE).matches
    error.value = ''
    submitting.value = true
    const finish = compact ? track?.() : null
    try {
      const form = fields instanceof FormData ? fields : new FormData()
      if (!(fields instanceof FormData)) {
        for (const [key, value] of Object.entries(fields)) if (value != null) form.append(key, value)
      }
      if (seed.value.trim()) form.set('seed', seed.value.trim())
      emit('created', await api.create(form))
    } catch (e) { error.value = e.message }
    finally { submitting.value = false; finish?.() }
  }
  return { seed, submitting, error, send }
}
