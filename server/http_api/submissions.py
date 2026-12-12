"""Shared submission validation and task-family dispatch."""

from aiohttp import web
from functools import partial
import random
from model_catalog import RESOLUTIONS
from server_settings import DURATION_RANGE, MAX_PROMPT, MAX_SEED
from job_views import job_view, queue_positions
from .environment import require_inference_environment
from .common import bad_request, check_models, model_required
from model_provision import ModelRequired


from job_forms.video import video_fields
from job_forms.media import music_fields
from job_forms.picture import image_fields
from job_forms.background import background_fields
from job_forms.mesh import mesh_fields
from job_forms.vision import vision_fields
from job_forms.audio import speech_fields, asr_fields
from job_forms.audio_tools import cover_fields, edit_fields

BUILDERS = {
    "video": video_fields,
    "image": image_fields,
    "remove_background": background_fields,
    "vision": vision_fields,
    "music": music_fields,
    "3d": mesh_fields,
    "speech": speech_fields,
    "asr": asr_fields,
    "cover": cover_fields,
    "audio_edit": edit_fields,
}


def common_fields(form):
    kind = form.get("kind") or "video"
    if kind not in BUILDERS:
        raise ValueError(f"unknown kind {kind}")
    if kind == "remove_background":
        return kind, {"prompt": "Remove background"}
    default_prompts = {"3d": "Image to 3D", "asr": "Transcription",
                       "cover": "Song cover", "audio_edit": "Audio edit"}
    prompt = (form.get("prompt") or default_prompts.get(kind, "")).strip()
    if not prompt:
        raise ValueError("prompt is required")
    if len(prompt) > MAX_PROMPT:
        raise ValueError("prompt is too long")
    if kind == "vision":
        return kind, {"prompt": prompt}
    if kind in ("speech", "asr", "cover", "audio_edit"):
        raw_seed = (form.get("seed") or "").strip()
        seed = int(raw_seed) % 2**32 if raw_seed.lstrip("-").isdigit() else random.randrange(2**32)
        return kind, {"prompt": prompt, "seed": seed}
    resolution = form.get("resolution") or "768p"
    if resolution not in RESOLUTIONS:
        raise ValueError(f"unknown resolution {resolution}")
    try:
        duration = float(form.get("duration") or (120 if kind == "music" else 5))
    except ValueError:
        raise ValueError("duration must be a number")
    if kind != "music" and not DURATION_RANGE[0] <= duration <= DURATION_RANGE[1]:
        raise ValueError(f"duration must be within {DURATION_RANGE}")
    raw_seed = (form.get("seed") or "").strip()
    seed = (
        int(raw_seed) % MAX_SEED
        if raw_seed.lstrip("-").isdigit()
        else random.randrange(MAX_SEED)
    )

    if any(
        isinstance(form.get(f), web.FileField)
        for f in ("image", "last_image", "ref_image", "ref_video", "audio")
    ) and kind == "music":
        raise ValueError(f"{kind} jobs take no input images or audio")

    return kind, {
        "prompt": prompt,
        "resolution": resolution,
        "duration": duration,
        "seed": seed,
    }


async def create_job(request):
    store, worker = request.app["store"], request.app["worker"]
    require_inference_environment(request)
    form = await request.post()
    try:
        kind, common = common_fields(form)
        options = {}
        if request.app["models"] is not None:
            options["check_models"] = partial(check_models, request)
        fields = BUILDERS[kind](form, common, request.app["settings"], **options)
    except ModelRequired as exc:
        return model_required(exc)
    except ValueError as exc:
        return bad_request(str(exc))
    job = store.create(**fields)
    if worker.state == "ready":
        worker.queue.put(job["id"])
    return web.json_response(job_view(job, queue_positions(store)), status=201)
