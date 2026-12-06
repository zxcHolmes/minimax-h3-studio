# MiniMax-H3 Action, Camera, and Storyboards

Use this guide to turn a scene into observable performances, shots that can be cut together, and prompts for MiniMax-H3 Studio. Start with what changes on screen, then choose how to show it. Use the production workflow for project records, API submission, assembly, and delivery. [Studio directing workflow](directing-workflow.md) · [Short video storytelling](short-video-storytelling.md)

## Direct the performance

Give each shot a purpose the audience can see or hear. Ask what the viewer would still learn if the dialogue were muted. A pause, withheld look, or hand coming to rest can carry a decision. A character can stay still while a sound, a prop, or another person's reaction changes the scene.

- **Give the actor a playable task.** Specify the initial posture, which hand touches which object, where the object goes, and what changes. Replace *she explains that the latch is stuck* with *her right thumb presses the latch, it catches halfway with a dry click, and she stops pushing when she hears a second click from inside*.
- **Stage the response.** Let the actor notice the cue, act, then register the result. Give the listener a specific eyeline, posture, and reaction. A listener who stays silent can keep holding a cup, turn toward the click, or look away at a revealing moment. In a close-up, an eye movement can do the work of a full turn.
- **Arrange action around speech.** Give significant lines time to land. Put a complex hand action before or after the line, or let the line play over a listener, a related insert, or an action that is simple enough to perform while speaking. Make the speaker's delivery and movement explicit. Keep off-screen narration over visible behavior or evidence.
- **Use physical cues selectively.** Show weight shifting before a step, resistance before a drawer opens, or a loose sleeve settling after the wrist stops. Use a single environmental response, such as moving dust or a shadow passing, when it clarifies what happened. If hand contact matters, frame the hands and check contact in the result.

