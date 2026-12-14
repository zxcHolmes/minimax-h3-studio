<script setup>
import { computed, nextTick, onMounted, onUnmounted, provide, ref, watch } from 'vue'
import { PhCaretLeft, PhCaretRight, PhFilmSlate, PhSignOut, PhSlidersHorizontal } from '@phosphor-icons/vue'
import { api, authEnabled, authRequired, navigateToModels } from './api'
import { useJobHistory } from './composables/useJobHistory'
import { COMPACT_WORKSPACE, trackSubmission } from './composables/useGeneration'
import { voiceInputActive, voiceInputContext } from './composables/useVoiceInput'
import ConfirmDialog from './components/ConfirmDialog.vue'
import SavePromptDialog from './components/SavePromptDialog.vue'
import EnvironmentPage from './components/EnvironmentPage.vue'
import GenerateForm from './components/GenerateForm.vue'
import JobCard from './components/JobCard.vue'
import LoginGate from './components/LoginGate.vue'
import ModelInventory from './components/ModelInventory.vue'
import ModeNav from './components/ModeNav.vue'
import TransportControls from './components/TransportControls.vue'
import { generationModes, historyForMode, initialMode } from './generationModes'
import Logo from './components/Logo.vue'

const mode = ref(initialMode())
const location = ref(window.location.pathname + window.location.hash)
const modelsPage = computed(() => location.value.split('#')[0] === '/models')
const environmentPage = computed(() => location.value.split('#')[0] === '/environment')
const utilityPage = computed(() => modelsPage.value || environmentPage.value)
const selectedModel = computed(() => modelsPage.value ? location.value.split('#')[1] || '' : '')

function syncLocation() {
  location.value = window.location.pathname + window.location.hash
}

function navigate(event) {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  const target = event.currentTarget.getAttribute('href')
  if (health.value?.setup_required && target !== '/environment') return
  if (target !== location.value) window.history.pushState(null, '', target)
  syncLocation()
  window.scrollTo(0, 0)
}

provide(navigateToModels, navigate)
const history = computed(() => historyForMode(mode.value))
const toolLabel = computed(() => generationModes.find((item) => item.id === mode.value)?.label)
const composerScroll = ref(null)
const dailies = ref(null)
const media = window.matchMedia(COMPACT_WORKSPACE)
const compact = ref(media.matches)
const settingsOpen = ref(false)
const viewportHeight = ref('')
const viewportTop = ref('')
const keyboardOpen = ref(false)
const { health, ready, offline, jobs, total, page, pages, pageList,
  loadingEarlier, earlierError, canLoadEarlier, loadEarlier, onHistoryScroll,
  nearLatest, showLatest, refresh, created, forget, goTo } = useJobHistory(history, compact, dailies)
const historyKey = computed(() => [history.value.kind, history.value.imageModel, history.value.audioModel].join(':'))
const pending = ref([])
const pendingHere = computed(() => compact.value && pending.value.some((item) => item.key === historyKey.value))
const queueBusy = computed(() =>
  !!health.value?.running
  || (health.value?.queued || 0) > 0
  || pending.value.length > 0
  || !!jobs.value?.some((j) => j.status === 'queued' || j.status === 'running')
)
watch([() => health.value?.setup_required, environmentPage], ([required, onEnvironment]) => {
  if (required && !onEnvironment) {
    window.history.replaceState(null, '', '/environment')
    syncLocation()
  }
})
provide(voiceInputContext, { queueBusy, health, offline, ready, refresh, workspaceHidden: utilityPage })
provide(trackSubmission, () => {
  const item = { id: Symbol(), key: historyKey.value }
  pending.value.push(item)
  showLatest()
  return () => { pending.value = pending.value.filter(({ id }) => id !== item.id) }
})
watch(mode, async (value) => {
  try {
    localStorage.setItem('h3.mode', value)
    if (generationModes.some((item) => item.id === value && item.family === 'mesh')) {
      localStorage.setItem('h3.mode.mesh', value)
    }
  } catch { /* storage */ }
  settingsOpen.value = false
  await nextTick()
  // A shorter family must not inherit a long form's previous scroll offset.
  composerScroll.value?.scrollTo({ top: 0 })
  if (compact.value) showLatest()
})
const mesh = ref(null)
const defaultHfSource = ref('hf-mirror')
const authChecking = ref(true)
const resolutions = ref([])
const groups = ref([])
const loras = ref([])
const defaultLoras = ref({})
const aspects = ref([])
const durationRange = ref([2, 15])
const maxRefs = ref(6)
const maxRefVideos = ref(3)
const strengthRange = ref([0, 2])
const samplers = ref([])
const videoVaes = ref([])
const solVaeReady = ref(false)
const refVideoResolutions = ref([])
const picture = ref(null)
const background = ref(null)
const vision = ref(null)
const music = ref(null)
const speech = ref(null)
const asr = ref(null)
const audioTools = ref(null)
const upscale = ref(null)
const form = ref(null)
const confirmer = ref(null)
const promptSaver = ref(null)
const now = ref(Date.now())
let clock = null

