"""Jobs endpoints."""

from aiohttp import web
import shutil
from image_models import IMAGE_MODELS
from audio_catalog import SPEECH_MODELS, ASR_MODELS
import random
from math import isfinite
import time
from model_catalog import (
    MUSIC_MODELS,
    RELAYVSR_MAX_SHORT_SIDE,
    RELAYVSR_MODELS,
    UPSCALERS,
    upscale_size,
    upscale_targets,
)
from server_settings import HISTORY_KINDS, JOB_MODES, MAX_SEED
from job_views import job_view, queue_positions
from .environment import require_inference_environment
from .common import APIError, bad_request, check_models, model_required, respond_json, respond_message
from model_provision import ModelRequired
from job_uploads import read_video, save_upload
from h3_jobs import ACTIVE


HISTORY_AUDIO_MODELS = {"speech": SPEECH_MODELS, "asr": ASR_MODELS, "music": MUSIC_MODELS}


async def list_jobs(request):
    store = request.app["store"]
    kind = request.query.get("kind")
    if kind is not None and kind not in HISTORY_KINDS:
        return bad_request("kind must be one of " + ", ".join(HISTORY_KINDS))
    has_page = "page" in request.query or "page_size" in request.query
    try:
        if has_page:
            page = max(int(request.query.get("page", "1")), 1)
            page_size = max(1, min(int(request.query.get("page_size", "20")), 500))
            limit = page_size
            offset = (page - 1) * page_size
        else:
            limit = max(1, min(int(request.query.get("limit", "60")), 500))
            offset = max(int(request.query.get("offset", "0")), 0)
            page_size = limit
            page = (offset // limit) + 1
    except ValueError:
        return bad_request("limit, offset, page, and page_size must be integers")
    before = request.query.get("before")
    if before is not None:
        try:
            created_at, job_id = before.split(",", 1)
            created_at = float(created_at)
            if not isfinite(created_at) or not job_id or offset:
                raise ValueError
            before = (created_at, job_id)
        except ValueError:
            return bad_request("before must be a created_at,id cursor and cannot be combined with an offset")
    image_model = request.query.get("image_model")
    if image_model is not None and (kind != "image" or image_model not in IMAGE_MODELS):
        return bad_request("image_model requires kind=image and a known image model")
    audio_model = request.query.get("audio_model")
    if audio_model is not None and audio_model not in HISTORY_AUDIO_MODELS.get(kind, {}):
        return bad_request("audio_model requires a known model for the selected speech, asr, or music history kind")
    modes = HISTORY_KINDS[kind] if kind else JOB_MODES
    positions = queue_positions(store)
    items = [
        job_view(j, positions)
        for j in store.list(limit, offset, modes=modes, image_model=image_model, audio_model=audio_model, before=before)
    ]
    total = store.count(modes=modes, image_model=image_model, audio_model=audio_model)
    return respond_json(
        {"list": items, "total": total, "page": page, "page_size": page_size},
        headers={"X-Total-Count": str(total)},
    )


def requested_job(request):
    job = request.app["store"].get(request.match_info["id"])
    if not job or job["mode"] not in JOB_MODES:
        raise APIError("job not found")
    return job


async def get_job(request):
    store = request.app["store"]
    job = requested_job(request)
    return respond_json(job_view(job, queue_positions(store)))


# Longest uploaded video accepted for upscaling: decoded source and output
# frames wait in system RAM, and site jobs are at most 15 s.
UPSCALE_UPLOAD_MAX_SECONDS = 20


def upscale_settings(form, width, height):
    """(upscaler, target, out_width, out_height, seed) for upscaling a width x height video; raises ValueError."""
    upscaler = form.get("upscaler") or "relayvsr"
    if upscaler not in UPSCALERS:
        raise ValueError(f"upscaler must be one of {', '.join(UPSCALERS)}")
    targets = upscale_targets(upscaler)
    target = form.get("target") or targets[0]
    if target not in targets:
        raise ValueError(f"target must be one of {', '.join(targets)}")
    short_side = min(width, height)
    if short_side <= 0:
        raise ValueError("the video has no picture")
    if short_side * RELAYVSR_MODELS[target]["factor"] > RELAYVSR_MAX_SHORT_SIDE:
        raise ValueError(f"{target} would exceed the {RELAYVSR_MAX_SHORT_SIDE} px short side limit")
    out_width, out_height = upscale_size(width, height, target)
    raw_seed = (form.get("seed") or "").strip()
    seed = int(raw_seed) % MAX_SEED if raw_seed.lstrip("-").isdigit() else random.randrange(MAX_SEED)
    return upscaler, target, out_width, out_height, seed


def queue(request, job):
    worker = request.app["worker"]
    if worker.state == "ready":
        worker.queue.put(job["id"])
    return respond_json(job_view(job, queue_positions(request.app["store"])))


async def upscale_job(request):
    """Queue an upscale of a finished video job; the new job keeps the source's prompt for display."""
    store = request.app["store"]
    source = requested_job(request)
    require_inference_environment(request)
    form = await request.post()
    if source["status"] != "done" or not source["video"]:
        return bad_request("only finished videos can be upscaled")
    try:
        upscaler, target, width, height, seed = upscale_settings(form, source["width"], source["height"])
        check_models(request, mode="upscale", upscaler=upscaler, preset=target)
    except ModelRequired as exc:
        return model_required(exc)
    except ValueError as exc:
        return bad_request(str(exc))
    job = store.create(
        mode="upscale",
        source=source["id"],
        upscaler=upscaler,
        preset=target,
        prompt=source["prompt"],
        width=width,
        height=height,
        duration=source["duration"],
        seed=seed,
        refs=[],
    )
    return queue(request, job)


async def upscale_upload(request):
    """Queue an upscale of an uploaded video (form field `video`) instead of a job of this server, so a client
    can upscale a video this machine never made. The file is kept under uploads as the job's input_media."""
    store, settings = request.app["store"], request.app["settings"]
    require_inference_environment(request)
    form = await request.post()
    try:
        video = read_video(form.get("video"), field="video", min_seconds=0.1)
        if video is None:
            raise ValueError("video is required")
        _, _, (src_width, src_height), seconds = video
        if seconds > UPSCALE_UPLOAD_MAX_SECONDS:
            raise ValueError(f"video must be at most {UPSCALE_UPLOAD_MAX_SECONDS} s long")
        upscaler, target, width, height, seed = upscale_settings(form, src_width, src_height)
        check_models(request, mode="upscale", upscaler=upscaler, preset=target)
    except ModelRequired as exc:
        return model_required(exc)
    except ValueError as exc:
        return bad_request(str(exc))
    job = store.create(
        mode="upscale",
        input_media=save_upload(video, settings.uploads),
        upscaler=upscaler,
        preset=target,
        prompt=(form.get("prompt") or "").strip()[:2000] or "Uploaded video",
        width=width,
        height=height,
        duration=seconds,
        seed=seed,
        refs=[],
    )
    return queue(request, job)


async def cancel_job(request):
    store, worker = request.app["store"], request.app["worker"]
    job = requested_job(request)
    if job["status"] == "queued":
        store.update(job["id"], status="canceled", finished_at=time.time())
    elif job["status"] == "running":
        worker.cancel(job["id"])
    return respond_message("job canceled")


async def delete_job(request):
    settings = request.app["settings"]
    store = request.app["store"]
    job = requested_job(request)
    if job["status"] in ACTIVE:
        return bad_request("cancel the job before deleting it")
    if job["mode"] == "vision":
        output = settings.pictures / "vision" / job["id"]
        if output.is_dir():
            shutil.rmtree(output)
    for folder, name in (
        (settings.models3d, job["model_3d"]),
        (settings.videos, job["video"]),
        (settings.pictures, job["picture"]),
        (settings.speech if job["mode"] == "tts" else settings.music, job["audio"]),
        (settings.uploads, job["input_media"]),
        (settings.uploads, (job["audio_options"] or {}).get("reference_media") if job["mode"] == "cover" else None),
        *((settings.transcripts, n) for n in (job["result"] or {}).get("transcript", {}).get("exports", {}).values()),
        (settings.thumbs, job["thumb"]),
        (settings.uploads, job["image"]),
        (settings.uploads, job["guide_audio"]),
        (settings.uploads, job["last_image"]),
        *((settings.uploads, n) for n in job["refs"]),
        *((settings.uploads, n) for n in job["ref_videos"]),
    ):
        if name:
            (folder / name).unlink(missing_ok=True)
    store.delete(job["id"])
    return respond_message("job deleted")
