# Fast Episodic I2V Production Workflow

Use this workflow to turn a script into a continuous, multi-episode video series (**15 seconds to unlimited total length**) with minimal complexity and maximum generation speed.

This route replaces slow multi-reference video inference with a streamlined, phase-batched pipeline:
- **5-minute batch cap**: Plan and produce **at most 5 minutes (300 seconds) of total runtime per batch**. If the full story runs longer than 5 minutes, complete the current batch through 2× upscaled episode assembly before planning the next batch.
- **Strict pre-video gate**: Before submitting a single video job in a batch, finish all episode/clip breakdowns, all first-frame and video prompts, all global assets, and **every `first_frame.png`** for the batch. Verify first frames in **3×3 contact sheets (9 images per grid)**—never inspect them one by one.
- **Global assets & keyframe composition**: `Ming Image 0.2 Design` (`image_model=ming-image-02-design`) — generates three-view character turnarounds and empty scene plates (`t2i`), then composes every clip's first frame in **edit mode (`i2i`)** using the active scene and all participating characters.
- **Video generation**: `pi-H3 1.5 2-step DWD · sparse` (`lora=pih3-1.5-2step-dwd-sparse`) — strictly **first-frame I2V** (`image`) at **768p** with 2-step pi-Flow sampling, Sol-Attn sparse attention, and direct pixel decoding.
- **Upscaling (mandatory)**: `RelayVSR 2×` (`upscaler=relayvsr`, `target=2x`) applied to every accepted 5–15 second clip before assembly.
- **Unified transcription & subtitles**: `Qwen3-ASR` (`audio_model=qwen3_asr`) run once after all clips/episodes are assembled, producing one reviewed original-language subtitle track and one requested target-language translation track.

---

## 1. Fixed Model & Parameter Contract

Do not ask the user to choose models unless they explicitly ask to override them.

| Stage | Model / Endpoint | Required Studio Settings |
| --- | --- | --- |
| Global character turnarounds & scene plates | Ming Image 0.2 Design (`t2i`) | `kind=image`, `image_model=ming-image-02-design` |
| Per-clip first-frame composition | Ming Image 0.2 Design (`i2i` edit) | `kind=image`, `image_model=ming-image-02-design`, `aspect_ratio=image`, up to 8 `ref_image` uploads |
| Per-clip video generation | pi-H3 1.5 2-step DWD · sparse (`i2v`) | `kind=video`, `lora=pih3-1.5-2step-dwd-sparse`, `resolution=768p`, `aspect_ratio=image`, `duration` 5–15, `image=@first_frame.png` (do **not** override `sampler` or `steps`) |
| Per-clip 2× upscaling (mandatory) | RelayVSR 2× (`POST /api/jobs/{id}/upscale`) | `upscaler=relayvsr`, `target=2x` |
| Post-assembly transcription | Qwen3-ASR (`asr`) | `kind=asr`, `audio_model=qwen3_asr`, `timestamps=word`, `language=<dialogue_language>` |