const status = computed(() => {
  if (offline.value) return { text: 'Server unreachable', tone: 'bad' }
  const h = health.value
  if (!h) return { text: 'Connecting', tone: '' }
  if (h.setup_required) return { text: 'Environment issue', tone: 'bad' }
  if (h.state === 'loading') return { text: 'Starting engine', tone: 'busy' }
  if (h.state === 'error') return { text: 'Models failed to load', tone: 'bad' }
  if (h.running) return { text: h.queued ? `Generating, ${h.queued} queued` : 'Generating', tone: 'busy' }
  if (h.dictating) return { text: 'Recognizing speech', tone: 'busy' }
  if (!h.unet) return { text: h.loaded_models?.length ? `Idle · ${h.loaded_models.join(', ')}` : 'Idle · models unloaded', tone: 'idle' }
  return { text: h.family === 'ref2va' ? 'Idle · reference model' : 'Idle', tone: 'idle' }
})

async function cancel(job) {
  await api.cancel(job.id)
  refresh()
}

const OUTPUT = { tts: 'speech', asr: 'transcript', i23d: '3D model', t2i: 'picture', i2i: 'picture', remove_background: 'cutout', vision: 'object result', t2m: 'song', cover: 'cover', audio_edit: 'edited audio' }

async function remove(job) {
  const scene = job.prompt.match(/(?:integrated_multimodal_description|detailed_description):\s*([\s\S]*?)(\n\s*\n|$)/)
  const ok = await confirmer.value.ask({
    title: 'Delete this job?',
    detail: (scene ? scene[1] : job.prompt).replace(/^\s*\[Shot \d+\]\s*/, '').trim(),
    message: `The ${OUTPUT[job.mode] || 'video'} and its uploaded inputs are removed from the server. This cannot be undone.`,
    image: job.thumb_url,
    confirmLabel: 'Delete',
  })
  if (!ok) return
  await api.remove(job.id)
  forget(job)
}

const upscaleError = ref(null)
async function upscaleJob(job, upscaler, target) {
  upscaleError.value = null
  try {
    created(await api.upscale(job.id, upscaler, target))
  } catch (error) {
    upscaleError.value = { message: error.message, url: error.modelsUrl }
  }
}

async function useInComposer(method, job, options) {
  await form.value?.[method](job, options)
  if (compact.value) {
    settingsOpen.value = true
    await nextTick()
    composerScroll.value?.scrollTo({ top: 0 })
  } else {
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }
}

function toggleSettings() {
  const follow = nearLatest()
  settingsOpen.value = !settingsOpen.value
  nextTick(() => {
    composerScroll.value?.scrollTo({ top: 0 })
    if (follow) showLatest()
  })
}

function submitted(job) {
  settingsOpen.value = false
  created(job)
}

function submitPrompt(event) {
  if (!compact.value || !event.target.matches('textarea[data-composer-prompt]')) return
  if (event.isComposing || event.keyCode === 229 || event.shiftKey || event.altKey || event.metaKey || event.ctrlKey) return
  event.preventDefault()
  if (!event.repeat && !voiceInputActive.value) event.target.form?.requestSubmit()
}

let viewportFrame = 0
let focusTimer = 0

