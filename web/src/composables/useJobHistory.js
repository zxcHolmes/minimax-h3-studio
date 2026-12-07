import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { api, authRequired } from '../api'

const PAGE_SIZE = 24
const isActive = (job) => job.status === 'queued' || job.status === 'running'
const newestFirst = (a, b) => b.created_at - a.created_at || b.id.localeCompare(a.id)

function mergeJobs(existing, incoming) {
  const byId = new Map(existing.map((job) => [job.id, job]))
  for (const job of incoming) byId.set(job.id, job)
  return [...byId.values()].sort(newestFirst)
}

function matchesHistory(job, history) {
  if (history.imageModel) return job.image_model === history.imageModel
  if (history.audioModel) return job.audio_model === history.audioModel
  if (history.kind === 'music') return job.mode === 't2m'
  if (history.kind === '3d') return job.mode === 'i23d'
  if (history.kind === 'remove_background') return job.mode === 'remove_background'
  if (history.kind === 'vision') return job.mode === 'vision'
  return ['t2v', 'i2v', 'fl2v', 'r2v', 'upscale'].includes(job.mode)
}

export function useJobHistory(history, compact, scroller) {
  const health = ref(null)
  const jobs = ref(null)
  const total = ref(0)
  const page = ref(1)
  const offline = ref(false)
  const loadingEarlier = ref(false)
  const earlierError = ref(false)
  const earlierExhausted = ref(false)
  const ready = computed(() => health.value?.state === 'ready')
  const canLoadEarlier = computed(() => compact.value && jobs.value?.length > 0
    && jobs.value.length < total.value && !earlierExhausted.value)
  const displayJobs = computed(() => compact.value && jobs.value ? jobs.value.slice().reverse() : jobs.value)
  const pages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))
  const pageList = computed(() => {
    const n = pages.value, cur = page.value
    const keep = [...new Set([1, n, cur - 1, cur, cur + 1])].filter((p) => p >= 1 && p <= n).sort((a, b) => a - b)
    return keep.flatMap((p, i) => (i && p - keep[i - 1] > 1 ? [null, p] : [p]))
  })
  let timer
  let refreshVersion = 0
  let historyVersion = 0

  function fetchPage(offset = 0, before = null) {
    const { kind, imageModel, audioModel } = history.value
    return api.jobs(PAGE_SIZE, offset, kind, imageModel, audioModel, before)
  }

  function nearLatest() {
    const element = scroller.value
    return !!element && element.scrollHeight - element.clientHeight - element.scrollTop < 65
  }

  async function showLatest() {
    await nextTick()
    if (compact.value && scroller.value) scroller.value.scrollTop = scroller.value.scrollHeight
  }

  async function refresh() {
    if (authRequired.value) {
      clearTimeout(timer)
      return
    }
    const version = ++refreshVersion
    clearTimeout(timer)
    try {
      const [h, newest] = await Promise.all([api.health(), fetchPage((page.value - 1) * PAGE_SIZE)])
      if (version !== refreshVersion) return
      if (h?.auth_required) {
        authRequired.value = true
        return
      }
      health.value = h
      total.value = newest.total
      offline.value = false
      if (!compact.value) {
        if (!newest.items.length && page.value > 1) {
          page.value = pages.value
          return refresh()
        }
        jobs.value = newest.items
      } else {
        const follow = !jobs.value || nearLatest()
        const boundary = newest.items.at(-1)
        const previous = jobs.value || []
        const retained = newest.items.length === PAGE_SIZE
          ? previous.filter((job) => newestFirst(job, boundary) > 0) : []
        jobs.value = mergeJobs(retained, newest.items)
        if (follow) showLatest()

        // Tasks scrolled out of the newest page still need final progress and output updates.
        const olderActive = retained.filter(isActive)
        if (olderActive.length) {
          const updated = await Promise.all(olderActive.map((job) => api.job(job.id).catch(() => null)))
          if (version !== refreshVersion) return
          const visible = new Set(jobs.value.map((job) => job.id))
          jobs.value = mergeJobs(jobs.value, updated.filter((job) => job && visible.has(job.id)))
          if (nearLatest()) showLatest()
        }
      }
    } catch (err) {
      if (version !== refreshVersion) return
      if (err?.status === 401 || authRequired.value) return
      offline.value = true
    }
    if (authRequired.value) return
    const active = health.value?.running || health.value?.queued || jobs.value?.some(isActive)
    timer = setTimeout(refresh, active || !ready.value ? 1500 : 8000)
  }

  async function loadEarlier() {
    if (!canLoadEarlier.value || loadingEarlier.value) return
    const version = historyVersion
    const boundary = jobs.value.at(-1)
    const element = scroller.value
    loadingEarlier.value = true
    earlierError.value = false
    try {
      const older = await fetchPage(0, boundary)
      if (version !== historyVersion) return
      const height = element.scrollHeight
      const top = element.scrollTop
      jobs.value = mergeJobs(jobs.value, older.items)
      await nextTick()
      if (version !== historyVersion) return
      element.scrollTop = top + element.scrollHeight - height
      earlierExhausted.value = older.items.length < PAGE_SIZE
    } catch {
      if (version === historyVersion) earlierError.value = true
    } finally {
      if (version === historyVersion) loadingEarlier.value = false
    }
  }

  function onHistoryScroll(event) {
    if (compact.value && event.target.scrollTop < 100 && !earlierError.value) loadEarlier()
  }

  function created(job) {
    if (compact.value && job && matchesHistory(job, history.value)) {
      const existing = jobs.value || []
      if (!existing.some((item) => item.id === job.id)) total.value++
      jobs.value = mergeJobs(existing, [job])
      showLatest()
    }
    page.value = 1
    refresh()
  }

  function forget(job) {
    if (compact.value && jobs.value) jobs.value = jobs.value.filter((item) => item.id !== job.id)
    refresh()
  }

  function goTo(target) {
    if (target === page.value || target < 1 || target > pages.value) return
    page.value = target
    refresh()
    scroller.value?.scrollIntoView({ behavior: 'smooth' })
  }

  watch(authRequired, (blocked) => {
    if (blocked) {
      refreshVersion++
      clearTimeout(timer)
    }
  })
  watch([() => history.value.kind, () => history.value.imageModel, () => history.value.audioModel, compact], () => {
    if (authRequired.value) return
    historyVersion++
    page.value = 1
    total.value = 0
    jobs.value = null
    loadingEarlier.value = earlierError.value = earlierExhausted.value = false
    refresh()
  })
  onUnmounted(() => { historyVersion++; refreshVersion++; clearTimeout(timer) })
  return { health, ready, offline, jobs: displayJobs, total, page, pages, pageList,
    loadingEarlier, earlierError, canLoadEarlier, loadEarlier, onHistoryScroll,
    nearLatest, showLatest, refresh, created, forget, goTo }
}
