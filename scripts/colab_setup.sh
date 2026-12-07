#!/usr/bin/env bash
# Prepare a Google Colab (or bare Ubuntu GPU) runtime to match the Studio Dockerfile,
# with verbose diagnostic logging for troubleshooting across A100 / L4 / RTX PRO 6000 GPUs.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)

H3_DATA="${H3_DATA:-/content/h3-data}"
H3_MODELS_ROOT="${H3_MODELS_ROOT:-/content/h3-models}"
H3_LOG_DIR="${H3_LOG_DIR:-/content/h3-logs}"
H3_CUDA_ARCHS="${H3_CUDA_ARCHS:-auto}"
H3_KITCHEN_WHEEL_URL="${H3_KITCHEN_WHEEL_URL:-}"
H3_KITCHEN_RELEASE_TAG="${H3_KITCHEN_RELEASE_TAG:-colab-wheels-v0.2.41}"
H3_KITCHEN_WHEEL_NAME="${H3_KITCHEN_WHEEL_NAME:-comfy_kitchen-0.2.41-cp312-abi3-linux_x86_64.whl}"
H3_KITCHEN_WHEEL_SHA256="${H3_KITCHEN_WHEEL_SHA256:-b5648a59b4a21b3fbce9e61a7ce2909d9fa31b3e24dd2157c66731b1134badb1}"
H3_INSTALL_AUDIO="${H3_INSTALL_AUDIO:-1}"
H3_BUILD_JOBS="${H3_BUILD_JOBS:-$(nproc)}"
H3_FORCE_REINSTALL="${H3_FORCE_REINSTALL:-0}"
H3_FORCE_FRONTEND_BUILD="${H3_FORCE_FRONTEND_BUILD:-0}"

export DEBIAN_FRONTEND=noninteractive
export PYTHONDONTWRITEBYTECODE=1
export PYTHONUNBUFFERED=1
export PYTHONNOUSERSITE=1
export UV_PYTHON_DOWNLOADS=never
export MPLBACKEND=Agg

mkdir -p "$H3_LOG_DIR"
SETUP_START=$(date +%s)
STEP_START=$SETUP_START

ts() {
  date "+%Y-%m-%d %H:%M:%S"
}

log() {
  printf '[colab-setup %s] %s\n' "$(ts)" "$*"
}

step() {
  local now
  now=$(date +%s)
  if [[ "$STEP_START" -ne "$SETUP_START" ]]; then
    log "Previous step finished in $((now - STEP_START))s"
  fi
  STEP_START=$now
  printf '\n[colab-setup %s] ============================================================\n' "$(ts)"
  printf '[colab-setup %s] %s\n' "$(ts)" "$*"
  printf '[colab-setup %s] ============================================================\n' "$(ts)"
}

on_error() {
  local exit_code=$?
  local line_no=$1
  printf '\n[colab-setup %s] ERROR: command failed (exit=%d) at %s:%s\n' \
    "$(ts)" "$exit_code" "${BASH_SOURCE[0]}" "$line_no" >&2
  printf '[colab-setup %s] Last command: %s\n' "$(ts)" "${BASH_COMMAND:-unknown}" >&2
  printf '[colab-setup %s] Disk usage snapshot:\n' "$(ts)" >&2
  df -h / /content /opt 2>/dev/null >&2 || true
  exit "$exit_code"
}
trap 'on_error $LINENO' ERR

# ---------------------------------------------------------------------------
step "Step 1/7: Environment and GPU diagnostics"
# ---------------------------------------------------------------------------
log "Repo root      : $REPO_ROOT"
log "Data dir       : $H3_DATA"
log "Models root    : $H3_MODELS_ROOT"
log "Log dir        : $H3_LOG_DIR"
log "Install audio  : $H3_INSTALL_AUDIO"
log "Build jobs     : $H3_BUILD_JOBS"
log "Requested arch : $H3_CUDA_ARCHS"
log "Kitchen wheel  : ${H3_KITCHEN_WHEEL_URL:-'(auto from GitHub Release, fallback to source)'}"
log "Kernel         : $(uname -a)"
if [[ -r /etc/os-release ]]; then
  # shellcheck disable=SC1091
  source /etc/os-release
  log "OS             : ${PRETTY_NAME:-unknown} (id=${ID:-unknown}, version=${VERSION_ID:-unknown})"
