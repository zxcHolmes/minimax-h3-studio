# MiniMax-H3 Studio

A self-hosted web studio for [MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3) audio-video generation on a single GPU machine. It drives ComfyUI as a Python library (no ComfyUI UI, no workflow JSON) so it can use the quantized ComfyUI checkpoints and ComfyUI's dynamic VRAM offloading, and puts a resident job server and a browser UI in front of it.

- **Text to video**, **image to video** (first frame, or first + last frame) and **references to video** (up to 6 images and 3 videos; a reference video passes on its motion, camera, scene and sound).
- Turbo adapters from [pi-H3 1.5](https://huggingface.co/Lakonik/pi-H3) (2 or 4 steps, Decoding Without a Decoder), [larryvrh](https://huggingface.co/larryvrh/MiniMax-H3-Turbo-Lora) (4 steps) and [Pika H3 Flex](https://huggingface.co/Pika-Labs/Pika-H3-Flex) (6 steps), optionally with training-free sparse attention, plus FastVideo's FastH3 bases, selectable per job; the base model follows the mode automatically.
- **Picture generation and editing** with [MOSS-Image](https://huggingface.co/Comfy-Org/MOSS-Image), [FLUX.2 Klein 4B](https://huggingface.co/Comfy-Org/Flux-2-Klein-4B) (4 steps), [Qwen Image 2.1 Turbo](https://huggingface.co/Comfy-Org/Qwen-Image-2.1) (8 steps) and [Ming Image 0.2 Design](https://huggingface.co/Comfy-Org/Ming-Image) (12 steps). Klein, Qwen and Ming edit input images. A finished picture goes into editing, video or 3D with one click.
- **Background removal** with [BiRefNet v2](https://huggingface.co/Comfy-Org/BiRefNet-v2) outputs a transparent PNG at the original image size.
- **Select by Prompt** with [WeVisOne-VL](https://huggingface.co/Comfy-Org/WeVisOne-VL) finds or cuts out specific objects in an image.
- **Image to 3D** with [Pixal3D](https://huggingface.co/Comfy-Org/Pixal3D) and [TRELLIS.2](https://huggingface.co/Comfy-Org/TRELLIS.2): a single image becomes a textured GLB, with interactive rotation/zoom and download.
- **Speech and transcription** through native [audio.cpp](https://github.com/0xShug0/audio.cpp) CUDA server: Qwen3-TTS, VoxCPM2 and OmniVoice for generation/cloning/design; Qwen3-ASR for uploaded audio/video transcription and supported subtitle exports.
- **Music generation** with [MiniMax Music 3](https://huggingface.co/Comfy-Org/MiniMax-Music-3) or [ACE Music](https://acemusic.ai) v1 Flash, from a caption and optional lyrics.
- **Upscaling** finished videos 2× with [RelayVSR](https://huggingface.co/Comfy-Org/RelayVSR), keeping their sound.
- **Guide audio** for video jobs: anchor a slice of a song or recording as the shot's soundtrack, so singing, speech and motion follow it (music videos, lip sync).
- FastVideo's distilled [FastH3](https://huggingface.co/FastVideo/FastVideo-FastH3-Comfy) 8-step checkpoints as a second model group that runs without a LoRA.
- Weights stay loaded between jobs; jobs run one at a time from a persistent queue.
- H3 video output is pixel-identical to the official ComfyUI example workflows with the same settings.
- Deploy the Docker image locally or over SSH, or launch directly on [Google Colab](#google-colab) (with Google AI / Google One Compute Units, optional password login, and a Cloudflare Tunnel), then download the models you use from the Studio sidebar.

On an RTX 4090 (with NVENC), a 5-second clip with sound takes as little as **~11 s at 544p / ~18 s at 768p** (`14.5 s` cached) with **pi-H3 1.5 2-step DWD · sparse**, or **~16 s / ~31 s** (`~14 s / ~28 s` cached) with **larryvrh v4 4-step · sparse + Sol-H3 Fast VAE**; a 15-second clip takes **~42 s at 544p / ~58 s at 768p** with pi-H3 2-step DWD, or **~49 s / ~106 s** with larryvrh 4-step.

![MiniMax-H3 Studio: the generation form on the left, matching generation history on the right](doc/screenshots/overview.webp)

## Docker deployment

Studio runs in Docker on an x86-64 Linux machine with an NVIDIA GPU. The GPU host needs Docker with Buildx, NVIDIA Container Toolkit, and an NVIDIA driver that supports CUDA 12.8 or newer. The image supplies the CUDA 12.8 runtime, CUDA PyTorch, headless ComfyUI, comfy_kitchen, FFmpeg, audio.cpp, SoulX and AuK. The build downloads runtime software. Checkpoints are mounted separately.

The image compiles CUDA kernels for RTX 40 series GPUs (compute capability 8.9) by default. Set `--build-arg CUDA_ARCHS` with the target GPU capability without the dot when building for another GPU, such as `86` for RTX 30 series. When using `deploy.sh`, set `H3_CUDA_ARCHS` instead.

The Docker build tracks upstream ComfyUI (`35415aed`, post-`v0.48.0`, with native ACE Music v1 Flash support and its low-VRAM fix) in a dedicated build stage (`scripts/prepare_comfy_runtime.sh`) so upgrading ComfyUI never invalidates the CUDA `comfy_kitchen` or audio runtime caches.

### Quick start

Copy `.env.example` to `.env` and keep machine-specific paths, deployment addresses, and tokens in that ignored file. Set `H3_DEPLOY_HOST` to an SSH target or leave it empty when running the script on the GPU host. Remote deployment requires `rsync` on both machines and SSH key access for a user who can run Docker on the target. Set `H3_DATA_DIR` and `H3_MODELS_DIR` to absolute paths on the GPU host. Create the data directory and the three model directories shown below, or point the individual model settings at their existing locations.

Run `./deploy.sh`. It checks the target's Docker engine, NVIDIA driver, and GPU access from inside a container. For remote deployment it uses `rsync` to send the source needed for the Docker build, excluding `.env`, data, and checkpoints. Docker builds on the GPU host and reuses its dependency layers. The script keeps the running container during the build, replaces it when idle, and restores it if the replacement fails its startup check. Use **Models** in Studio to download checkpoints after deployment.

For a direct Docker run on the GPU host, substitute your paths in this example. The image runs as UID and GID 1000.

```bash
sudo install -d -o 1000 -g 1000 /srv/studio/data \
  /srv/studio/models/comfyui /srv/studio/models/audio_cpp /srv/studio/models/audio_tools

docker build -t minimax-h3-studio:local .
docker run -d --name minimax-h3-studio --restart unless-stopped \
  --network host --device nvidia.com/gpu=all \
  --mount type=bind,src=/srv/studio/data,dst=/data \
  --mount type=bind,src=/srv/studio/models/comfyui,dst=/models/comfyui \
  --mount type=bind,src=/srv/studio/models/audio_cpp,dst=/models/audio_cpp \
  --mount type=bind,src=/srv/studio/models/audio_tools,dst=/models/audio_tools \
  minimax-h3-studio:local
```

Open `http://<gpu-host>:8190`. Use **Environment** to see the container's data, database and model paths, free space and write access. Open **Models** to download the checkpoints you will use.

`nvidia-ctk cdi list` should list `nvidia.com/gpu=all` on CDI-enabled hosts. CDI keeps GPU access across systemd unit reloads. On older Docker setups, select GPUs with `--gpus all` or set `H3_GPU_DEVICE=legacy` for the deploy script. [NVIDIA Container Toolkit documentation](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/cdi-support.html)

### Persistent mounts

| Container path | Host setting for `deploy.sh` | What it preserves |
|---|---|---|
| `/data` | `H3_DATA_DIR` | Uploads, generated media, thumbnails, local TLS certificates, and `jobs.db` by default. |
| `/sqlite` | `H3_SQLITE_HOST_DIR` (optional) | A separate `jobs.db` and its SQLite sidecar files. For a manual run, mount the directory and pass `-e H3_SQLITE_DIR=/sqlite`. |
| `/models/comfyui` | `H3_MODELS_DIR/comfyui` or `H3_COMFY_MODELS_DIR` | Checkpoints used by the headless ComfyUI pipelines. |
| `/models/audio_cpp` | `H3_MODELS_DIR/audio_cpp` or `H3_AUDIOCPP_MODELS_DIR` | audio.cpp speech and transcription models. |
| `/models/audio_tools` | `H3_MODELS_DIR/audio_tools` or `H3_AUDIO_TOOLS_MODELS_DIR` | SoulX under `soulx-singer-svc/` and AuK under `auk-flash/`. |

Give UID 1000 write access to the data directory and the SQLite directory if mounted separately. Writable model directories retain completed weights and partial downloads across container replacements. Read-only model mounts support inference with existing weights. Docker stores the runtime image and build cache on the host. The rsync staging directory is temporary.

When migrating an existing Studio instance, stop it and mount its original data directory so the new container can read the same SQLite database and media. To split SQLite onto its own mount, stop Studio and move the database and any SQLite sidecar files together. Use one running Studio container per database.

### Windows (Docker Desktop + WSL2)

> **Reference guide (not directly tested on Windows):** Studio targets x86-64 Linux hosts, but the same Linux container can run on Windows 10/11 through Docker Desktop's WSL2 backend with NVIDIA CUDA-on-WSL GPU passthrough.

- **Prerequisites**: Install an NVIDIA Windows driver that supports CUDA 12.8 or newer on the Windows host (do not install a Linux GPU driver inside WSL2), enable WSL2, and use Docker Desktop with the WSL2 backend. Verify GPU passthrough in PowerShell before building:
  ```powershell
  docker run --rm --gpus all nvidia/cuda:12.8.0-base-ubuntu24.04 nvidia-smi
  ```
- **GPU & port flags**: Use `--gpus all` instead of CDI (`--device nvidia.com/gpu=all`) and explicit port publishing (`-p 8190:8190`, plus `-p 8443:8443` when `H3_HTTPS=1`) instead of `--network host`. Pass `--build-arg CUDA_ARCHS=86` for RTX 30 series, `89` for RTX 40 series (default), or `120` for RTX 50 series.
- **Keep data and checkpoints on ext4 / Docker volumes**: ComfyUI's DynamicVRAM memory-maps multi-gigabyte checkpoints and Studio writes SQLite WAL files under `/data`. Avoid bind-mounting Windows NTFS paths (e.g. `D:\models` via WSL2 9P), which severely slows weight loading and can break SQLite locking. Use Docker named volumes or a WSL2 ext4 directory:
  ```powershell
  docker volume create h3_data
  docker volume create h3_models_comfyui
  docker volume create h3_models_audio_cpp
  docker volume create h3_models_audio_tools

  docker run -d --name minimax-h3-studio --restart unless-stopped `
    --gpus all `
    -p 8190:8190 `
    -v h3_data:/data `
    -v h3_models_comfyui:/models/comfyui `
    -v h3_models_audio_cpp:/models/audio_cpp `
    -v h3_models_audio_tools:/models/audio_tools `
    minimax-h3-studio:local
  ```
- **Reusing an existing Linux ext4 SSD on a dual-boot machine**: If checkpoints and `/data` live on a separate physical ext4 SSD, mount it directly into WSL2 (Administrator PowerShell) instead of re-downloading weights or using third-party NTFS/ext4 drivers:
  ```powershell
  Get-CimInstance -Query "SELECT DeviceID, Model, Size, Partitions FROM Win32_DiskDrive"
  wsl --mount \\.\PHYSICALDRIVE1 --partition 1 --type ext4
  # Unmount cleanly before rebooting or switching OS:
  wsl --unmount \\.\PHYSICALDRIVE1
  ```
  Mounted partitions appear inside WSL2 under `/mnt/wsl/` (and in Windows File Explorer at `\\wsl.localhost\<Distro>\mnt\wsl\`) and can be bind-mounted into Docker from a WSL2 shell. Disable Windows **Fast Startup** on dual-boot systems to avoid dirty filesystem locks when switching OS.
- **WSL2 memory limit**: WSL2 defaults to 50% of host RAM, which can be tight when buffering the 32B text encoder and 21 GB DiT. Raise it in `%UserProfile%\.wslconfig` (for example on a 64 GB host), then run `wsl --shutdown`:
  ```ini
  [wsl2]
  memory=48GB
  swap=16GB
  ```
- **NVENC fallback**: If `h264_nvenc` is unavailable under WSL2's driver passthrough, Studio logs a warning and automatically falls back to software `libx264` (`veryfast`, `crf=18`) with no configuration changes needed.

### HTTPS

Set `H3_HTTPS=1` to also serve HTTPS on port 8443. Set `H3_TLS_HOSTS` to the names or addresses used by client browsers. Studio stores the local CA and certificates under `/data/tls`. For remote microphone recording, download the CA from `/ca.crt` and trust it on the device running the browser.

### Install on iPhone or iPad

Open the Studio URL in Safari and choose **Share → Add to Home Screen**. If Safari shows **Open as Web App**, leave it on, then tap **Add**. Launch **H3 Studio** from the new icon to open it outside the Safari browser chrome. The app needs a network connection to the Studio server.

The compact workspace keeps the tools on the left and the composer below the results. Open **Settings** for generation parameters and optional inputs. Press **Enter** in the main prompt to submit or **Shift+Enter** for a newline. New tasks appear at the bottom. Scroll toward the top to load earlier results.

## Google Colab

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/)

No local NVIDIA GPU is required. Anyone with a **Google AI / Google One subscription** (which includes monthly Colab Compute Units) or a Colab Pro / Pro+ / Pay-As-You-Go plan can run MiniMax-H3 Studio directly on Google Colab using [`colab/minimax_h3_studio.ipynb`](colab/minimax_h3_studio.ipynb), exposed over HTTPS via a Cloudflare Tunnel and protected by optional password login.

### Recommended Colab GPUs

| Colab GPU | VRAM / Arch | Suitability | Notes |
|---|---|---|---|
| **RTX PRO 6000** | 96 GB (`sm_120`, Blackwell) | **Best (Recommended)** | Keeps the full ~42 GB MiniMax-H3 video stack resident in VRAM with native hardware NVFP4 and BF16 support. Fastest choice for video, image, music, audio, and 3D. |
| **A100** | 40 GB / 80 GB (`sm_80`, Ampere) | **Recommended** | Plenty of VRAM and ~83 GB system RAM for MiniMax-H3 video and all other modes. Automatically falls back to software `libx264` for MP4 encoding (A100 has no NVENC). |
| **L4 (High-RAM)** | 24 GB (`sm_89`, Ada) | **Supported** | Same architecture as RTX 4090 (`sm_89`); runs image, audio, 3D, and video via DynamicVRAM offloading (slower than A100 / RTX PRO 6000). |
| **T4** | 16 GB (`sm_75`, Turing) | **Testing only** | Too slow and tight on RAM for MiniMax-H3 video and lacks hardware BF16 Tensor Cores. Useful only for verifying the notebook setup, tunnel, login flow, or lightweight tasks. |

### How to run on Colab

1. **Open the notebook in Colab**. Click **Open in Colab**, paste the GitHub URL for this repository or its [`colab/minimax_h3_studio.ipynb`](colab/minimax_h3_studio.ipynb) file, and select the notebook.
2. **Select a GPU runtime**: choose **Runtime → Change runtime type** and select **RTX PRO 6000** or **A100** (enable **High-RAM** if shown).
3. **Run Cell 1 — Check GPU, RAM, and Disk**: confirms the assigned GPU, driver version, compute capability, RAM, and available local disk space.
4. **Run Cell 2 — Clone or Update Repository**. Enter the repository's Git clone URL on the first run. Re-running this cell pulls updates into the existing checkout.
5. **Run Cell 3 — Install Runtime**: executes [`scripts/colab_setup.sh`](scripts/colab_setup.sh), mirroring the `Dockerfile` (system packages, `cloudflared`, Node 22 frontend build, Python 3.12 via `uv`, headless ComfyUI, PyTorch cu128, `comfy_kitchen`, `audio.cpp`, and audio tools) with live streaming logs saved to `/content/h3-logs/setup.log`.
   - **Fast prebuilt `comfy_kitchen` install**: leaving `KITCHEN_WHEEL_URL` empty automatically downloads and SHA256-verifies the prebuilt multi-architecture wheel (`75-real;80-real;89;120`, covering T4 / A100 / L4 / RTX PRO 6000) from the repository's `colab-wheels-v0.2.41` GitHub Release, skipping CUDA 12.8 compilation. Set `KITCHEN_WHEEL_URL` to `source` to force a local compile, or leave empty to fall back automatically if unavailable.
   - Uncheck `INSTALL_AUDIO` if you do not need speech/transcription/SoulX/AuK and want a faster startup.
6. **Run Cell 4 — Launch Studio + Cloudflare Tunnel**:
   - Set **`H3_AUTH_PASSWORD`** (strongly recommended before exposing Studio to the public internet).
   - Keep **`H3_HF_SOURCE`** on `huggingface` (official Hugging Face downloads are fastest from Colab's network).
   - Optionally provide `HF_TOKEN` for gated Hugging Face repos, or `CF_TUNNEL_TOKEN` for a fixed Named Tunnel hostname (leave empty for an automatic `https://<random>.trycloudflare.com` Quick Tunnel).
   - Cell 4 waits for `/api/health` to report `ready`, prints the public URL banner, streams live `[studio]` and `[tunnel]` logs, and **stays running in the foreground** to hold the Colab runtime until you click the **Stop** button (`■`).
7. **Download models in the UI**: open `<public-url>/models`, sign in with `H3_AUTH_PASSWORD`, and download only the models you want to use onto Colab's fast local SSD (`/content/h3-models`).
8. **Stop and release Compute Units when done**: download any generated files you want to keep (Colab local storage is ephemeral), press **Stop** on Cell 4 for a clean shutdown, and select **Runtime → Disconnect and delete runtime** so Compute Units stop being billed.

If anything fails during setup or startup, run **Cell 5 — Dump Diagnostic Logs** to print GPU info and the tail of `/content/h3-logs/{setup,studio,tunnel}.log`.

### Password protection & remote API access

Authentication is **disabled by default** when `H3_AUTH_PASSWORD` is unset or empty—local and Docker deployments continue to open directly without a login prompt. When `H3_AUTH_PASSWORD` is set:

- Browser users are prompted for the password and receive an `HttpOnly` signed session cookie (automatically marked `Secure` behind HTTPS proxies such as Cloudflare Tunnel), with a **Sign out** button in the header.
- All `/api/*` endpoints (except `/api/auth/*` and a minimal `/api/health` state check) and all `/files/*` media routes require authentication.
- External API clients can authenticate directly using `Authorization: Bearer <H3_AUTH_PASSWORD>` (or via `POST /api/auth/login` with cookies).

## Configuration

The Environment page displays mount configuration. Pass runtime settings to the container with `--env` or use the matching settings in `.env` when running `deploy.sh`. Values already exported in the shell take precedence over `.env`.

| Variable | Default | Purpose |
|---|---|---|
| `H3_DEPLOY_HOST` | Local GPU host | Optional `user@host` SSH target for `deploy.sh` |
| `H3_DEPLOY_WORKSPACE` | `~/.cache/minimax-h3-studio/<container name>` on the GPU host | Absolute host path for temporary build contexts and the deployment lock |
| `H3_DATA_DIR` | Required by `deploy.sh` | Host path bound to `/data` |
| `H3_MODELS_DIR` | Set a root or the individual paths | Host parent directory for `comfyui`, `audio_cpp`, and `audio_tools` mounts |
| `H3_COMFY_MODELS_DIR`, `H3_AUDIOCPP_MODELS_DIR`, `H3_AUDIO_TOOLS_MODELS_DIR` | Subdirectories under `H3_MODELS_DIR` | Individual host model directories |
| `H3_SQLITE_HOST_DIR` | Same mount as Studio data | Optional host database directory for `deploy.sh` |
| `H3_SQLITE_DIR` | `/data` in the image | Container directory containing `jobs.db` |
| `H3_CONTAINER_NAME` | `minimax-h3-studio` | Container name used by `deploy.sh` |
| `H3_IMAGE` | `minimax-h3-studio:local` | Image tag used by `deploy.sh` |
| `H3_GPU_DEVICE` | `nvidia.com/gpu=all` | Docker CDI device selector. Set `legacy` to use `--gpus all` |
| `H3_CUDA_ARCHS` | `89` | CUDA architectures passed to the Docker build by `deploy.sh` |
| `H3_HOST`, `H3_PORT` | `0.0.0.0`, `8190` | Studio's HTTP listener |
| `H3_HTTPS`, `H3_HTTPS_PORT` | Off, `8443` | Optional HTTPS listener |
| `H3_TLS_HOSTS` | Local addresses and hostname | Extra DNS names or IP addresses for the TLS certificate |
| `H3_COMFY_ARGS` | `--enable-triton-backend --use-sage-attention` | ComfyUI arguments |
| `H3_AUDIOCPP_PORT`, `H3_AUDIOCPP_THREADS`, `H3_AUDIOCPP_TIMEOUT`, `H3_AUDIOCPP_INSTANCES` | `8191`, `8`, `1800` seconds, `1` | Loopback audio.cpp port, request threads, timeout and server slots |
| `H3_AUTH_PASSWORD` | Empty (disabled) | Optional password protecting the Studio UI, `/api/*`, and `/files/*` routes |
| `H3_HF_SOURCE` | `hf-mirror` | Default Hugging Face download source in Models (`hf-mirror` or `huggingface`) |
| `HF_TOKEN` | Empty | Token for official Hugging Face downloads |

## Models

The standalone **Models** page (`/models`) groups variants of the same model and lists shared files once under **Shared dependencies**. It shows file paths on the GPU host, sizes, and download progress. Choose **Download** to start a background transfer with any required shared files, **Pause** to keep the partial files, or **Resume** / **Retry** to continue. The page fetches remote size metadata if it is not already known. A missing size is shown as a dash.

Submitting a job with a missing model returns HTTP 409 with a link to Models. Once the model is ready, submit the job again. Downloads run separately from the inference queue, so already installed models remain usable. In Models, the Hugging Face source defaults to **HF Mirror**. Switch to the official Hugging Face site for subsequent downloads or retries. Studio uses the `HF_TOKEN` passed to the container for official Hugging Face downloads.

| File | Folder | Source | Size |
|---|---|---|---|
| `qwen3vl_32b_minimax_h3_nvfp4_awq` (text encoder) | `text_encoders` | Comfy-Org/MiniMax-H3 | 15.7 GB |
| `minimax_h3_video_vae_int8_convrot`, `minimax_h3_audio_vae_fp32` | `vae` | Comfy-Org/MiniMax-H3 | 3.4 GB |
| `minimax_h3_sol_vae_int8_convrot` (optional Sol-H3 Fast Video VAE) | `vae` | Comfy-Org/MiniMax-H3 | 1.99 GB |
| `minimax_h3_fl2va_pruned_int8_convrot` (text / image to video) | `diffusion_models` | Comfy-Org/MiniMax-H3 | 21 GB |
| `minimax_h3_ref2va_pruned_int8_convrot` (reference, Pika) | `diffusion_models` | Comfy-Org/MiniMax-H3 | 21 GB |
| Pika H3 Flex LoRAs (fl2va, ref2va) | `loras` | Pika-Labs/Pika-H3-Flex | 2 GB each |
| `minimax_h3_turbo_v4_step600_ema` | `loras` | larryvrh/MiniMax-H3-Turbo-Lora | 0.8 GB |
| `pi_h3_1_5_2step_dwd_adapter_int8_convrot`, `pi_h3_1_5_4step_dwd_adapter_int8_convrot` | `loras` | Lakonik/pi-H3 | 2.19 GB each |
| `fastvideo_fasth3_8step_v2_pruned_int8_convrot` (FastH3, text / image) | `diffusion_models` | FastVideo/FastVideo-FastH3-Comfy | 22 GB |
| `fasth3_omniref_8step_pruned_int8_convrot` (FastH3, reference) | `diffusion_models` | FastVideo/FastH3-Omni-Comfy | 22 GB |
| `moss_image_sft_int8_convrot` (pictures) | `diffusion_models` | Comfy-Org/MOSS-Image | 5.4 GB |
| `qwen3.5_9b_w4a8_gptq` (picture text encoder) | `text_encoders` | Comfy-Org/MOSS-Image | 7.3 GB |
| `flux2-vae_small` (picture VAE) | `vae` | Comfy-Org/MOSS-Image | 0.25 GB |
| `flux-2-klein-4b` (distilled, 4-step generation/editing; not Base) | `diffusion_models` | Comfy-Org/Flux-2-Klein-4B | 7.2 GB |
| `qwen_3_4b` (Klein text encoder) | `text_encoders` | Comfy-Org/Flux-2-Klein-4B | 7.5 GB |
| `flux2-vae-klein` (Klein VAE; source filename `flux2-vae`) | `vae` | Comfy-Org/Flux-2-Klein-4B | 0.31 GB |
| `qwen_image_2.1_turbo_int8_convrot` (8-step generation/editing) | `diffusion_models` | Comfy-Org/Qwen-Image-2.1 | 6.8 GB |
| `qwen3vl_8b_int8_convrot` (Qwen Image 2.1 text/vision encoder) | `text_encoders` | Comfy-Org/Qwen-Image-2.1 | 8.7 GB |
| `qwen_image_2.1_vae_bf16` (Qwen Image 2.1 VAE) | `vae` | Comfy-Org/Qwen-Image-2.1 | 0.63 GB |
| `ming_image_0.2_design_int8_convrot` (12-step generation/editing) | `diffusion_models` | Comfy-Org/Ming-Image | 5.8 GB |
| `ming_image_0.2_ling_mini_2.0_int8_convrot` (Ming Image 0.2 text encoder) | `text_encoders` | Comfy-Org/Ming-Image | 19 GB |
| `ming_image_vae_bf16` (Ming Image 0.2 VAE) | `vae` | Comfy-Org/Ming-Image | 0.24 GB |
| `minimax_music3_dit_int8_convrot` (music) | `diffusion_models` | Comfy-Org/MiniMax-Music-3 | 2.5 GB |
| `minimax_music3_text_encoder_pruned_int8_convrot` (music text encoder) | `text_encoders` | Comfy-Org/MiniMax-Music-3 | 9.2 GB |
| `minimax_music3_dav` (music VAE) | `vae` | Comfy-Org/MiniMax-Music-3 | 0.22 GB |
| `relayvsr_x2_lightx2v_int8_convrot` (RelayVSR 2×) | `diffusion_models` | Comfy-Org/RelayVSR | 4.8 GB |
| `relayvsr_flash_vae_x2_fp32` (RelayVSR decoder) | `vae` | Comfy-Org/RelayVSR | 0.12 GB |
| `pixal3d_int8_convrot` (image to 3D) | `diffusion_models` | Comfy-Org/Pixal3D | 5.2 GB |
| `trellis_2_int8_convrot`, `trellis_2_bf16` (image to 3D) | `diffusion_models` | Comfy-Org/TRELLIS.2 | 4.89 GiB / 9.63 GiB |
| `dino_v3_L_naf_fp32` (3D image encoder) | `clip_vision` | Comfy-Org/Pixal3D | 1.1 GB |
| `trellis_2_shape_vae_bf16` (3D shape VAE) | `vae` | Comfy-Org/Pixal3D | 1.0 GB |
| `trellis_2_texture_vae_bf16` (3D texture VAE) | `vae` | Comfy-Org/Pixal3D | 0.88 GB |
| `moge_2_vitl_normal_fp16` (3D camera estimation) | `geometry_estimation` | Comfy-Org/MoGe | 0.62 GB |
| `birefnet` (3D background removal) | `background_removal` | Comfy-Org/BiRefNet | 0.41 GB |
| BiRefNet v2 DIS5K, COD and HRSOD (BF16) | `background_removal` | Comfy-Org/BiRefNet-v2 | 596 MiB each |
| BiRefNet v2 DIS5K Lite (BF16) | `background_removal` | Comfy-Org/BiRefNet-v2 | 68 MiB |
| WeVisOne-VL 2B / 4B (INT8) | `text_encoders` | Comfy-Org/WeVisOne-VL | 2.69 GiB / 4.93 GiB |

Under **Models → Image → BiRefNet v2**, download any variant individually. Studio verifies the SHA-256 of each download and saves the checkpoint under the `/models/comfyui/background_removal` mount. The [model card](https://huggingface.co/Comfy-Org/BiRefNet-v2) lists the DINOv3 license and describes the variants.

The Klein and Qwen Turbo additions require approximately **31.1 GiB (33.4 GB)** in total. Table sizes are approximate binary gigabytes. Klein files are stored under `split_files/` in its Hugging Face repository; its VAE is saved as `flux2-vae-klein.safetensors` to preserve any pre-existing `flux2-vae.safetensors`; the downloader maps them into ComfyUI's normal model folders. Only the distilled `flux-2-klein-4b` and standalone Qwen Turbo checkpoint are downloaded; the full-step Base models, extracted Turbo LoRA and optional prompt-enhancement encoders are excluded.

Open **Models** to download FLUX.2 Klein 4B or Qwen Image 2.1 Turbo.

Downloads resume from `.part` files and the six new files are verified against their official SHA256 checksums before being made available. `--workers` controls concurrent downloads (1–8, default 1). For parallel connections within each file, install `aria2c` and add `--connections 8`; the default uses only the Python standard library. Segmented `.part.aria2` downloads must be resumed with `--connections` greater than one. Existing files in these two new groups are also checked against the pinned hashes. Allow at least 35 GiB of additional free space for these two model groups; generated images and other data need their own space.

The models are under their own licenses (MiniMax-H3 Community License for the base checkpoints); review them before use.

## Using the studio

| Mode | Base model | Inputs |
|---|---|---|
| Text | fl2va | prompt |
| Frames | fl2va | first frame, optional last frame |
| Reference | FastH3 OmniRef or ref2va + Pika H3 Flex | prompt, optional reference images (up to 6) and videos (up to 3) |
| Picture / MOSS-Image | MOSS-Image | prompt; generation only |
| Picture / FLUX.2 Klein 4B | distilled 4-step Klein | prompt; optional input images for editing |
| Picture / Qwen Image 2.1 Turbo | 8-step Turbo int8 | prompt; optional input images for editing |
| Picture / Ming Image 0.2 Design | 12-step Design int8 | prompt; optional input images for editing (up to 8) |
| Image / Remove background | BiRefNet v2 | one image; outputs a transparent PNG |
| Image / Select by Prompt | WeVisOne-VL (2B / 4B INT8) | one image and a query; outputs object coordinates or transparent cutouts |
| MiniMax Music 3 | MiniMax Music 3 | caption, optional lyrics, maximum length up to 5 min |
| ACE Music v1 Flash | ACE Music v1 Flash | caption, optional lyrics, maximum length up to 10 min |
| Image to 3D | Pixal3D or TRELLIS.2 (INT8 / BF16) | one image; textured GLB output |

Prompts are edited in three sections: picture, sound and music. Reference mode builds the official ref2va prompt layout (subject definitions, summary, retention) from the images and their descriptions; refer to them as `<Subject 1>`, `<Subject 2>`... Switch to the raw prompt view to see or edit the full text. Job cards show the first lines of the prompt; long prompts expand with Show more.

![Reference mode with two subjects, each with a short description](doc/screenshots/reference.webp)

Finished jobs appear in the matching task-type history: videos play inline, songs get an audio player and their lyrics, pictures link to the full-size PNG, and 3D models offer interactive preview and GLB download. Reuse loads a job's settings back into the form; a picture's **Reference** / **Frame** buttons and a song's **Video** button hand it to a video job, while a picture's **3D** button opens image-to-3D generation.

![Two job cards: the same prompt with FastH3 V2 at 768p (71 s) and 544p (39 s)](doc/screenshots/cards.webp)

Models come in four groups. All warm timings below were measured on a single RTX 4090 (24 GB) in Docker with CUDA 12.8, `comfy_kitchen` CUDA INT8 linear + `comfy_kitchen_int8` attention, Sol-H3 Fast Video VAE (`minimax_h3_sol_vae_int8_convrot`, or DWD direct pixel head for pi-H3), and `h264_nvenc` MP4 encoding.

**pi-H3 1.5 (DWD)** runs Lakonik's 2-step and 4-step pi-Flow v2 adapters (`Lakonik/pi-H3`, `int8_convrot`) on the official fl2va base model (text / image / first+last frame modes, plus guide audio; not Ref2VA) using `ComfyUI-piFlow`. DWD (Decoding Without a Decoder) predicts video pixels directly at the last DiT step, skipping the video VAE decoder (`decoding` drops to ~0.3–0.8 s for audio decode only). Sparse choices follow the official workflow (Sol-Attn `tau=1.0`, first two blocks dense). Works best with detailed prompts in the structured MiniMax-H3 format:

| Adapter | Mode | Steps | 5 s · 544p | 5 s · 768p | 15 s · 544p | 15 s · 768p |
|---|---|---:|---:|---:|---:|---:|
| pi-H3 1.5 2-step DWD · sparse (recommended) | text / image | 2 | ~11 s (sampling 7 s) | ~18 s (sampling 13 s; **14.5 s** cached) | **~42 s** (sampling 37 s) | **~58 s** (sampling 52 s) |
| pi-H3 1.5 2-step DWD · dense | text / image | 2 | — | ~25 s (sampling 21 s; **22.1 s** cached) | — | ~109 s (sampling 103 s; **107.2 s** cached) |
| pi-H3 1.5 4-step DWD · sparse | text / image | 4 | — | ~30 s (sampling 25 s; **27.0 s** cached) | — | ~101 s (sampling 96 s; **98.9 s** cached) |
| pi-H3 1.5 4-step DWD · dense | text / image | 4 | — | — | — | ~206 s (sampling 200 s; **203.5 s** cached) |

**MiniMax-H3 + LoRA** runs the fl2va base model with larryvrh's 4-step turbo LoRA for text and image modes. The recommended **sparse** choice adds training-free Sol-Attn sparse attention (`tau=1.3`):

| LoRA | Mode | Steps | 5 s · 544p | 5 s · 768p | 15 s · 544p | 15 s · 768p |
|---|---|---:|---:|---:|---:|---:|
| larryvrh v4 4-step · sparse (recommended) | text / image | 4 | ~16 s (sampling 12 s; ~14 s cached) | ~31 s (sampling 24 s; ~28 s cached) | ~49 s (sampling 41 s) | ~106 s (sampling 93 s) |
| larryvrh v4 4-step · dense | text / image | 4 | ~21 s (sampling 17 s) | ~44 s (sampling 38 s) | — | — |

The lightx2v turbo LoRAs were removed on 2026-10-31.

**FastVideo FastH3** runs FastVideo's distilled 8-step checkpoints, which replace the base model and take no LoRA. They use the settings of the ComfyUI FastH3 templates, including `comfy_kitchen` attention with Video Sparse Attention (keep 10%):

| Model | Mode | Sampler | Shift | 5 s · 544p | 5 s · 768p | 15 s · 544p | 15 s · 768p |
|---|---|---|---|---:|---:|---:|---:|
| FastH3 V2 8-step | text / image | res_multistep | 10/3 | ~31 s (sampling 27 s) | ~56 s (sampling 50 s) | ~97 s (sampling 90 s) | ~226 s (sampling 213 s) |
| FastH3 OmniRef 8-step | reference (0 refs) | euler | 12/3 | ~31 s (sampling 27 s) | ~51 s (sampling 44 s) | — | — |

**Pika H3 Flex** puts Pika's Comfy-format BF16 LoRAs (`Pika-Labs/Pika-H3-Flex`, `comfy/loras/`) on the official fl2va and ref2va bases, one for text / image modes and one for reference mode. It samples like Comfy-Org's `video_pika_h3_flex_*` templates: the `lcm` sampler (fresh noise every step) over six fixed sigmas `1.0, 0.972973, 0.923077, 0.8, 0.571429, 0.333333, 0.0` (Pika's knots 1000/750/500/250/100/40/0 at shift 12; audio shift 3), so the sampler and steps cannot be changed. Pika trains for 480p / 768p; 544p works as well.

| Choice | Mode | 5 s · 544p | 5 s · 768p | 15 s · 544p | 15 s · 768p |
|---|---|---:|---:|---:|---:|
| Pika H3 Flex 6-step · sparse (recommended) | text / image | ~21 s (sampling 16 s) | ~38 s (sampling 32 s) | ~62 s (sampling 54 s) | ~159 s (sampling 146 s) |
| Pika H3 Flex 6-step · sparse, dense 1st step | text / image | — | ~42 s (sampling 36 s) | — | — |
| Pika H3 Flex 6-step · dense | text / image | — | ~58 s (sampling 52 s) | — | — |

### Video speed optimizations (RTX 4090 benchmarks)

Studio stacks five orthogonal speedups on top of the int8 checkpoints:

1. **`comfy_kitchen` CUDA INT8 linear & INT8 attention**: All video choices—including dense LoRA choices—use `comfy_kitchen`'s CUDA CUTLASS INT8 linear ops and `comfy_kitchen_int8` attention (replacing the slower `sageattention` fallback on dense paths). This cuts dense 5 s 768p generation from ~67 s to ~44 s (`larryvrh v4`) and from ~81 s to ~58 s (`Pika H3 Flex`).
2. **Sol-H3 Fast Video VAE (`video_vae=sol`)**: Download **Sol-H3 Fast Video VAE** (`minimax_h3_sol_vae_int8_convrot.safetensors`, 1.99 GB) from **Models → Video** to switch from the 36-layer causal decoder to ComfyUI's native 24-layer non-causal ViT3D decoder while keeping the full causal encoder. Decoding speeds up by ~2.5× with no OOM even at 15 s 768p.
3. **In-memory encoding cache**: Studio keeps an 8-entry CPU LRU cache of encoded conditioning keyed by prompt, dimensions, duration, VAE, and SHA-256 hashes of uploaded inputs. Re-rolling a seed or switching LoRA/sampler on the same inputs drops `encoding` to `0.0 s` (saving ~2.3 s on T2V and ~32 s on 768p reference-video jobs).
4. **Ref2VA reference video resolution (`ref_video_resolution`)**: Scaling `<Video k>` to `544p` (960×544 area) or `384p` (672×384 area) while keeping the generated output at `768p` shrinks the reference token prefix and accelerates Ref2VA sampling by up to 2.9×.
5. **Hardware `h264_nvenc` MP4 encoding**: Video and RelayVSR exports encode with NVENC (`preset=p4`, `cq=19`, `movflags=+faststart`) and automatically fall back to `libx264` (`veryfast`, `crf=18`) if NVENC is unavailable.

| Optimization comparison (RTX 4090, warm) | Encoding | Sampling | Decoding | Saving | Total |
|---|---:|---:|---:|---:|---:|
| **5 s 768p** `larryvrh-v4-sparse` · Standard VAE | 2.4 s | 25.9 s | 6.6 s | 1.4 s | **36.3 s** |
| **5 s 768p** `larryvrh-v4-sparse` · **Sol-H3 Fast VAE** | 2.3 s | 24.3 s | **2.7 s** | 1.2 s | **30.5 s** |
| **5 s 768p** `larryvrh-v4-sparse` · **Sol-H3 Fast VAE + Cache hit** | **0.0 s** | 24.3 s | **2.7 s** | 1.2 s | **28.2 s** |
| **5 s 768p** `pih3-1.5-2step-dwd-sparse` · **2-step DWD + Cache hit** | **0.0 s** | **13.0 s** | **0.3 s** | 1.2 s | **14.5 s** |
| **15 s 768p** `larryvrh-v4-sparse` · Standard VAE (NVENC) | 2.1 s | 93.3 s | 18.7 s | 3.2 s | **117.3 s** |
| **15 s 768p** `larryvrh-v4-sparse` · **Sol-H3 Fast VAE (NVENC)** | 2.3 s | 93.0 s | **7.5 s** | 3.4 s | **106.2 s** |
| **15 s 768p** `pih3-1.5-2step-dwd-sparse` · **2-step DWD (NVENC)** | 2.2 s | **52.4 s** | **0.8 s** | 2.4 s | **57.8 s** |
| **5 s 768p Ref2VA** (`pika-flex-ref2va-sparse-all`, 1× 5 s 768p ref video) · `match` | 31.8 s | 160.8 s | 2.7 s | 1.4 s | **197.4 s** |
| **5 s 768p Ref2VA** (same shot) · `match` + **Cache hit** | **0.0 s** | 153.2 s | 2.7 s | 0.9 s | **156.8 s** |
| **5 s 768p Ref2VA** (same shot) · **`ref_video_resolution=544p`** | **16.4 s** | **83.4 s** | 2.7 s | 1.2 s | **103.7 s** |
| **5 s 768p Ref2VA** (same shot) · **`ref_video_resolution=384p`** | **9.1 s** | **54.3 s** | 2.7 s | 1.4 s | **67.5 s** |
| **15 s RelayVSR 2×** (NVENC) · `544×960 → 1088×1920` (1080p) | — | 4.6 s | 6.6 s | 4.9 s | **17.1 s** (`65.8 s` w/ 544p gen) |
| **15 s RelayVSR 2×** (NVENC) · `768×1344 → 1536×2688` | — | 5.6 s | 13.0 s | 10.5 s | **30.9 s** (`137.1 s` w/ 768p gen) |

Dense Pika is slower than FastH3 although it takes fewer steps, because FastH3 uses Video Sparse Attention (VSA). VSA needs the coarse attention branch FastH3 learned in training, so it cannot run on the official bases. The **sparse** choices use the training-free Sol-Attn method of the same ComfyUI node instead. That node is ComfyUI's built-in `BlockSparseAttention` (`comfy_extras/nodes_sparse_attention.py`), not a custom node; the engine switches the model to `comfy kitchen attention` and selects `sol-attn`. Its kernels come from comfy_kitchen (`ck.sol_attn`), so the sparse choices, like VSA, need a comfy_kitchen build whose CUDA ops load on your GPU (see [Docker build](#docker-deployment)); otherwise the node reports "no compiled sol_attn kernel for this GPU". Settings: tau 1.3 (about 10% of key blocks computed exactly), with text, reference and audio rows kept exact. The recommended one runs all steps sparse and roughly halves sampling at 768p; the `dense 1st step` Pika choice keeps the first step dense (`start_percent=0.2`) for about 4 s more. On test shots, picture quality, subject identity and motion held up in both; the shots diverge from the dense ones, as any change to attention makes them do. Pika was not trained for sparse attention; the dense choice reproduces Pika's templates.

Reference mode used to offer the lightx2v ref2v 4-step LoRAs on the ref2va base; they smeared fast motion (swinging sleeves, blades) into streaks even at 6–8 steps, so they were removed in favour of OmniRef. Pika's ref2va LoRA, on the same base, kept the fast sword dance that broke them free of streaks. FastH3 needs a comfy_kitchen build whose CUDA kernels match the driver (the cu13 wheel fails on CUDA 12.8 drivers; rebuild it from source with `COMFY_CUDA_ARCHS` set). With torch older than cu130, stock ComfyUI disables comfy_kitchen's CUDA backend in `comfy/quant_ops.py` even when it works; keeping it enabled (only disable it when its ops fail to load) and ensuring `libcublasLt.so` is on the dynamic linker path keeps INT8 CUTLASS linear and sparse attention kernels active on the 4090. Keep `--enable-triton-backend` as well. Switching between groups swaps the resident base model, which takes about a second plus the first-use load from disk.

**MOSS-Image pictures** use MOSS-Image with the settings of the ComfyUI template: 25 steps, cfg 2.5, er_sde, simple scheduler, about one megapixel (1024×1024 for 1:1). Write the prompt as a detailed English caption. A picture takes about 10–16 s on a 4090 depending on the prompt; the first picture job also loads the MOSS models. The video models stay resident. A finished picture's **Reference** and **Frame** buttons add it to the reference images or set it as the first frame of the video form. For image editing, use Klein, Qwen or Ming.

![Picture mode](doc/screenshots/picture.webp)

**Guide audio**: any video job can take an audio file and a start time. The slice of the audio as long as the shot is anchored as its soundtrack from frame 0 (ComfyUI's `MiniMaxH3AddGuide`), and the model generates the picture to match: singers sing along, motion follows the beat. In the measured shots the clip's audio envelope correlates 0.92–0.99 with the song slice. A finished song's **Video** button puts it into the form as guide audio. For a music video, cut the song into shots whose lengths are on the frame grid (124, 141, 158, ... frames), give each shot its start time in the song, and lay the original song under the assembled video.

The Audio menu has separate **MiniMax Music 3** and **ACE Music v1 Flash** entries with their own drafts and song history. Both accept a caption describing the style, vocals, and arrangement. Add optional lyrics with section tags such as `[Verse]` and `[Chorus]`, or leave them empty for an instrumental. The length is a maximum and the model can finish earlier. Both models write V0 MP3 files and use the Studio GPU queue.

- **MiniMax Music 3** is the default and accepts a maximum length of 10–300 seconds. The caption and lyrics can each contain up to 20,000 characters. It follows the ComfyUI template with 30 Euler steps at CFG 1.7 and tiled decoding.
- **ACE Music v1 Flash** accepts a maximum length of 10–600 seconds and a 4,096-character input including the caption, lyrics, and prompt headers. The [ComfyUI template](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/audio_ace_music_flash.json) generates an ABC score and a YAML plan, then uses 15 AB3 steps at CFG 1 and decodes 48 kHz stereo audio. Download the 6.92 GB INT8 checkpoint from **Models → ACE Music v1 Flash** or run `python scripts/prepare_models.py --only ace-music-v1-flash` from the Studio runtime.

See the [ACE Music v1 Flash prompting guide](doc/ace-music-v1-flash-guide.md) for Studio settings, example prompts, and a review of the sample music jobs.

ACE Music v1 Flash weights are covered by the [ACE Music v1 Flash Community License](https://huggingface.co/ACE-Music/ACE-Music-V1-Flash/blob/main/LICENSE). The license requires attribution and has separate terms for commercial use and hosted music-generation services.

On an existing Colab runtime, rerun setup with `H3_FORCE_REINSTALL=1` and `H3_FORCE_FRONTEND_BUILD=1` to pick up the updated ComfyUI and music forms.

![ACE Music v1 Flash showing the shared text budget and maximum length range](doc/screenshots/music.webp)

### Song covers and audio editing

**Cover song** changes the lead singer's timbre using SoulX-Singer-SVC. Upload a song up to five minutes long and a reference with 2–15 seconds of solo singing. Full-song mode uses Mel-Band RoFormer to extract the lead and mixes the converted vocal into the stereo backing track at the original key and duration. Isolated-vocals mode returns a mono vocal WAV. **Edit audio** uses AuK-Flash for short clips up to 15 seconds. It can replace lyrics in solo singing, change spoken timbre from a description, extract singing, clean up speech, or apply a custom instruction. Both histories can play the original and the result and download WAV files.

Download the **SoulX-Singer-SVC** and **AuK-Flash** weights from **Models**. The image supplies their separate CUDA 12.8 Python environments and FFmpeg. Each job owns a subprocess and shares the Studio GPU queue. AuK-Flash uses CPU offload and checks for 19 GiB of available GPU memory after offloading existing models.

The public API and form fields are described in [Song covers and audio editing](doc/api.md#song-covers-and-audio-editing).

Use **Vocal gain** in Full song mode to balance the converted lead against the backing track. New jobs start at +3 dB. The mixer applies the gain to the converted vocal before adding the backing track.

Use **Record voice** under Target voice to record a reference in the browser on trusted HTTPS or a loopback origin. Read the sample text or sing a short phrase. The form previews the recording and sends it with the cover job.

### Native speech and transcription (audio.cpp)

Speech/ASR runs in the pinned **audio.cpp v0.9.3 CUDA 12.8 server**, independently of ComfyUI inference nodes. Studio starts its own loopback-only child on demand, with lazy loading, `max_loaded_models: 1`, a 1024 MiB native load headroom guard, and no idle unload timer. Repeated requests reuse the same model/session. The image's ComfyUI Python environment supplies CUDA and NCCL shared libraries to the child.

Only the requested families are included:

| Studio model | Prepared variant | Modes / timing |
|---|---|---|
| Qwen3-TTS | 1.7B Q8 Base, CustomVoice, VoiceDesign | Clone / preset speech / voice design use their respective checkpoints |
| VoxCPM2 | Q8 | Generate, clone, design; descriptions use its native parenthesized text prefix |
| OmniVoice | Q8 | Generate, clone, design; design uses the model's supported gender, age, pitch, accent/dialect and whisper attributes |
| Qwen3-ASR | 1.7B Q8 + 0.6B Q8 Forced Aligner | Text and aligned words; subtitle cues are grouped from real aligned word spans |

This integration transcribes uploaded recordings, not live microphone streams. Upload audio or video (WAV, MP3, M4A, FLAC, MP4, MOV, WebM and other PyAV-readable files); the worker extracts/resamples audio to mono 16 kHz PCM, retaining video start offsets and audio gaps so exported timestamps stay on the original playback timeline. Metadata-less browser WebM recordings are supported too. Maximum input is 2 hours / 256 MB. Clone references may be audio or video up to 30 seconds. Qwen cloning can use a reference transcript or its speaker-embedding-only mode when the transcript is omitted.

Exports: TXT and JSON for every transcript; word JSON for aligned Qwen words; SRT and VTT only when the model actually returned timing spans. Qwen subtitle segments are grouped from alignment rather than claimed as native sentence detection.

**Prepare audio models**

Open **Models** and download the speech or transcription models you use.

The Docker build installs the [audio.cpp v0.9.3 CUDA 12.8 release](https://github.com/0xShug0/audio.cpp/releases/download/v0.9.3/audio-v0.9.3-bin-ubuntu-x64-cuda12.8-colab.tar.gz) and verifies it using the SHA256 in `server/audio_releases.py`. The downloadable weights total about **15.1 GiB**, plus the small Silero VAD dependency for Qwen's timestamp-safe chunking. GGUF files include their tokenizers and codecs.

| File (relative to `<audio_cpp>/models/`) | Source | Approx. size |
|---|---|---|
| `Qwen3-TTS-12Hz-1.7B-Base-GGUF/qwen3-tts-12hz-1.7b-base-q8_0_v2.gguf` | audio-cpp/audio.cpp-gguf | 2.51 GiB |
| `Qwen3-TTS-12Hz-1.7B-CustomVoice-GGUF/qwen3-tts-12hz-1.7b-customvoice-q8_0.gguf` | audio-cpp/audio.cpp-gguf | 2.62 GiB |
| `Qwen3-TTS-12Hz-1.7B-VoiceDesign-GGUF/qwen3-tts-12hz-1.7b-voicedesign-q8_0.gguf` | audio-cpp/audio.cpp-gguf | 2.62 GiB |
| `VoxCPM2-GGUF/voxcpm2-q8_0.gguf` | audio-cpp/audio.cpp-gguf | 2.75 GiB |
| `OmniVoice-GGUF/omnivoice-q8_0.gguf` | audio-cpp/audio.cpp-gguf | 1.26 GiB |
| `Qwen3-ASR-1.7B-GGUF/qwen3-asr-1.7b-q8_0.gguf` | audio-cpp/audio.cpp-gguf | 2.30 GiB |
| `Qwen3-ForcedAligner-0.6B-GGUF/qwen3-forced-aligner-0.6b-q8_0.gguf` | audio-cpp/audio.cpp-gguf | 1.05 GiB |
| `Silero-VAD/silero_vad_16k.safetensors` | audio.cpp v0.9.3 bundled asset | 1.2 MB |

API: `POST /api/jobs` with `kind=speech`, `audio_model` (`qwen3_tts`, `voxcpm2`, `omnivoice`), `speech_mode` (`generate`, `clone`, `design`), `prompt` (text to speak), optional `instruction`, `language`, `voice`, `reference_text`, `seed`, and `voice_audio` for cloning. Design requires instructions; OmniVoice accepts only the declared attributes. Speech WAVs are under `/files/speech/` and can become video guide audio or another voice reference.

For ASR, use `kind=asr`, `audio_model` (`qwen3_asr`), `media`, optional `language` and `timestamps` (`none`, `word`, `segment`; word alignment is the default). Export URLs are returned as `transcript_urls`; raw native details remain in the JSON export. History filters accept `kind=speech` or `kind=asr` plus the matching `audio_model`. Model files, generated runtime configs, logs, uploads and results stay outside tracked source.

![Native voice cloning](doc/screenshots/speech.webp)

![Qwen3-ASR aligned words and subtitle exports](doc/screenshots/asr.webp)

### GPU memory and model residency

Healthy consecutive jobs reuse their model objects and warm GPU weights; there is no idle timer that clears the cache. Before each job, `runtime_memory.py` checks ComfyUI's available memory (including reusable allocator cache) against its native minimum inference headroom. With enough space, managed video/image/music/upscale tasks keep resident weights and let DynamicVRAM size allocations per node. Under pressure, ComfyUI offloads only as much as needed, then falls back to a full GPU offload. If headroom is still unavailable, the job fails before model loading.

Changing the image model or video base releases only the old model family and its clones. Entering audio.cpp or 3D generation releases ComfyUI GPU weights because these pipelines also allocate outside DynamicVRAM. CPU model objects remain cached, and 3D jobs free GPU weights before meshing.

Before returning from audio.cpp to ComfyUI, the worker explicitly unloads the native model. If its private CUDA context/cache still leaves insufficient execution headroom, the owned child process is stopped. Audio cancellation also terminates only that owned child; the next request starts a clean server.

An OOM stops the current job and releases its inference frames and cached models without an automatic retry. The next queued job can proceed after successful recovery. If cleanup fails, the inference worker stops and health reports an error requiring a service restart; queued jobs stay in the database. `/api/health` includes the last worker memory snapshot and its action (`retained`, `reclaimed`, `offloaded_for_external`, or recovery). `POST /api/unload` remains available while idle for explicitly freeing the GPU.

### Image generation and editing models

The Image navigation category includes **MOSS-Image**, **FLUX.2 Klein 4B**, **Qwen Image 2.1 Turbo** and **Ming Image 0.2 Design**. Klein and Qwen support up to four input images for editing, and Ming supports up to eight. Output images can be sent into another edit or into video/3D generation. Each model has a separate draft and filtered history.

- **Klein** follows the [official distilled workflow](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/image_flux2_klein_image_edit_4b_distilled.json): four Euler steps, CFG 1, `Flux2Scheduler`, Qwen3 4B text encoding, and VAE reference latents for edits. It uses `flux-2-klein-4b.safetensors`, never the `base-4b` checkpoint.
- **Qwen 2.1 Turbo** follows the [official Turbo generation](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/image_qwen_image_2_1_turbo_t2i.json) and [editing workflows](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/image_qwen_image_2_1_turbo_image_edit.json): eight Euler steps, CFG 1 and the exact manual sigma ladder `1, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0`. `TextEncodeQwenImage21` handles text/vision conditioning and reference latents; edits follow the first input's canvas, and the native KV cache stays on auto/default. Optional prompt enhancement is omitted for lower latency.
- **Ming Image 0.2 Design** uses the [Comfy-Org quantized checkpoints](https://huggingface.co/Comfy-Org/Ming-Image) and the native [generation](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/image_ming_image_01_design_t2i.json) and [edit](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/image_ming_image_01_design_image_edit.json) sampling settings. It uses 12 steps, CFG 1, the simple scheduler, and Euler for generation or LCM for edits. Studio uses roughly 1 MP canvases and passes the prompt directly to Ming. Edits follow the first input's aspect ratio. PNG output retains alpha. To request transparency, start the prompt with `RGBA, 4-channel, transparent background`. The three model files total about 26 GB.

Download Ming weights from **Models**. ComfyUI at `2f894332` includes the required Ming nodes and model loaders. The layered Design checkpoint is a separate model for layer decomposition.

On the RTX 4090 with ComfyUI at `2f894332`, a 1024×1024 transparent product image took 7.5 s and a warm single-reference recolor took 8.0 s through the Studio API. Both outputs were RGBA PNGs. Peak GPU memory across the two jobs was about 17.2 GiB in one-second samples.

Measured on the RTX 4090 at 1024×1024 with seed 42: Klein generation about 4.3 s, single-image edit 2.9 s; Qwen Turbo generation 5.5 s, edit 4.6 s (including image model loading where needed, with the server already initialized). Both editing checks added a red scarf to the generated zebra while retaining its pose and markings. These are single-run measurements; resolution, reference count and prompt length affect latency.

![FLUX.2 Klein 4B editing a zebra image](doc/screenshots/klein.webp)

![Qwen Image 2.1 Turbo editing a zebra image](doc/screenshots/qwen.webp)

API: `POST /api/jobs` with `kind=image`, `image_model` (`moss`, `flux-klein-4b`, `qwen-image-21-turbo`, `ming-image-02-design`), `prompt`, optional `seed`, and an aspect ratio for generation. Add repeatable `ref_image` files (or a single `image`) to create an edit (`mode=i2i`); otherwise the mode is `t2i`. Qwen and Ming edits follow the first reference with `aspect_ratio=image`. References are kept around one megapixel and editing uses text instructions.

### Select by Prompt

Download **WeVisOne-VL → 2B INT8** or **4B INT8** from **Models → Image**. Studio verifies the official checkpoint hash and keeps it in the mounted `/models/comfyui/text_encoders` directory.

Choose **Image → Select by Prompt**, upload an image, and choose **Cut out** or **Find objects**. A cutout query can describe an instance, such as “the person in red on the left.” For detection, put one label on each line. The result shows numbered matches on the source image. Select a match to preview or export it individually. Cutouts and grayscale alpha masks preserve the input dimensions, and the JSON export records bounding boxes in source-image pixel coordinates. Use a cutout as a video reference or send it to Image to 3D with transparency preserved.

The multipart job API takes `kind=vision`, `image`, `prompt`, optional `vision_model` (`wevisone-vl-2b` by default or `wevisone-vl-4b`) and optional `vision_task` (`segmentation` by default or `detection`). The job's `vision` object contains matches and output URLs.

### Image to 3D

In the left navigation, choose **3D → Pixal3D** or **3D → TRELLIS.2**. The TRELLIS.2 form offers INT8 and BF16 precision. Upload a clear image of a single object, or use a finished picture's **3D** button to open the last-used 3D model. The result card offers **Explore in 3D** (drag to rotate, scroll to zoom) and **GLB** download.

Both models use the native nodes from the [official single-image workflow](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/3d_pixal3d_trellis2_image_to_model.json). They use BiRefNet for the foreground mask, crop and pad it by 1.1, then condition on DINOv3 features. Pixal3D also estimates the camera field of view with MoGe. The sampler runs 12 structure, 20 shape, 12 shape refinement and 12 texture steps with Euler and the template's CFG overrides, rescaling and structure shift. One job seed controls all four passes. Geometry defaults to 1024 (1536 optional) and textures to 2K (1K/4K optional). Studio runs solid remeshing at 768 (fill 20, band 1, smooth 20), decimates to at most 100k triangles, unwraps UVs and bakes base color, metallic and roughness from the decoded surface.

The Docker image's pinned headless ComfyUI already includes the required TRELLIS.2, MoGe, background removal and mesh nodes. The FIFO worker loads checkpoints lazily, shares the encoder and VAEs across choices, and keeps one 3D diffusion checkpoint cached. `/api/unload` drops the 3D cache.

Open **Models → 3D → TRELLIS.2** to download either precision. Studio verifies the diffusion weights against the official SHA-256 and stores them on the existing `/models/comfyui` mount. Pixal3D installations already have the required DINOv3 encoder, shape and texture VAEs, and BiRefNet checkpoint. Those four files are shared across all three choices. MoGe belongs to Pixal3D only.

Measured on the RTX 4090 with the zebra picture: 1024 geometry / 2K texture, including the solid remesh, took 20 s including first load (10.5 MB GLB, 99,990 triangles). Geometry inspection after welding UV seams found **zero open boundary edges and zero non-manifold edges**; direct decimation had left 14,891 boundary edges. Consecutive 3D jobs and a following FastH3 video job completed normally. Runtime depends on the object and mesh complexity.

The Pixal3D bundle takes approximately 9.3 GB and includes `pixal3d_int8_convrot`, DINOv3, TRELLIS.2 shape/texture VAEs, MoGe and BiRefNet. The Models page lists the files in the bundle.

API: `POST /api/jobs` with multipart `kind=3d`, required `image`, optional `mesh_model` (`pixal3d` by default, `trellis2-int8`, or `trellis2-bf16`), `seed`, `mesh_resolution` (1024/1536), `texture_size` (1024/2048/4096), `remove_background` (true/false, default true), and `prompt` for a custom label. Turn background removal off for an already transparent PNG to use its alpha channel as the mask. Jobs have mode `i23d` and expose the selected `mesh_model` and finished `model_3d_url`. Their result records timings, face/vertex counts and model names.

![Pixal3D image-to-3D mode](doc/screenshots/3d.webp)


### Backend structure

`server/app.py` only assembles the aiohttp application and starts the service. `server_settings.py` reads environment variables and owns the data paths; each application receives its own settings instead of mutating module globals. HTTP handlers are grouped under `http_api/`, multipart form builders under `job_forms/`, file validation/storage in `job_uploads.py`, job serialization in `job_views.py`, and the FIFO worker in `job_worker.py`. SQLite persistence remains in `h3_jobs.py`.

`model_catalog.py` is the standard-library-only video/shared registry. `image_models.py` owns picture choices, and `mesh_models.py` owns the image-to-3D catalog. The model downloader imports the catalogs directly. `h3_engine.py` owns ComfyUI bootstrap, model caches, VRAM lifecycle and cancellation. The video, picture, music, RelayVSR and 3D implementations live in `pipelines/` and import GPU libraries after bootstrap.

Run backend regression tests with the project's configured Python interpreter: `python -m unittest discover -s tests -v`. The tests use the real application factory with isolated settings and a stub engine, covering submission validation, task-family history, cancellation/deletion/upscaling, and dispatch to every pipeline.

### Frontend structure

The history panel follows the selected task type: Videos (including upscales), Pictures, Music or 3D models. Counts and pagination are filtered on the server through `GET /api/jobs?kind=video|image|music|3d`; omitting `kind` preserves the all-jobs API. Switching type returns to page one and discards stale responses from the previous type.

The left navigation is defined in `web/src/generationModes.js`, grouped by video, image, audio and 3D. `GenerateForm.vue` only routes to a family form and handles reuse; `KeepAlive` preserves inputs while switching families. `forms/VideoForm.vue`, `PictureForm.vue`, `MusicForm.vue` and `MeshForm.vue` own their settings. Video prompt fields and model settings are separate components, prompt assembly/parsing is in `useVideoPrompt.js`, and shared submission, drafts and seed controls live in `useGeneration.js` / `FormFooter.vue`. The desktop settings panel has a dedicated scroll region, resets to the top when the mode changes, and uses page scrolling on small screens. Result-card actions occupy a single horizontal scroll strip (touchpad/swipe, mouse wheel or arrow keys), and upscale options render outside the strip to avoid clipping. Each family saves its draft separately and migrates the old combined draft. To add a family, add its form component and registry entry.

**Upscaling**: a finished video's **Upscale** button queues a RelayVSR 2× job; the audio and frame rate are copied from the source. H3 already produces 768p natively; upscaling adds sharpness, it does not add content.

- **RelayVSR** (int8) with the settings of the workflow attached to [ComfyUI PR #17511](https://github.com/Comfy-Org/ComfyUI/pull/17511): one euler step on every 15th frame, then its Flash decoder restores all frames from those latents and the source frames. The source goes in at its native size and comes out at **2×** (LightX2V's model, trained for this and recommended for H3 clips), not at a target resolution; the API refuses an output short side above 2176 px, because decoded frames wait in system RAM for the encoder. On the 4090, 15 s clips took 45 s (768p, 2688×1536) and 27 s (544p). The 4× checkpoint was offered before and has been removed (544p 4× took 89 s with 54 GB of system RAM in use at the peak). About half of each run is encoding the large mp4. A 5 s 544p clip takes 9 s at 2×. SeedVR2 and FlashVSR v1.1 were offered before and have been removed: on that clip they took 116 s and 43 s to 1080p.

To add a LoRA, add an entry to `LORAS` in `server/model_catalog.py` (file, source repo, steps, sigma shift, resolutions), rebuild the Docker image, then download the model from **Models**. The sigma shift must match what the LoRA was trained with.

## Operating Studio

```bash
./deploy.sh                            # Build and deploy an updated image.
docker logs -f minimax-h3-studio      # On the GPU host.
docker stop minimax-h3-studio
docker start minimax-h3-studio
```

The Docker build caches the CUDA, ComfyUI, audio, and npm dependency layers. Frontend or Python changes rebuild the changed layer and replace the container. Reuse the same bind mounts when replacing it. Back up `jobs.db` with SQLite's backup API while Studio is running, or copy the database and any sidecar files after stopping the container. Back up `/data` to retain uploads, outputs and TLS certificates.

## HTTP API

See **[the complete API guide](doc/api.md)** for every model's parameters and curl examples, voice generation/cloning/design, ASR timestamp exports, task polling, downloads and GPU memory management.

| Method | Path | |
|---|---|---|
| GET | `/api/health` | server state, running job, resident base model |
| GET | `/api/presets` | resolutions, model groups, LoRAs, default LoRA per mode and resolution, picture sizes, music length range, upscale targets |
| GET | `/api/jobs` | recent jobs |
| POST | `/api/jobs` | create a job (multipart form, below) |
| GET | `/api/jobs/{id}` | one job |
| POST | `/api/jobs/{id}/cancel` | cancel a queued or running job |
| POST | `/api/jobs/{id}/upscale` | queue an upscale of a finished video (form fields `upscaler`: `relayvsr`, the default and only choice; `target`: `2x`, the only factor; optional `seed`) |
| POST | `/api/jobs/{id}/export` | download a Full HD MP4 from a finished video or upscale, with form field `fps` set to `source` (default) or `30` |
| DELETE | `/api/jobs/{id}` | delete a finished job and its files |
| POST | `/api/unload` | free the GPU for another program while nothing is running or queued (409 otherwise); returns `vram_free_mb` / `vram_total_mb`, and the next job reloads its models |

`POST /api/jobs` fields: `prompt`, `resolution` (`544p` / `768p`), `lora` (optional; a LoRA, FastH3 or Pika model id, defaults to the recommended LoRA), `lora_strength` (optional, 0–2, default 1; ignored for FastH3), `sampler` (optional, `euler` / `res_multistep` / `er_sde`; defaults to the model choice's own sampler, ignored for larryvrh, FastH3 and Pika), `steps` (optional, 1–30; defaults to the model choice's own count, ignored for larryvrh, FastH3 and Pika), `duration` (2–15 s), `seed` (optional), `aspect_ratio` (`16:9`, `9:16`, `4:3`, `3:4`, `1:1`, or `image` to follow the input picture), and files `image`, `last_image` or repeated `ref_image` / `ref_video`. A ref2va `lora` runs a reference job even with no `ref_image`, on the prompt alone. Reference videos accept up to three files of at least two seconds each. The server trims each to the shot's length and scales it down to the shot's pixel area. Their tokens join every attention call, so a reference video costs time: a 5 s 544p shot takes ~100 s of sampling instead of ~26 s, 768p ~145 s, and 15 s with a 15 s reference ~560 s on a 4090. Optional `audio` (an audio file) with `audio_start` (seconds into the file, default 0) anchors that slice of the audio as the shot's soundtrack from the first frame; it works in every video mode.

A picture job sends `kind=image`, `image_model` (`moss`, `flux-klein-4b`, `qwen-image-21-turbo`, `ming-image-02-design`), `prompt`, `aspect_ratio` and optional `seed`. Klein, Qwen and Ming accept input images for editing. Qwen and Ming use `aspect_ratio=image` for edits. The finished job has `picture_url`.

A music job sends `kind=music` with `prompt` (the caption) and optional `lyrics`, `duration`, `seed`, and `audio_model`. Choose `minimax-music-3` (the default, 10–300 s) or `ace-music-v1-flash` (10–600 s). The default maximum length is 120 s. Use `GET /api/jobs?kind=music&audio_model=…` to list one model's songs. A finished job reports its MP3 in `audio_url` and its actual length in `result.seconds`.

An upscale job (mode `upscale`) has `source` (the source job's id), `upscaler`, `preset` (the target) and the source's prompt; the finished job has its own `video_url`.

Use **Export 1080p** on a finished video or RelayVSR result to encode a separate Full HD MP4. The export runs with FFmpeg and libx264 on the CPU, outside the GPU queue. It can keep the source frame rate or produce 30 fps by evenly repeating or dropping frames.

Save the shared text-to-video example as `prompt.txt` and submit it with the video API. [H3 text-to-video prompt](doc/h3-video-directing-guide.md#text-to-video-t2v) · [Studio video API](doc/api.md#text-to-video)

## Production guides

[doc/narrated-image-workflow.md](doc/narrated-image-workflow.md) covers illustrated channels and series: a topic becomes episode outlines, complete scripts, dense still-image sequences, narration and Ken Burns editing. Artwork uses Studio's own Qwen Image API and speech uses Studio's own TTS API. Lock the visual style across the series and edit from selected character references whenever a defined character appears. This route supports history, children's picture books, science and other topics, independently of H3 audiovisual generation.

[doc/directing-workflow.md](doc/directing-workflow.md) describes directing generated audiovisual shots through the Studio API: complete scripts, fixed character/location references and voices, reference-mode video generation, continuity checks, assembly and reviewed subtitles.

Plan performance, camera coverage, and continuity, then select the prompt example for the job's video mode. [MiniMax-H3 Action, Camera, and Storyboards](doc/h3-video-directing-guide.md)

[doc/novel-adaptation-workflow.md](doc/novel-adaptation-workflow.md) extends that route to novels: one source chapter per independent film, resuming the earliest unfinished chapter, adapting its essential plot before storyboarding, and sharing versioned character/location references and progress records across chapters.

For a continuous film or serialized drama, choose the relevant style for casting, staging, and art direction. [Long-Form Film workflow](doc/long-form-film-workflow.md), [Live-Action Drama](doc/long-form-film-styles/live-action-drama.md), and [Comic Drama](doc/long-form-film-styles/comic-drama.md).

For story-first commerce videos (`带货创意视频`), use the Short Series style. It covers the 75/25 story-to-product structure, nine creative formats, and real-photo product shots. [Creative Commerce Video](doc/short-series-styles/commerce-video.md)

## Development

```bash
cd web && npm install && npm run dev
```

The dev server reads `.env` from the repo root and proxies `/api` and `/files` to the deployed server.

## License

The code in this repository is released under the Apache License 2.0. ComfyUI (GPL-3.0) is installed during the Docker build and imported at run time. Model weights are distributed by their authors under their own licenses.
