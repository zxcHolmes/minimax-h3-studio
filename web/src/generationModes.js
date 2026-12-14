import { PhCube, PhFilmStrip, PhImage, PhMusicNotes, PhTextT, PhUserFocus, PhMicrophone, PhTextAlignLeft, PhMicrophoneStage, PhWaveform, PhScissors } from '@phosphor-icons/vue'

// Navigation and form routing share one registry. New families add an entry here.
export const generationModes = [
  { id: 't2v', family: 'video', group: 'VIDEO', label: 'Text to video', model: 'MiniMax-H3 / FastH3', icon: PhTextT },
  { id: 'i2v', family: 'video', group: 'VIDEO', label: 'Animate frames', model: 'MiniMax-H3 / FastH3', icon: PhFilmStrip },
  { id: 'r2v', family: 'video', group: 'VIDEO', label: 'Reference to video', model: 'FastH3 OmniRef', icon: PhUserFocus },
  { id: 't2i', family: 'picture', imageModel: 'moss', group: 'IMAGE', label: 'MOSS-Image', model: 'MOSS-Image', hint: 'Generate', short: 'MO', icon: PhImage },
  { id: 'flux-klein-4b', family: 'picture', imageModel: 'flux-klein-4b', group: 'IMAGE', label: 'FLUX.2 Klein 4B', model: '4-step · Generate & edit', hint: '4-step · Generate & edit', short: 'FL', icon: PhImage },
  { id: 'qwen-image-21-turbo', family: 'picture', imageModel: 'qwen-image-21-turbo', group: 'IMAGE', label: 'Qwen Image 2.1', model: '8-step Turbo · Generate & edit', hint: '8-step Turbo · Generate & edit', short: 'QW', icon: PhImage },
  { id: 'ming-image-02-design', family: 'picture', imageModel: 'ming-image-02-design', group: 'IMAGE', label: 'Ming Image 0.2 Design', model: '12-step · Generate & edit', hint: '12-step · Generate & edit', short: 'MI', icon: PhImage },
  { id: 'remove_background', family: 'background', group: 'IMAGE', label: 'Remove background', model: 'BiRefNet v2', icon: PhScissors },
  { id: 'vision', family: 'vision', group: 'IMAGE', label: 'Select by Prompt', model: 'WeVisOne-VL', icon: PhUserFocus },
  { id: 't2m', family: 'music', audioModel: 'minimax-music-3', group: 'AUDIO', label: 'MiniMax Music 3', icon: PhMusicNotes },
  { id: 'ace-music-v1-flash', family: 'music', audioModel: 'ace-music-v1-flash', group: 'AUDIO', label: 'ACE Music v1 Flash', icon: PhMusicNotes },
  { id: 'cover', family: 'cover', group: 'AUDIO', label: 'Cover song', model: 'SoulX-Singer-SVC', icon: PhMicrophoneStage },
  { id: 'audio_edit', family: 'audio_edit', group: 'AUDIO', label: 'Edit audio', model: 'AuK-Flash', icon: PhWaveform },
  { id: 'speech-qwen3_tts', family: 'speech', audioModel: 'qwen3_tts', group: 'SPEECH', label: 'Qwen3-TTS', model: '1.7B · Generate / clone / design', short: 'QT', icon: PhMicrophone },
  { id: 'speech-voxcpm2', family: 'speech', audioModel: 'voxcpm2', group: 'SPEECH', label: 'VoxCPM2', model: 'Generate / clone / design', short: 'VX', icon: PhMicrophone },
  { id: 'speech-omnivoice', family: 'speech', audioModel: 'omnivoice', group: 'SPEECH', label: 'OmniVoice', model: 'Multilingual · Generate / clone / design', short: 'OV', icon: PhMicrophone },
  { id: 'asr-qwen3_asr', family: 'asr', audioModel: 'qwen3_asr', group: 'TRANSCRIBE', label: 'Qwen3-ASR', model: '1.7B · Aligned word timing', short: 'QA', icon: PhTextAlignLeft },
  { id: 'pixal3d', family: 'mesh', group: '3D', label: 'Pixal3D', model: 'Image to 3D', short: 'PX', icon: PhCube },
  { id: 'trellis2', family: 'mesh', group: '3D', label: 'TRELLIS.2', model: 'Image to 3D', short: 'TR', icon: PhCube },
]
export function initialMode() {
  try {
    const saved = localStorage.getItem('h3.mode') || JSON.parse(localStorage.getItem('h3.form.v2'))?.mode
    if (generationModes.some((m) => m.id === saved)) return saved
    if (saved === 'i23d') return lastMeshMode()
    if (saved?.startsWith('asr-')) return 'asr-qwen3_asr'
  } catch { /* storage unavailable */ }
  return 't2v'
}

export const historyTypes = {
  video: { kind: 'video', label: 'Videos', empty: 'Your generated videos and upscales will appear here.' },
  picture: { kind: 'image', label: 'Pictures', empty: 'Your generated pictures will appear here.' },
  background: { kind: 'remove_background', label: 'Cutouts', empty: 'Your transparent cutouts will appear here.' },
  vision: { kind: 'vision', label: 'Object results', empty: 'Your matches and cutouts will appear here.' },
  music: { kind: 'music', label: 'Music', empty: 'Your generated songs will appear here.' },
  cover: { kind: 'cover', label: 'Song covers', empty: 'Your song covers will appear here.' },
  audio_edit: { kind: 'audio_edit', label: 'Audio edits', empty: 'Your edited audio will appear here.' },
  speech: { kind: 'speech', label: 'Speech', empty: 'Your generated speech and voice clones will appear here.' },
  asr: { kind: 'asr', label: 'Transcripts', empty: 'Your transcribed recordings will appear here.' },
  mesh: { kind: '3d', label: '3D models', empty: 'Your generated 3D models will appear here.' },
}

export function imageMode(model = 'moss') {
  return generationModes.find((m) => m.imageModel === model)?.id || 't2i'
}

export function meshMode(model) {
  return model?.startsWith('trellis2-') ? 'trellis2' : 'pixal3d'
}

export function lastMeshMode() {
  try {
    const mode = localStorage.getItem('h3.mode.mesh')
    if (mode === 'pixal3d' || mode === 'trellis2') return mode
    const draft = JSON.parse(localStorage.getItem('h3.form.mesh') || localStorage.getItem('h3.form.v2'))
    return meshMode(draft?.meshModel)
  } catch { return 'pixal3d' }
}

export function historyForMode(mode) {
  const current = generationModes.find((m) => m.id === mode) || generationModes[0]
  const history = historyTypes[current.family]
  if (current.family === 'music') return { ...history, audioModel: current.audioModel, label: `${current.label} songs` }
  if (current.audioModel) return { ...history, audioModel: current.audioModel, label: `${current.label} ${current.family === 'speech' ? 'speech' : 'transcripts'}` }
  return current.family === 'picture'
    ? { ...history, imageModel: current.imageModel, label: `${current.label} pictures` }
    : history
}

export function audioMode(model, family = 'speech') {
  const fallback = { speech: 'speech-qwen3_tts', asr: 'asr-qwen3_asr', music: 't2m' }
  return generationModes.find((m) => m.family === family && m.audioModel === model)?.id || fallback[family]
}
