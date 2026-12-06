"""Initialize headless ComfyUI and load Studio's Turbo custom nodes."""

import os
import sys
from pathlib import Path


def bootstrap_comfy(comfyui_path, comfy_argv):
    """Replicate the parts of ComfyUI's main.py that matter for inference."""
    sys.path.insert(0, str(comfyui_path))
    os.chdir(comfyui_path)
    sys.argv = [sys.argv[0], *comfy_argv]

    import comfy.options
    comfy.options.enable_args_parsing()
    from comfy.cli_args import args as comfy_args, enables_dynamic_vram

    import cuda_malloc  # noqa: F401  (sets the CUDA allocator backend before torch init)
    import comfy_aimdo.control
    if enables_dynamic_vram():
        headroom = None if comfy_args.reserve_vram is None else int(comfy_args.reserve_vram * 1024 ** 3)
        comfy_aimdo.control.init(simple_vram_headroom=headroom, nvml_pressure=not comfy_args.disable_nvml_pressure)

    from app.logger import setup_logger
    setup_logger(log_level="INFO")

    import utils.extra_config
    extra = os.path.join(comfyui_path, "extra_model_paths.yaml")
    if os.path.isfile(extra):
        utils.extra_config.load_extra_path_config(extra)

    # The legacy ModelPatcher keeps the whole DiT resident and can exhaust VRAM.
    import comfy.memory_management
    import comfy.model_management
    import comfy.model_patcher
    if enables_dynamic_vram() and comfy.model_management.is_nvidia():
        devices = comfy.model_management.get_all_torch_devices()
        try:
            ok = comfy_aimdo.control.init_devices((d.index, int(comfy_args.vram_headroom * 1024 ** 3)) for d in devices)
        except TypeError:
            ok = comfy_aimdo.control.init_devices(d.index for d in devices)
        if ok:
            comfy_aimdo.control.set_log_warning()
            comfy.model_patcher.CoreModelPatcher = comfy.model_patcher.ModelPatcherDynamic
            comfy.memory_management.aimdo_enabled = True
            print("DynamicVRAM enabled", flush=True)
        else:
            print("WARNING: comfy-aimdo init failed; DynamicVRAM disabled", flush=True)


def load_larryvrh_nodes(comfyui_path):
    import importlib.util

    init = Path(comfyui_path) / "custom_nodes" / "ComfyUI-MiniMax-H3-Turbo" / "__init__.py"
    spec = importlib.util.spec_from_file_location("minimax_h3_turbo_nodes", init)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_piflow_nodes(comfyui_path):
    import importlib.util

    pkg_dir = Path(comfyui_path) / "custom_nodes" / "ComfyUI-piFlow"
    init = pkg_dir / "__init__.py"
    spec = importlib.util.spec_from_file_location(
        "comfyui_piflow", init, submodule_search_locations=[str(pkg_dir)]
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module
