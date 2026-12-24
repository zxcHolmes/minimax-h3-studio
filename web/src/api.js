import { shallowRef } from 'vue'

export const modelRequirement = shallowRef(null)
export const authRequired = shallowRef(false)
export const authEnabled = shallowRef(false)
export const navigateToModels = Symbol('navigateToModels')

async function request(method, url, body, headers) {
  const res = await fetch(url, { method, body, headers })
  const payload = await res.json().catch(() => ({}))
  if (!res.ok) {
    if (res.status === 401 && url !== '/api/auth/login') authRequired.value = true
    const error = new Error(payload.message || payload.error || `${res.status} ${res.statusText}`)
    error.status = res.status
    throw error
  }
  if (payload && typeof payload === 'object' && 'success' in payload) {
    if (!payload.success) {
      const error = new Error(payload.message || 'Request failed')
      error.status = res.status
      const errData = payload.data && typeof payload.data === 'object' ? payload.data : {}
      if (errData.model_id) {
        error.modelsUrl = errData.models_url
        modelRequirement.value = { message: error.message, url: error.modelsUrl }
      }
      throw error
    }
    return payload.data !== undefined ? payload.data : payload
  }
  return payload
}

export const api = {
  authStatus: () => request('GET', '/api/auth/status'),
  login: (password) => request(
    'POST',
    '/api/auth/login',
    JSON.stringify({ password }),
    { 'Content-Type': 'application/json' },
  ),
  logout: () => request('POST', '/api/auth/logout'),
  health: () => request('GET', '/api/health'),
  presets: () => request('GET', '/api/presets'),
  environment: () => request('GET', '/api/environment'),
  models: (source) => request('GET', `/api/models?source=${encodeURIComponent(source)}&storage=1`),
  model: (id) => request('GET', `/api/models/${encodeURIComponent(id)}`),
  pauseModel: (id, source) => request('POST', `/api/models/${encodeURIComponent(id)}/pause?source=${encodeURIComponent(source)}`),
  prepareModel: (id, source) => request('POST', `/api/models/${encodeURIComponent(id)}/prepare?source=${encodeURIComponent(source)}`),
  job: (id) => request('GET', `/api/jobs/${id}`),
  // One page of jobs, newest first, returning { items, total }.
  jobs: async (limit, offset = 0, kind = '', imageModel = '', audioModel = '', before = null) => {
    const query = new URLSearchParams({ limit, offset })
    if (kind) query.set('kind', kind)
    if (imageModel) query.set('image_model', imageModel)
    if (audioModel) query.set('audio_model', audioModel)
    if (before) query.set('before', `${before.created_at},${before.id}`)
    const data = await request('GET', `/api/jobs?${query}`)
    if (Array.isArray(data)) {
      return { items: data, total: data.length }
    }
    const items = Array.isArray(data?.list) ? data.list : []
    return { items, total: Number(data?.total ?? items.length) }
  },
  create: (form) => request('POST', '/api/jobs', form),
  cancel: (id) => request('POST', `/api/jobs/${id}/cancel`),
  upscale: (id, upscaler, target) => {
    const form = new FormData()
    form.append('upscaler', upscaler)
    form.append('target', target)
    return request('POST', `/api/jobs/${id}/upscale`, form)
  },
  exportVideo: async (id, fps, signal) => {
    const res = await fetch(`/api/jobs/${id}/export`, {
      method: 'POST', body: new URLSearchParams({ fps }), signal,
    })
    const contentType = res.headers.get('Content-Type') || ''
    if (!res.ok || contentType.includes('application/json')) {
      if (res.status === 401) authRequired.value = true
      const payload = await res.json().catch(() => ({}))
      const error = new Error(payload.message || payload.error || `${res.status} ${res.statusText}`)
      error.status = res.status
      throw error
    }
    return res.blob()
  },
  remove: (id) => request('DELETE', `/api/jobs/${id}`),
  dictate: (blob, filename = 'recording.webm', language = 'auto') => {
    const form = new FormData()
    form.append('audio', blob, filename)
    if (language && language !== 'auto') form.append('language', language)
    return request('POST', '/api/dictate', form)
  },
}
