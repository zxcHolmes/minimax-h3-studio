"""Music form validation."""

import re

from model_catalog import DEFAULT_MUSIC_MODEL, MUSIC_MODELS
from server_settings import MAX_PROMPT


def music_fields(form, common, settings, *, check_models=None):
    choice = form.get("audio_model") or DEFAULT_MUSIC_MODEL
    if choice not in MUSIC_MODELS:
        raise ValueError(f"unknown music model {choice}")
    model = MUSIC_MODELS[choice]
    lo, hi = model["duration_range"]
    if not lo <= common["duration"] <= hi:
        raise ValueError(f"duration must be within ({lo}, {hi})")
    lyrics = (form.get("lyrics") or "").strip()
    if len(lyrics) > MAX_PROMPT:
        raise ValueError("lyrics are too long")
    if limit := model.get("prompt_limit"):
        # Match ComfyUI's ACE tokenizer, which would silently truncate this text.
        normalized = "\n".join(line.strip() for line in lyrics.splitlines())
        if not re.sub(r"\[[^\]]*\]", "", normalized).strip():
            normalized = "[Instrumental]"
        if len(f"# Caption\n{common['prompt']}\n\n# Lyric\n{normalized}\n") > limit:
            raise ValueError("caption and lyrics together exceed the model's input limit")
    if check_models:
        check_models(mode="t2m", audio_model=choice)
    return dict(
        mode="t2m",
        audio_model=choice,
        prompt=common["prompt"],
        lyrics=lyrics,
        duration=common["duration"],
        seed=common["seed"],
        refs=[],
    )
