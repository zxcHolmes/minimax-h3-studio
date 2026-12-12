"""Native ComfyUI text-to-music pipelines."""

import gc
import time

from engine_errors import Canceled
from model_catalog import ACE_MUSIC_MODEL, MUSIC_MODELS, MUSIC_VAE, music_model_info


def _load_music_models(engine, key, config):
    if engine._music is not None:
        model, clip, vae = engine._music
        for patcher in (model, clip.patcher, vae.patcher):
            engine.mm.unload_model_and_clones(patcher)
        engine._music = engine._music_model = None
        del model, clip, vae, patcher
        gc.collect()
        engine.mm.soft_empty_cache()

    nodes = engine.nodes
    if key == ACE_MUSIC_MODEL:
        loaded = nodes.CheckpointLoaderSimple().load_checkpoint(ckpt_name=config["unet"])
    else:
        model = nodes.UNETLoader().load_unet(unet_name=config["unet"], weight_dtype="default")[0]
        clip = nodes.CLIPLoader().load_clip(clip_name=config["text_encoder"], type="minimax", device="default")[0]
        vae = nodes.VAELoader().load_vae(vae_name=MUSIC_VAE)[0]
        loaded = model, clip, vae
    engine._music = loaded
    engine._music_model = key


def _compose_minimax(clip, caption, lyrics, duration, seed, config, stage):
    from comfy_extras.nodes_minimax_music import EmptyMiniMaxMusic3LatentAudio, MiniMaxMusic3TextEncode

    stage("composing")
    positive, seconds = MiniMaxMusic3TextEncode.execute(
        clip=clip, caption=caption, lyrics=lyrics, seed=seed, max_duration=duration,
        cfg_scale=config["encode_cfg"], top_k=config["encode_top_k"],
    )
    latent = EmptyMiniMaxMusic3LatentAudio.execute(seconds=seconds, batch_size=1)[0]
    return positive, latent, seconds


def _compose_ace(clip, caption, lyrics, duration, seed, stage):
    from comfy_extras.nodes_ace import AceMusicFlashGenerateABC, EmptyAceMusicFlashLatentAudio, TextEncodeAceMusicFlash

    stage("scoring")
    abc, plan = AceMusicFlashGenerateABC.execute(
        clip=clip, caption=caption, lyrics=lyrics, duration=duration, seed=seed,
    )
    stage("composing")
    positive, seconds = TextEncodeAceMusicFlash.execute(
        clip=clip, caption=caption, lyrics=lyrics, duration=duration, seed=seed,
        plan_mode={"plan_mode": "use supplied plan", "plan": plan}, abc=abc,
    )
    latent = EmptyAceMusicFlashLatentAudio.execute(seconds=seconds, batch_size=1)[0]
    return positive, latent, seconds


def generate_music(engine, *, audio_model, caption, lyrics, duration, seed, audio_path, on_progress):
    """Generate one song and report its actual length and runtime settings."""
    import torch
    from comfy_extras.nodes_audio import VAEDecodeAudio, VAEDecodeAudioTiled

    config = MUSIC_MODELS[audio_model]
    use_ace = audio_model == ACE_MUSIC_MODEL
    timings = {}
    current = None

    def stage(name):
        nonlocal current
        engine._check()
        engine._after_node()
        current = name
        on_progress(name, 0.0)
        timings[name] = time.perf_counter()

    def hook(value, total, preview, node_id=None):
        if current in ("composing", "sampling") and total:
            on_progress(current, value / total)

    engine.utils.set_progress_bar_global_hook(hook)
    try:
        with torch.inference_mode():
            if engine._music_model != audio_model:
                stage("loading")
                _load_music_models(engine, audio_model, config)
            model, clip, vae = engine._music
            if use_ace:
                positive, latent, seconds = _compose_ace(clip, caption, lyrics, float(duration), seed, stage)
            else:
                positive, latent, seconds = _compose_minimax(clip, caption, lyrics, float(duration), seed, config, stage)
            negative = engine.nodes.ConditioningZeroOut().zero_out(positive)[0]

            stage("sampling")
            samples = engine.nodes.KSampler().sample(
                model=model,
                seed=seed,
                steps=config["steps"],
                cfg=config["cfg"],
                sampler_name=config["sampler"],
                scheduler=config["scheduler"],
                positive=positive,
                negative=negative,
                latent_image=latent,
                denoise=1.0,
            )[0]

            stage("decoding")
            if use_ace:
                audio = VAEDecodeAudio.execute(vae=vae, samples=samples)[0]
            else:
                audio = VAEDecodeAudioTiled.execute(
                    vae=vae, samples=samples, tile_size=config["tile"], overlap=config["overlap"],
                )[0]

            stage("saving")
            engine._save_mp3(audio, audio_path)
    except engine.mm.InterruptProcessingException:
        raise Canceled()
    finally:
        engine._after_node()
        engine.utils.set_progress_bar_global_hook(None)
        engine.mm.interrupt_current_processing(False)

    end = time.perf_counter()
    names = list(timings)
    durations = {
        name: round((timings[names[i + 1]] if i + 1 < len(names) else end) - timings[name], 1)
        for i, name in enumerate(names)
    }
    return {
        "seconds": round(float(seconds), 2),
        "steps": config["steps"],
        "timings": durations,
        "models": music_model_info(audio_model),
    }
