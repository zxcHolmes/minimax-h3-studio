#!/usr/bin/env bash
# Install the headless ComfyUI checkout, custom nodes, and Python environment.
# Kept separate from prepare_docker_runtime.sh so upgrading ComfyUI never invalidates
# the CUDA comfy_kitchen compilation or audio runtime Docker build stages.
set -euo pipefail

github_prefix="https://github.com/"
if [[ -s /run/secrets/github_mirror ]]; then
  github_prefix="$(< /run/secrets/github_mirror)"
  github_prefix="${github_prefix%/}/"
fi

if [[ -s /run/secrets/python_wheels ]]; then
  export UV_FIND_LINKS="$(< /run/secrets/python_wheels)"
fi

fetch_repo() {
  local slug=$1 revision=$2 directory=$3
  mkdir -p "$directory"
  curl -fsSL --retry 4 --retry-delay 2 "${github_prefix}${slug}/archive/${revision}.tar.gz" \
    | tar -xz --strip-components=1 -C "$directory"
}

COMFYUI_REV=${COMFYUI_REV:-35415aed11de69d5aee991790e29648e3dabfacd}
TURBO_REV=${TURBO_REV:-77bfa67575b14e3be6214f1747732e540c68b5dd}
PIFLOW_REV=${PIFLOW_REV:-f259c78d494b16536626617104383ec0d88c0960}

fetch_repo Comfy-Org/ComfyUI "$COMFYUI_REV" /opt/ComfyUI
fetch_repo larryvrh/ComfyUI-MiniMax-H3-Turbo "$TURBO_REV" /opt/ComfyUI/custom_nodes/ComfyUI-MiniMax-H3-Turbo
fetch_repo Lakonik/ComfyUI-piFlow "$PIFLOW_REV" /opt/ComfyUI/custom_nodes/ComfyUI-piFlow

cd /opt/ComfyUI
python3 -m venv /opt/studio-venv
python=/opt/studio-venv/bin/python
uv pip install --python "$python" --torch-backend=cu128 \
  torch==2.11.0+cu128 torchvision==0.26.0+cu128 torchaudio==2.11.0+cu128
# Studio calls ComfyUI's nodes without running its UI. Install the CUDA wheel separately.
sed -E '/^comfyui-(frontend-package|workflow-templates|embedded-docs)==/d; /^comfy-kitchen==/d' \
  requirements.txt >/tmp/comfy-requirements.txt
uv pip install --python "$python" \
  -r /tmp/comfy-requirements.txt sageattention 'Pillow>=10,<13'
"$python" - <<'PY'
from pathlib import Path

path = Path("comfy/quant_ops.py")
source = path.read_text()
original = 'if cuda_version < (13,):\n            ck.registry.disable("cuda")'
patched = 'if cuda_version < (13,) and not ck.list_backends().get("cuda", {}).get("available"):'
assert source.count(original) == 1, "Update the comfy_kitchen patch for this ComfyUI revision"
path.write_text(source.replace(original, patched + '\n            ck.registry.disable("cuda")'))
PY
# Upstream ships empty model folders as placeholders.
rm -r models
