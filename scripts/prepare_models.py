#!/usr/bin/env python3
"""Prepare Studio ComfyUI checkpoints and audio.cpp model weights.

The file list comes from server/model_catalog.py (base DiTs, text encoder, VAEs and
every entry in LORAS, including FastH3 bases, plus the image_models.py catalog,
music models and upscalers), mesh_models.py for image to 3D, and audio_catalog.py for native speech/ASR,
so adding a LoRA there is enough for it to be prepared.
Run it in the Studio container to use the configured model mounts.

    python scripts/prepare_models.py
    python scripts/prepare_models.py --list                 # show what would be fetched
    python scripts/prepare_models.py --skip ref2va fasth3   # leave out groups

Existing files are skipped; interrupted downloads resume from their .part file.
HF_ENDPOINT selects a mirror (e.g. https://hf-mirror.com), HF_TOKEN is sent if set.
The Docker build supplies the software runtimes and nodes.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

from model_catalog import (  # noqa: E402
    ACE_MUSIC_CHECKPOINT,
    ACE_MUSIC_MODEL,
    ACE_MUSIC_REPO,
    ACE_MUSIC_REVISION,
    ACE_MUSIC_SHA256,
    AUDIO_VAE,
    CLIP,
    LORAS,
    RELAYVSR_CHECKSUMS,
    RELAYVSR_MODELS,
    RELAYVSR_REPO,
    MOSS_CLIP,
    MOSS_REPO,
    MOSS_UNET,
    MOSS_VAE,
    MUSIC_CLIP,
    MUSIC_REPO,
    MUSIC_UNET,
    MUSIC_VAE,
    SOL_VIDEO_VAE,
    SOL_VIDEO_VAE_SHA256,
    UNETS,
    VIDEO_VAE,
)

from image_models import IMAGE_FILES, IMAGE_CHECKSUMS
import background_models as background
import vision_models as vision
from mesh_models import MESH_MODELS, MESH_SHARED, PIXAL3D, PIXAL_CAMERA, TRELLIS_INT8, TRELLIS_BF16, TRELLIS_REPO, TRELLIS_REVISION
from audio_catalog import AUDIO_GROUPS, AUDIO_CHECKSUMS, audio_manifest
from model_download import fetch_file

COMFY_REPO = "Comfy-Org/MiniMax-H3"
LARRYVRH_NODE = "custom_nodes/ComfyUI-MiniMax-H3-Turbo"
PIFLOW_NODE = "custom_nodes/ComfyUI-piFlow"
GROUPS = (
    "shared",
    "sol-vae",
    "fl2va",
    "ref2va",
    "larryvrh",
    "pih3",
    "pika",
    "fasth3",
    "image",
    "music",
    ACE_MUSIC_MODEL,
    "relayvsr",
    PIXAL3D,
    "trellis2",
    TRELLIS_INT8,
    TRELLIS_BF16,
    "klein",
    "qwen-image",
    "ming-image",
    "birefnet-v2",
    "wevisone-vl",
)

GROUPS = (*GROUPS, *AUDIO_GROUPS)
# Pinned hashes of the LoRAs that publish one (verified after download and on existing files).
LORA_CHECKSUMS = {v["file"]: v["sha256"] for v in LORAS.values() if v.get("sha256")}
BACKGROUND_SIZES = {model["file"]: model["size"] for model in background.MODELS.values()}
BACKGROUND_CHECKSUMS = {model["file"]: model["sha256"] for model in background.MODELS.values()}
MESH_CHECKSUMS = {model["file"]: model["sha256"] for model in MESH_MODELS.values() if "sha256" in model}
VISION_CHECKSUMS = {model["file"]: model["sha256"] for model in vision.MODELS.values()}
CHECKSUMS = (
    IMAGE_CHECKSUMS | AUDIO_CHECKSUMS | LORA_CHECKSUMS | RELAYVSR_CHECKSUMS
    | BACKGROUND_CHECKSUMS | MESH_CHECKSUMS | VISION_CHECKSUMS
    | {SOL_VIDEO_VAE: SOL_VIDEO_VAE_SHA256, ACE_MUSIC_CHECKPOINT: ACE_MUSIC_SHA256}
)
REPO_REVISIONS = {
    background.REPO: background.REVISION,
    TRELLIS_REPO: TRELLIS_REVISION,
    vision.REPO: vision.REVISION,
    ACE_MUSIC_REPO: ACE_MUSIC_REVISION,
}


def manifest():
    """(group, repo, path in repo, models subfolder, file name) for every checkpoint."""
    items = [
        ("shared", COMFY_REPO, f"text_encoders/{CLIP}", "text_encoders", CLIP),
        ("shared", COMFY_REPO, f"vae/{VIDEO_VAE}", "vae", VIDEO_VAE),
        ("sol-vae", COMFY_REPO, f"vae/{SOL_VIDEO_VAE}", "vae", SOL_VIDEO_VAE),
        ("shared", COMFY_REPO, f"vae/{AUDIO_VAE}", "vae", AUDIO_VAE),
    ]
    items += [
        (family, COMFY_REPO, f"diffusion_models/{name}", "diffusion_models", name)
        for family, name in UNETS.items()
    ]
    for lora in LORAS.values():
        if lora.get("unet"):  # FastH3: its own base, no LoRA
            items.append(
                (
                    "fasth3",
                    lora["unet_source"],
                    f"diffusion_models/{lora['unet']}",
                    "diffusion_models",
                    lora["unet"],
                )
            )
        if lora["file"]:
            group = "larryvrh" if lora["loader"] == "larryvrh" else lora["group"]
            path = lora.get("source_path", lora["file"])
            items.append((group, lora["source"], path, "loras", lora["file"]))
    items += [
        (
            "image",
            MOSS_REPO,
            f"diffusion_models/{MOSS_UNET}",
            "diffusion_models",
            MOSS_UNET,
        ),
        ("image", MOSS_REPO, f"text_encoders/{MOSS_CLIP}", "text_encoders", MOSS_CLIP),
        ("image", MOSS_REPO, f"vae/{MOSS_VAE}", "vae", MOSS_VAE),
        (
            "music",
            MUSIC_REPO,
            f"diffusion_models/{MUSIC_UNET}",
            "diffusion_models",
            MUSIC_UNET,
        ),
        (
            "music",
            MUSIC_REPO,
            f"text_encoders/{MUSIC_CLIP}",
            "text_encoders",
            MUSIC_CLIP,
        ),
        ("music", MUSIC_REPO, f"vae/{MUSIC_VAE}", "vae", MUSIC_VAE),
        (ACE_MUSIC_MODEL, ACE_MUSIC_REPO, f"checkpoints/{ACE_MUSIC_CHECKPOINT}", "checkpoints", ACE_MUSIC_CHECKPOINT),
    ]
    for files in RELAYVSR_MODELS.values():
        items += [
            ("relayvsr", RELAYVSR_REPO, f"diffusion_models/{files['unet']}", "diffusion_models", files["unet"]),
            ("relayvsr", RELAYVSR_REPO, f"vae/{files['vae']}", "vae", files["vae"]),
        ]
    items += [(key, model["repo"], f"diffusion_models/{model['file']}", "diffusion_models", model["file"])
              for key, model in MESH_MODELS.items()]
    items += [("mesh-shared", repo, f"{sub}/{name}", sub, name) for repo, sub, name in MESH_SHARED.values()]
    repo, sub, name = PIXAL_CAMERA
    items.append((PIXAL3D, repo, f"{sub}/{name}", sub, name))
    items += IMAGE_FILES
    items += [
        ("birefnet-v2", background.REPO, f"{background.FOLDER}/{name}", background.FOLDER, name)
        for name in BACKGROUND_SIZES
    ]
    items += [
        ("wevisone-vl", vision.REPO, f"{vision.FOLDER}/{name}", vision.FOLDER, name)
        for name in VISION_CHECKSUMS
    ]
    # A LoRA or FastH3 base belongs to its family too, so skipping "ref2va" also skips the ref2v ones.
    families = {
        lora[k]: lora["family"]
        for lora in LORAS.values()
        for k in ("file", "unet")
        if lora.get(k)
    }
    seen = set()
    items = [it for it in items if (it[3], it[4]) not in seen and not seen.add((it[3], it[4]))]
    return [
        (
            g,
            repo,
            path,
            sub,
            name,
            ("image" if g in ("klein", "qwen-image", "ming-image") else families.get(name)),
        )
        for g, repo, path, sub, name in items
    ] + audio_manifest()


def asset_path(item, models, audio_root):
    _, _, _, sub, name, family = item
    base = audio_root / "models" if family == "audio" else models
    return base / sub / name


def asset_ready(item, models, audio_root):
    path = asset_path(item, models, audio_root)
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def hf_url(repo, path, revision="main", *, endpoint=None):
    endpoint = (endpoint or os.environ.get("HF_ENDPOINT") or "https://huggingface.co").rstrip("/")
    return f"{endpoint}/{repo}/resolve/{revision}/{path}"


def asset_urls(item, *, hf_endpoint=None):
    _, repo, path, _, _, _ = item
    if repo.startswith("https://"):
        return [repo]
    revision = REPO_REVISIONS.get(repo, "main")
    urls = [hf_url(repo, path, revision, endpoint=hf_endpoint)]
    if hf_endpoint is None and (os.environ.get("H3_MODEL_SOURCE") or "").lower() == "modelscope":
        urls.insert(0, f"https://www.modelscope.cn/models/{repo}/resolve/master/{path}")
    return urls


def fetch_asset(item, models, audio_root, *, connections=1, verify_existing=True, on_progress=None, check=None, hf_endpoint=None):
    name = item[4]
    fetch_file(
        asset_urls(item, hf_endpoint=hf_endpoint), asset_path(item, models, audio_root), CHECKSUMS.get(name), connections,
        on_progress=on_progress, check=check, verify_existing=verify_existing,
    )


def main():
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "--comfyui",
        default=os.environ.get("H3_COMFYUI"),
        help="ComfyUI checkout (default: $H3_COMFYUI)",
    )
    p.add_argument("--audio-cpp", default=os.environ.get("H3_AUDIOCPP_DIR"), help="audio.cpp runtime/model directory (default: sibling of ComfyUI)")
    p.add_argument(
        "--skip",
        nargs="*",
        default=[],
        choices=GROUPS,
        metavar="GROUP",
        help=f"groups to leave out: {', '.join(GROUPS)}",
    )
    p.add_argument(
        "--connections",
        type=int,
        choices=range(1, 9),
        default=1,
        help="connections per file (2-8 requires aria2c)",
    )
    p.add_argument(
        "--workers",
        type=int,
        choices=range(1, 9),
        default=1,
        help="parallel downloads (1-8, default 1)",
    )
    p.add_argument(
        "--only", nargs="+", choices=GROUPS, help="download only these groups"
    )
    p.add_argument("--list", action="store_true", help="print the files and exit")
    args = p.parse_args()

    only, skip = set(args.only or ()), set(args.skip)
    for selection in (only, skip):
        if "trellis2" in selection:
            selection.update((TRELLIS_INT8, TRELLIS_BF16))
    if (only & MESH_MODELS.keys()) - skip:
        only.add("mesh-shared")
    if MESH_MODELS.keys() <= skip:
        skip.add("mesh-shared")
    items = [
        it
        for it in manifest()
        if it[0] not in skip
        and it[5] not in skip
        and (not only or it[0] in only or it[5] in only)
    ]

    if args.list:
        for group, repo, path, sub, name, family in items:
            prefix = "audio_cpp/models/" if family == "audio" else "models/"
            print(f"{group:12} {prefix}{sub}/{name}  <-  {repo}{'/' + path if path else ''}")
        return
    needs_comfy = any(it[5] != "audio" for it in items)
    if needs_comfy and not args.comfyui:
        p.error("--comfyui (or $H3_COMFYUI) is required for ComfyUI model groups")
    if not args.audio_cpp and not args.comfyui:
        p.error("--audio-cpp is required without --comfyui")
    audio_root = Path(args.audio_cpp).expanduser() if args.audio_cpp else Path(args.comfyui).expanduser().parent / "audio_cpp"
    models = Path(args.comfyui).expanduser() / "models" if args.comfyui else None
    if needs_comfy and not models.is_dir():
        p.error(f"{models} does not exist; point --comfyui at a ComfyUI checkout")

    def fetch(item):
        i, asset = item
        _, repo, _, sub, name, _ = asset
        try:
            verb = "check" if asset_ready(asset, models, audio_root) else "fetch"
            print(f"[{i}/{len(items)}] {verb:7} {sub}/{name}  ({repo})")
            fetch_asset(asset, models, audio_root, connections=args.connections)
        except Exception as e:
            print(f"\n    failed {name}: {e}")
            return name
        return None

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        failed = [name for name in pool.map(fetch, enumerate(items, 1)) if name]

    if (
        (not args.only or "larryvrh" in args.only)
        and "larryvrh" not in args.skip
        and not (Path(args.comfyui).expanduser() / LARRYVRH_NODE).is_dir()
    ):
        print(
            f"\nnote: the larryvrh LoRA also needs its ComfyUI node:\n"
            f"    git clone https://github.com/larryvrh/ComfyUI-MiniMax-H3-Turbo {args.comfyui}/{LARRYVRH_NODE}"
        )
    if failed:
        print(
            f"\n{len(failed)} download(s) failed: {', '.join(failed)}; rerun to resume."
        )
        sys.exit(1)
    print("\nall models ready")


if __name__ == "__main__":
    main()
