# ACE Music v1 Flash Prompting Guide

In Studio, open **Audio → ACE Music v1 Flash**. Write the sound and arrangement in **Caption**, put the words to sing in **Lyrics**, then choose a maximum length and an optional seed. For instrumental BGM, leave **Lyrics** empty and describe the arrangement in the caption. [Official Flash prompting guide](https://github.com/ACE-Music/ACE-Music-V1-Flash/blob/54cc0996633b726a1d01c7cec9e05816ef9b758e/docs/PROMPTING.md)

## Studio controls

| UI field | API field | How to use it |
|---|---|---|
| Caption | `prompt` | Required. Describe genre, voice or instrumental intent, main instruments, energy, and production. Tempo, key, metre, and cues about when the arrangement changes all go here. |
| Lyrics | `lyrics` | Optional. Use a separate line for each section tag and each sung phrase. Leave this field empty for an instrumental. |
| Maximum length | `duration` | From 10 to 600 seconds, with a default of 120 seconds. The slider advances in 10-second steps. Choose a ceiling that fits the lyrics and arrangement. Use `result.seconds` to check the generated length. |
| Seed | `seed` | Optional integer. Leave it blank for a new seed. Reuse the recorded seed when comparing a prompt edit under the same runtime. |

The API uses `kind=music` and `audio_model=ace-music-v1-flash`. The model's text budget is 4,096 characters after Studio accounts for the prompt headers, line breaks, normalized lyrics, and the instrumental marker when applicable. The form shows the shared count. Studio returns one 48 kHz stereo V0 MP3 per job. [Studio API](api.md#5-music-generation) · [ComfyUI template](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/audio_ace_music_flash.json) · [Pinned text encoder](https://github.com/Comfy-Org/ComfyUI/blob/35415aed11de69d5aee991790e29648e3dabfacd/comfy/text_encoders/ace_music_flash.py)

Studio runs score-first generation. ACE creates a YAML plan and an ABC score, then uses them to generate music tokens for decoding. Studio fixes the sampler to AB3 with 15 steps, the simple scheduler, and CFG 1. The ComfyUI nodes use loop depth 2 and an ABC token limit of 8,192 by default. The Studio seed goes to score generation, music encoding, and waveform sampling. [Studio pipeline](../server/pipelines/music.py) · [Pinned nodes](https://github.com/Comfy-Org/ComfyUI/blob/35415aed11de69d5aee991790e29648e3dabfacd/comfy_extras/nodes_ace.py)

Treat BPM, key, metre, and modulation in the Studio caption as directions. For a fixed tempo, key, or metre, the ComfyUI graph can take a supplied YAML plan. The standalone Flash app also exposes direct controls, editable scores, and stage-specific sampling. Studio uses its automatically generated plan and score for text-to-music jobs. [Flash settings](https://github.com/ACE-Music/ACE-Music-V1-Flash/blob/54cc0996633b726a1d01c7cec9e05816ef9b758e/docs/PROMPTING.md#settings-that-override-the-text) · [ComfyUI template](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/audio_ace_music_flash.json)

## Write the caption

Start with the genre and what the listener should hear. Add the lead voice or instrumental intent, a few prominent instruments, and one clear change in energy. Add tempo, metre, key, or a production detail where it changes the result. A short paragraph and a list of concrete tags are both valid. English captions with lyrics in the intended singing language are a reliable starting point in the published examples. Name the desired language for non-English vocals. [Official Flash prompting guide](https://github.com/ACE-Music/ACE-Music-V1-Flash/blob/54cc0996633b726a1d01c7cec9e05816ef9b758e/docs/PROMPTING.md#the-description)

Describe a musical reference through audible qualities. For early-2000s British and Irish vocal-group pop, a close piano, a clear male tenor, stacked harmonies on the hook, and a lift in the final chorus communicate the arrangement. For BGM under dialogue, specify a consistent level, sparse accents, and which instruments should lead. For a musical stinger, specify one short motif and how it decays.

### Instrumental BGM

```text
Instrumental suspense cue at about 72 BPM for quiet dialogue. Felt piano plays
a sparse three-note motif over low cello and a faint drone. Hold the pulse
gentle and the dynamics even. Let the cello rise near the close, then thin
to one soft piano note.
```

Leave **Lyrics** empty. Set **Maximum length** to 40 seconds. Put instrumental section changes in the caption in Studio. In the pinned ComfyUI encoder, lyrics containing only bracketed tags are replaced with an instrumental marker in the planner input. [Pinned text encoder](https://github.com/Comfy-Org/ComfyUI/blob/35415aed11de69d5aee991790e29648e3dabfacd/comfy/text_encoders/ace_music_flash.py)

### Musical transition

```text
Instrumental title stinger. A brief glass swell resolves into a three-note
mallet motif, followed by a soft low accent and a short clean tail.
```

Leave **Lyrics** empty and choose the 10-second Studio ceiling. To place a short cue at a frame in an edit, trim and position the result. For isolated everyday sounds such as a door latch or footsteps, use a Foley recording or a sound-effects model. The ACE door experiment below produced a sustained tonal clip.

## Write the lyrics

- Put each tag on its own line. Use familiar sections such as `[Verse 1]`, `[Pre-Chorus]`, `[Chorus]`, and `[Bridge]`.
- Put the vocal or arrangement cue in the tag after a dash. For example, `[Verse 1 - Solo Tenor, Piano]` assigns the lead and texture, and `[Chorus - Stacked Male Harmonies]` gives the hook a specific lift.
- Give each sung phrase its own line. Repeat the words wherever a chorus returns. Use parentheses for sung ad-libs or backing vocals and a separate tag for a wordless break.
- Leave room for an intro, breaths, fills, and the final cadence. If a chorus feels rushed, simplify the lyric or raise the duration ceiling before asking for more sections. [Official lyric guidance](https://github.com/ACE-Music/ACE-Music-V1-Flash/blob/54cc0996633b726a1d01c7cec9e05816ef9b758e/docs/PROMPTING.md#lyrics)

### English vocal-group ballad

**Caption**

```text
Early-2000s British and Irish vocal-group pop ballad in English, around
76 BPM in 4/4. Close piano and a clear male tenor in the verse. The chorus
opens into warm strings, soft drums, and stacked male harmonies.
Let the final chorus lift and close on a held harmony.
```

**Lyrics**

```text
[Verse 1 - Solo Tenor, Close Piano]
You leave the paper folded
Beside the kitchen chair
I hear the kettle singing
And know that you are there

[Pre-Chorus - Second Tenor, Strings Enter]
When the years turn all our plans around
Let me keep this ordinary sound

[Chorus - Stacked Male Harmonies]
Give me every ordinary day
Coffee going cold and storms that stay
When the world has nothing new to say
I'll still choose you in the same old way

[Final Chorus - Full Harmonies, Lift]
Give me every ordinary day
Coffee going cold and storms that stay
When the world has nothing new to say
I'll still choose you in the same old way
```

Start with a 70-second maximum and a recorded seed. For a duet, use the same form with explicit lead assignments such as `[Verse 1 - Male Lead]`, `[Verse 2 - Female Lead]`, and `[Chorus - Both Voices]`.

## Review of the Studio sample batch

All 12 prompts fit the text budget and generated playable files. The captions give concrete style, instrumentation, and dynamics. The vocal prompts name the singing language and use recognizable section tags. The main opportunity is to move section-level directions into the tags, give short jobs fewer sections, and use seeds to explore alternate takes. Each sample used one seed. The review below assesses prompt design and measured output lengths. The wood-door finding comes from its audio spectrum, and the suggested rewrites remain candidates for comparison.

| Sample | Cap → output | What to keep and what to try next |
|---|---:|---|
| Cinematic suspense BGM | 40 → 39.76 s | Keep the clear dialogue use case and sparse piano and cello. Give the piano a single small recurring motif and describe one rise before the close. |
| Cozy puzzle-game BGM | 30 → 29.40 s | Keep the distinct marimba and pizzicato palette. For a loop, stay on one groove and chord cycle, then trim at a matching beat and check the seam. |
| Title stinger | 10 → 10.00 s | Keep the three-note identity. Simplify the timbre instructions and trim to the motif and its tail for a frame-specific edit. |
| Wooden door Foley | 10 → 10.00 s | The result has repeated attacks and sustained pitched bands. Use isolated Foley for the requested open-and-close cue. |
| Mandarin pop | 45 → 39.92 s | Keep the explicit Mandarin lead and compact lyrics. Use `[Verse - Intimate Female Lead]` and `[Chorus - Strings Open Up]` to describe the transition. |
| English funk | 40 → 40.00 s | Keep the bass, brass, and vocal response. Shorten the longest verse lines or allow more time. Mark backing answers as parenthetical vocal lines. |
| Japanese anime-opening rock | 40 → 40.00 s | Keep Japanese lyrics, 164 BPM as a direction, and the twin guitars. Use a short intro and mark the chorus harmonies at the tag. |
| Downtempo electronic instrumental | 40 → 40.00 s | Keep the instrumental setup and the late lift. Make one synth motif the anchor and describe the sequence of the filtering and fade in the caption. |
| Porch Light | 60 → 59.64 s | Keep the intimate verse and title hook. Tag the chorus's vocal doubles where they enter. Write out another full chorus only if the song has time for it. |
| We Took the Long Way | 60 → 59.88 s | Keep the 6/8 acoustic palette and compact hook. Assign the two leads in the verse tags and mark the shared chorus explicitly. |
| Every Ordinary Day | 70 → 69.44 s | Keep the piano-to-harmony progression and written final chorus. Put the second lead in the pre-chorus tag, keep the hook's words stable, and audition alternate seeds for the lift. |
| The Miles We Carry | 70 → 69.92 s | Keep the acoustic opening and repeated chorus. Mark the bridge dynamic and final harmonies in their tags. For this time budget, let the arrangement lift carry the ending and treat the exact interval as optional. |

For the next revision, reuse an existing job and fix its seed and duration while changing one element, such as the duet assignments or the chorus tag. Compare the placement of the vocals, whether all lines fit, and how the track ends. Once the arrangement works, try a few seeds with the same text to choose among different takes.
