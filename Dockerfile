FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/index.html web/vite.config.js ./
COPY web/public ./public
COPY web/src ./src
RUN npm run build

FROM ubuntu:24.04 AS base
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONNOUSERSITE=1 \
    UV_PYTHON_DOWNLOADS=never
RUN apt-get update -o Acquire::Retries=3 \
    && apt-get install -y --no-install-recommends \
        aria2 bzip2 build-essential ca-certificates curl ffmpeg git openssl \
        python3-dev python3-venv rsync tini \
    && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /tmp/uv \
    && /tmp/uv/bin/pip install --no-cache-dir uv==0.10.12 \
    && install /tmp/uv/bin/uv /usr/local/bin/uv \
    && rm -rf /tmp/uv

FROM base AS kitchen
ARG CUDA_ARCHS=89
ARG BUILD_JOBS=8
RUN curl -fsSL --retry 4 https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2404/x86_64/cuda-keyring_1.1-1_all.deb -o /tmp/cuda-keyring.deb \
    && dpkg -i /tmp/cuda-keyring.deb \
    && rm /tmp/cuda-keyring.deb \
    && apt-get update -o Acquire::Retries=3 \
    && apt-get install -y --no-install-recommends cuda-nvcc-12-8 cuda-cudart-dev-12-8 libcublas-dev-12-8 \
    && rm -rf /var/lib/apt/lists/*
COPY scripts/prepare_docker_runtime.sh /tmp/prepare-runtime
RUN --mount=type=secret,id=github_mirror bash /tmp/prepare-runtime kitchen

FROM base AS audio
WORKDIR /opt/studio
COPY server/audio_releases.py ./server/
COPY scripts/model_download.py scripts/prepare_audio_runtime.py scripts/prepare_audio_tools.py \
    scripts/prepare_docker_runtime.sh ./scripts/
RUN --mount=type=secret,id=github_mirror \
    --mount=type=secret,id=audio_runtime_url \
    --mount=type=secret,id=python_wheels \
    bash scripts/prepare_docker_runtime.sh audio

FROM base AS comfy-python
COPY scripts/prepare_docker_runtime.sh /tmp/prepare-runtime
RUN --mount=type=cache,id=studio-comfy-uv,target=/root/.cache/uv \
    --mount=type=secret,id=github_mirror \
    --mount=type=secret,id=python_wheels \
    bash /tmp/prepare-runtime comfy

FROM comfy-python AS comfy
RUN --mount=type=bind,from=kitchen,source=/wheels,target=/wheels \
    uv pip install --no-cache --python /opt/studio-venv/bin/python /wheels/comfy_kitchen-*.whl
RUN --mount=type=bind,source=scripts/comfy-birefnet-v2.patch,target=/tmp/comfy-birefnet-v2.patch \
    --mount=type=bind,source=scripts/comfy-wevisone-vl.patch,target=/tmp/comfy-wevisone-vl.patch \
    git -C /opt/ComfyUI apply /tmp/comfy-birefnet-v2.patch /tmp/comfy-wevisone-vl.patch

FROM base AS studio
ENV PATH=/opt/studio-venv/bin:$PATH \
    NVIDIA_DRIVER_CAPABILITIES=compute,utility,video \
    H3_COMFYUI=/opt/ComfyUI \
    H3_AUDIOCPP_DIR=/opt/audio-cpp \
    H3_AUDIO_TOOLS_DIR=/opt/audio-tools \
    H3_DATA=/data \
    HOME=/home/studio

WORKDIR /opt/studio
COPY --from=comfy /opt/ComfyUI /opt/ComfyUI
COPY --from=comfy /opt/studio-venv /opt/studio-venv
COPY --from=audio /opt/audio-cpp /opt/audio-cpp
COPY --from=audio /opt/audio-tools /opt/audio-tools
COPY --from=frontend /build/dist ./web_dist
COPY server ./server
COPY scripts ./scripts
COPY LICENSE ./

RUN cublas_lt=$(find /opt/studio-venv -name 'libcublasLt.so.12' -print -quit) \
    && test -n "$cublas_lt" \
    && ln -sf "$cublas_lt" /usr/local/lib/libcublasLt.so \
    && ldconfig \
    && install -d -o 1000 -g 1000 /home/studio /data /models /models/comfyui /models/audio_cpp /models/audio_tools \
    && bash scripts/prepare_docker_runtime.sh model-paths \
    && chown -R 1000:1000 /models \
    && git config --system --add safe.directory /opt/ComfyUI

USER 1000:1000
EXPOSE 8190 8443
VOLUME ["/data"]
HEALTHCHECK --start-period=60s --timeout=5s CMD ["python", "-c", "import json, os, urllib.request; port = os.getenv('H3_PORT', '8190'); state = json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=3)); raise SystemExit(state['state'] != 'ready')"]
ENTRYPOINT ["tini", "--", "python", "scripts/launch_docker.py"]
