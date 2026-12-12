"""Local model inventory and on-demand downloads, independent of the inference worker."""

import logging
import queue
import stat
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from audio_catalog import ASR_MODELS, AUDIO_WEIGHTS, NATIVE_MODELS, SPEECH_MODELS, native_id
from audio_tools_catalog import AUK, FILES, SOULX, TOOLS, runtime_installed as tool_runtime_installed
from image_models import IMAGE_MODELS
from background_models import MODELS as BACKGROUND_MODELS
from mesh_models import MESH_MODELS, MESH_SHARED, PIXAL3D, PIXAL_CAMERA
from vision_models import MODELS as VISION_MODELS
from model_catalog import AUDIO_VAE, CLIP, LORAS, RELAYVSR_MODELS, SOL_VIDEO_VAE, SOL_VIDEO_VAE_SIZE, VIDEO_VAE, unet_file
from model_catalog import ACE_MUSIC_CHECKPOINT, ACE_MUSIC_MODEL, ACE_MUSIC_SIZE, DEFAULT_MUSIC_MODEL, MUSIC_MODELS

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from prepare_audio_runtime import runtime_installed as audio_runtime_installed
from prepare_models import BACKGROUND_SIZES, LARRYVRH_NODE, PIFLOW_NODE, asset_path, asset_ready, asset_urls, fetch_asset, hf_url, manifest
from model_download import fetch_file, remote_size

ACTIVE = {"queued", "downloading", "pausing"}
HF_SOURCES = {"hf-mirror": "https://hf-mirror.com", "huggingface": "https://huggingface.co"}
DEFAULT_HF_SOURCE = "hf-mirror"
KNOWN_SIZES = (
    BACKGROUND_SIZES
    | {SOL_VIDEO_VAE: SOL_VIDEO_VAE_SIZE, ACE_MUSIC_CHECKPOINT: ACE_MUSIC_SIZE}
    | {lora["file"]: lora["size"] for lora in LORAS.values() if lora.get("file") and lora.get("size")}
    | {model["file"]: model["size"] for model in VISION_MODELS.values()}
    | {model["file"]: model["size"] for model in MESH_MODELS.values() if "size" in model}
    | {Path(weight["target"]).name: weight["size"] for weight in AUDIO_WEIGHTS.values()}
)


log = logging.getLogger("h3.models")


def model_storage(models):
    """Measure allocated bytes for unique catalog files and their partial downloads."""
    paths = {
        Path(file["location"])
        for model in models for file in model["files"]
        if file["location"]
    }
    seen = set()

    def allocated(files):
        total = 0
        for path in files:
            try:
                info = path.stat()
            except OSError:
                continue
            identity = (info.st_dev, info.st_ino)
            if stat.S_ISREG(info.st_mode) and identity not in seen:
                seen.add(identity)
                total += info.st_blocks * 512
        return total

    return {
        "installed_bytes": allocated(paths),
        "partial_bytes": allocated(path.with_name(path.name + ".part") for path in paths),
    }


@dataclass(frozen=True)
class Bundle:
    key: str
    label: str
    category: str
    assets: tuple = ()
    tool: str | None = None
    requires_turbo: bool = False
    requires_piflow: bool = False
    requires_audio_runtime: bool = False


