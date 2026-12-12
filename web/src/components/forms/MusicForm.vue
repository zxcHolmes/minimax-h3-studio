<script setup>
import { computed, toRefs } from 'vue'
import { useDraft, useJobSubmission } from '../../composables/useGeneration'
import { shortModel } from '../../models'
import SavedPromptBar from '../SavedPromptBar.vue'
import VoiceInputButton from '../VoiceInputButton.vue'
import FormFooter from './FormFooter.vue'
const MUSIC_CAPTION_HINT = `Global Metadata: Lo-fi hip-hop, 78 BPM, D flat major. Laid-back and dreamy, late-night study mood.

Vocal Details: Soft androgynous vocal, hushed half-sung delivery, sitting low in the mix.

Arrangement: Dusty boom-bap drums, warm Rhodes chords, mellow jazzy guitar, vinyl crackle.`
const ACE_CAPTION_HINT = 'Instrumental cinematic underscore at 84 BPM. Sparse felt piano, low strings and a soft pulse. Stay under dialogue, then fade out gently.'
const MUSIC_LYRICS_HINT = `[Intro]
Mmm...

[Verse]
Midnight and the canvas glows

[Chorus]
Let it render on

[Outro]
Ooh... goodnight`


const props = defineProps({ music: Object, audioModel: String, ready: Boolean })
const emit = defineEmits(['created'])
const isAce = computed(() => props.audioModel === 'ace-music-v1-flash')
const draft = useDraft(isAce.value ? props.audioModel : 'music', {
  musicCaption: '', musicLyrics: '', musicDuration: 120,
}, { migrateLegacy: !isAce.value })
const { musicCaption, musicLyrics, musicDuration } = toRefs(draft)
const { seed, submitting, error, send } = useJobSubmission(emit)
const choice = computed(() => props.music?.choices?.find((option) => option.id === props.audioModel))
const models = computed(() => choice.value?.models)
const musicRange = computed(() => choice.value?.duration_range || [10, 300])
const sharedLimit = computed(() => choice.value?.prompt_limit)
const fieldLimit = computed(() => props.music?.field_limit)
const number = new Intl.NumberFormat('en-US')
const characterCount = (text) => Array.from(text).length
const formatCharacters = (count) => `${number.format(count)} ${count === 1 ? 'character' : 'characters'}`
const captionLength = computed(() => characterCount(musicCaption.value.trim()))
const lyricsLength = computed(() => characterCount(musicLyrics.value.trim()))
const captionTooLong = computed(() => !!fieldLimit.value && captionLength.value > fieldLimit.value)
const lyricsTooLong = computed(() => !!fieldLimit.value && lyricsLength.value > fieldLimit.value)
function clock(s) { return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}` }
const musicLength = computed(() => clock(musicDuration.value))
// Rough length the lyrics need: about 0.6 s per sung Chinese character (or English word), a few seconds
// per section for breaths and fills, plus intro and outro. The duration is only a cap, so err long.
const lyricsNeed = computed(() => {
  const text = musicLyrics.value
  const sections = (text.match(/\[[^\]]+\]/g) || []).length
  const sung = text.replace(/\[[^\]]+\]/g, '')
  const units = (sung.match(/[\u3400-\u9fff]/g) || []).length + (sung.match(/[A-Za-z']+/g) || []).length
  if (!units) return null
  const [lo, hi] = musicRange.value
  return Math.min(hi, Math.max(lo, Math.ceil((units * 0.6 + sections * 4 + 15) / 10) * 10))
})
const lyricsTooShort = computed(() => lyricsNeed.value !== null && musicDuration.value < lyricsNeed.value)
const sharedLength = computed(() => {
  if (!sharedLimit.value) return 0
  // ACE counts the formatted prompt, including the instrumental marker when lyrics are empty.
  let lyrics = musicLyrics.value.trim().split(/\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/).map((line) => line.trim()).join('\n')
  if (!lyrics.replace(/\[[^\]]*\]/g, '').trim()) lyrics = '[Instrumental]'
  const input = `# Caption\n${musicCaption.value.trim()}\n\n# Lyric\n${lyrics}\n`
  return characterCount(input)
})
const sharedTooLong = computed(() => !!sharedLimit.value && sharedLength.value > sharedLimit.value)
const textTooLong = computed(() => sharedTooLong.value || captionTooLong.value || lyricsTooLong.value)
// Measured on the RTX 4090: writing the acoustic tokens dominates and grows with the song length.
const MUSIC_SECONDS_PER_SECOND = 1.3
const musicEstimate = computed(() => Math.round(20 + MUSIC_SECONDS_PER_SECOND * musicDuration.value))

