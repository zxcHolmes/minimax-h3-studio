# Fast Episodic T2V Workflow (Prompt-First, No Image Model)

A text-only alternative to [fast-episodic-i2v-workflow.md](fast-episodic-i2v-workflow.md) for episodic series that can hold visual consistency through prompts alone. **No Ming Image, no first-frame composition, no reference-image (r2v) routes, no pre-generation image QC.** Every clip is a plain text-to-video job whose prompt carries its own complete identity, wardrobe, scene, and style locks. All prompts for a batch are written in one pass before anything is submitted, then the whole batch goes straight into the queue.

- **Video generation**: `pih3-1.5-2step-dwd-sparse` (pi-H3 1.5 2-step DWD, Sol-Attn sparse) in **t2v mode** (no `image` field) at **768p**, 24 fps, `duration` 5–15 s on the `17k+5` frame grid. This remains the fastest fixed Studio route (model, resolution, fps, and RelayVSR contract are unchanged from the I2V workflow).
- **Upscaling (mandatory)**: `RelayVSR 2×` per accepted clip, same as every visual route.
- **Transcription**: unified Qwen3-ASR once after assembly, same as the I2V workflow.

## 1. When this route is appropriate

Text-only consistency works when the chosen look is easy to describe and reproduce from prompts, and when the character designs are simple enough that a sentence-level description pins them. The rule of thumb: **the simpler the art style, the more forgiving this route is; the more photoreal or detail-heavy the characters, the less it is.**

**Well suited** (in rough order of safety):

- **Anime and anything simpler**: flat 2D cel-shaded anime, chibi / Q-version, sticker- or picture-book-style flat illustration, hand-painted ink-wash / watercolor, simple shapes with bold outlines. Simple stylized faces recur reliably from the same written description because there is little detail to drift.
- **Distinctive stylized 3D** (Arcane-like, donghua CG) when characters carry strong readable silhouettes, fixed costume blocks, and limited facial realism.
- **Dialogue-driven, modest-cast scenes** where camera distances stay medium/wide enough that face detail is forgiving.
- **Speed-critical delivery** where skipping per-clip image generation and QC gates matters more than frame-exact identity.

**Not suited** (use the [Ming first-frame I2V route](fast-episodic-i2v-workflow.md) instead):

- **Photorealistic live-action drama** — a specific human face cannot be re-summoned identically from text across jobs; every clip re-invents the face within prompt tolerance. This includes realistic-CG and semi-realistic looks.
- **Detail-heavy character designs** — intricate faces, asymmetric features, ornate costumes, or many look-alike characters: the more descriptive surface needed to "lock" them, the more room each job has to reinterpret. Minute wording differences compound into visible drift.

**Description depth scales with style, not with ambition**: a chibi protagonist may lock fine with one short named-costume sentence, while a painterly-real look would need a paragraph and still drift. If a character cannot be pinned by a compact, explicitly repeated description block, that character belongs to the I2V route — do not patch it with longer prompts.

## 2. Fixed model & parameter contract

| Stage | Model / Endpoint | Studio settings |
| --- | --- | --- |
| Per-clip video (t2v) | pi-H3 1.5 2-step DWD · sparse | `kind=video`, `lora=pih3-1.5-2step-dwd-sparse`, `resolution=768p`, `aspect_ratio=16:9` or `9:16` (fixed project value), `duration` 5–15, **no `image`, no `sampler`, no `steps`** |
| Per-clip 2× upscale (mandatory) | RelayVSR 2× | `POST /api/jobs/{id}/upscale`, `upscaler=relayvsr`, `target=2x` |
| Post-assembly transcription | Qwen3-ASR | `kind=asr`, `audio_model=qwen3_asr`, `timestamps=word`, `language=<dialogue_language>` |

