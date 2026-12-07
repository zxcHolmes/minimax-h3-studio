"""Environment-backed server configuration and data paths; no process-wide mutable state."""

import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_SEED = 2**48
MAX_PROMPT = 20000
DURATION_RANGE = (2.0, 15.0)


def _env_flag(name, default=False):
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")
HISTORY_KINDS = {
    "video": ("t2v", "i2v", "fl2v", "r2v", "upscale"),
    "image": ("t2i", "i2i"),
    "remove_background": ("remove_background",),
    "vision": ("vision",),
    "music": ("t2m",),
    "3d": ("i23d",),
    "speech": ("tts",),
    "asr": ("asr",),
    "cover": ("cover",),
    "audio_edit": ("audio_edit",),
}
JOB_MODES = tuple(mode for modes in HISTORY_KINDS.values() for mode in modes)


VALID_HF_SOURCES = ("hf-mirror", "huggingface")


def _hf_source(raw):
    value = (raw or "").strip().lower()
    if not value:
        return "hf-mirror"
    if value not in VALID_HF_SOURCES:
        raise ValueError(f"H3_HF_SOURCE must be one of {', '.join(VALID_HF_SOURCES)} (got {raw!r})")
    return value


def _auth_password(raw):
    if raw is None:
        return None
    value = raw.strip()
    return value or None


@dataclass(frozen=True)
class ServerSettings:
    comfyui: Path | None
    data: Path
    web_dist: Path
    host: str = "0.0.0.0"
    port: int = 8190
    https_enabled: bool = False
    https_port: int = 8443
    tls_hosts: tuple = ()
    audio_cpp_dir: Path | None = None
    audio_cpp_port: int = 8191
    audio_cpp_threads: int = 8
    audio_cpp_timeout: int = 1800
    audio_cpp_instances: int = 1
    audio_tools_dir: Path | None = None
    comfy_args: tuple = ("--enable-triton-backend", "--use-sage-attention")
    sqlite_dir: Path | None = None
    auth_password: str | None = None
    hf_source: str = "hf-mirror"

    @classmethod
    def from_env(cls):
        def path(variable, default=None):
            raw = os.environ.get(variable) or default
            return Path(raw).expanduser().resolve() if raw else None

        return cls(
            comfyui=path("H3_COMFYUI"),
            data=path("H3_DATA", ROOT / "data"),
            web_dist=Path(os.environ.get("H3_WEB_DIST") or (ROOT / "web_dist" if (ROOT / "web_dist").is_dir() else ROOT / "web/dist")).expanduser().resolve(),
            host=os.environ.get("H3_HOST", "0.0.0.0"),
            port=int(os.environ.get("H3_PORT", "8190")),
            https_enabled=_env_flag("H3_HTTPS"),
            https_port=int(os.environ.get("H3_HTTPS_PORT", "8443")),
            tls_hosts=tuple(h for h in re.split(r"[\s,]+", os.environ.get("H3_TLS_HOSTS", "").strip()) if h),
            audio_cpp_dir=path("H3_AUDIOCPP_DIR"),
            audio_cpp_port=int(os.environ.get('H3_AUDIOCPP_PORT', '8191')),
            audio_cpp_threads=int(os.environ.get('H3_AUDIOCPP_THREADS', '8')),
            audio_cpp_timeout=int(os.environ.get('H3_AUDIOCPP_TIMEOUT', '1800')),
            audio_cpp_instances=int(os.environ.get('H3_AUDIOCPP_INSTANCES', '1')),
            audio_tools_dir=path("H3_AUDIO_TOOLS_DIR"),
            sqlite_dir=path("H3_SQLITE_DIR"),
            auth_password=_auth_password(os.environ.get("H3_AUTH_PASSWORD")),
            hf_source=_hf_source(os.environ.get("H3_HF_SOURCE")),
            comfy_args=tuple(
                shlex.split(
                    os.environ.get(
                        "H3_COMFY_ARGS", "--enable-triton-backend --use-sage-attention"
                    )
                )
            ),
        )

    @property
    def database(self):
        return (self.sqlite_dir or self.data) / "jobs.db"

    @property
    def videos(self):
        return self.data / "videos"

    @property
    def pictures(self):
        return self.data / "pictures"

    @property
    def music(self):
        return self.data / "music"

    @property
    def audio_root(self):
        return self.audio_cpp_dir or (self.comfyui.parent / "audio_cpp" if self.comfyui else self.data / "audio_cpp_runtime")

    @property
    def speech(self):
        return self.data / "speech"

    @property
    def audio_tools(self):
        return self.audio_tools_dir or self.data / "audio_tools"

    @property
    def transcripts(self):
        return self.data / "transcripts"

    @property
    def thumbs(self):
        return self.data / "thumbs"

    @property
    def uploads(self):
        return self.data / "uploads"

    @property
    def models3d(self):
        return self.data / "models3d"

    @property
    def tls_dir(self):
        return self.data / "tls"

    def prepare_directories(self):
        for path in (
            self.data,
            self.database.parent,
            self.videos,
            self.pictures,
            self.music,
            self.thumbs,
            self.uploads,
            self.models3d,
            self.speech,
            self.transcripts,
        ):
            path.mkdir(parents=True, exist_ok=True)
