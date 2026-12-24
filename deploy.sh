#!/usr/bin/env bash
# Sync the build context and deploy Studio in Docker on the GPU host.
set -euo pipefail
cd "$(dirname "$0")"

if [[ $# != 0 ]]; then
  echo "Usage: ./deploy.sh (configure the Docker host and mounts in .env)" >&2
  exit 2
fi

if [[ -f .env ]]; then
  preset=$(env | grep -E '^(H3_|HF_TOKEN=)' || true)
  set -a
  . ./.env
  set +a
  while IFS= read -r line; do [[ -z "$line" ]] || export "$line"; done <<< "$preset"
fi

runtime_keys=(H3_HOST H3_PORT H3_HTTPS H3_HTTPS_PORT H3_TLS_HOSTS H3_COMFY_ARGS
  H3_AUDIOCPP_PORT H3_AUDIOCPP_THREADS H3_AUDIOCPP_TIMEOUT H3_AUDIOCPP_INSTANCES
  H3_AUTH_PASSWORD H3_HF_SOURCE HF_TOKEN)

fail() {
  printf '%s\n' "$*" >&2
  exit 1
}

mount_dir() {
  local source=$1 target=$2
  [[ "$source" = /* && "$source" != *,* && -d "$source" ]] ||
    fail "$target needs an existing absolute host directory (without commas): $source"
  mounts+=(--mount "type=bind,src=$source,dst=$target")
}

configure_target() {
  name=${H3_CONTAINER_NAME:-minimax-h3-studio}
  [[ "$name" =~ ^[[:alnum:]][[:alnum:]_.-]*$ ]] || fail "Invalid H3_CONTAINER_NAME: $name"
  image=${H3_IMAGE:-minimax-h3-studio:local}
  workspace=${H3_DEPLOY_WORKSPACE:-"$HOME/.cache/minimax-h3-studio/$name"}
  workspace=${workspace%/}
  [[ "$workspace" = /* ]] || fail "H3_DEPLOY_WORKSPACE must be an absolute target path."

  mounts=()
  mount_dir "${H3_DATA_DIR:?Set H3_DATA_DIR to the Docker host data directory}" /data
  mount_dir "${H3_COMFY_MODELS_DIR:-${H3_MODELS_DIR:?Set H3_MODELS_DIR or all three model paths}/comfyui}" /models/comfyui
  mount_dir "${H3_AUDIOCPP_MODELS_DIR:-${H3_MODELS_DIR:?Set H3_MODELS_DIR or all three model paths}/audio_cpp}" /models/audio_cpp
  mount_dir "${H3_AUDIO_TOOLS_MODELS_DIR:-${H3_MODELS_DIR:?Set H3_MODELS_DIR or all three model paths}/audio_tools}" /models/audio_tools
  environment=()
  if [[ -n "${H3_SQLITE_HOST_DIR:-}" ]]; then
    mount_dir "$H3_SQLITE_HOST_DIR" /sqlite
    environment+=(--env H3_SQLITE_DIR=/sqlite)
  fi
  for key in "${runtime_keys[@]}"; do
    if [[ -n "${!key+x}" ]]; then environment+=(--env "$key"); fi
  done

  gpu=(--device "${H3_GPU_DEVICE:-nvidia.com/gpu=all}")
  if [[ "${H3_GPU_DEVICE:-}" == legacy ]]; then gpu=(--gpus all); fi
}

check_target() {
  local platform cuda smi
  command -v docker >/dev/null || fail "Install Docker on the target machine."
  platform=$(docker info --format '{{.OSType}}/{{.Architecture}}') ||
    fail "Start Docker and give the deployment user access to the Docker engine."
  [[ "$platform" == linux/x86_64 || "$platform" == linux/amd64 ]] ||
    fail "Studio requires an x86-64 Linux Docker engine (found $platform)."
  docker buildx version >/dev/null || fail "Install the Docker Buildx plugin on the target machine."
  command -v flock >/dev/null || fail "Install util-linux (flock) on the target machine."
  command -v nvidia-smi >/dev/null || fail "Install an NVIDIA driver on the target machine."
  smi=$(LC_ALL=C nvidia-smi) || fail "The NVIDIA driver cannot communicate with the GPU."
  cuda=$(sed -nE 's/.*CUDA Version: ([0-9]+\.[0-9]+).*/\1/p' <<< "$smi")
  if [[ ! "$cuda" =~ ^([0-9]+)\.([0-9]+)$ ]] ||
    (( BASH_REMATCH[1] < 12 || (BASH_REMATCH[1] == 12 && BASH_REMATCH[2] < 8) )); then
    fail "Studio requires a driver that supports CUDA 12.8 or newer (found ${cuda:-unknown})."
  fi
  printf 'Checking Docker GPU access (driver supports CUDA %s)...\n' "$cuda" >&2
  docker run --rm "${gpu[@]}" ubuntu:24.04 nvidia-smi --query-gpu=name --format=csv,noheader >&2 ||
    fail "Docker cannot access the GPU. Check NVIDIA Container Toolkit and H3_GPU_DEVICE."
}

prepare_remote() {
  configure_target
  command -v rsync >/dev/null || fail "Install rsync on the target machine."
  check_target
  mkdir -p "$workspace"
  mktemp -d "$workspace/build.XXXXXXXX"
}

remove_context() {
  workspace=${H3_DEPLOY_WORKSPACE:-"$HOME/.cache/minimax-h3-studio/${H3_CONTAINER_NAME:-minimax-h3-studio}"}
  # Delete only the temporary directory allocated by prepare_remote.
  if [[ "${1%/*}" == "${workspace%/}" && "${1##*/}" == build.???????? ]]; then
    rm -rf -- "$1"
  fi
}

health() {
  docker exec "$1" python -c '
import json, os, sqlite3, sys, urllib.request
from pathlib import Path

port = os.getenv("H3_PORT", "8190")
headers = {}
password = (os.getenv("H3_AUTH_PASSWORD") or "").strip()
if password:
    headers["Authorization"] = f"Bearer {password}"
req = urllib.request.Request(f"http://127.0.0.1:{port}/api/health", headers=headers)
with urllib.request.urlopen(req, timeout=4) as response:
    payload = json.load(response)
health = payload["data"] if isinstance(payload, dict) and payload.get("success") is True and isinstance(payload.get("data"), dict) else payload
if sys.argv[1] == "idle":
    busy = ("running", "queued", "speech_running", "dictating", "model_download_active")
    if any(health.get(key) for key in busy):
        raise SystemExit("Studio has active jobs or model downloads.")
    if "speech_running" not in health:
        # Earlier Docker images did not report parallel speech tasks in health.
        db = Path(os.getenv("H3_SQLITE_DIR") or os.getenv("H3_DATA", "/data")) / "jobs.db"
        with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as conn:
            if conn.execute("SELECT 1 FROM jobs WHERE status IN (?, ?) LIMIT 1",
                            ("queued", "running")).fetchone():
                raise SystemExit("Studio has active jobs.")
elif health["state"] != "ready":
    raise SystemExit(1)
' "$2"
}

deploy_target() (
  configure_target
  if [[ "$1" == . ]]; then check_target; fi

  mkdir -p "$workspace"
  exec 9>"$workspace/$name.lock"
  flock 9
  build_args=(--build-arg "CUDA_ARCHS=${H3_CUDA_ARCHS:-89}")
  if [[ -n "${H3_BUILD_PROXY:-}" ]]; then
    build_args+=(--build-arg "HTTP_PROXY=$H3_BUILD_PROXY" --build-arg "HTTPS_PROXY=$H3_BUILD_PROXY" --build-arg "NO_PROXY=127.0.0.1,localhost")
  fi
  if [[ -n "${H3_GITHUB_MIRROR:-}" ]]; then build_args+=(--secret id=github_mirror,env=H3_GITHUB_MIRROR); fi
  if [[ -n "${H3_AUDIO_RUNTIME_URL:-}" ]]; then build_args+=(--secret id=audio_runtime_url,env=H3_AUDIO_RUNTIME_URL); fi
  if [[ -n "${H3_PYTHON_WHEELS:-}" ]]; then build_args+=(--secret id=python_wheels,env=H3_PYTHON_WHEELS); fi
  DOCKER_BUILDKIT=1 docker build "${build_args[@]}" -t "$image" "$1"

  candidate="$name.next.$$"
  previous="$name.previous.$$"
  created=0
  old_stopped=0
  old_renamed=0
  cleanup() {
    local status=$?
    trap - EXIT
    if (( status != 0 )); then
      set +e
      if (( created )); then docker rm -f "$candidate" >/dev/null; fi
      if (( old_renamed )); then docker rename "$previous" "$name"; fi
      if (( old_stopped )); then docker start "$name" >/dev/null; fi
    fi
    exit "$status"
  }
  trap cleanup EXIT

  state=$(docker inspect --type container -f '{{.State.Status}}' "$name" 2>/dev/null) || state=
  if [[ -n "$state" ]]; then
    target_hostname=$(docker inspect --type container -f '{{.Config.Hostname}}' "$name")
  else
    target_hostname=$(hostname)
  fi
  docker create --name "$candidate" --hostname "$target_hostname" --network host \
    --restart unless-stopped "${gpu[@]}" "${mounts[@]}" ${environment[@]+"${environment[@]}"} "$image" >/dev/null
  created=1

  if [[ -n "$state" ]]; then
    if [[ "$state" == running ]]; then
      health "$name" idle
      docker stop -t 30 "$name" >/dev/null
      old_stopped=1
    fi
    docker rename "$name" "$previous"
    old_renamed=1
  fi

  docker start "$candidate" >/dev/null
  for (( attempt=1; attempt<=30; attempt++ )); do
    if health "$candidate" ready 2>/dev/null; then break; fi
    if (( attempt == 30 )); then
      docker logs --tail 25 "$candidate" >&2
      fail "The new container did not become ready."
    fi
    sleep 2
  done

  docker rename "$candidate" "$name"
  trap - EXIT
  if (( old_renamed )); then docker rm "$previous" >/dev/null; fi
  printf 'Studio is ready over HTTP on port %s.\n' "${H3_PORT:-8190}"
)

remote() {
  local key
  {
    printf 'set -euo pipefail\n'
    for key in H3_DATA_DIR H3_MODELS_DIR H3_COMFY_MODELS_DIR H3_AUDIOCPP_MODELS_DIR \
      H3_AUDIO_TOOLS_MODELS_DIR H3_SQLITE_HOST_DIR H3_DEPLOY_WORKSPACE H3_CONTAINER_NAME \
      H3_IMAGE H3_GPU_DEVICE H3_CUDA_ARCHS H3_BUILD_PROXY H3_GITHUB_MIRROR H3_AUDIO_RUNTIME_URL H3_PYTHON_WHEELS \
      "${runtime_keys[@]}"; do
      if [[ -n "${!key+x}" ]]; then printf 'export %s=%q\n' "$key" "${!key}"; fi
    done
    declare -p runtime_keys
    declare -f fail mount_dir configure_target check_target prepare_remote remove_context health deploy_target
    printf '%q ' "$@"
    printf '\n'
  } | ssh -o BatchMode=yes "$H3_DEPLOY_HOST" bash -s
}

if [[ -z "${H3_DEPLOY_HOST:-}" ]]; then
  deploy_target .
else
  command -v rsync >/dev/null || fail "Install rsync on the machine launching deploy.sh."
  context=$(remote prepare_remote)
  trap 'remote remove_context "$context" >/dev/null || true' EXIT
  printf 'Syncing the Docker build context to the GPU host...\n'
  rsync -rt -e 'ssh -o BatchMode=yes' \
    --include='/Dockerfile' --include='/.dockerignore' --include='/LICENSE' \
    --exclude='.env*' --exclude='.DS_Store' --exclude='.git' --exclude='__pycache__' \
    --exclude='*.safetensors' --exclude='*.gguf' --exclude='*.ckpt' \
    --exclude='*.pt' --exclude='*.pth' --exclude='*.onnx' \
    --include='/server/' --include='/server/**/' --include='/server/**.py' \
    --include='/scripts/' --include='/scripts/*.py' --include='/scripts/*.sh' \
    --include='/web/' --include='/web/index.html' --include='/web/vite.config.js' \
    --include='/web/package.json' --include='/web/package-lock.json' \
    --include='/web/public/***' --include='/web/src/***' --exclude='*' \
    ./ "$H3_DEPLOY_HOST:$(printf '%q' "$context/")"
  remote deploy_target "$context"
fi