function syncViewport() {
  const follow = nearLatest()
  compact.value = media.matches
  const viewport = window.visualViewport
  const unzoomed = viewport && Math.abs((viewport.scale ?? 1) - 1) < 0.02
  if (compact.value && unzoomed) {
    viewportHeight.value = `${Math.round(viewport.height)}px`
    const offset = Math.max(0, Math.round(viewport.offsetTop))
    viewportTop.value = `${offset}px`
    keyboardOpen.value = window.innerHeight - viewport.height > 100
    if (offset > 0) window.scrollTo(0, 0)
  } else {
    viewportHeight.value = ''
    viewportTop.value = ''
    keyboardOpen.value = false
  }
  if (follow && compact.value) showLatest()
}

function resizeWorkspace() {
  cancelAnimationFrame(viewportFrame)
  syncViewport()
  viewportFrame = requestAnimationFrame(syncViewport)
}

function onFocusChange() {
  if (!compact.value) return
  resizeWorkspace()
  // iOS Safari may shift visualViewport after the keyboard animation settles.
  clearTimeout(focusTimer)
  focusTimer = setTimeout(resizeWorkspace, 250)
}

function onVisible() {
  if (document.visibilityState === 'visible' && !authRequired.value) refresh()
}

async function bootstrapWorkspace() {
  try {
    const p = await api.presets()
    defaultHfSource.value = p.default_hf_source || 'hf-mirror'
    resolutions.value = p.resolutions
    groups.value = p.groups || []
    loras.value = p.loras
    defaultLoras.value = p.default_loras
    aspects.value = p.aspect_ratios
    durationRange.value = p.duration_range
    maxRefs.value = p.max_refs || 6
    maxRefVideos.value = p.max_ref_videos || 3
    strengthRange.value = p.lora_strength_range || [0, 2]
    samplers.value = p.samplers || []
    videoVaes.value = p.video_vaes || []
    solVaeReady.value = !!p.sol_vae_ready
    refVideoResolutions.value = p.ref_video_resolutions || []
    picture.value = p.image || null
    background.value = p.remove_background || null
    vision.value = p.vision || null
    mesh.value = p.mesh || null
    music.value = p.music || null
    audioTools.value = p.audio_tools || null
    speech.value = p.speech || null
    asr.value = p.asr || null
    upscale.value = p.upscale || null
  } catch { /* refresh() reports offline or authRequired */ }
  if (!authRequired.value) refresh()
}

async function onAuthenticated() {
  authRequired.value = false
  await bootstrapWorkspace()
}

async function signOut() {
  try { await api.logout() } catch { /* ignore network errors */ }
  authRequired.value = true
}

onMounted(async () => {
  window.addEventListener('popstate', syncLocation)
  media.addEventListener('change', resizeWorkspace)
  window.visualViewport?.addEventListener('resize', resizeWorkspace)
  window.visualViewport?.addEventListener('scroll', resizeWorkspace)
  window.addEventListener('focusin', onFocusChange)
  window.addEventListener('focusout', onFocusChange)
  document.addEventListener('visibilitychange', onVisible)
  resizeWorkspace()
  try {
    const state = await api.authStatus()
    authEnabled.value = !!state.enabled
    authRequired.value = !!state.enabled && !state.authenticated
  } catch {
    authEnabled.value = false
    authRequired.value = false
  } finally {
    authChecking.value = false
  }
  if (!authRequired.value) await bootstrapWorkspace()
  clock = setInterval(() => { now.value = Date.now() }, 1000)
})
onUnmounted(() => {
  cancelAnimationFrame(viewportFrame)
  clearTimeout(focusTimer)
  window.removeEventListener('popstate', syncLocation)
  media.removeEventListener('change', resizeWorkspace)
  window.visualViewport?.removeEventListener('resize', resizeWorkspace)
  window.visualViewport?.removeEventListener('scroll', resizeWorkspace)
  window.removeEventListener('focusin', onFocusChange)
  window.removeEventListener('focusout', onFocusChange)
  document.removeEventListener('visibilitychange', onVisible)
  clearInterval(clock)
})
</script>

