"""Job serialization and queue positions shared by all HTTP endpoints."""

from audio_catalog import model_info as audio_model_info
from audio_tools_catalog import TOOLS, model_info as audio_tool_info
from background_models import MODELS as BACKGROUND_MODELS
from mesh_models import PIXAL3D, mesh_model_info
from vision_models import MODELS as VISION_MODELS

from model_catalog import (
    DEFAULT_MUSIC_MODEL,
    LORAS,
    model_info,
    image_model_info,
    music_model_info,
    upscale_model_info,
)


def job_view(job, positions):
    view = dict(job)
    view["queue_position"] = positions.get(job["id"])
    for key, folder in (
        ("model_3d", "models3d"),
        ("video", "videos"),
        ("picture", "pictures"),
        ("audio", "speech" if job["mode"] == "tts" else "music"),
        ("thumb", "thumbs"),
        ("image", "uploads"),
        ("last_image", "uploads"),
        ("guide_audio", "uploads"),
        ("input_media", "uploads"),
    ):
        view[f"{key}_url"] = f"/files/{folder}/{job[key]}" if job[key] else None
    view["ref_urls"] = [f"/files/uploads/{name}" for name in job["refs"]]
    view["ref_video_urls"] = [f"/files/uploads/{name}" for name in job["ref_videos"]]
    # Finished jobs record what they ran on; others show what their LoRA will use.
    stored = (job["result"] or {}).get("models")
    if job["mode"] in ("tts", "asr"):
        view["models"] = stored or audio_model_info(job["audio_model"], (job["audio_options"] or {}).get("speech_mode", "generate"))
        exports = (job["result"] or {}).get("transcript", {}).get("exports", {})
        view["transcript_urls"] = {key: f"/files/transcripts/{name}" for key, name in exports.items()}
    elif job["mode"] in TOOLS:
        options = job["audio_options"] or {}
        reference = options.get("reference_media")
        view["reference_audio_url"] = f"/files/uploads/{reference}" if reference else None
        view["models"] = stored or audio_tool_info(job["mode"], options)
    elif job["mode"] == "i23d":
        view["mesh_model"] = (job["mesh_options"] or {}).get("mesh_model", PIXAL3D)
        view["models"] = stored or mesh_model_info(view["mesh_model"])
    elif job["mode"] == "remove_background":
        model = BACKGROUND_MODELS.get(job["image_model"])
        view["models"] = stored or ({"unet": model["file"]} if model else None)
    elif job["mode"] == "vision":
        model = VISION_MODELS.get(job["image_model"])
        view["models"] = stored or ({"unet": model["file"]} if model else None)
        result = (job["result"] or {}).get("vision")
        if result:
            prefix = f"/files/pictures/vision/{job['id']}/"
            view["vision"] = {
                **result,
                "mask_url": prefix + result["mask"] if result.get("mask") else None,
                "json_url": prefix + result["json"],
                "objects": [
                    {
                        **obj,
                        "mask_url": prefix + obj["mask"] if obj.get("mask") else None,
                        "picture_url": prefix + obj["picture"] if obj.get("picture") else None,
                    }
                    for obj in result["objects"]
                ],
            }
    elif job["mode"] in ("t2i", "i2i"):
        view["image_model"] = job["image_model"] or "moss"
        view["models"] = stored or image_model_info(view["image_model"], editing=job["mode"] == "i2i")
    elif job["mode"] == "t2m":
        view["audio_model"] = job["audio_model"] or DEFAULT_MUSIC_MODEL
        view["models"] = stored or music_model_info(view["audio_model"])
    elif job["mode"] == "upscale":
        view["models"] = stored or upscale_model_info(job["upscaler"], job["preset"])
    else:
        view["models"] = stored or (
            model_info(job["lora"], job_strength(job), job["sampler"], job["steps"], job.get("video_vae"))
            if job["lora"] in LORAS
            else None
        )
    return view


def job_strength(job):
    """Jobs from before the LoRA strength option ran at full strength."""
    return 1.0 if job["lora_strength"] is None else job["lora_strength"]


def queue_positions(store):
    return {job_id: i + 1 for i, job_id in enumerate(store.queued_ids())}
