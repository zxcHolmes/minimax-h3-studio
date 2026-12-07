<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { PhArrowDown, PhPause } from '@phosphor-icons/vue'
import { api } from '../api'
import { bytes, organizeModels, progress } from '../modelInventory'
import ModelFileList from './ModelFileList.vue'

const props = defineProps({
  selected: String,
  defaultSource: { type: String, default: 'hf-mirror' },
})
const sourceLabels = { 'hf-mirror': 'HF Mirror', huggingface: 'Hugging Face (official)' }
let savedSource = ''
try {
  const stored = localStorage.getItem('h3.hfSource')
  if (stored && stored in sourceLabels) savedSource = stored
} catch { /* storage unavailable */ }
const initialSource = savedSource || (props.defaultSource in sourceLabels ? props.defaultSource : 'hf-mirror')
const source = ref(initialSource)
watch(() => props.defaultSource, (value) => {
  if (!savedSource && value in sourceLabels && source.value !== value) source.value = value
})
const models = ref(null)
const storage = ref(null)
const storageTotal = computed(() => storage.value ? storage.value.installed_bytes + storage.value.partial_bytes : null)
const filter = ref('all')
const error = ref('')
const requests = ref({})
const expanded = ref({})
const sharedOpen = ref(false)
const sharedSection = ref(null)
const expandedFamilies = ref({})
const states = {
  ready: 'Ready', missing: 'Missing', queued: 'Queued', downloading: 'Downloading',
  pausing: 'Pausing', paused: 'Paused', failed: 'Failed', unavailable: 'Unavailable',
}
const active = new Set(['queued', 'downloading', 'pausing'])
const inventory = computed(() => organizeModels(models.value ?? []))
const installed = computed(() => inventory.value.families.filter(
  (family) => family.variants.every((model) => model.status === 'ready'),
).length)
const downloading = computed(() => models.value?.filter((model) => active.has(model.status)).length ?? 0)
const shared = computed(() => progress(inventory.value.sharedFiles))
const groups = computed(() => inventory.value.categories.map(([category, families]) => [
  category,
  families.map((family) => ({
    ...family,
    visible: family.variants.filter(matchesFilter).map((model) => ({
      ...model, transfer: progress(model.files), ownTransfer: progress(model.ownFiles),
    })),
    ready: family.variants.filter((model) => model.status === 'ready').length,
    open: expandedFamilies.value[family.id] ?? family.variants.some((model) => active.has(model.status)),
  })).filter((family) => family.visible.length),
]).filter(([, families]) => families.length))

function matchesFilter(model) {
  if (filter.value === 'missing') return model.status !== 'ready'
  if (filter.value === 'downloads') return active.has(model.status) || ['failed', 'paused'].includes(model.status)
  return true
}

async function showShared() {
  sharedOpen.value = true
  await nextTick()
  sharedSection.value?.scrollIntoView({ block: 'start' })
}

let timer
let mounted = false
let refreshVersion = 0

async function refresh() {
  const version = ++refreshVersion
  try {
    const result = await api.models(source.value)
    if (version !== refreshVersion || !mounted) return
    models.value = result.models ?? result
    storage.value = result.storage ?? null
    error.value = ''
  } catch (err) {
    if (version === refreshVersion && mounted) error.value = err.message
  } finally {
    if (version === refreshVersion && mounted) timer = setTimeout(refresh, 1500)
  }
}

async function change(model, action) {
  requests.value[model.id] = { busy: true, error: '' }
  const requestedSource = source.value
  try {
    const updated = await action(model.id, requestedSource)
    if (source.value === requestedSource) {
      models.value = models.value.map((item) => item.id === model.id ? updated : item)
    }
  } catch (err) {
    requests.value[model.id].error = err.message
  } finally {
    requests.value[model.id].busy = false
    clearTimeout(timer)
    if (mounted) refresh()
  }
}

watch(source, (value) => {
  if (mounted) {
    savedSource = value
    try { localStorage.setItem('h3.hfSource', value) } catch { /* storage unavailable */ }
  }
  clearTimeout(timer)
  if (mounted) refresh()
})

watch(() => [props.selected, !!models.value], async ([id, loaded]) => {
  if (!id || !loaded) return
  filter.value = 'all'
  expanded.value[id] = true
  expandedFamilies.value[inventory.value.familyByVariant.get(id)] = true
  await nextTick()
  document.getElementById(id)?.scrollIntoView({ block: 'nearest' })
}, { immediate: true })

onMounted(() => {
  mounted = true
  refresh()
})
onUnmounted(() => {
  mounted = false
  clearTimeout(timer)
})

function buttonText(model) {
  if (model.status === 'paused') return 'Resume'
  if (model.status === 'failed') return 'Retry'
  return model.status === 'missing' && model.files.some((file) => !file.ready && file.downloaded > 0) ? 'Resume' : 'Download'
}
</script>