<template>
  <LoginGate v-if="!authChecking && authRequired" @authenticated="onAuthenticated" />
  <div
    v-else-if="!authChecking"
    class="app-shell"
    :class="{ 'keyboard-open': keyboardOpen }"
    :style="{ '--viewport-height': viewportHeight || undefined, '--viewport-top': viewportTop || undefined }"
  >
  <header class="top">
    <div class="brand">
      <Logo :size="24" :live="!!health?.running" />
      <span>MiniMax-H3 Studio</span>
    </div>
    <div class="top-right">
      <TransportControls :transport="health?.transport" />
      <span class="status" :class="status.tone" role="status">
        <i v-if="status.tone" />
        <span class="status-text" :title="status.text">{{ status.text }}</span>
      </span>
      <button v-if="authEnabled" class="btn quiet small" type="button" title="Sign out" @click="signOut">
        <PhSignOut :size="15" />
        <span>Sign out</span>
      </button>
    </div>
  </header>

  <main class="layout" :class="{ 'models-layout': utilityPage }">
    <ModeNav v-model="mode" :models="modelsPage" :environment="environmentPage" :setup-required="health?.setup_required" @navigate="navigate" />
    <ModelInventory v-if="modelsPage" class="inventory" :selected="selectedModel" :default-source="defaultHfSource" />
    <EnvironmentPage v-if="environmentPage" class="inventory" @navigate="navigate" />
    <aside v-show="!utilityPage" class="composer">
      <div class="composer-tools">
        <span class="composer-tool-name">{{ toolLabel }}</span>
        <button class="btn settings-toggle" type="button" :aria-expanded="settingsOpen" aria-controls="generation-settings" @click="toggleSettings">
          <PhSlidersHorizontal :size="16" />
          {{ settingsOpen ? 'Hide settings' : 'Settings' }}
        </button>
      </div>
      <div id="generation-settings" ref="composerScroll" class="composer-scroll" :class="{ 'is-expanded': settingsOpen }" tabindex="0" aria-label="Generation settings" @keydown.enter="submitPrompt">
      <GenerateForm
        ref="form"
        v-model:mode="mode"
        :mesh="mesh"
        :resolutions="resolutions"
        :groups="groups"
        :loras="loras"
        :default-loras="defaultLoras"
        :aspects="aspects"
        :duration-range="durationRange"
        :max-refs="maxRefs"
        :max-ref-videos="maxRefVideos"
        :strength-range="strengthRange"
        :samplers="samplers"
        :video-vaes="videoVaes"
        :sol-vae-ready="solVaeReady"
        :ref-video-resolutions="refVideoResolutions"
        :picture="picture"
        :background="background"
        :vision="vision"
        :music="music"
        :speech="speech"
        :asr="asr"
        :audio-tools="audioTools"
        :ready="ready"
        @created="submitted"
      />
      <details v-if="health?.load_error" class="load-error">
        <summary>Model loading error</summary>
        <pre>{{ health.load_error }}</pre>
      </details>
      </div>
    </aside>

    <section v-show="!utilityPage" ref="dailies" class="dailies" :aria-label="`${history.label} history`" @scroll.passive="onHistoryScroll" tabindex="0">
      <h1 class="title">{{ history.label }}<span v-if="total" class="count mono">{{ total }}</span></h1>
      <p v-if="upscaleError" class="error" role="alert">
        {{ upscaleError.message }}
        <a v-if="upscaleError.url" :href="upscaleError.url" @click="navigate">Open Models</a>
      </p>
      <button v-if="canLoadEarlier" class="btn quiet earlier" type="button" :disabled="loadingEarlier" @click="loadEarlier">
        {{ loadingEarlier ? 'Loading earlier results…' : earlierError ? 'Retry loading earlier results' : 'Load earlier results' }}
      </button>

      <div v-if="jobs === null" class="grid">
        <div v-for="n in 4" :key="n" class="skeleton" />
      </div>
      <div v-else-if="!jobs.length" class="empty">
        <PhFilmSlate :size="34" weight="duotone" />
        <p>{{ history.empty }}</p>
      </div>
      <div v-else class="grid" :class="{ 'vision-grid': mode === 'vision' }">
        <JobCard
          v-for="job in jobs"
          :key="job.id"
          :job="job"
          :now="now"
          :upscale="upscale"
          @cancel="cancel"
          @remove="remove"
          @reuse="(job, withSeed) => useInComposer('reuse', job, { withSeed })"
          @save-prompt="promptSaver?.open($event)"
          @use-ref="useInComposer('useAsRef', $event)"
          @use-frame="useInComposer('useAsFrame', $event)"
          @use-audio="useInComposer('useAsAudio', $event)"
          @use-voice="useInComposer('useAsVoice', $event)"
          @use-3d="useInComposer('useAs3D', $event)"
          @use-edit="useInComposer('useAsEdit', $event)"
          @use-cutout="useInComposer('useAsCutout', $event)"
          @use-vision="useInComposer('useAsVision', $event)"
          @upscale="upscaleJob"
        />
      </div>
      <div v-if="pendingHere" class="submission-placeholder" role="status">Submitting…</div>

      <nav v-if="!compact && pages > 1" class="pager mono" aria-label="Pages">
        <button class="btn icon small" :disabled="page === 1" aria-label="Previous page" @click="goTo(page - 1)">
          <PhCaretLeft :size="14" />
        </button>
        <template v-for="(p, i) in pageList" :key="p ?? `gap${i}`">
          <span v-if="p === null" class="gap">…</span>
          <button v-else class="btn small" :class="{ current: p === page }" :aria-current="p === page ? 'page' : null" @click="goTo(p)">
            {{ p }}
          </button>
        </template>
        <button class="btn icon small" :disabled="page === pages" aria-label="Next page" @click="goTo(page + 1)">
          <PhCaretRight :size="14" />
        </button>
      </nav>
    </section>
  </main>
  <ConfirmDialog ref="confirmer" />
  <SavePromptDialog ref="promptSaver" />
  </div>