Estimate the spoken line out loud and leave time for action and reactions. If a shot has too much to do, shorten the line, hold one clear gesture under it, or split the shot around a meaningful cut. Use the actual generated duration for timing. [Speech and action budget](directing-workflow.md#speech-and-action-budget)

## Frame the action and move the camera

Establish the room, geography, and eyelines in a wide or two-shot where needed. Use a medium or over-the-shoulder shot to show the actor and their task together, an insert to show a key contact or result, and a close-up to show the reaction. Plan selective coverage that answers the viewer's next question. Change size or angle enough for the next cut to feel intentional. [BBC Academy on shooting a sequence](https://downloads.bbc.co.uk/academy/collegeofproduction/docs/five_essential_shots_ts.pdf)

Define the initial frame in plain language. State who is left, right, near, or far, what the viewer must see, and where the important prop or landmark sits. Specify the light source and direction, the layer in focus, and only the background details that help orientation or mood. Keep space in the frame toward the movement or gaze when the next event happens there. Inspect the first frame at the delivery aspect ratio so a vertical crop leaves the moving hand or object visible.

Write camera direction as a concrete sentence with the starting framing, movement, subject, speed or range when useful, and the composition it should reach. MiniMax's guide recommends expressing camera motion in natural prose as **`[Motion Type] + [Amplitude] + [Speed]`** (for example, *the camera pushes in with small amplitude at slow speed toward her face*), while allowing speed and range to stay implicit when ordinary. Start with one primary move per shot as a Studio planning heuristic; stable framing makes physical action easier to read and keeps 2-step distilled models steady. [MiniMax base prompt guide](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/.agents/skills/h3-prompt-writing/references/base-en.txt)

| Direction | Use it when | Example |
| --- | --- | --- |
| **Locked camera** | The geography is already clear and the action carries the shot. | Hold a medium two-shot as the cup passes between the actors. Keep both hands in frame. |
| **Push in / pull out** | Physical movement should emphasize a realization or reveal more space. | As the mechanism clicks, slowly push from a medium close-up to a tighter view of her face. Keep the dial at the lower edge. |
| **Pan / tilt** | The camera can stay in place and turn toward a new point of interest. | Pan right a short distance, following her glance from the bench to the door. |
| **Truck / pedestal** | The camera should change its position sideways or vertically, so foreground and background shift relative to each other. | Truck right slowly until the prop clears the foreground shelf. |
| **Track / arc** | A moving subject needs to stay framed, or a partial move around it reveals a relationship. | Track beside her from the same side of the corridor, keeping her hands and the box in a medium shot. |
| **Zoom** | A change in focal length suits the viewpoint while the camera stays in place. | Make a short optical zoom toward the dial from a fixed position. |
| **Handheld / POV / roll** | A specific viewpoint, physical jolt, or change of balance serves the scene. | Use a steady shoulder-height POV with a brief jolt as a foot lands on the loose step. |
| **Rack focus** | Attention should shift between visible foreground and background subjects while the camera holds its position. | Start sharp on her hand, then shift focus to the door after the knock. |

## Build the storyboard

Define the scene's starting state, turning point, and consequence before writing individual prompts. For each new shot, write the information or reaction it adds. Save the plan with the production's existing storyboard instead of rebuilding it in each prompt.

| Field | What to record |
| --- | --- |
| Shot ID and time | Requested and expected actual duration, final timeline position, and any frames reserved for trimming. |
| Story purpose | The action, discovery, change in emotion, or new information this shot adds. |
| Opening, beats, and ending | Starting posture and prop state, action and reaction in time order, and the exact visible state at the cut. |
| Frame and sound | Shot size, viewpoint, camera path, focus and lighting, exact dialogue windows, and sounds timed to visible events. |
| References and join | Cast, set and prop reference IDs, first-frame source where applicable, next shot's starting state, and the reason for the cut. |

MiniMax's animation storyboard specification also plans shot timing, spatial anchors, sound, and the handoff between shots. Use those planning ideas in Studio and translate storyboard markup into plain shot direction for the video prompt. [MiniMax storyboard shot-table specification](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/skills/3d-animation-short-generator/references/shot-table-spec.md)

### Example storyboard

Lin repairs radios in a mountain workshop. She hears a signal and realizes it is connected to the closed green door. The window sits on the left, the door sits on the right, and both shots of Lin stay on the same side of her line of sight.

| Shot | What changes | Framing, action, and sound | Join |
| --- | --- | --- | --- |
| S01 · request 5 s | Lin commits to listening for the signal. | Locked medium-wide. She sits at the bench and puts her right fingers on the dial. Her left palm steadies the case. Rain places us in the room. | Cut to a tighter angle on the same side. Keep her hands and the radio in the same state. |
| S02 · request 10 s | The whistle becomes a warning, then a door knock redirects her attention. | Medium close shot with a short push. Her right hand turns the dial, freezes at the whistle, and stays put while she speaks. She turns her eyes and head at the knock. | Cut on her rightward gaze. Leave the door shut and the knock's position clear. |
| S03 · request 5 s | The door is the source of the sound. | Static insert from Lin's side of the room. A second knock makes the closed latch tremble. The bench stays off-screen to the left. | Hold long enough to read the motion. Carry room ambience across the cut in the edit. |

## Join separate generations

Plan the cut before rendering either shot. Record the actors' screen and room positions, who remains just outside the frame, their eyes and body direction, speed and phase of any shared movement, which hand holds each object, and the light and sound cues. Keep stable landmarks and the same screen direction through a conversation or movement. An establishing view or a visible camera move can establish a new axis. [Moving Image Arts teacher guidance on continuity](https://ccea.org.uk/downloads/docs/Support/General/2019/Moving%20Image%20Arts%20-%20Teacher%20Guidance.pdf#page=24)

| What should happen at the join | How to plan and generate it |
| --- | --- |
| One uninterrupted view must carry on | In first-frame mode, use the previous accepted clip's clean last frame as the next input. Check that needed faces, hands, and landmarks are readable, and that the frame has little motion blur. Describe the inherited pose and the next movement. Review for a restart or speed jump, trim any duplicated boundary frame, and re-anchor with a composed frame if identity starts drifting. Keep chains short, typically three or four clips at most. |
| A new angle continues the action | Generate overlapping coverage from a composed first frame or shared Ref2VA references. Match the acting hand, direction, and action phase. Trim both shots at a matching point while the action is underway so the assembled cut shows the gesture once. |
| An eyeline, reaction, or prop motivates the cut | Finish with a look, a sound, or a physical cause. Open on what was seen, the response, or the consequence. Specify the same prop condition and geography in both jobs. Use a planned insert or reaction if a clean chained frame is unavailable. |
| The same cast or set must hold across distinct shots | Use Ref2VA with the approved location and the whole continuing cast, including silent people. Give each person a role, position, and pose in the shot. Use approved composition references or compose a new first frame when camera framing matters more than reference flexibility. |
| The picture changes but the sound should carry | Finish important lines inside one generated clip. In the edit, place the next sound before the picture cut for a J-cut, or carry the outgoing line or sound over the incoming reaction or insert for an L-cut. Use clean audio handles and coherent room tone. Keep the original audio in sync wherever a speaker's lips are visible. [Adobe on J- and L-cuts](https://helpx.adobe.com/premiere/desktop/edit-projects/trim-clips/perform-j-cuts-and-l-cuts.html) |

Independent jobs carry no shared motion or audio state. A first-frame image carries appearance, pose, and framing at one instant. Use editing or a planned cut when a perfect continuous movement or sound bridge cannot be reproduced. Review the cut at normal speed and then step across the boundary frame by frame. [Studio submission and assembly](directing-workflow.md#7-submit-video-jobs-through-the-api)

## H3 prompt formats

| Studio mode | Use it for | Prompt to start from |
| --- | --- | --- |
| `t2v` | A standalone concept, detail, or insert without a locked image. | [Text-to-video](#text-to-video-t2v) |
| `i2v` | A composed opening, precise start pose, or continuation from an accepted frame. | [First frame](#first-frame-i2v) |
| `fl2v` | A shot that needs two designed endpoints with a plausible path between them. | [First and last frames](#first-and-last-frames-fl2v) |
| `r2v` | Character, location, prop, or motion references that should inform the shot. | [Full reference](#full-reference-r2v) |

Text and keyframe prompts use literal plain-text headers: `integrated_multimodal_description:`, `overall_soundscape:`, and `non_diegetic_music:` (do not wrap headers in Markdown). Full-reference prompts use the six sections shown below. MiniMax-H3 and pi-H3 run at `cfg=1` with no negative prompt branch—never add `Negative prompt:` blocks or comma-separated quality buzzwords (`8K, masterpiece`); describe concrete visuals, materials, and observable motion instead. Build the main body in English, with action, camera, dialogue, and synchronized sound in playback order. Preserve dialogue in the spoken language, enclose intentional visible text verbatim in double quotes (`"OPEN"`), describe the starting frame before the action changes it, and state the intended actual duration. Fill in all references and use the upload order recorded for that job. Paste the complete prompt in Studio's **Raw prompt** view or send it as the API's `prompt` field. [MiniMax base prompt guide](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/.agents/skills/h3-prompt-writing/references/base-en.txt) · [MiniMax full-reference prompt guide](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/.agents/skills/h3-prompt-writing/references/ref-en.txt)

Studio's multi-clip production convention is one planned shot per job, named `[Shot 1]` with no timestamp on the marker. Describe its beats in prose using local elapsed time where helpful. MiniMax also documents `[Shot 2] At 00:03.500, ...` for an intentional internal cut within one generation. Use subsequent shot markers for actual cuts and keep their times inside that job's duration. Actual cue timing remains approximate and needs review. [MiniMax shots and cuts](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/.agents/skills/h3-prompt-writing/references/base-en.txt) · [Studio storyboard workflow](directing-workflow.md#3-build-the-storyboard-and-allocate-time)

### Dialogue and sound

Keep the same speaker ID and vocal description wherever that speaker returns. Put the speaker, action, voice, and delivery outside the dialogue block. Put the language label and exact words inside, as in `<d>[Chinese] 门闩在响。</d>`. For narration, use `says in an off-screen voiceover` and state that the visible character's lips stay closed. Inside a single job, `<scenetrans>` marks speech that spans an internal cut and `<cutoff>` marks speech interrupted by the end of the clip. Plan cross-job sound bridges in the edit. [MiniMax dialogue syntax](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/.agents/skills/h3-prompt-writing/references/base-en.txt)

Time the individual sound cue in the shot description. Use `overall_soundscape` for room tone, ambience, physical effects, and nonverbal sounds. Keep spoken words in the shot body. Use `non_diegetic_music` for the audience-only score and `N/A` for no score. When the brief calls for clean footage, request the picture without burned-in subtitles or incidental readable text.

### Text-to-video (`t2v`)

This example is the latch insert from S03. Request `duration=5` for a nominal 5.167-second clip at 24 fps.

```text
integrated_multimodal_description:
[Shot 1] A continuous 5.167-second live-action insert holds on a steel latch at the right edge of a closed green workshop door. Cool window light grazes the painted wood from screen left. The camera stays locked as a dull knock from the far side makes the latch tremble once. The metal settles, and the door stays closed through the last frame. No dialogue or readable text.

overall_soundscape:
Rain taps the workshop window. One dull knock is followed immediately by a short metallic rattle.

non_diegetic_music:
N/A
```

### First frame (`i2v`)

Upload `image` and prefer placing the first-frame alignment line explicitly at the very top (followed by one blank line) as shown below, matching `base-en.txt`; if `<Picture 1>` is omitted, Studio auto-inserts the tag. Always anchor `<Picture 1>` explicitly in sentence 1 of `[Shot 1]` (subject identity, clothing colors, spatial placement, held props, and lighting)—this semantic grounding is especially important for **pi-H3 1.5 (2-step DWD)**, which is more sensitive to loose or underspecified prompts than base H3. The example assumes that the supplied image already shows the stated position and prop state.

```text
For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.

integrated_multimodal_description:
[Shot 1] A continuous 10.125-second live-action medium close shot starts with Lin seated on screen left in a charcoal jacket and rust scarf. Her right fingers rest on a radio dial, her left palm steadies the case, and the closed green door remains visible on screen right. At first the camera holds. Lin turns the dial slowly until the static narrows into a whistle. Her fingers stop and the camera begins a small, slow push toward her face. Between four and six seconds, Lin, in a low, lightly husky Mandarin voice with measured diction (S1), says quietly, <d>[Chinese] 这不是求救，是警告。</d> After the line, a knock comes from the door and the camera settles. She closes her mouth and turns her eyes and head toward the door while her hands stay on the radio. Hold that gaze through the final frame. No internal cut.

overall_soundscape:
Steady rain and quiet room tone. Radio static thins into a whistle. A muted knock comes from screen right.

non_diegetic_music:
N/A
```

### First and last frames (`fl2v`)

Upload `image` and `last_image`. Pick two frames on the same visual path. The prompt should describe the intermediate action, including what stays stable as the subject, camera, or prop approaches the fixed end pose. This example lets Studio insert both alignment tags. If you write both explicitly, use the timestamp of the last frame, `(frame_count(duration) - 1) / 24`, for the Studio single-shot format. [Studio first- and last-frame API](api.md#first-frame--first--last-frame) · [MiniMax keyframe guide](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/.agents/skills/h3-prompt-writing/references/base-en.txt)

```text
integrated_multimodal_description:
[Shot 1] A continuous 5.167-second live-action close view begins with a right thumb and forefinger resting on a black radio dial. The dial's marker points down and the left palm holds the case still. The right fingers turn the dial steadily counterclockwise through a quarter turn. Static drops away as the marker reaches the right, and the fingers stop without leaving the control. End on the supplied final pose with the marker pointing right. The camera stays fixed under the same cool window light throughout.

overall_soundscape:
Rain at the window and one soft tick from the dial. The static fades as the dial stops.

non_diegetic_music:
N/A
```

### Full reference (`r2v`)

The example uses the character image first and the empty workshop image second. Define each asset's job in `subject_definitions` and describe what the shot carries forward in `retention_analysis`. The official visual markers include `fully_preserved`, `partially_preserved`, `attribute_transfer`, and `weak_reference`. Studio treats a reference image as guidance for the named role. Use the keyframe modes for an exact first- or last-frame input. Reference uploads use `ref_image` and `ref_video`, with the keyframe fields reserved for `i2v` and `fl2v`. [MiniMax full-reference prompt guide](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/.agents/skills/h3-prompt-writing/references/ref-en.txt) · [Studio reference API](api.md#reference-images--videos)

Number `<Picture N>` and `<Video N>` in their respective upload orders. Use `<Subject N>` for what the asset contributes, such as a character, a room, or a recognizable prop. Keep those assignments stable throughout the prompt. If you want to reference a video's soundtrack explicitly, define its audio separately as `<Audio N>` and state what it contributes. [MiniMax reference labels](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/.agents/skills/h3-prompt-writing/references/ref-en.txt)

```text
subject_definitions:
<Subject 1> is Lin in <Picture 1>, a woman with dark chin-length hair, a notch in her left eyebrow, a charcoal jacket, and a faded rust scarf. Use the picture for her identity and costume.
<Subject 2> is the empty workshop in <Picture 2>. The scarred oak bench sits beneath a rain-streaked window on screen left, and a closed green steel door sits on screen right. Use the picture for geography, materials, and window light.

summary:
[reference generation] In a continuous 10.125-second shot, <Subject 1> tunes a radio in <Subject 2> and turns toward a knock.

retention_analysis:
<Subject 1> (appears in [Shot 1]): fully_preserved - Keep Lin's face, haircut, jacket, and scarf. Use the workshop for the setting.
<Subject 2> (appears in [Shot 1]): fully_preserved - Keep the bench, window, and door in their established positions, with cool light from the left.

detailed_description:
[Shot 1] A live-action medium close view frames <Subject 1> at the bench on screen left, with the green door visible on the right. Her left palm holds the radio case still. During the first two seconds, her right fingers turn the dial until a whistle breaks through the static. The fingers stop, and she leans forward. The camera makes a short, slow push that keeps the door visible. Between four and six seconds, <Subject 1>, in a low, lightly husky Mandarin voice with measured diction (S1), says quietly, <d>[Chinese] 这不是求救，是警告。</d> A knock comes from the closed door. Her lips close and her head and eyes turn right while her hands stay in place. The camera settles before the final frame. No internal cut.

overall_soundscape:
Steady rain and quiet room tone. Radio static thins into a whistle. A muted knock comes from the right.

non_diegetic_music:
N/A
```

For motion guidance, define `<Video 1>` as the source of a particular movement, camera path, or rhythm. Name the timing or the movement you want in the body while identifying the new scene and cast separately. A clip supplied only for camera or movement guidance still fits `[reference generation]`. Choose a simple reference with the motion clearly visible. Studio trims uploaded video references to the job's duration. [MiniMax video reference roles](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/.agents/skills/h3-prompt-writing/references/ref-en.txt) · [Studio reference-video parameters](api.md#reference-images--videos)

## Diagnose a stiff result

| Symptom | First change to try |
| --- | --- |
| Only the mouth moves | Give the actor or listener a visible task and a reaction to its result. Put a key prop or consequence in frame, and reserve time for it outside the longest line. |
| The character gestures constantly without meaning | Remove filler gestures and keep one action driven by the character's immediate goal. Allow a brief preparation and a visible stop. |
| The camera wanders or crops the action | Reduce the shot to one move or hold the camera. Specify the framing at the end, what must stay visible, and when the move starts and stops. |
| A prop jumps, a person vanishes, or direction flips | Compare outgoing and incoming frames. Fix the screen axis, cast placement, hand, and prop state in the storyboard and the next frame or prompt. Use an insert if the faulty view can be omitted without losing story information. |
| The movement visibly restarts at the cut | Use the preceding shot's accepted frame for a continuous view, or generate overlapping action from a deliberate new angle and trim to matching frames. |
| The action is missing or the line is truncated | Shorten the speech, give the action its own time window, or split the shot at a motivated cut. Review the rendered take and update the next shot from its actual ending. |

Test changes on a single difficult join before applying them to a full batch. When comparing prompt revisions, hold the model, references, duration, and seed fixed where practical. Watch once without sound for performance and geography, once with sound for pacing and continuity, then inspect the shared cut frame by frame. Keep the accepted prompt and the reason for the change in the generation log. [Studio segment review](directing-workflow.md#8-review-segments-and-their-joins)
