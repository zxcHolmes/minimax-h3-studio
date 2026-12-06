"""Video pipeline and helpers."""

from collections import OrderedDict
import hashlib
import time
from model_catalog import (
    FPS,
    LORAS,
    fixed_sampling,
    frame_count,
    model_info,
    ref_video_area,
    unet_file,
    video_vae_file,
)
from engine_errors import Canceled
from .media import load_image

MAX_COND_CACHE = 8


def _file_hash(path):
    """Content digest for uploaded inputs; uploads get a fresh filename per job, so path alone would miss."""
    if path is None:
        return None
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _clone_cond(value):
    """Deep-copy ComfyUI conditioning onto CPU so cached entries hold no VRAM and cannot be mutated."""
    if hasattr(value, "detach") and hasattr(value, "clone"):
        tensor = value.detach()
        if hasattr(tensor, "cpu"):
            tensor = tensor.cpu()
        return tensor.clone()
    if isinstance(value, dict):
        return {k: _clone_cond(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clone_cond(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_clone_cond(v) for v in value)
    return value


def _cond_cache(engine):
    cache = getattr(engine, "_video_cond_cache", None)
    if cache is None:
        cache = OrderedDict()
        engine._video_cond_cache = cache
    return cache


def _cache_get(engine, key):
    cache = _cond_cache(engine)
    if key not in cache:
        return None
    cache.move_to_end(key)
    return _clone_cond(cache[key])


def _cache_put(engine, key, cond):
    cache = _cond_cache(engine)
    cache[key] = _clone_cond(cond)
    cache.move_to_end(key)
    while len(cache) > MAX_COND_CACHE:
        cache.popitem(last=False)


def generate(
    engine,
    *,
    lora,
    prompt,
    width,
    height,
    duration,
    seed,
    lora_strength=1.0,
    sampler=None,
    steps=None,
    video_vae=None,
    ref_video_resolution=None,
    image_path=None,
    last_image_path=None,
    ref_paths=(),
    ref_video_paths=(),
    audio_path=None,
    audio_start=0.0,
    video_path,
    thumb_path,
    on_progress,
):
    """Run one job; on_progress(stage, fraction) is called from this thread.

    With `audio_path`, the clip of that file starting at `audio_start` seconds is anchored as the soundtrack
    from frame 0 (MiniMaxH3AddGuide), so the picture is generated to match it: singing, beats, dialogue."""
    import torch

    engine._cancel = False
    engine.mm.interrupt_current_processing(False)
    timings = {}
    family = LORAS[lora]["family"]
    dwd = bool(LORAS[lora].get("dwd"))
    # DWD decodes pixels inside the last DiT step; reuse any already-loaded video VAE for keyframe encoding.
    target_vae = (
        getattr(engine, "vae_file", None) or video_vae_file(None)
        if dwd
        else video_vae_file(video_vae)
    )
    vae_choice = None if dwd else video_vae
    if (
        engine.clip is None
        or engine.vae is None
        or (not dwd and getattr(engine, "vae_file", None) != target_vae)
        or engine.audio_vae is None
        or engine.unet != unet_file(lora)
    ):
        on_progress("loading", 0.0)
        timings["loading"] = time.perf_counter()
        engine._load_video_components(vae_choice)
        engine._check()
        engine._use_base(lora)
    model, sigmas, ksampler = engine._lora_model(lora, lora_strength)
    if fixed_sampling(lora):
        sampler = steps = None  # jobs queued before a model choice became fixed
    if sampler:
        ksampler = engine._sampler(sampler)
    if steps and steps != LORAS[lora]["steps"]:
        sigmas = engine.n["BasicScheduler"].execute(model, "simple", steps, 1.0)[0]
    steps = steps or LORAS[lora]["steps"]

    def stage(name):
        engine._after_node()
        on_progress(name, 0.0)
        timings[name] = time.perf_counter()

    def hook(value, total, preview, node_id=None):
        if current["stage"] == "sampling" and total:
            on_progress("sampling", value / total)

    current = {"stage": None}
    engine.utils.set_progress_bar_global_hook(hook)
    try:
        with torch.inference_mode():
            current["stage"] = "encoding"
            stage("encoding")
            frames = frame_count(duration)
            target_ref_area = ref_video_area(width, height, ref_video_resolution) if ref_video_paths else None
            cache_key = (
                family,
                target_vae,
                prompt,
                width,
                height,
                frames,
                target_ref_area,
                _file_hash(image_path),
                _file_hash(last_image_path),
                tuple(_file_hash(p) for p in ref_paths),
                tuple(_file_hash(p) for p in ref_video_paths),
                _file_hash(audio_path),
                round(float(audio_start), 3) if audio_path else None,
            )
            cached_cond = _cache_get(engine, cache_key)
            encoding_cached = cached_cond is not None
            if encoding_cached:
                cond = cached_cond
                latent = engine.n["EmptyLatentAV"].execute(
                    width=width, height=height, length=frames
                )[0]
            else:
                # Keyword arguments: ComfyUI has reordered these node signatures between releases.
                if family == "ref2va":
                    refs = {
                        f"ref_image_{i}": load_image(p) for i, p in enumerate(ref_paths, 1)
                    }
                    videos, soundtracks = {}, {}
                    for i, p in enumerate(ref_video_paths, 1):
                        videos[f"ref_video_{i}"], track = engine._ref_video(
                            p, width, height, frames, max_area=target_ref_area
                        )
                        if track:
                            soundtracks[f"ref_video_audio_{i}"] = track
                    cond, latent = engine.n["ReferenceToVideo"].execute(
                        clip=engine.clip,
                        vae=engine.vae,
                        audio_vae=engine.audio_vae,
                        prompt=prompt,
                        width=width,
                        height=height,
                        length=frames,
                        ref_image_size="match",
                        ref_images=refs,
                        ref_videos=videos,
                        ref_video_audios=soundtracks,
                    )
                else:
                    first = load_image(image_path) if image_path else None
                    last = load_image(last_image_path) if last_image_path else None
                    cond, latent = engine.n["ImageToVideo"].execute(
                        clip=engine.clip,
                        vae=engine.vae,
                        prompt=prompt,
                        width=width,
                        height=height,
                        length=frames,
                        first_frame=first,
                        last_frame=last,
                    )
                if audio_path:
                    cond = engine.n["AddGuide"].execute(
                        positive=cond,
                        latent=latent,
                        frame_idx=0,
                        audio_vae=engine.audio_vae,
                        audio=engine._audio_clip(audio_path, audio_start, duration),
                    )[0]
                _cache_put(engine, cache_key, cond)
            engine._check()

            current["stage"] = "sampling"
            stage("sampling")
            guider = engine.n["BasicGuider"].execute(model, cond)[0]
            noise = engine.n["RandomNoise"].execute(seed)[0]
            samples = engine.n["SamplerCustomAdvanced"].execute(
                noise, guider, ksampler, sigmas, latent
            )[0]
            engine._check()

            current["stage"] = "decoding"
            stage("decoding")
            if dwd:
                images = engine._piflow_nodes().DWDDecode().decode(samples)[0]
            else:
                images = engine.nodes.VAEDecode().decode(engine.vae, samples)[0]
            audio = engine.n["VAEDecodeAudio"].execute(engine.audio_vae, samples)[0]
            engine._check()

            current["stage"] = "saving"
            stage("saving")
            engine._save_video(images, float(FPS), audio, video_path)
            engine._save_thumb(images[images.shape[0] // 2], thumb_path)
    except engine.mm.InterruptProcessingException:
        raise Canceled()
    finally:
        engine._after_node()
        engine.utils.set_progress_bar_global_hook(None)
        engine.mm.interrupt_current_processing(False)

    end = time.perf_counter()
    names = list(timings)
    durations = {
        n: round((timings[names[i + 1]] if i + 1 < len(names) else end) - timings[n], 1)
        for i, n in enumerate(names)
    }
    result = {
        "frames": int(images.shape[0]),
        "steps": steps,
        "timings": durations,
        "models": model_info(lora, lora_strength, sampler, steps, video_vae),
    }
    if encoding_cached:
        result["encoding_cached"] = True
    return result