</template>

<style scoped>
.top {
  --header-gutter: 28px;
  height: var(--header-height);
  display: flex; justify-content: space-between; align-items: center; gap: 12px;
  padding: var(--safe-top) max(var(--header-gutter), var(--safe-right)) 0 max(var(--header-gutter), var(--safe-left));
  position: sticky; top: 0; z-index: 10;
  background: color-mix(in srgb, var(--bg) 86%, transparent); backdrop-filter: blur(10px);
  border-bottom: 1px solid var(--line);
}
.brand { display: flex; flex: none; align-items: center; gap: 9px; font-weight: 650; letter-spacing: -.01em; }
.top-right { display: flex; min-width: 0; align-items: center; gap: 10px; }
.status { display: inline-flex; min-width: 0; align-items: center; gap: 7px; font-size: 12.5px; color: var(--text-2); }
.status-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.status i { flex: none; width: 7px; height: 7px; border-radius: 50%; background: var(--muted); }
.status.idle i { background: var(--done); }
.status.busy i { background: var(--live); }
.status.bad { color: var(--live); }
.status.bad i { background: var(--live); }

.layout {
  --layout-gutter: 28px;
  display: grid; grid-template-columns: 176px minmax(340px, 400px) minmax(0, 1fr); gap: 24px;
  max-width: 1800px; margin: 0 auto; align-items: start;
  padding: var(--layout-gutter) max(var(--layout-gutter), var(--safe-right))
    calc(var(--layout-gutter) + var(--safe-bottom)) max(var(--layout-gutter), var(--safe-left));
}
.inventory { grid-column: 2 / -1; min-width: 0; }
.composer {
  background: var(--surface); border-radius: var(--r-card); box-shadow: var(--shadow);
  position: sticky; top: calc(var(--header-height) + 24px);
  height: calc(100dvh - var(--header-height) - var(--safe-bottom) - 48px);
  min-width: 0; overflow: hidden;
  display: flex; flex-direction: column;
}
.composer-scroll {
  flex: 1 1 auto; min-height: 0; padding: 20px; overflow-y: auto; overflow-x: hidden;
  scrollbar-gutter: stable; overscroll-behavior-y: contain; overflow-anchor: none; touch-action: pan-y;
}
.composer-tools { display: none; }
.title {
  margin: 4px 0 18px; font-size: 26px; font-weight: 650; letter-spacing: -.025em;
  display: flex; align-items: baseline; gap: 10px;
}
.count { font-size: 13px; font-weight: 500; color: var(--muted); letter-spacing: 0; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(360px, 100%), 1fr)); gap: 20px; align-items: start; }
.vision-grid { grid-template-columns: minmax(0, 1fr); max-width: 900px; }
.skeleton {
  height: 330px; border-radius: var(--r-card); background: var(--surface);
  background-image: linear-gradient(100deg, transparent 30%, var(--surface-sunk) 50%, transparent 70%);
  background-size: 200% 100%; animation: shimmer 1.4s linear infinite;
}
@keyframes shimmer { to { background-position: -200% 0; } }
.empty {
  display: flex; flex-direction: column; align-items: center; gap: 10px; text-align: center;
  padding: 90px 24px; color: var(--muted); border: 1.5px dashed var(--line); border-radius: var(--r-card);
}
.empty p { margin: 0; max-width: 34ch; }
.pager { display: flex; justify-content: center; align-items: center; gap: 6px; margin: 28px 0 8px; }
.pager .small { padding: 4px 11px; font-size: 12px; min-width: 32px; justify-content: center; }
.pager .icon.small { padding: 5px 7px; }
.pager .current { background: var(--accent); border-color: var(--accent); color: var(--accent-ink); }
.pager .gap { color: var(--muted); padding: 0 2px; }
.load-error { margin-top: 16px; }
.load-error summary { color: var(--live); cursor: pointer; font-size: 12.5px; }
.load-error pre { white-space: pre-wrap; font-size: 11px; color: var(--live); }