<template>
  <section class="model-inventory" aria-labelledby="models-title">
    <header class="inventory-heading">
      <h1 id="models-title">Models</h1>
      <p>Download the models you want to use. Ready models stay available while downloads run.</p>
      <div v-if="storageTotal != null" class="storage-summary" aria-label="Model storage on disk">
        <span>Model storage on disk</span>
        <strong class="mono">{{ bytes(storageTotal) }}</strong>
        <span v-if="storage.partial_bytes" class="storage-detail">Includes {{ bytes(storage.partial_bytes) }} in partial downloads</span>
      </div>
      <label class="source-picker">
        <span>Hugging Face source</span>
        <select v-model="source" class="input">
          <option v-for="(label, id) in sourceLabels" :key="id" :value="id">{{ label }}</option>
        </select>
      </label>
      <div v-if="models?.length" class="inventory-tools">
        <div class="filters" aria-label="Filter models">
          <button v-for="[id, label] in [['all', 'All models'], ['missing', 'Not ready'], ['downloads', 'Downloads']]"
            :key="id" type="button" class="btn small" :aria-pressed="filter === id" @click="filter = id">{{ label }}</button>
        </div>
        <span class="counts mono">{{ installed }} / {{ inventory.families.length }} ready<span v-if="downloading"> · {{ downloading }} active</span></span>
      </div>
    </header>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-else-if="models === null" class="muted">Loading models…</p>
    <p v-else-if="!models.length" class="muted">Model management is unavailable on this server.</p>
    <p v-else-if="!groups.length" class="muted">{{ filter === 'downloads' ? 'No downloads to show.' : 'All models are ready.' }}</p>

    <details v-if="inventory.sharedFiles.length || inventory.sharedRuntimes.length" id="shared-dependencies" ref="sharedSection" class="model shared-section"
      :open="sharedOpen || undefined" @toggle="sharedOpen = $event.target.open">
      <summary>
        <strong>Shared dependencies</strong>
        <span v-if="inventory.sharedFiles.length" class="mono counts">{{ shared.ready }}/{{ inventory.sharedFiles.length }} files ready<span v-if="shared.total"> · {{ bytes(shared.total) }}</span></span>
      </summary>
      <p>Studio downloads the shared files required by the model you choose.</p>
      <ModelFileList :files="inventory.sharedFiles" :runtimes="inventory.sharedRuntimes" />
    </details>

    <section v-for="[category, families] in groups" :key="category" class="model-group">
      <h2>{{ category }}</h2>
      <article v-for="family in families" :key="family.id" class="model" :class="{ selected: family.variants.some((model) => selected === model.id) }">
        <div v-if="family.variants.length > 1" class="family-heading">
          <div>
            <h3>{{ family.title }}</h3>
            <span class="counts mono">{{ family.ready }} / {{ family.variants.length }} variants ready</span>
          </div>
          <button v-if="filter === 'all'" class="btn small" type="button"
            :aria-expanded="family.open" :aria-controls="`variants-${family.id}`"
            :aria-label="`Variants for ${family.title}`" @click="expandedFamilies[family.id] = !family.open">
            Variants
          </button>
        </div>
        <div v-show="family.variants.length === 1 || filter !== 'all' || family.open" :id="`variants-${family.id}`"
          :class="{ variants: family.variants.length > 1 }">
          <div v-for="model in family.visible" :id="model.id" :key="model.id" class="model-option">
            <div class="model-body">
              <div class="model-overview">
                <div>
                  <component :is="family.variants.length > 1 ? 'h4' : 'h3'">{{ model.label }}</component>
                  <div class="model-status">
                    <span class="state" :class="model.status">{{ states[model.status] }}</span>
                    <span class="mono">{{ model.ownTransfer.ready }}/{{ model.ownFiles.length }} files<span v-if="model.ownTransfer.total"> · {{ bytes(model.ownTransfer.total) }}</span></span>
                  </div>
                </div>
                <button v-if="model.status === 'queued' || model.status === 'downloading'" type="button" class="btn small"
                  :aria-label="`Pause ${family.variants.length > 1 ? family.title + ' ' : ''}${model.label}`"
                  :disabled="requests[model.id]?.busy" @click="change(model, api.pauseModel)">
                  <PhPause :size="15" /> Pause
                </button>
                <button v-else-if="['missing', 'paused', 'failed'].includes(model.status)" type="button" class="btn small download"
                  :aria-label="`${buttonText(model)} ${family.variants.length > 1 ? family.title + ' ' : ''}${model.label}`"
                  :disabled="requests[model.id]?.busy" @click="change(model, api.prepareModel)">
                  <PhArrowDown :size="15" /> {{ buttonText(model) }}
                </button>
              </div>
              <div v-if="active.has(model.status) || (model.status !== 'ready' && model.files.some((file) => !file.ready && file.downloaded))" class="transfer">
                <progress v-if="model.status === 'downloading' || model.status === 'pausing' || model.transfer.total"
                  :value="model.transfer.total ? Math.min(model.transfer.done, model.transfer.total) : undefined"
                  :max="model.transfer.total || 1" :aria-label="`${model.label} download progress`" />
                <div class="transfer-details mono">
                  <span v-if="model.phase || model.source">{{ [model.phase, sourceLabels[model.source]].filter(Boolean).join(' · ') }}</span>
                  <span>{{ bytes(model.transfer.done) }}<template v-if="model.transfer.total"> / {{ bytes(model.transfer.total) }}</template></span>
                </div>
              </div>
              <p v-if="model.message || requests[model.id]?.error" class="error" role="alert">{{ requests[model.id]?.error || model.message }}</p>
            </div>
            <div class="file-actions">
              <button v-if="model.sharedCount" type="button" class="shared-link" @click="showShared">
                {{ model.sharedCount }} shared {{ model.sharedCount === 1 ? 'file' : 'files' }}
              </button>
              <details v-if="model.ownFiles.length || model.ownRuntime" :open="expanded[model.id] || undefined"
                @toggle="expanded[model.id] = $event.target.open">
                <summary>Model files</summary>
                <ModelFileList :files="model.ownFiles" :runtimes="model.ownRuntime ? [model.ownRuntime] : []" />
              </details>
            </div>
          </div>
        </div>
      </article>
    </section>
  </section>