def bundles():
    assets = manifest()
    by_name = {asset[4]: asset for asset in assets}
    models, video_keys = {}, {}

    def add(key, label, category, files=(), **kwargs):
        models[key] = Bundle(key, label, category, tuple(by_name[name] for name in files), **kwargs)

    video_files = {}
    for lora, model in LORAS.items():
        files = tuple(name for name in (CLIP, VIDEO_VAE, AUDIO_VAE, unet_file(lora), model["file"]) if name)
        if files not in video_files:
            key = f"video-{lora.removesuffix('-sparse-all').removesuffix('-sparse')}"
            label = model["label"].split(" · ", 1)[0]
            if model["group"] == "pika":
                label += " (Reference)" if model["family"] == "ref2va" else " (Text and frames)"
            add(
                key,
                label,
                "Video",
                files,
                requires_turbo=model["loader"] == "larryvrh",
                requires_piflow=model["loader"] == "piflow",
            )
            video_files[files] = key
        video_keys[lora] = video_files[files]

    add("video-sol-vae", "Sol-H3 Fast Video VAE", "Video", (SOL_VIDEO_VAE,))
    for target, model in RELAYVSR_MODELS.items():
        add(f"relayvsr-{target}", f"RelayVSR {target}", "Video", (model["unet"], model["vae"]))
    for key, model in IMAGE_MODELS.items():
        add(key, model["label"], "Image", tuple(model[name] for name in ("unet", "clip", "vae")))
    for key, model in BACKGROUND_MODELS.items():
        add(key, f"BiRefNet v2 {model['label']}", "Image", (model["file"],))
    for key, model in VISION_MODELS.items():
        add(key, f"WeVisOne-VL {model['label']}", "Image", (model["file"],))
    for key, model in MESH_MODELS.items():
        files = (model["file"], *(asset[2] for asset in MESH_SHARED.values()))
        if key == PIXAL3D:
            files += (PIXAL_CAMERA[2],)
        add(key, model["label"], "3D", files)
    add(DEFAULT_MUSIC_MODEL, MUSIC_MODELS[DEFAULT_MUSIC_MODEL]["label"], "Audio", [asset[4] for asset in assets if asset[0] == "music"])
    add(ACE_MUSIC_MODEL, MUSIC_MODELS[ACE_MUSIC_MODEL]["label"], "Audio", (ACE_MUSIC_CHECKPOINT,))
    add(SOULX, "SoulX-Singer-SVC", "Audio", tool=SOULX)
    add(AUK, "AuK-Flash", "Audio", tool=AUK)
    for key, (family, weight, task) in NATIVE_MODELS.items():
        label = (SPEECH_MODELS | ASR_MODELS)[family]["label"]
        if family == "qwen3_tts":
            label += f" ({key.rsplit('_', 1)[1].title()})"
        names = (
            [asset[4] for asset in assets if asset[0] == family]
            if task == "asr" else [Path(AUDIO_WEIGHTS[weight]["target"]).name]
        )
        add(key, label, "Speech and transcription", names, requires_audio_runtime=True)
    return models, video_keys


BUNDLES, VIDEO_KEYS = bundles()


def job_bundle(job):
    mode = job["mode"]
    if mode in ("t2i", "i2i"):
        return job.get("image_model") or "moss"
    if mode == "remove_background":
        return job["image_model"]
    if mode == "vision":
        return job["image_model"]
    if mode == "tts":
        return native_id(job["audio_model"], (job.get("audio_options") or {}).get("speech_mode", "generate"))
    if mode == "asr":
        return job["audio_model"]
    if mode == "upscale" and job["upscaler"] == "relayvsr":
        return f"relayvsr-{job['preset']}"
    if mode == "t2m":
        return job.get("audio_model") or DEFAULT_MUSIC_MODEL
    if mode == "i23d":
        return job.get("mesh_model") or (job.get("mesh_options") or {}).get("mesh_model") or PIXAL3D
    return TOOLS.get(mode) or VIDEO_KEYS.get(job.get("lora"))


class ModelRequired(Exception):
    def __init__(self, key):
        self.key = key
        super().__init__(f"{BUNDLES[key].label} is not ready. Open Models to download it, then submit again.")


class DownloadPaused(Exception):
    pass


def file_size(path):
    try:
        return path.stat().st_size if path.is_file() else 0
    except OSError:
        return 0


@dataclass(frozen=True)
class ModelFile:
    name: str
    path: Path | None
    urls: tuple
    asset: tuple | None = None


