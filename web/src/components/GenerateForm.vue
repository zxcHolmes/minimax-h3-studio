<script setup>
import { computed, nextTick, ref } from 'vue'
import { generationModes, imageMode, audioMode, meshMode, lastMeshMode } from '../generationModes'
import VideoForm from './forms/VideoForm.vue'
import PictureForm from './forms/PictureForm.vue'
import BackgroundForm from './forms/BackgroundForm.vue'
import VisionForm from './forms/VisionForm.vue'
import MusicForm from './forms/MusicForm.vue'
import MeshForm from './forms/MeshForm.vue'
import SpeechForm from './forms/SpeechForm.vue'
import TranscriptionForm from './forms/TranscriptionForm.vue'
import AudioToolForm from './forms/AudioToolForm.vue'
import './forms/form.css'

const props = defineProps({
  resolutions: Array, groups: Array, loras: Array, defaultLoras: Object, aspects: Array, durationRange: Array,
  maxRefs: Number, maxRefVideos: Number, strengthRange: Array, samplers: Array,
  videoVaes: Array, solVaeReady: Boolean, refVideoResolutions: Array,
  picture: Object, background: Object, vision: Object, music: Object, mesh: Object, speech: Object, asr: Object, audioTools: Object, ready: Boolean,
})
const mode = defineModel('mode', { default: 't2v' })
const emit = defineEmits(['created'])
const forms = { video: VideoForm, picture: PictureForm, background: BackgroundForm, vision: VisionForm, music: MusicForm, mesh: MeshForm, speech: SpeechForm, asr: TranscriptionForm, cover: AudioToolForm, audio_edit: AudioToolForm }
const current = computed(() => generationModes.find((m) => m.id === mode.value) || generationModes[0])
const child = ref(null)
const familyProps = computed(() => {
  const { picture, background, vision, music, mesh, speech, asr, audioTools, ready, ...video } = props
  if (forms[current.value.family] === AudioToolForm) return { tool: current.value.id, config: audioTools?.[current.value.id], ready }
  if (current.value.family === 'music') return { music, ready, audioModel: current.value.audioModel }
  if (current.value.family === 'speech') return { speech, ready, audioModel: current.value.audioModel }
  if (current.value.family === 'asr') return { asr, ready, audioModel: current.value.audioModel }
  if (current.value.family === 'background') return { config: background, ready }
  if (current.value.family === 'vision') return { config: vision, ready }
  return current.value.family === 'video' ? { ...video, ready, mode: mode.value }
    : current.value.family === 'picture' ? { picture, aspects: props.aspects, ready, imageModel: current.value.imageModel }
      : { mesh, ready, meshMode: current.value.id }
})
async function route(targetMode, method, job, options) {
  mode.value = targetMode
  await nextTick()
  return child.value?.[method]?.(job, options)
}
function reuse(job, options) {
  if (job.mode === 't2m') return route(audioMode(job.audio_model, 'music'), 'reuse', job, options)
  if (job.mode === 'i23d') return route(meshMode(job.mesh_model), 'reuse', job, options)
  const mode = job.mode === 'tts' ? audioMode(job.audio_model) : job.mode === 'asr' ? audioMode(job.audio_model, 'asr') : ['t2i', 'i2i'].includes(job.mode) ? imageMode(job.image_model) : job.mode === 'fl2v' ? 'i2v' : job.mode
  return route(mode, 'reuse', job, options)
}
function useAsEdit(job) {
  const choice = current.value.imageModel
  return route(imageMode(choice && choice !== 'moss' ? choice : 'flux-klein-4b'), 'useAsEdit', job)
}
defineExpose({
  reuse,
  useAsEdit,
  useAsVoice: (job) => route(audioMode(current.value.family === 'speech' ? current.value.audioModel : 'qwen3_tts'), 'useAsVoice', job),
  useAsRef: (job) => route('r2v', 'useAsRef', job),
  useAsFrame: (job) => route('i2v', 'useAsFrame', job),
  useAsAudio: (job) => route('t2v', 'useAsAudio', job),
  useAs3D: (job) => route(lastMeshMode(), 'useAs3D', job),
  useAsCutout: (job) => route('remove_background', 'useAsCutout', job),
  useAsVision: (job) => route('vision', 'useAsVision', job),
})
</script>
<template>
  <div class="form-heading">
    <h2>{{ current.label }}</h2><span v-if="current.model" class="mono">{{ current.model }}</span>
  </div>
  <KeepAlive>
    <component :is="forms[current.family]" :key="current.imageModel || current.audioModel || current.family" ref="child" v-bind="familyProps" @update:mode="mode = $event" @created="emit('created', $event)" />
  </KeepAlive>
</template>
<style scoped>
.form-heading { padding-bottom: 18px; margin-bottom: 22px; border-bottom: 1px solid var(--line); }
h2 { margin: 0 0 4px; font-size: 19px; letter-spacing: -.025em; font-weight: 600; }
.form-heading span { font-size: 11px; color: var(--muted); }
</style>