fi
log "System Python  : $(command -v python3) ($(python3 --version 2>&1))"
log "Memory:"
free -h || true
log "Disk space:"
df -h / /content /opt 2>/dev/null || df -h

if ! command -v nvidia-smi >/dev/null 2>&1; then
  log "ERROR: nvidia-smi not found. Select a GPU runtime in Colab (Runtime -> Change runtime type)."
  exit 1
fi

log "GPU summary (nvidia-smi):"
nvidia-smi --query-gpu=index,name,driver_version,memory.total,compute_cap --format=csv
nvidia-smi || true

DETECTED_CC=$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader | head -n 1 | tr -d '[:space:]')
DETECTED_ARCH="${DETECTED_CC//./}"
DRIVER_VERSION=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader | head -n 1 | tr -d '[:space:]')
DRIVER_MAJOR="${DRIVER_VERSION%%.*}"

if [[ "$H3_CUDA_ARCHS" == "auto" || -z "$H3_CUDA_ARCHS" ]]; then
  CUDA_ARCHS="$DETECTED_ARCH"
else
  CUDA_ARCHS="$H3_CUDA_ARCHS"
fi
export CUDA_ARCHS
log "Detected compute capability: ${DETECTED_CC} -> COMFY_CUDA_ARCHS=${CUDA_ARCHS}"
log "Detected NVIDIA driver     : ${DRIVER_VERSION}"

if [[ "$DRIVER_MAJOR" =~ ^[0-9]+$ ]] && (( DRIVER_MAJOR < 570 )); then
  log "WARNING: NVIDIA driver ${DRIVER_VERSION} is older than 570. CUDA 12.8 PyTorch (torch==2.11.0+cu128) normally requires driver >= 570."
  log "WARNING: Continuing setup; if PyTorch CUDA init fails later, share this full log."
fi

# ---------------------------------------------------------------------------
step "Step 2/7: System packages, uv, and cloudflared"
# ---------------------------------------------------------------------------
PY_MINOR=$(python3 -c 'import sys; print(sys.version_info.minor)')
PY_VENV_PKG="python3.${PY_MINOR}-venv"

apt-get update -o Acquire::Retries=3
apt-get install -y --no-install-recommends \
  aria2 bzip2 build-essential ca-certificates curl ffmpeg git openssl \
  python3-dev python3-venv rsync xz-utils
apt-get install -y --no-install-recommends "$PY_VENV_PKG" 2>/dev/null || true

if ! command -v uv >/dev/null 2>&1 || [[ "$(uv --version 2>&1)" != *"0.10.12"* ]]; then
  log "Installing uv==0.10.12..."
  rm -rf /tmp/uv-install
  python3 -m venv /tmp/uv-install
  /tmp/uv-install/bin/pip install --no-cache-dir uv==0.10.12
  install /tmp/uv-install/bin/uv /usr/local/bin/uv
  rm -rf /tmp/uv-install
fi
log "uv version     : $(uv --version)"

# Studio Dockerfile targets Python 3.12 (and audio tools require Python 3.10-3.12).
# Colab runtimes may ship Python 3.13+, so provision a managed Python 3.12 via uv when needed.
if python3 -c 'import sys; raise SystemExit(0 if (3, 10) <= sys.version_info[:2] <= (3, 12) else 1)'; then
  STUDIO_PY312=$(command -v python3)
  log "Runtime Python : $STUDIO_PY312 ($("$STUDIO_PY312" --version 2>&1))"
else
  log "System Python is $(python3 --version 2>&1); installing Python 3.12 via uv for Dockerfile parity..."
  UV_PYTHON_DOWNLOADS=automatic uv python install 3.12
  STUDIO_PY312=$(UV_PYTHON_DOWNLOADS=automatic uv python find 3.12)
  mkdir -p /opt/studio-python-bin
  ln -sf "$STUDIO_PY312" /opt/studio-python-bin/python3
  ln -sf "$STUDIO_PY312" /opt/studio-python-bin/python
  export PATH="/opt/studio-python-bin:$PATH"
  log "Runtime Python : $STUDIO_PY312 ($("$STUDIO_PY312" --version 2>&1))"
fi