@media (max-width: 960px) {
  .app-shell {
    position: fixed; left: 0; right: 0;
    top: var(--viewport-top, 0px);
    height: var(--viewport-height, 100dvh);
    display: flex; flex-direction: column; overflow: hidden;
  }
  .app-shell.keyboard-open { --safe-bottom: 0px; }
  .top { --header-gutter: 16px; position: relative; flex: none; }
  .layout {
    --layout-gutter: 16px;
    --workspace-height: calc(var(--viewport-height, 100dvh) - var(--header-height));
    flex: 1 1 auto; min-height: 0; width: 100%;
    grid-template-columns: 160px minmax(0, 1fr);
    grid-template-rows: minmax(0, 1fr) auto;
    height: auto;
    padding-top: 4px;
    column-gap: 16px; row-gap: 8px;
    align-items: stretch;
  }
  .app-shell.keyboard-open .layout { padding-bottom: 6px; }
  .models-layout { grid-template-rows: minmax(0, 1fr); }
  .models-layout .mode-nav { grid-area: 1 / 1; }
  .inventory { grid-area: 1 / 2; overflow-y: auto; min-height: 0; padding: 0 2px 12px; }
  .mode-nav { grid-area: 1 / 1 / span 2; position: static; min-height: 0; max-height: none; }
  .composer {
    grid-area: 2 / 2; position: static; height: auto;
    max-height: calc((var(--workspace-height) - var(--safe-bottom)) * .65);
    border: 1px solid var(--line);
  }
  .composer-tools {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 5px 9px 0;
  }
  .composer-tool-name {
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    font-size: 12px; font-weight: 600; color: var(--text-2);
  }
  .settings-toggle { min-height: 36px; padding: 4px 9px; font-size: 12px; }
  .settings-toggle[aria-expanded="true"] { color: var(--accent); background: var(--accent-soft); }
  .composer-scroll { padding: 8px 9px 10px; scrollbar-gutter: auto; }
  .composer-scroll.is-expanded { padding: 12px; }
  .composer-scroll :deep(.form-heading) { display: none; }
  .dailies {
    grid-area: 1 / 2; display: flex; flex-direction: column;
    min-width: 0; min-height: 0; overflow-y: auto; overflow-anchor: none;
    overscroll-behavior-y: contain; padding: 0 1px 2px;
  }
  .title { flex: none; margin: 6px 2px 10px; font-size: 17px; }
  .earlier { align-self: center; min-height: 40px; margin-bottom: 8px; }
  .grid { flex: none; grid-template-columns: minmax(0, 1fr); gap: 12px; margin-top: auto; }
  .empty { flex: none; padding: 24px 12px; margin: auto 0; font-size: 13px; }
  .submission-placeholder {
    flex: none; margin: 10px 0 0 auto; padding: 9px 13px; border-radius: 12px;
    background: var(--accent-soft); color: var(--accent); font-size: 13px;
  }
}
@media (max-width: 700px) {
  .layout { --layout-gutter: 8px; grid-template-columns: 44px minmax(0, 1fr); column-gap: 8px; }
  .brand { font-size: 13px; }
  .status { font-size: 11px; }
}
</style>