</template>

<style scoped>
.model-inventory { max-width: 1080px; width: 100%; }
.inventory-heading { margin: 4px 0 24px; }
h1 { font-size: clamp(24px, 4vw, 34px); letter-spacing: -.045em; margin: 0 0 7px; }
.inventory-heading p { margin: 0 0 18px; color: var(--muted); font-size: 13px; }
.inventory-tools, .family-heading, .model-overview, .model-status, .transfer-details {
  display: flex; justify-content: space-between; align-items: center; gap: 10px;
}
.inventory-tools { flex-wrap: wrap; }
.storage-summary { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px; padding: 10px 12px; margin-bottom: 16px; border: 1px solid var(--line); border-radius: 8px; background: var(--surface); font-size: 12px; }
.storage-summary strong { font-size: 16px; }
.storage-detail { font-size: 11px; color: var(--muted); }
.source-picker { display: flex; flex-wrap: wrap; align-items: center; gap: 7px 10px; margin-bottom: 16px; font-size: 12px; }
.source-picker .input { width: auto; max-width: 100%; }
.filters { display: flex; gap: 5px; flex-wrap: wrap; }
.filters [aria-pressed="true"], .download { color: var(--accent); background: var(--accent-soft); border-color: var(--accent); }
.counts, .model-status, .transfer-details { font-size: 11px; color: var(--muted); }
.model-group { margin: 0 0 24px; }
h2 { font-size: 14px; margin: 0 0 8px; }
.model { border: 1px solid var(--line); border-radius: 12px; background: var(--surface); margin: 0 0 8px; scroll-margin-top: calc(var(--header-height) + 16px); }
.model.selected { border-color: var(--accent); }
.model-body { padding: 12px 14px 8px; }
h3 { margin: 0 0 5px; font-size: 14px; }
.model-status { justify-content: flex-start; flex-wrap: wrap; }
.state { font-weight: 650; color: var(--text-2); }
.state.ready { color: var(--text); }
.state.downloading, .state.queued { color: var(--accent); }
.state.failed { color: var(--live); }
.model-overview .btn { flex-shrink: 0; }
.transfer { margin-top: 9px; }
.transfer-details { flex-wrap: wrap; overflow-wrap: anywhere; margin-top: 3px; }
progress { width: 100%; height: 5px; display: block; accent-color: var(--accent); }
.family-heading { padding: 12px 14px; }
.variants { border-top: 1px solid var(--line); }
.variants .model-option + .model-option { border-top: 1px solid var(--line); }
.model-option { scroll-margin-top: calc(var(--header-height) + 16px); }
h4 { margin: 0 0 5px; font-size: 13px; }
.file-actions { margin: 0 14px; padding-bottom: 9px; font-size: 12px; }
summary { cursor: pointer; color: var(--text-2); width: fit-content; }
details[open] summary { margin-bottom: 8px; }
.shared-link { background: none; border: 0; padding: 0; margin-bottom: 5px; color: var(--accent); cursor: pointer; }
.shared-link:hover { text-decoration: underline; }
.shared-section { margin-bottom: 22px; padding: 10px 14px; }
.shared-section summary { color: var(--text); }
.shared-section summary .counts { margin-left: 9px; }
.shared-section p { margin: 0 0 10px; color: var(--muted); font-size: 12px; }
.error { margin: 6px 0; }
@media (max-width: 700px) {
  .model-body, .family-heading, .shared-section { padding-inline: 10px; }
  .file-actions { margin-inline: 10px; }
  .model-overview { align-items: flex-start; }
  .model, .model-option { scroll-margin-top: 8px; }
}
</style>