if ! command -v cloudflared >/dev/null 2>&1; then
  log "Downloading cloudflared (linux-amd64)..."
  curl -fsSL --retry 4 --retry-delay 2 \
    https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 \
    -o /usr/local/bin/cloudflared
  chmod +x /usr/local/bin/cloudflared
fi
log "cloudflared    : $(cloudflared --version 2>&1 | head -n 1)"

# ---------------------------------------------------------------------------
step "Step 3/7: Frontend build (web_dist)"
# ---------------------------------------------------------------------------
if [[ "$H3_FORCE_FRONTEND_BUILD" == "1" || ! -f "$REPO_ROOT/web_dist/index.html" ]]; then
  NEED_NODE=1
  if command -v node >/dev/null 2>&1; then
    NODE_MAJOR=$(node -p 'process.versions.node.split(".")[0]')
    log "Existing Node  : $(node -v) (npm $(npm -v 2>/dev/null || echo missing))"
    if (( NODE_MAJOR >= 20 )); then
      NEED_NODE=0
    fi
  fi
  if (( NEED_NODE == 1 )); then
    NODE_VER="v22.14.0"
    log "Installing Node ${NODE_VER} into /usr/local/node..."
    curl -fsSL --retry 4 --retry-delay 2 \
      "https://nodejs.org/dist/${NODE_VER}/node-${NODE_VER}-linux-x64.tar.xz" \
      -o /tmp/node.tar.xz
    rm -rf /usr/local/node
    mkdir -p /usr/local/node
    tar -xJf /tmp/node.tar.xz --strip-components=1 -C /usr/local/node
    rm -f /tmp/node.tar.xz
    export PATH="/usr/local/node/bin:$PATH"
    log "Installed Node : $(node -v), npm $(npm -v)"
  fi

  log "Building Vue frontend in $REPO_ROOT/web..."
  (
    cd "$REPO_ROOT/web"
    npm ci --no-audit --no-fund
    npm run build
  )
  rm -rf "$REPO_ROOT/web_dist"
  cp -a "$REPO_ROOT/web/dist" "$REPO_ROOT/web_dist"
  log "Frontend built : $REPO_ROOT/web_dist ($(find "$REPO_ROOT/web_dist" -type f | wc -l) files)"
else
  log "Reusing existing frontend bundle at $REPO_ROOT/web_dist (set H3_FORCE_FRONTEND_BUILD=1 to rebuild)"
fi

# ---------------------------------------------------------------------------
step "Step 4/7: Headless ComfyUI and Python environment (/opt/studio-venv)"
# ---------------------------------------------------------------------------
if [[ "$H3_FORCE_REINSTALL" == "1" || ! -x /opt/studio-venv/bin/python || ! -f /opt/ComfyUI/main.py ]]; then
  rm -rf /opt/ComfyUI /opt/studio-venv
  log "Running scripts/prepare_comfy_runtime.sh..."
  (
    cd "$REPO_ROOT"
    bash scripts/prepare_comfy_runtime.sh
  )
else
  log "Reusing existing /opt/ComfyUI and /opt/studio-venv (set H3_FORCE_REINSTALL=1 to reinstall)"
fi

# ---------------------------------------------------------------------------
step "Step 5/7: Build and install comfy_kitchen CUDA wheel (CUDA_ARCHS=${CUDA_ARCHS})"
# ---------------------------------------------------------------------------
find_nvcc_home() {
  local candidate nvcc_ver major minor
  for candidate in /usr/local/cuda-12.8 /usr/local/cuda-12.9 /usr/local/cuda; do
    if [[ -x "${candidate}/bin/nvcc" ]]; then
      nvcc_ver=$("${candidate}/bin/nvcc" --version | sed -n 's/.*release \([0-9]\+\.[0-9]\+\).*/\1/p' | head -n 1)
      major="${nvcc_ver%%.*}"
      minor="${nvcc_ver##*.}"
      if [[ "$major" =~ ^[0-9]+$ && "$minor" =~ ^[0-9]+$ ]]; then
        if (( major > 12 || (major == 12 && minor >= 8) )); then
          printf '%s\n' "$candidate"
          return 0
        fi
      fi
    fi
  done
  return 1
}

log "Inspecting installed CUDA toolkits:"
ls -ld /usr/local/cuda* 2>/dev/null || true
if command -v nvcc >/dev/null 2>&1; then
  nvcc --version || true