Duration snaps to the 24 fps `17k+5` grid exactly as in the I2V route (5 → 5.167 s, 10 → 10.125 s, 15 → 15.083 s; full table in [fast-episodic-i2v-workflow.md §6.3](fast-episodic-i2v-workflow.md#63-generate-768p-video-clips-pih3-15-2step-dwd-sparse-i2v)). State the **actual** duration in `[Shot 1]`.

## 3. Step 1: Script analysis & upfront confirmation

Same rules as the I2V workflow: read the script, then confirm in one round — visual style (with `style_prompt_anchor`), orientation at fixed 768p, dialogue language, subtitle/translation plan, and the episode/batch plan (**≤ 300 s total runtime per batch**). Two adjustments for this route:

- The **style recommendation must weigh prompt-stability and character-design simplicity**: stylized or simple looks first (anime, chibi, ink-wash, flat illustration). If the script calls for photorealistic live-action or detail-heavy character designs, say plainly that this route cannot hold them and route the project to the [Ming first-frame I2V workflow](fast-episodic-i2v-workflow.md) instead of proceeding with a warning.
- Confirm the user accepts the trade: identity holds by description, not by image; the batch proceeds without pre-generation approval.

## 4. Step 2: The consistency bible (`project.json`)

Consistency lives in three locked text blocks. **Rules that make them work:**

1. Write each character's `description` once, as one canonical paragraph: age/build, face and hair with colors, eye color, wardrobe as **named fixed items with exact colors and materials**, accessories, distinguishing marks. Same for every recurring location (`scenes[].description`), plus one global `style.style_prompt_anchor`.
2. **Every prompt embeds the full block verbatim — byte-identical, never paraphrased.** No "the same woman as before", no shortened forms. Each job is stateless; the text is the reference.
3. A new character or location introduced later gets its block added to the bible **first**, then is embedded in prompts. Mid-series wardrobe or age change creates `description_v2` and the episode marks which version applies; old episodes stay valid against the version they used.
4. Each speaking character carries a locked `voice_description` and a stable speaker ID reused everywhere.

```json
{
  "schema_version": 1,
  "project_id": "fast-t2v-ashen-bloom",
  "specs": {
    "resolution": "768p",
    "aspect_ratio": "9:16",
    "video_mode": "t2v",
    "video_lora": "pih3-1.5-2step-dwd-sparse",
    "upscaler": "relayvsr",
    "upscale_target": "2x",
    "max_batch_duration_sec": 300,
    "dialogue_language": "Chinese",
    "subtitle_plan": { "enabled": true, "source_language": "Chinese", "translation_language": "English" }
  },
  "style": {
    "category": "anime",
    "style_prompt_anchor": "2D Japanese anime with hand-inked linework, flat cel shading with soft watercolor washes, and a muted indigo and rust palette."
  },
  "cast": [
    {
      "id": "char_mei",
      "name": "Mei",
      "role": "Protagonist, herbalist courier",
      "description": "Mei is a 19-year-old woman of small build with a round face, pale skin, and a small mole under her right eye. She has waist-length ink-black hair tied with a faded red cloth strip, two loose strands framing her face, and dark amber eyes. She wears a rust-orange cross-collar Hanfu robe with wide sleeves, a faded indigo sash at the waist, brown cloth wrist wraps, and a woven bamboo back-basket. A small jade hairpin holds her hair in place.",
      "voice_description": "A bright young adult female Mandarin voice (S1), quick and warm with a slight breathiness",
      "status": "locked"
    }
  ],
  "scenes": [
    {
      "id": "scene_river_dock",
      "name": "Misty River Dock",
      "description": "A weathered wooden dock on a slow green river at dawn, low mist over the water, three stone steps descending into the river on screen right, a single weeping willow drooping over the dock's left end, distant terraced hills in pale blue."
    }
  ],
  "batches": [ { "batch_id": "batch_001", "status": "planning", "planned_duration_sec": 180 } ],
  "resume": { "current_batch": "batch_001", "next_stage": "write_all_prompts" }
}
```

## 5. Step 3: Write every prompt for the batch (before any job)

For each clip, compose **one complete t2v prompt file** under `prompts/` and record it in the episode JSON. A prompt is assembled from locked blocks plus clip-specific direction, in this order:

1. **`style_prompt_anchor`** (verbatim).
2. **Scene block** of the clip's location (verbatim).
3. **Every visible character's full `description` block** (verbatim), each followed by that character's screen position, posture, and props **in this shot only**.
4. **Clip action** starts with the initial frame state, followed by camera movement (`Motion Type + Amplitude + Speed`), timed physical action, dialogue as `(S#) <d>[Language] exact line</d>` with the locked voice description, and a clear final pose. Keep the locked blocks and the action together under one `[Shot 1]` and state the actual duration.
5. **`overall_soundscape`** (ambience/foley only) and **`non_diegetic_music`** (score only, or `N/A`).

Use the plain-text H3 layout with `integrated_multimodal_description:` first. The opening description inside `[Shot 1]` establishes the starting frame. Keep the shared rules on concrete visuals, one shot per clip, verbatim on-screen text in quotes, and clean footage. See the [H3 text-to-video format](h3-video-directing-guide.md#text-to-video-t2v) and the [shared prompt rules](fast-episodic-i2v-workflow.md#minimax-h3--pi-h3-15-i2v-prompt-specification-mandatory).

```text
integrated_multimodal_description:
[Shot 1] 2D Japanese anime with hand-inked linework, flat cel shading with soft watercolor washes, and a muted indigo and rust palette. A weathered wooden dock on a slow green river at dawn, low mist over the water, three stone steps descending into the river on screen right, a single weeping willow drooping over the dock's left end, distant terraced hills in pale blue. Mei is a 19-year-old woman of small build with a round face, pale skin, and a small mole under her right eye. She has waist-length ink-black hair tied with a faded red cloth strip, two loose strands framing her face, and dark amber eyes. She wears a rust-orange cross-collar Hanfu robe with wide sleeves, a faded indigo sash at the waist, brown cloth wrist wraps, and a woven bamboo back-basket. A small jade hairpin holds her hair in place. At the start of the continuous 10.125-second medium-wide shot, Mei stands at screen left facing screen right, the willow behind her and mist drifting over the river. The camera holds static. Between two and five seconds she lifts the bundle from her basket with both hands and scans the river. Between five and eight seconds she murmurs to herself. A bright young adult female Mandarin voice (S1), quick and warm with a slight breathiness: <d>[Chinese] 他迟到了一炷香。</d> She turns her head toward the stone steps as the bundle lowers. Hold on her listening expression through the final frame. Keep the picture free of burned-in subtitles and incidental text.

overall_soundscape:
Slow river lapping at dock pilings, a distant morning bird, faint creak of wood, soft rustle of the bundle.

non_diegetic_music:
A sparse guzheng phrase over a low drone, quiet and patient.
```

Directory layout (no `assets/`, no `qc/` contact sheets):

```text
outputs/fast-t2v-<project-name>/
  project.json
  script.txt
  prompts/
    b001-e001-c01.txt          # one complete prompt per clip, batch-episode-clip ordered
    ...
  episodes/
    001-<slug>/
      episode.json             # clips: prompt path, job ID, raw_768p.mp4, clip_2x.mp4, status
      clips/
        001-<slug>/
          raw_768p.mp4
          clip_2x.mp4
      episode.clean.mp4
      episode.mp4
  film.clean.mp4 / film.mp4
  subs/...
```

`episode.json` per clip: `{ "clip_number", "slug", "duration_sec", "scene_id", "character_ids", "prompt_file": "prompts/b001-e001-c01.txt", "video": { "job_id", "status", "actual_duration_sec" }, "upscale": { "job_id", "status", "output_path" } }`. Cross-clip continuity notes live in `incoming_handoff` / `outgoing_handoff` blocks (positions, props, unresolved hooks) exactly as in the I2V workflow; they inform the **next prompt's text**, not an image.

## 6. Step 4: Submit the whole batch, then fix-forward

There is **no pre-generation gate** — that is the point of this route.

1. **Submit all video jobs** for the batch back-to-back (the FIFO queue runs them serially). Judge nothing before submission; the prompts were the review.
2. **Upscale each clip 2×** (`POST /api/jobs/{id}/upscale`, `upscaler=relayvsr`, `target=2x`) as its job finishes; download as `clip_2x.mp4`.
3. **Assemble** the episode at 24 fps frame-exact (same `-fps_mode cfr -r 24 libx264` recipe and audio padding as [fast-episodic-i2v-workflow.md §7](fast-episodic-i2v-workflow.md#7-step-5-episode-assembly-24-fps)); update `project.json` resume state.
4. **Optional fix-forward pass (the only QC)**: watch the assembled episode once at normal speed. Regenerate **only clips whose error breaks the story** (collapsed limbs, unreadable identity, wrong action) by tightening that clip's prompt block — typically restating the offending character block or narrowing the action — and re-run the fix-forward loop on the same batch. Cosmetic drift is accepted, not chased.
5. When every planned batch is assembled, run **unified Qwen3-ASR and dual-track subtitle muxing** once, exactly as in the I2V workflow §8.

## 7. Risks & fallbacks

| Risk | Mitigation |
| --- | --- |
| Face/wardrobe drift between clips | Stylized look + byte-identical description blocks + named wardrobe items; prefer medium/wide framing over close-ups; fix-forward only story-breaking clips |
| pi-H3 2-step prompt sensitivity | Full four-beat `[Shot 1]` with observable kinematics and exact opening state, as in §5; never loose keyword prompts |
| New character appears mid-batch | Add the locked block to `cast` first, then write prompts embedding it; never improvise descriptions inside a prompt |
| Photoreal or detail-heavy designs requested | Route the project to the [Ming first-frame I2V workflow](fast-episodic-i2v-workflow.md), the default for live-action and identity-critical work; do not try to patch it with longer prompts |

## 8. Relation to the other episodic workflows

- This doc overrides `fast-episodic-i2v-workflow.md` **only** when the user explicitly chooses the prompt-first text-only route. Otherwise the Ming first-frame I2V workflow remains the default for episodic series.
- `pih3-1.5-2step-dwd-sparse` @ 768p, 24 fps, mandatory RelayVSR 2×, and unified Qwen3-ASR subtitles are shared by both routes; only the identity anchor (composed image vs locked text) differs.