const canSubmit = computed(() => props.ready && !!choice.value && !submitting.value && !!musicCaption.value.trim() && !textTooLong.value)
function submit() {
  if (canSubmit.value) return send({
    kind: 'music',
    audio_model: props.audioModel,
    prompt: musicCaption.value,
    lyrics: musicLyrics.value,
    duration: musicDuration.value,
  })
}
function reuse(job, { withSeed = true } = {}) {
  musicCaption.value = job.prompt
  musicLyrics.value = job.lyrics || ''
  const [lo, hi] = musicRange.value
  musicDuration.value = Math.min(hi, Math.max(lo, Math.round(job.duration)))
  seed.value = withSeed && job.seed != null ? String(job.seed) : ''
}
defineExpose({ reuse })
</script>
<template>
  <form class="generation-form" @submit.prevent="submit">
      <p v-if="isAce" class="help">Model by <a href="https://acemusic.ai" target="_blank" rel="noopener">ACE Music</a>.</p>

      <div class="field composer-primary">
        <div class="field-head">
          <label for="music-caption" class="field-label">Caption<span class="aside">Style, mood, vocals, arrangement</span></label>
          <VoiceInputButton
            id="music-caption"
            label="Caption"
            @result="(t) => { musicCaption = t }"
          />
        </div>
        <SavedPromptBar category="music" @pick="(item) => { musicCaption = item.prompt; if (item.lyrics) musicLyrics = item.lyrics }" />
        <textarea
          id="music-caption"
          v-model="musicCaption"
          class="textarea"
          rows="6"
          data-composer-prompt
          enterkeyhint="send"
          spellcheck="false"
          :placeholder="isAce ? ACE_CAPTION_HINT : MUSIC_CAPTION_HINT"
          :aria-invalid="sharedTooLong || captionTooLong"
          aria-describedby="music-caption-help music-caption-budget"
        />
        <p v-if="sharedLimit" id="music-caption-budget" class="text-budget" :class="{ exceeded: sharedTooLong }">
          <span>Shared by caption and lyrics, including formatting</span>
          <span class="mono">{{ number.format(sharedLength) }} / {{ number.format(sharedLimit) }}</span>
        </p>
        <p v-else-if="fieldLimit" id="music-caption-budget" class="text-budget" :class="{ exceeded: captionTooLong }">
          <span>Caption characters</span>
          <span class="mono">{{ number.format(captionLength) }} / {{ number.format(fieldLimit) }}</span>
        </p>
        <p v-if="isAce" id="music-caption-help" class="help">Describe the style, tempo and instruments. ACE builds an ABC score and song plan from your text.</p>
        <p v-else id="music-caption-help" class="help">Use a structured caption with genre, BPM, key, mood, vocal details and arrangement.</p>
        <p v-if="sharedTooLong" class="budget-warning" role="status">Shorten the caption or lyrics by {{ formatCharacters(sharedLength - sharedLimit) }}.</p>
        <p v-else-if="captionTooLong" class="budget-warning" role="status">Shorten the caption by {{ formatCharacters(captionLength - fieldLimit) }}.</p>
      </div>

      <div class="field">
        <div class="field-head">
          <label for="music-lyrics" class="field-label">Lyrics<span class="aside">Optional</span></label>
          <VoiceInputButton
            id="music-lyrics"
            label="Lyrics"
            compact
            @result="(t) => { musicLyrics = t }"
          />
        </div>
        <textarea
          id="music-lyrics"
          v-model="musicLyrics"
          class="textarea mono raw"
          rows="7"
          spellcheck="false"
          :placeholder="MUSIC_LYRICS_HINT"
          :aria-invalid="sharedTooLong || lyricsTooLong"
          :aria-describedby="sharedLimit ? 'music-lyrics-help music-caption-budget' : 'music-lyrics-help music-lyrics-budget'"
        />
        <p v-if="!sharedLimit && fieldLimit" id="music-lyrics-budget" class="text-budget" :class="{ exceeded: lyricsTooLong }">
          <span>Lyrics characters</span>
          <span class="mono">{{ number.format(lyricsLength) }} / {{ number.format(fieldLimit) }}</span>
        </p>
        <p id="music-lyrics-help" class="help">Leave empty for instrumental BGM or musical transitions. Use tags like [Verse] and [Chorus] to structure a song.</p>
        <p v-if="lyricsTooLong && !sharedTooLong" class="budget-warning" role="status">Shorten the lyrics by {{ formatCharacters(lyricsLength - fieldLimit) }}.</p>
      </div>

      <div class="field">
        <label for="music-duration" class="field-label">
          <span>Maximum length</span>
          <span class="aside mono">{{ musicLength }}</span>
        </label>
        <input
          id="music-duration"
          v-model.number="musicDuration"
          class="range"
          type="range"
          :min="musicRange[0]"
          :max="musicRange[1]"
          step="10"
          :aria-valuetext="musicLength"
          aria-describedby="music-duration-help"
        />
        <div v-if="choice" class="duration-bounds mono" aria-hidden="true">
          <span>{{ clock(musicRange[0]) }}</span>
          <span>{{ clock(musicRange[1]) }}</span>
        </div>
        <p id="music-duration-help" class="help">
          The model may end the song earlier.<template v-if="lyricsNeed && !lyricsTooShort"> The lyrics may need about {{ clock(lyricsNeed) }}.</template>
        </p>
        <p v-if="lyricsTooShort" class="help warn">
          The lyrics may need about {{ clock(lyricsNeed) }}.
          <button type="button" class="btn quiet small" @click="musicDuration = lyricsNeed">Use {{ clock(lyricsNeed) }}</button>
        </p>
        <dl v-if="models" class="models music-details">
          <div><dt>Checkpoint</dt><dd class="mono" :title="models.unet">{{ shortModel(models.unet) }}</dd></div>
          <div><dt>Sampler</dt><dd class="mono">{{ models.sampler }} · {{ models.steps }} steps · cfg {{ models.cfg }}</dd></div>
        </dl>
      </div>

    <FormFooter v-model:seed="seed" :ready="ready" :submitting="submitting" :can-submit="canSubmit" :error="error" label="Generate music">
      <span class="mono">≤ {{ musicLength }}</span><span v-if="!isAce" class="muted">About {{ musicEstimate }} s</span>
    </FormFooter>
  </form>
</template>
<style scoped>
.text-budget, .duration-bounds {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 2px 10px;
  margin: 0;
  color: var(--text-2);
  font-size: 11.5px;
}
.text-budget > .mono { white-space: nowrap; }
.duration-bounds { color: var(--muted); }
.text-budget.exceeded, .budget-warning { color: var(--live); }
.budget-warning { margin: 0; font-size: 12px; }
.generation-form .music-details > div { grid-template-columns: 65px minmax(0, 1fr); }
</style>