fi

KITCHEN_INSTALLED=0
if [[ "$H3_FORCE_REINSTALL" != "1" ]] && /opt/studio-venv/bin/python -c 'import comfy_kitchen' >/dev/null 2>&1; then
  KITCHEN_INSTALLED=1
fi

resolve_default_kitchen_wheel_url() {
  local remote repo_url
  remote=$(git -C "$REPO_ROOT" remote get-url origin 2>/dev/null || true)
  case "$remote" in
    https://github.com/*)
      repo_url="${remote%.git}"
      printf '%s/releases/download/%s/%s\n' "$repo_url" "$H3_KITCHEN_RELEASE_TAG" "$H3_KITCHEN_WHEEL_NAME"
      ;;
    git@github.com:*)
      repo_url="https://github.com/${remote#git@github.com:}"
      repo_url="${repo_url%.git}"
      printf '%s/releases/download/%s/%s\n' "$repo_url" "$H3_KITCHEN_RELEASE_TAG" "$H3_KITCHEN_WHEEL_NAME"
      ;;
    *)
      return 1
      ;;
  esac
}

if (( KITCHEN_INSTALLED == 0 )) && [[ "$H3_KITCHEN_WHEEL_URL" != "source" && "$H3_KITCHEN_WHEEL_URL" != "none" ]]; then
  WHEEL_URL="$H3_KITCHEN_WHEEL_URL"
  VERIFY_SHA=""
  if [[ -z "$WHEEL_URL" ]]; then
    if WHEEL_URL=$(resolve_default_kitchen_wheel_url); then
      VERIFY_SHA="$H3_KITCHEN_WHEEL_SHA256"
    fi
  fi
  if [[ -n "$WHEEL_URL" ]]; then
    wheel_name=$(basename "${WHEEL_URL%%\?*}")
    if [[ "$wheel_name" != *.whl ]]; then
      wheel_name="$H3_KITCHEN_WHEEL_NAME"
    fi
    rm -rf /tmp/kitchen-wheels
    mkdir -p /tmp/kitchen-wheels
    log "Downloading prebuilt comfy_kitchen wheel: $WHEEL_URL"
    if curl -fsSL --retry 4 --retry-delay 2 "$WHEEL_URL" -o "/tmp/kitchen-wheels/${wheel_name}"; then
      ls -lh "/tmp/kitchen-wheels/${wheel_name}"
      sha_ok=1
      if [[ -n "$VERIFY_SHA" ]]; then
        actual_sha=$(sha256sum "/tmp/kitchen-wheels/${wheel_name}" | awk '{print $1}')
        if [[ "$actual_sha" != "$VERIFY_SHA" ]]; then
          log "WARNING: Prebuilt wheel SHA256 mismatch (expected ${VERIFY_SHA}, got ${actual_sha}); falling back to source build."
          sha_ok=0
        else
          log "Verified wheel SHA256: ${actual_sha}"
        fi
      fi
      if (( sha_ok == 1 )); then
        if uv pip install --no-cache --python /opt/studio-venv/bin/python "/tmp/kitchen-wheels/${wheel_name}"; then
          KITCHEN_INSTALLED=1
          log "Installed prebuilt comfy_kitchen wheel (skipped CUDA 12.8 compilation)."
        else
          log "WARNING: Prebuilt wheel install failed (possibly Python ABI mismatch); falling back to source build."
        fi
      fi
    else
      log "WARNING: Failed to download prebuilt wheel; falling back to source build."
    fi
    rm -rf /tmp/kitchen-wheels
  fi
fi