class ModelManager:
    def __init__(self, settings):
        self.settings = settings
        self.weights = settings.comfyui.resolve() / "models" if settings.comfyui else None
        self.audio_root = settings.audio_root
        self._lock = threading.Lock()
        self._queue = queue.Queue()
        self._metadata = queue.Queue()
        self._sizes = {}
        self._probed = {}
        self._downloads = {}
        self._thread = None
        self._metadata_threads = []
        self._closed = False

    def close(self):
        with self._lock:
            self._closed = True
            for record in self._downloads.values():
                record["stop"].set()
            self._queue.put(None)
            for _ in self._metadata_threads:
                self._metadata.put(None)
        # File downloads flush their partials and stop cooperatively.
        if self._thread is not None:
            self._thread.join(timeout=4)

    def _files(self, bundle, source=DEFAULT_HF_SOURCE):
        endpoint = HF_SOURCES[source]
        if bundle.tool:
            root = self.settings.audio_tools / bundle.tool
            return [ModelFile(Path(name).name, root / folder / name, (hf_url(repo, name, revision, endpoint=endpoint),))
                    for repo, revision, folder, names in FILES[bundle.tool] for name in names]
        return [
            ModelFile(item[4], asset_path(item, self.weights, self.audio_root)
                      if self.weights is not None or item[5] == "audio" else None, tuple(asset_urls(item, hf_endpoint=endpoint)), item)
            for item in bundle.assets
        ]

    def _file_ready(self, file):
        return bool(file.path and (asset_ready(file.asset, self.weights, self.audio_root)
                                   if file.asset else file_size(file.path)))

    def _ready(self, files):
        return all(self._file_ready(file) for file in files)

    def _requirements(self, bundle, files):
        if any(file.path is None for file in files):
            return "The ComfyUI model directory is unavailable in this container."
        if bundle.requires_turbo and not (self.settings.comfyui / LARRYVRH_NODE).is_dir():
            return "The H3 Turbo node is missing from the image. Rebuild the container."
        if bundle.requires_piflow and not (self.settings.comfyui / PIFLOW_NODE).is_dir():
            return "The pi-Flow node is missing from the image. Rebuild the container."
        if bundle.requires_audio_runtime and not audio_runtime_installed(self.audio_root):
            return "The audio.cpp runtime is missing from the image. Rebuild the container."
        if bundle.tool and not tool_runtime_installed(self.settings.audio_tools, bundle.tool):
            return "The audio tool runtime is missing from the image. Rebuild the container."
        return None

    def require(self, key):
        bundle = BUNDLES[key]
        files = self._files(bundle)
        if not self._ready(files) or self._requirements(bundle, files):
            raise ModelRequired(key)

    def _read_sizes(self):
        while (file := self._metadata.get()) is not None:
            with self._lock:
                if self._closed:
                    return
                if file.path in self._sizes:
                    continue
            for url in file.urls:
                try:
                    if size := remote_size(url):
                        with self._lock:
                            self._sizes.setdefault(file.path, size)
                        break
                except (OSError, ValueError):
                    continue

    def _probe(self, file):
        with self._lock:
            key = (file.path, file.urls)
            if self._closed or file.path in self._sizes or time.monotonic() < self._probed.get(key, 0):
                return
            self._probed[key] = time.monotonic() + 300
            if not self._metadata_threads:
                for index in range(3):
                    worker = threading.Thread(target=self._read_sizes, name=f"h3-model-sizes-{index}", daemon=True)
                    self._metadata_threads.append(worker)
                    worker.start()
            self._metadata.put(file)

    def view(self, key, *, probe=True, source=DEFAULT_HF_SOURCE):
        bundle = BUNDLES[key]
        files = self._files(bundle, source)
        ready = self._ready(files)
        reason = self._requirements(bundle, files)
        with self._lock:
            record = self._downloads.get(key, {})
            state, phase, message, download_source = (record.get(field) for field in ("status", "phase", "message", "source"))
            sizes = dict(self._sizes)
        if state not in ACTIVE:
            state = "unavailable" if reason else "ready" if ready else state if state in {"failed", "paused"} else "missing"
        rows = []
        for file in files:
            size_on_disk = file_size(file.path) if file.path else 0
            size = size_on_disk or sizes.get(file.path) or KNOWN_SIZES.get(file.name)
            partial = file_size(file.path.with_name(file.path.name + ".part")) if file.path and not size_on_disk else 0
            file_ready = self._file_ready(file)
            if probe and file.path and not size and not file_ready:
                self._probe(file)
            rows.append({
                "name": file.name,
                "location": str(file.path) if file.path else None,
                "download_url": file.urls[0],
                "size": size,
                "downloaded": size_on_disk or partial,
                "ready": file_ready,
            })
        runtime = None
        if bundle.tool:
            runtime = str(self.settings.audio_tools / bundle.tool / ".venv")
        elif bundle.requires_audio_runtime:
            runtime = str(self.audio_root / "runtime")
        return {"id": key, "label": bundle.label, "category": bundle.category, "status": state,
                "files": rows, "runtime": runtime, "phase": phase if state in ACTIVE else None,
                "source": download_source if state in ACTIVE else None,
                "message": reason if state == "unavailable" else message if state == "failed" else None}

    def inventory(self, source=DEFAULT_HF_SOURCE, *, include_storage=False):
        models = [self.view(key, source=source) for key in BUNDLES]
        return {"models": models, "storage": model_storage(models)} if include_storage else models

    def has_active_downloads(self):
        with self._lock:
            return any(record["status"] in ACTIVE for record in self._downloads.values())

    def prepare(self, key, source=DEFAULT_HF_SOURCE):
        info = self.view(key, probe=False, source=source)
        if info["status"] == "unavailable":
            raise ValueError(info["message"])
        if info["status"] == "ready":
            return
        with self._lock:
            if self._closed or self._downloads.get(key, {}).get("status") in ACTIVE:
                return
            record = {"status": "queued", "stop": threading.Event(), "source": source}
            self._downloads[key] = record
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="h3-model-downloads", daemon=True)
                self._thread.start()
            self._queue.put((key, record))

    def pause(self, key, source=DEFAULT_HF_SOURCE):
        with self._lock:
            record = self._downloads.get(key)
            if record and record["status"] in {"queued", "downloading"}:
                record["stop"].set()
                record["status"] = "paused" if record["status"] == "queued" else "pausing"
        return self.view(key, source=source)

    def _run(self):
        while (item := self._queue.get()) is not None:
            key, record = item
            bundle = BUNDLES[key]
            with self._lock:
                if self._closed or record["stop"].is_set():
                    continue
                record["status"] = "downloading"

            def check():
                if record["stop"].is_set():
                    raise DownloadPaused()

            try:
                self._download(bundle, record, check)
                if not self._ready(self._files(bundle)):
                    raise RuntimeError("model files were not installed")
            except DownloadPaused:
                with self._lock:
                    record["status"] = "paused"
            except Exception:
                log.exception("Model preparation failed for %s", key)
                with self._lock:
                    if record["stop"].is_set():
                        record["status"] = "paused"
                    else:
                        record.update(status="failed",
                                      message=f"Could not prepare {bundle.label}. Retry or check the Studio server log.")
            else:
                with self._lock:
                    record["status"] = "ready"

    def _download(self, bundle, record, check):
        source = record["source"]
        endpoint = HF_SOURCES[source]
        for file in self._files(bundle, source):
            check()
            if self._file_ready(file):
                continue
            with self._lock:
                record["phase"] = file.name

            def report(_done, total):
                if total:
                    with self._lock:
                        self._sizes[file.path] = total

            if file.asset:
                fetch_asset(
                    file.asset, self.weights, self.audio_root, verify_existing=False,
                    on_progress=report, check=check, hf_endpoint=endpoint,
                )
            else:
                fetch_file(file.urls, file.path, on_progress=report, check=check)