> **Critical Ming Image 0.2 edit rule**: Ming Image 0.2 enforces `edit_follows_input=True`. Every `i2i` edit request **must** use `aspect_ratio=image` (or omit `aspect_ratio`), and the output canvas **always inherits the aspect ratio of the FIRST uploaded image (`ref_image` #1)**. Always upload a target-ratio image (`16:9` or `9:16`) first.

---

## 2. Step 1: Script Analysis & Upfront Confirmation

When the user provides a script (or premise/outline), read it thoroughly before creating any jobs. Extract:
- Core storyline and dramatic arc boundaries
- Principal and recurring characters
- Recurring locations that need visual consistency across clips
- Implicit tone, era, pacing, and dialogue density

Present a brief analysis and confirm **all five decisions** with the user in one concise round:

1. **Visual style (category + specific art direction)**:
   Analyze the script and recommend 2–3 concrete options across live-action or animation, explaining why each fits. Examples:
   - *Live-action*: modern cinematic realism (35mm film grain, naturalistic lighting), moody neo-noir, prestige period drama, warm retro 1990s Hong Kong film, handheld documentary realism.
   - *Anime / Animation*: Japanese 2D cel-shaded anime, luminous Makoto Shinkai atmospheric anime, stylized Chinese 3D donghua / Xianxia CG, hand-painted ink-wash / watercolor 2D, stylized painterly 3D (Arcane-like).
   Once confirmed, freeze a single concise **`style_prompt_anchor`** string reused in every image and video prompt.
2. **Orientation at fixed 768p**:
   - Landscape **`16:9`** (1344×768 native → 2688×1536 after RelayVSR 2×)
   - Portrait **`9:16`** (768×1344 native → 1536×2688 after RelayVSR 2×)
3. **Dialogue language**:
   Confirm the exact spoken language generated inside the video clips (e.g., `Chinese`, `English`, `Japanese`), or `No dialogue` for a speech-free project.
4. **Subtitle & translation plan**:
   Confirm whether to embed soft subtitles after unified ASR, and if so, which **target translation language** should accompany the **original-language** subtitle track (for example: Chinese original + English translation, original only, or no subtitles). Also confirm whether final delivery is per-episode files (`episode.mp4`), one combined film (`film.mp4`), or both.
5. **Episodic & batch plan (≤ 5 minutes per batch)**:
   Propose and confirm the episode breakdown for the **current batch**: target length per episode (must exceed 15 seconds; e.g., 30–180 seconds based on story beats), episode count, and clip count per episode (each clip **5–15 seconds**). **The total planned runtime of any single planning batch must not exceed 5 minutes (300 seconds).** If the script requires more than 5 minutes in total, outline high-level story arcs now, but only design detailed episodes/clips for the first ≤ 5-minute batch; plan the next ≤ 5-minute batch only after the current batch finishes.

---

## 3. Required `outputs/` Directory Structure

Create a new project under `outputs/fast-episodic-<project-name>/` with a filesystem-safe project slug. Keep the `fast-episodic-` prefix. If the user gives an existing project path, resume directly inside it.

```text
outputs/fast-episodic-<project-name>/
  project.json                           # Global config, style, cast, scenes, story arcs, episode index & resume pointer
  script.txt                             # Source script snapshot for reference
  assets/
    canvas_anchor.png                    # Optional blank/neutral image at target ratio (16:9 or 9:16) for scene-less edits
    characters/
      <char-id>/
        turnaround.png                   # Global 3-view character turnaround sheet (front / side / back)
        turnaround_v2.png                # Optional versioned turnaround if outfit/age changes later
    scenes/
      <scene-id>/
        scene.png                        # Empty establishing scene plate at exact target aspect ratio (16:9 or 9:16)
  qc/
    batch_001_grid_001.jpg               # 3x3 contact sheet (up to 9 first frames per image) for batch visual QC
    batch_001_grid_002.jpg               # Additional 3x3 grids when a batch has >9 clips
  episodes/
    001-<episode-slug>/
      episode.json                       # Episode plot, handoffs, ordered 5-15 s clips, prompts, job IDs & status
      clips/
        001-<clip-slug>/
          first_frame.png                # Ming Image 0.2 edit-mode keyframe (at target aspect ratio)
          raw_768p.mp4                   # pi-H3 1.5 2-step sparse 768p I2V output
          clip_2x.mp4                    # Mandatory RelayVSR 2x upscaled clip
          last_frame.png                 # Extracted clean final frame for continuity handoff
        002-<clip-slug>/
          ...
      episode.clean.mp4                  # 24 fps assembled 2x episode (before subtitle muxing)
      episode.mp4                        # Final episode (with selectable soft subtitles when applicable)
    002-<episode-slug>/
      ...
  film.clean.mp4                         # Combined 24 fps 2x film across episodes (when delivering combined or unified ASR)
  film.mp4                               # Combined final film with selectable soft subtitles
  subs/
    transcript.md                        # Reviewed transcript of actual speech (or "No dialogue")
    transcript.asr.json                  # Raw Qwen3-ASR JSON export (or asr/001.json... when split for >7200 s / >256 MiB)
    source.reviewed.srt                  # Reviewed original-language subtitles
    translation.<lang>.srt               # Translated target-language subtitles (when requested)
```

Use zero-padded three-digit numbers (`001`, `002`, ...) for all episodes and clips. Store all file paths inside JSON records relative to the project root (`outputs/fast-episodic-<project-name>/`).

---

## 4. Step 2: Structured Production Plan (JSON)

Splitting global state (`project.json`) from per-episode shot sheets (`episodes/NNN-<slug>/episode.json`) keeps files compact and fast to parse even when a series grows to dozens or hundreds of episodes.

**Strict planning & pre-video rule**:
- Never plan more than **300 seconds (5 minutes)** of total runtime in one active batch.
- Before starting **any** video generation in the active batch, finish writing `project.json`, every `episode.json` in the batch (including all clip first-frame edit prompts and I2V video prompts), all needed global assets, and **all `first_frame.png` images** for the batch.

### 4.1 Global Master Document (`project.json`)

```json
{
  "schema_version": 1,
  "project_id": "fast-episodic-neon-courier",
  "title": "Neon Courier",
  "specs": {
    "resolution": "768p",
    "aspect_ratio": "16:9",
    "video_lora": "pih3-1.5-2step-dwd-sparse",
    "video_mode": "i2v",
    "image_model": "ming-image-02-design",
    "upscaler": "relayvsr",
    "upscale_target": "2x",
    "max_batch_duration_sec": 300,
    "dialogue_language": "Chinese",
    "delivery_mode": "episodes_and_film",
    "subtitle_plan": {
      "enabled": true,
      "source_language": "Chinese",
      "translation_language": "English"
    }
  },
  "style": {
    "category": "anime",
    "substyle": "Cyberpunk 2D cel-shaded anime with high-contrast rain reflections",
    "style_prompt_anchor": "2D Japanese cyberpunk anime film still, crisp ink linework, rich cel shading, wet neon reflections, cinematic atmospheric depth, no text, no watermark",
    "lighting_palette": "Deep indigo night shadows with cyan and magenta rim highlights",
    "negative_constraints": "No burned-in subtitles, no comic panels, no multi-view grid in scene frames"
  },
  "characters": [
    {
      "id": "char_lin",
      "name": "Lin",
      "role": "Protagonist courier",
      "appearance_summary": "24-year-old woman, short dark asymmetrical bob, small scar on left brow, worn matte-black utility jacket over rust collar, fingerless gloves, slim crossbody courier satchel",
      "voice_description": "A clear, calm young adult female Mandarin voice (S1), slightly brisk and composed with crisp diction",
      "turnaround_prompt": "Character design turnaround sheet showing three full-body views side by side: front view, left side profile view, and back view of Lin, a 24-year-old woman with short dark asymmetrical bob hair, small scar on left eyebrow, matte-black utility jacket over a rust high-collar shirt, dark cargo pants, combat boots, slim crossbody satchel, standing in neutral A-pose on a plain light gray studio background, even flat reference lighting, 2D Japanese cyberpunk anime style, crisp ink linework, rich cel shading, no text, no labels",
      "asset_path": "assets/characters/char_lin/turnaround.png",
      "job_id": null,
      "status": "pending",
      "versions": []
    }
  ],
  "scenes": [
    {
      "id": "scene_rain_alley",
      "name": "Lower Market Rain Alley",
      "description": "Narrow rain-soaked cyberpunk market alley with shuttered metal stalls on left, glowing cyan noodle sign ahead, and wet asphalt reflecting neon light",
      "scene_prompt": "Empty wide establishing shot of a narrow rain-soaked cyberpunk market alley at night, shuttered metal stalls along screen left, glowing vertical cyan holographic noodle sign in the mid-background, steam rising from a street grate, wet asphalt reflecting cyan and magenta neon, no people, 2D Japanese cyberpunk anime film still, crisp ink linework, rich cel shading, cinematic depth, no text",
      "asset_path": "assets/scenes/scene_rain_alley/scene.png",
      "job_id": null,
      "status": "pending"
    }
  ],
  "story_arcs": [
    {
      "arc_id": "arc_01",
      "title": "The Unmarked Parcel",
      "summary": "Lin picks up an encrypted metal case in Lower Market and realizes she is being tracked.",
      "episode_range": [1, 3]
    }
  ],
  "batches": [
    {
      "batch_id": "batch_001",
      "episode_numbers": [1, 2, 3],
      "planned_duration_sec": 180,
      "qc_grids": ["qc/batch_001_grid_001.jpg", "qc/batch_001_grid_002.jpg"],
      "status": "planning"
    }
  ],
  "episodes": [
    {
      "episode_number": 1,
      "batch_id": "batch_001",
      "slug": "001-the-drop",
      "title": "The Drop",
      "arc_id": "arc_01",
      "target_duration_sec": 60,
      "clip_count": 6,
      "episode_json": "episodes/001-the-drop/episode.json",
      "status": "planned"
    }
  ],
  "resume": {
    "current_batch": "batch_001",
    "next_episode": 1,
    "next_clip": 1,
    "next_stage": "assets",
    "handoff_note": "Generate global character turnarounds and scene plates, then all batch_001 first frames and 3x3 QC grids before any video job."
  },
  "final_delivery": {
    "film_clean_path": "film.clean.mp4",
    "film_final_path": "film.mp4",
    "asr_job_id": null,
    "source_srt": "subs/source.reviewed.srt",
    "translation_srt": "subs/translation.en.srt",
    "status": "pending"
  }
}
```

### 4.2 Per-Episode & Per-Clip Document (`episodes/NNN-<slug>/episode.json`)

Each episode decomposes into ordered **5–15 second clips**. Every clip defines its active scene, **every character visible in the clip**, its Ming edit-mode first-frame prompt, its pi-H3 I2V prompt, and its job records.

```json
{
  "episode_number": 1,
  "slug": "001-the-drop",
  "title": "The Drop",
  "arc_id": "arc_01",
  "summary": "Lin enters the rain alley, collects the sealed courier case from a locker, hears footsteps behind her, and slips into the side passage.",
  "target_duration_sec": 45,
  "status": "planned",
  "incoming_handoff": null,
  "outgoing_handoff": {
    "time_of_day": "Late night, steady rain",
    "location_scene_id": "scene_rain_alley",
    "present_characters": ["char_lin"],
    "blocking_state": "Lin holds the silver case under her left arm at the far bend of the alley, glancing back over her right shoulder.",
    "last_frame_path": "episodes/001-the-drop/clips/004-escape-turn/last_frame.png",
    "unresolved_hook": "A silhouette steps under the cyan sign behind her."
  },
  "clips": [
    {
      "clip_number": 1,
      "slug": "001-alley-entry",
      "duration_sec": 10,
      "story_beat": "Lin walks into the rain-slick alley and spots the pickup locker.",
      "scene_id": "scene_rain_alley",
      "character_ids": ["char_lin"],
      "use_prev_last_frame": false,
      "first_frame": {
        "mode": "i2i",
        "ref_paths": [
          "assets/scenes/scene_rain_alley/scene.png",
          "assets/characters/char_lin/turnaround.png"
        ],
        "prompt": "Single cinematic anime film frame, not a character sheet. Place Lin from image 2 inside the rain-soaked cyberpunk alley from image 1, preserving the exact alley layout, shuttered stalls on the left, cyan neon sign ahead, and wet reflective pavement. Medium-wide three-quarter back-side shot: Lin stands on screen left in her matte-black utility jacket, rust collar, and crossbody satchel, looking toward a row of metal lockers on screen right. Steady night rain, cyan and magenta rim light on her jacket and hair, 2D Japanese cyberpunk anime film still, crisp ink linework, rich cel shading, no text, no watermark.",
        "job_id": null,
        "output_path": "episodes/001-the-drop/clips/001-alley-entry/first_frame.png",
        "status": "pending"
      },
      "video": {
        "mode": "i2v",
        "lora": "pih3-1.5-2step-dwd-sparse",
        "resolution": "768p",
        "prompt": "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\nintegrated_multimodal_description: [Shot 1] A continuous 10.125-second 2D Japanese cyberpunk anime medium-wide shot starts from <Picture 1>, preserving Lin on screen left in her matte-black utility jacket, rust high-collar shirt, and crossbody satchel inside the rain-soaked neon alley, with shuttered metal stalls on the left, a glowing cyan sign ahead, and metal lockers on screen right. Steady night rain reflects cyan and magenta neon across the wet asphalt. The camera tracks forward with small amplitude at slow speed behind her shoulder as she walks briskly toward the lockers, unzips her satchel strap with her left hand, and stops in front of locker four. Between five and eight seconds, Lin, in a clear, calm young adult female Mandarin voice (S1), slightly brisk and composed with crisp diction, mutters quietly, <d>[Chinese] 比约定时间晚了两分钟，希望东西还在。</d> Her right fingers rest on the cold metal keypad as she glances up sharply toward the alley entrance. Hold on her alert expression through the final frame with no internal cut and no burned-in text.\noverall_soundscape: Steady night rain patters against metal shutters and asphalt puddles, accompanied by wet boots splashing briskly, the faint metallic zip of a satchel strap, and a low distant neon hum.\nnon_diegetic_music: A restrained, low-frequency dark analog synth pulse plays at a slow tempo under the rain, subtly tightening as she reaches the keypad.",
        "seed": null,
        "job_id": null,
        "raw_path": "episodes/001-the-drop/clips/001-alley-entry/raw_768p.mp4",
        "actual_duration_sec": null,
        "status": "pending"
      },
      "upscale": {
        "upscaler": "relayvsr",
        "target": "2x",
        "job_id": null,
        "output_path": "episodes/001-the-drop/clips/001-alley-entry/clip_2x.mp4",
        "status": "pending"
      },
      "last_frame_path": "episodes/001-the-drop/clips/001-alley-entry/last_frame.png",
      "continuity_note": "Cut to medium close-up at the locker keypad; keep Lin on screen left, right hand on keypad, rain steady."
    }
  ],
  "assembly": {
    "clean_path": "episodes/001-the-drop/episode.clean.mp4",
    "final_path": "episodes/001-the-drop/episode.mp4",
    "actual_duration_sec": null,
    "status": "pending"
  }
}
```

---

## 5. Step 3: Generate Global Visual Assets (Ming Image 0.2 `t2i`)

Generate all global references in one batch while Ming Image 0.2 is loaded in GPU memory.

### 5.1 Character Three-View Turnaround Sheets

Generate one `turnaround.png` per main character with **front view, side profile view, and back view** on a clean neutral background:
- Use `aspect_ratio=16:9` so the three full-body poses sit side by side cleanly without clipping.
- Lock every clothing detail, hairstyle, facial mark, accessory, and the project's `style_prompt_anchor`.
- Never overwrite an approved turnaround if a character later changes costume or ages; save `turnaround_v2.png` and register it under `versions` in `project.json`.

```bash
curl --fail-with-body "$STUDIO_URL/api/jobs" \
  -F kind=image -F image_model=ming-image-02-design -F aspect_ratio=16:9 \
  --form-string "prompt=$TURNAROUND_PROMPT"
```

### 5.2 Scene Assets

Generate one empty `scene.png` for every recurring location that spans multiple clips or episodes:
- **Always use the project's exact confirmed `aspect_ratio` (`16:9` or `9:16`)**.
- Keep the scene **empty of characters** so edit mode can place any subset of the cast cleanly.
- If the project is **portrait (`9:16`)** and a clip needs characters without a recurring scene asset, create one neutral `assets/canvas_anchor.png` at `9:16` so edit mode still inherits a `9:16` canvas (because `turnaround.png` is `16:9`).

```bash
curl --fail-with-body "$STUDIO_URL/api/jobs" \
  -F kind=image -F image_model=ming-image-02-design -F aspect_ratio=16:9 \
  --form-string "prompt=$SCENE_PROMPT"
```

Inspect every generated turnaround and scene image before proceeding. Record each approved `job_id`, `asset_path`, and `"status": "done"` in `project.json`.

---

## 6. Step 4: Fast Phase-Batched Production (≤ 5-Minute Batch)

Studio runs one FIFO GPU queue and caches one model family at a time. Execute the entire active batch (**total planned duration ≤ 300 seconds**) in four strict, sequential phases so every model stays warm and no video job starts before all first frames pass visual inspection:

1. **Phase A — Pre-Video Planning & First Frames (Ming Image 0.2 warm)**:
   Finish all episode plans, clip breakdowns, first-frame prompts, and video prompts for the batch, then generate **every `first_frame.png`** across all episodes in the batch.
2. **Phase B — 3×3 Contact-Sheet Visual QC (Hard Gate)**:
   Stitch the batch's first frames into **3×3 grids (9 images per grid)** and inspect each grid once. Regenerate any defective frames and verify them before leaving Ming Image 0.2. **Do not submit any video job until every first frame in the batch is approved.**
3. **Phase C — 768p I2V Video Generation (pi-H3 1.5 warm)**:
   Submit all `pih3-1.5-2step-dwd-sparse` 768p I2V jobs for the batch.
4. **Phase D — Mandatory 2× Upscaling (RelayVSR warm)**:
   Submit all `relayvsr` 2× upscale jobs for the accepted clips in the batch.

### 6.1 Compose All First Frames in the Batch (Ming Image 0.2 Edit Mode)

For every clip with characters or a recurring scene, compose `first_frame.png` with `image_model=ming-image-02-design` in edit mode (`i2i`):

- **Reference ordering rule (mandatory)**:
  1. **`ref_image` #1 MUST match the project's target aspect ratio (`16:9` or `9:16`)**:
     - Use the clip's `scene.png` (standard cut/angle inside a recurring scene), **or**
     - Use the previous batch/episode's already-generated `last_frame.png` (when opening a new batch directly from the end of the previous completed batch), **or**
     - Use `assets/canvas_anchor.png` (only when there is no recurring scene and character sheets have a different aspect ratio).
  2. **`ref_image` #2 … #8**: Attach the `turnaround.png` of **every character participating in the clip** (including silent characters visible in frame).
  3. **Maximum 8 total `ref_image` files** per job. If a scene involves more than 7 characters plus 1 scene, stage a two-shot/cutaway or pre-compose a background plate first.
- **Edit prompt rules**:
  - Explicitly open with `"Single cinematic film frame, not a character sheet or multi-panel layout."` so Ming Image never copies the 3-view layout from turnaround sheets.
  - Refer to each uploaded file by upload index (`image 1`, `image 2`, ...), state each character's exact screen position (left/center/right, foreground/background), posture, eyeline, props, lighting, and repeat `style_prompt_anchor`.
  - Always pass `-F aspect_ratio=image`.

```bash
curl --fail-with-body "$STUDIO_URL/api/jobs" \
  -F kind=image -F image_model=ming-image-02-design -F aspect_ratio=image \
  -F 'ref_image=@assets/scenes/scene_rain_alley/scene.png' \
  -F 'ref_image=@assets/characters/char_lin/turnaround.png' \
  --form-string "prompt=$FIRST_FRAME_PROMPT"
```

Because every clip in the batch gets its own composed `first_frame.png` up front using the shared scene and character references, you can queue all first frames back-to-back while Ming Image 0.2 is warm and pass the pre-video gate cleanly. *(Reserve direct `last_frame.png` chaining only for a rare targeted revision where an unbroken single-take camera move is strictly required after video generation.)*

### 6.2 Batch-Verify First Frames via 3×3 Contact Sheets (Never One-by-One)

**Do NOT inspect `first_frame.png` files one by one.** Once all first frames for the active batch are downloaded, group them sequentially in chunks of **9** (row-major order: top-left `#1` → top-right `#3`, middle `#4`–`#6`, bottom `#7`–`#9`) and stitch each group into a single **3×3 contact sheet** under `qc/` (e.g. `qc/batch_001_grid_001.jpg`, `qc/batch_001_grid_002.jpg`).

Example using `ffmpeg` (scales each frame to 640 px wide, keeps aspect ratio, and tiles up to 9 images into a 3×3 grid; pass 1–9 input images per grid):

```bash
ffmpeg -y \
  -i episodes/001-the-drop/clips/001-alley-entry/first_frame.png \
  -i episodes/001-the-drop/clips/002-locker-close/first_frame.png \
  -i episodes/001-the-drop/clips/003-footsteps/first_frame.png \
  -i episodes/001-the-drop/clips/004-escape-turn/first_frame.png \
  -i episodes/002-chase/clips/001-side-passage/first_frame.png \
  -i episodes/002-chase/clips/002-bridge/first_frame.png \
  -i episodes/002-chase/clips/003-cornered/first_frame.png \
  -i episodes/002-chase/clips/004-reveal/first_frame.png \
  -i episodes/002-chase/clips/005-standoff/first_frame.png \
  -filter_complex "[0:v][1:v][2:v][3:v][4:v][5:v][6:v][7:v][8:v]concat=n=9:v=1:a=0,scale=640:-2,tile=3x3:padding=8:margin=8:color=black" \
  -frames:v 1 -q:v 3 qc/batch_001_grid_001.jpg
```

*(For a final partial group of `k < 9` frames, set `concat=n=k` and keep `tile=3x3`—empty cells fill with black. Record each grid's ordered cell-to-clip mapping in `qc/batch_001_grids.json` or the batch log so every cell position maps unambiguously to its clip.)*

Inspect each 3×3 contact sheet in **one image read** and check all 9 cells at once for:
- Character face, hair, and outfit consistency against the global `turnaround.png`
- Scene layout, lighting, and style match against `scene.png` and `style_prompt_anchor`
- Absence of character-sheet/multi-panel artifacts, duplicated limbs, wrong character count, or unwanted text/watermarks
- Clean framing and screen-direction continuity across adjacent cells

If any cells fail, regenerate **only** those failed `first_frame.png` files (tightening the edit prompt or changing seed), stitch only the regenerated replacements into a follow-up grid (up to 9 per grid), and verify them. Mark `first_frame.status = "approved"` in `episode.json` for every clip before starting Phase C.

### 6.3 Generate 768p Video Clips (`pih3-1.5-2step-dwd-sparse` I2V)

Submit each approved `first_frame.png` to pi-H3 1.5 2-step sparse in **I2V mode**:

```bash
curl --fail-with-body "$STUDIO_URL/api/jobs" \
  -F kind=video \
  -F lora=pih3-1.5-2step-dwd-sparse \
  -F resolution=768p \
  -F aspect_ratio=image \
  -F duration=10 \
  -F 'image=@episodes/001-the-drop/clips/001-alley-entry/first_frame.png' \
  -F 'prompt=<video_prompt.txt'
```

#### MiniMax-H3 & pi-H3 1.5 I2V Prompt Specification (Mandatory)

**pi-H3 1.5 (2-step DWD) is significantly more sensitive to prompt structure than base H3.** Loose, short, or keyword-list prompts cause motion drift and visual collapse in 2 steps. Every clip's `video.prompt` **must** strictly follow the official MiniMax-H3 I2VA (`base-en.txt`) multimodal format and [H3 first-frame directing guide](h3-video-directing-guide.md#first-frame-i2v):

```text
For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.

integrated_multimodal_description: [Shot 1] <First-frame anchor matching Picture 1> <Camera move: Motion Type + Amplitude + Speed> <Chronological physical action, timed dialogue with (S1) and <d>[Language] ...</d>, and reaction> <Stable ending state>.
overall_soundscape: <1-4 sentences: ambience, room tone, physical foley, non-verbal human sounds; NO dialogue and NO background score; or N/A>.
non_diegetic_music: <1-3 sentences: concrete instruments, tempo, rhythm, and mood heard only by the audience; or N/A>.
```

Follow every rule below when authoring `video.prompt`:

1. **Exact plain-text header layout (no Markdown)**:
   - Always include the exact alignment line at the very top (`For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.`), followed by one blank line, then the three literal plain-text headers in order: `integrated_multimodal_description:`, `overall_soundscape:`, and `non_diegetic_music:`.
   - Do **not** wrap headers in Markdown (`**bold**`, bullets, headings). Including `<Picture 1>` explicitly at the top also ensures Studio's `with_keyframe_prefix()` passes the official layout through verbatim without relocating the alignment line.
2. **Explicit `<Picture 1>` first-frame semantic anchor at `0.00s`**:
   - Never assume the 2-step model "already sees" every detail in `first_frame.png`. Sentence 1 of `[Shot 1]` must explicitly anchor `<Picture 1>`: style, exact character identities and clothing colors, screen placement (left/right, foreground/background), held props, and lighting matching the approved `first_frame.png`.
3. **4-beat chronological timeline with observable kinematics**:
   - Structure `[Shot 1]` strictly in playback order:
     1. **Opening anchor (`0.00s`)**: State the exact initial frame from `<Picture 1>`.
     2. **Camera & action onset**: Specify one primary camera direction using MiniMax-H3's **`[Motion Type] + [Amplitude] + [Speed]`** pattern in natural prose (e.g., *"The camera pushes in with small amplitude at slow speed toward her face"*, *"The camera pans right with medium amplitude at steady speed"*, *"The camera holds static"*).
     3. **Development, speech & diegetic sound**: Describe concrete physical motion (which hand moves which object, weight shift, gaze turn) and time spoken lines clearly within the clip.
     4. **Result & clean ending pose**: Describe the exact visible state at the end of the clip so the cut to the next clip lands cleanly.
   - Stick to **one continuous `[Shot 1]` per clip** for maximum 2-step stability. Only use an intentional internal cut (`[Shot 2] At 00:05.000, ...`) when a clip specifically requires one; use `<scenetrans>` only when speech spans an internal cut and `<cutoff>` only when speech is deliberately cut off at clip end.
4. **No negative prompts and no tag-soup**:
   - MiniMax-H3 / pi-H3 runs at `cfg=1` with **no negative prompt branch**. Never write `Negative prompt:` or comma-separated quality buzzwords (`8K, masterpiece, best quality, photorealistic`). Describe concrete visuals, materials, and lighting instead.
   - Write all visual, camera, and audio direction in **English**; preserve spoken words inside `<d>...</d>` in the confirmed dialogue language. Enclose intentional on-screen text verbatim in double quotes (`"OPEN"`); otherwise state clean footage with no burned-in subtitles or incidental text.
5. **Strict 3-field audio separation & locked voices**:
   - Put all spoken lines inside `integrated_multimodal_description`, with the speaker's exact locked `voice_description` from `project.json` and stable speaker ID `(S1)`, `(S2)` placed **outside** `<d>[Language] exact line</d>`. For narration, specify `says in an off-screen voiceover` and state that visible characters' lips stay closed.
   - Put only room tone, environmental ambience, physical foley, and nonverbal sounds (breathing, footsteps, rain, clicks) in `overall_soundscape` (1–4 sentences; never duplicate dialogue or score).
   - Put only audience-only score in `non_diegetic_music` (1–3 sentences naming specific instruments, tempo, and dynamics; write `N/A` for no score).
6. **Exact `17k+5` duration budget (5–15 seconds)**:
   - Studio snaps requested `duration` to the 24 fps `17k+5` frame grid. State the **actual duration** in `[Shot 1]` and size spoken lines to leave room for opening/closing action (never overcrowd a 5 s clip with a long monologue):

   | Request (`duration`) | Frames (24 fps) | Actual duration | Request (`duration`) | Frames (24 fps) | Actual duration |
   | --- | --- | --- | --- | --- | --- |
   | `5` | 124 | `5.167 s` | `11` | 277 | `11.542 s` |
   | `6` | 158 | `6.583 s` | `12` | 294 | `12.250 s` |
   | `7` | 175 | `7.292 s` | `13` | 328 | `13.667 s` |
   | `8` | 192 | `8.000 s` | `14` | 345 | `14.375 s` |
   | `9` | 226 | `9.417 s` | `15` | 362 | `15.083 s` |
   | `10` | 243 | `10.125 s` | | | |

7. **Fixed sampling**:
   - Never submit `sampler` or `steps` overrides (`pih3-1.5-2step-dwd-sparse` uses fixed 2-step PiFlow sampling).

Download the completed video to `raw_768p.mp4`. Perform fast QC (verify audio stream exists, check start/middle/end frames for character identity, anatomy, and intended action). Extract `last_frame.png` for downstream continuity:

```bash
ffmpeg -y -sseof -0.5 -i raw_768p.mp4 -update 1 last_frame.png
```

### 6.4 Mandatory RelayVSR 2× Upscale

Immediately after each clip's `raw_768p.mp4` passes QC, upscale it 2× directly from its completed Studio video `job_id` (no re-upload required):

```bash
curl --fail-with-body "$STUDIO_URL/api/jobs/$VIDEO_JOB_ID/upscale" \
  -F upscaler=relayvsr -F target=2x
```

Poll the returned upscale job ID, download `video_url` as `clip_2x.mp4`, and save the job ID and status in `episode.json`. Do **not** skip this step; episode assembly always uses `clip_2x.mp4`.

---

## 7. Step 5: Episode Assembly (24 fps)

Once every clip in an episode has an accepted `clip_2x.mp4`, assemble them in order into `episode.clean.mp4` at 24 fps using frame-exact audio padding/trimming (never stream-copy concat, which introduces AAC priming drift). [Directing workflow assembly](directing-workflow.md#10-assemble-the-entire-film)

For clip `i` with `d_i = counted_video_frames / 24`:
- Normal cut (`first_frame.mode != "chain"`):
  `[i:v]setpts=N/24/TB,setsar=1[v_i]; [i:a]asetpts=PTS-STARTPTS,apad=whole_dur=d_i,atrim=0:d_i[a_i];`
- Direct chained clip (`first_frame.mode == "chain"`): drop its duplicated frame 0:
  `[i:v]trim=start_frame=1,setpts=N/24/TB,setsar=1[v_i]; [i:a]atrim=start=1/24,asetpts=PTS-STARTPTS,apad=whole_dur=d_i,atrim=0:d_i[a_i];` with `d_i = (counted_video_frames - 1) / 24`.

Encode `episode.clean.mp4` with `-fps_mode cfr -r 24 -c:v libx264 -crf 16 -preset slow -pix_fmt yuv420p -c:a aac -b:a 192k -movflags +faststart`. Verify frame rate (`24/1`), 2× 768p resolution, and audio/video duration with `ffprobe`.

Update `episode.json` (`assembly.actual_duration_sec`, `outgoing_handoff`, `status: "assembled"`) and `project.json` (`episodes[k].status`, `resume`).

---

## 8. Step 6: Unified Post-Generation ASR & Dual-Track Subtitles

**Wait until all planned episodes for the delivery are assembled** before running Qwen3-ASR. Running ASR once at the end avoids interrupting video/upscale GPU residency and produces consistent terminology across the entire series.

1. **Speech-free projects (`dialogue_language == "No dialogue"`)**:
   Confirm silence, write `No dialogue` in `subs/transcript.md`, and publish `episode.clean.mp4` as `episode.mp4` (and `film.clean.mp4` as `film.mp4` if delivering combined).
2. **Prepare the unified edit for ASR**:
   - Concatenate the completed `episode.clean.mp4` files (in order, recording each episode's exact start offset in `project.json`) into `film.clean.mp4` (or, for audio-only upload under the 256 MiB / 7200 s API limit, extract a single lossless/high-bitrate audio file from `film.clean.mp4`; if the series exceeds 7200 s, split into consecutive chunks with exact offsets recorded in `project.json`).
3. **Run Qwen3-ASR once**:
   ```bash
   curl --fail-with-body "$STUDIO_URL/api/jobs" \
     -F kind=asr -F audio_model=qwen3_asr \
     -F language="$DIALOGUE_LANGUAGE" -F timestamps=word \
     -F 'prompt=Unified series transcription' \
     -F 'media=@film.clean.mp4'
   ```
   Download `transcript_urls.json`, `.words`, `.srt`, and `.txt` into `subs/` (`subs/transcript.asr.json`, etc.). [Studio transcription API](api.md#8-transcription-qwen3-asr)
4. **Review original subtitles & create target translation**:
   - Review the ASR output against the actual spoken audio and script: fix proper names, homophones, punctuation, and hallucinated silences, while keeping what was truly spoken and trusting real aligned timestamps. Save **`subs/source.reviewed.srt`** and **`subs/transcript.md`**.
   - If the user requested a target translation language, translate the reviewed cues yourself using the full story and character context, preserving cue IDs and timestamps. Save **`subs/translation.<lang>.srt`**. [Subtitle review & translation rules](directing-workflow.md#12-review-correct-and-translate-subtitles)
5. **Mux selectable soft subtitles (no re-encoding)**:
   Embed the original track and (when requested) the translation track as selectable `mov_text` streams into `film.mp4`:
   ```bash
   ffmpeg -i film.clean.mp4 -i subs/source.reviewed.srt -i subs/translation.en.srt \
     -map 0:v:0 -map 0:a:0 -map 1:0 -map 2:0 \
     -c:v copy -c:a copy -c:s mov_text \
     -metadata:s:s:0 language=zho -metadata:s:s:0 title='Chinese (Original)' \
     -metadata:s:s:1 language=eng -metadata:s:s:1 title='English' \
     -disposition:s:0 default -disposition:s:1 0 \
     -movflags +faststart film.mp4
   ```
   If delivering per-episode files (`episodes/NNN-<slug>/episode.mp4`), slice `subs/source.reviewed.srt` and `subs/translation.<lang>.srt` by each episode's recorded start/end offset, subtract the episode offset, save per-episode SRTs if desired, and mux into each `episode.mp4` with `-c:v copy -c:a copy -c:s mov_text`.

---

## 9. Resuming & Continuing Next ≤ 5-Minute Batches

This workflow is built for continuous, indefinite serialization in manageable **≤ 5-minute (300-second)** batches. When resuming an existing `outputs/fast-episodic-<project-name>/` directory:

1. **Read `project.json` first**: Do not re-ask locked style, orientation, dialogue language, or subtitle settings unless the user explicitly asks to change them.
2. **Finish the active batch before planning the next one**:
   - Check `resume.current_batch` and the active `batches[]` entry.
   - Inspect every recorded `job_id` whose status is not `"done"` via `GET /api/jobs/{id}` before creating any new job (never submit duplicates after a timeout or disconnect).
   - Resume at the exact unfinished phase (`assets` → `first_frames` → `first_frame_qc_grid` → `video` → `upscale` → `assembly`). Do **not** plan or start a new batch while the current batch has unfinished clips or un-assembled episodes.
3. **Start the next ≤ 5-minute batch seamlessly**:
   - Only after the current batch's episodes are all assembled (`status: "assembled"`), create the next batch entry (`batch_002`, ...) with `planned_duration_sec <= 300`.
   - Read the highest completed episode's `outgoing_handoff` (`time_of_day`, `location_scene_id`, `present_characters`, `blocking_state`, `last_frame_path`, `unresolved_hook`) and copy it into the next episode's `incoming_handoff`.
   - Reuse existing `assets/characters/` and `assets/scenes/` directly. When new characters or locations enter the story, add them to `project.json` and generate their turnaround/scene assets first.
   - Follow the exact same pre-video gate for the new batch: complete all episode/clip plans, all prompts, all `first_frame.png` images, and **3×3 contact-sheet QC** before submitting any video job.
   - Run unified Qwen3-ASR and dual-track subtitle muxing (Section 8) once all planned batches for the delivery are assembled.
   - Update `project.json` (`story_arcs`, `batches`, `episodes`, `resume`) after every completed milestone so any future session can pick up immediately.