if (( KITCHEN_INSTALLED == 0 )); then
  CUDA_HOME_FOUND=""
  if CUDA_HOME_FOUND=$(find_nvcc_home); then
    log "Using existing CUDA toolkit at ${CUDA_HOME_FOUND}"
  else
    UBUNTU_REPO="ubuntu2404"
    if [[ "${VERSION_ID:-24.04}" == "22.04" ]]; then
      UBUNTU_REPO="ubuntu2204"
    fi
    log "No nvcc >= 12.8 found; installing CUDA 12.8 compiler packages from NVIDIA (${UBUNTU_REPO})..."
    curl -fsSL --retry 4 \
      "https://developer.download.nvidia.com/compute/cuda/repos/${UBUNTU_REPO}/x86_64/cuda-keyring_1.1-1_all.deb" \
      -o /tmp/cuda-keyring.deb
    dpkg -i /tmp/cuda-keyring.deb
    rm -f /tmp/cuda-keyring.deb
    apt-get update -o Acquire::Retries=3
    apt-get install -y --no-install-recommends \
      cuda-nvcc-12-8 cuda-cudart-dev-12-8 libcublas-dev-12-8
    CUDA_HOME_FOUND="/usr/local/cuda-12.8"
  fi

  log "nvcc version   : $("${CUDA_HOME_FOUND}/bin/nvcc" --version | tail -n 2 | tr '\n' ' ')"
  rm -rf /tmp/comfy-kitchen /tmp/kitchen-build-venv /tmp/kitchen-wheels
  git -c http.version=HTTP/1.1 clone --branch v0.2.41 --depth 1 \
    --recurse-submodules --shallow-submodules \
    https://github.com/Comfy-Org/comfy-kitchen.git /tmp/comfy-kitchen
  python3 -m venv /tmp/kitchen-build-venv
  log "Compiling comfy-kitchen v0.2.41 with CUDA_HOME=${CUDA_HOME_FOUND} COMFY_CUDA_ARCHS=${CUDA_ARCHS} MAX_JOBS=${H3_BUILD_JOBS}..."
  CUDA_HOME="$CUDA_HOME_FOUND" \
    PATH="${CUDA_HOME_FOUND}/bin:$PATH" \
    COMFY_CUDA_ARCHS="$CUDA_ARCHS" \
    MAX_JOBS="$H3_BUILD_JOBS" \
    CMAKE_BUILD_PARALLEL_LEVEL="$H3_BUILD_JOBS" \
    /tmp/kitchen-build-venv/bin/pip wheel /tmp/comfy-kitchen --no-deps -w /tmp/kitchen-wheels
  ls -lh /tmp/kitchen-wheels
  uv pip install --no-cache --python /opt/studio-venv/bin/python /tmp/kitchen-wheels/comfy_kitchen-*.whl
  rm -rf /tmp/comfy-kitchen /tmp/kitchen-build-venv /tmp/kitchen-wheels
else
  log "Reusing already installed comfy_kitchen in /opt/studio-venv"
fi

log "Linking libcublasLt.so from /opt/studio-venv..."
cublas_lt=$(find /opt/studio-venv -name 'libcublasLt.so.12' -print -quit)
if [[ -z "$cublas_lt" ]]; then
  log "ERROR: libcublasLt.so.12 not found inside /opt/studio-venv"
  exit 1
fi
ln -sf "$cublas_lt" /usr/local/lib/libcublasLt.so
ldconfig
log "Linked         : /usr/local/lib/libcublasLt.so -> $cublas_lt"

# ---------------------------------------------------------------------------
step "Step 6/7: Audio runtimes (H3_INSTALL_AUDIO=${H3_INSTALL_AUDIO}) and local paths"
# ---------------------------------------------------------------------------
if [[ "$H3_INSTALL_AUDIO" == "1" ]]; then
  if [[ "$H3_FORCE_REINSTALL" == "1" || ! -d /opt/audio-cpp ]]; then
    rm -rf /opt/audio-cpp
    log "Installing audio.cpp CUDA runtime into /opt/audio-cpp..."
    (
      cd "$REPO_ROOT"
      PYTHONPATH=server:scripts "$STUDIO_PY312" - <<'PY'
from pathlib import Path
from audio_releases import RUNTIME_NAME, RUNTIME_SHA256, RUNTIME_URL
from model_download import fetch_file
from prepare_audio_runtime import install_runtime

root = Path("/opt/audio-cpp")
fetch_file([RUNTIME_URL], root / "packages" / RUNTIME_NAME, RUNTIME_SHA256)
install_runtime(root)
PY
      rm -rf /opt/audio-cpp/packages
    )
  else
    log "Reusing existing /opt/audio-cpp"
  fi

  if [[ "$H3_FORCE_REINSTALL" == "1" \
    || ! -d /opt/audio-tools/soulx-singer-svc/.venv || -f /opt/audio-tools/soulx-singer-svc/.runtime-pending \
    || ! -d /opt/audio-tools/auk-flash/.venv || -f /opt/audio-tools/auk-flash/.runtime-pending ]]; then
    if [[ "$H3_FORCE_REINSTALL" == "1" ]]; then
      rm -rf /opt/audio-tools
    fi
    log "Installing SoulX and AuK audio-tools runtimes with $STUDIO_PY312..."
    (
      cd "$REPO_ROOT"
      UV_CACHE_DIR=/tmp/audio-wheel-cache UV_LINK_MODE=hardlink UV_PYTHON_DOWNLOADS=automatic MPLBACKEND=Agg \
        "$STUDIO_PY312" scripts/prepare_audio_tools.py --runtime-only --root /opt/audio-tools
      rm -rf /tmp/audio-wheel-cache
    )
  else
    log "Reusing existing /opt/audio-tools"
  fi
else
  log "Skipping audio.cpp and audio-tools runtimes (H3_INSTALL_AUDIO=0)"
fi

mkdir -p "$H3_DATA" "$H3_MODELS_ROOT/comfyui" "$H3_MODELS_ROOT/audio_cpp" "$H3_MODELS_ROOT/audio_tools"

link_dir() {
  local link_path=$1
  local target_path=$2
  mkdir -p "$target_path" "$(dirname "$link_path")"
  if [[ -L "$link_path" ]]; then
    rm -f "$link_path"
  elif [[ -d "$link_path" ]]; then
    rm -rf "$link_path"
  fi
  ln -s "$target_path" "$link_path"
  log "Linked         : $link_path -> $target_path"
}

link_dir /opt/ComfyUI/models "$H3_MODELS_ROOT/comfyui"
if [[ -d /opt/audio-cpp ]]; then
  link_dir /opt/audio-cpp/models "$H3_MODELS_ROOT/audio_cpp"
fi
if [[ -d /opt/audio-tools ]]; then
  PYTHONPATH="$REPO_ROOT/server" H3_MODELS_ROOT="$H3_MODELS_ROOT" python3 - <<'PY'
import os
from pathlib import Path
from audio_tools_catalog import FILES

models_root = Path(os.environ["H3_MODELS_ROOT"]) / "audio_tools"
for tool, bundles in FILES.items():
    for _, _, folder, _ in bundles:
        target = models_root / tool / folder
        target.mkdir(parents=True, exist_ok=True)
        link = Path("/opt/audio-tools") / tool / folder
        link.parent.mkdir(parents=True, exist_ok=True)
        if link.is_symlink():
            link.unlink()
        elif link.is_dir():
            import shutil
            shutil.rmtree(link)
        link.symlink_to(target, target_is_directory=True)
print("[colab-setup] Linked audio-tools model directories under", models_root)
PY
fi

git config --system --add safe.directory /opt/ComfyUI || true

# ---------------------------------------------------------------------------
step "Step 7/7: Runtime verification"
# ---------------------------------------------------------------------------
/opt/studio-venv/bin/python - <<'PY'
import json
import sys
import torch

info = {
    "python": sys.version.split()[0],
    "torch": torch.__version__,
    "torch_cuda": torch.version.cuda,
    "cuda_available": torch.cuda.is_available(),
}
if torch.cuda.is_available():
    props = torch.cuda.get_device_properties(0)
    info["gpu_name"] = props.name
    info["compute_capability"] = f"{props.major}.{props.minor}"
    info["vram_gib"] = round(props.total_memory / (1024 ** 3), 2)

try:
    import comfy_kitchen as ck
    info["comfy_kitchen"] = getattr(ck, "__version__", "unknown")
    info["comfy_kitchen_backends"] = ck.list_backends()
except Exception as exc:
    info["comfy_kitchen_error"] = repr(exc)

try:
    import sageattention  # noqa: F401
    info["sageattention"] = "ok"
except Exception as exc:
    info["sageattention_error"] = repr(exc)

print(json.dumps(info, indent=2, default=str))
if not info["cuda_available"]:
    raise SystemExit("CUDA is not available inside /opt/studio-venv!")
PY

TOTAL_ELAPSED=$(($(date +%s) - SETUP_START))
log "Setup complete in ${TOTAL_ELAPSED}s!"
log "Disk space remaining:"
df -h / /content /opt 2>/dev/null || df -h
