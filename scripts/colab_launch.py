#!/usr/bin/env python3
"""Launch MiniMax-H3 Studio and a Cloudflare Tunnel, then hold the cell in the foreground.

Designed for Google Colab notebooks:
- Prints thorough, secret-redacted startup diagnostics and live logs.
- Waits for /api/health to report ready before opening the tunnel.
- Extracts and prints the trycloudflare.com URL prominently.
- Stays blocked in the foreground so the Colab runtime remains active until the user
  clicks the Jupyter Stop button (KeyboardInterrupt) or sends SIGTERM.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRY_CF_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com", re.IGNORECASE)


def ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


def log(msg: str) -> None:
    print(f"[colab-launch {ts()}] {msg}", flush=True)


def run_cmd_capture(cmd: list[str]) -> str:
    try:
        out = subprocess.check_output(cmd, stderr=subprocess.STDOUT, text=True, timeout=10)
        return out.strip()
    except Exception as exc:
        return f"(failed: {exc})"


def stop_previous(pid_file: Path) -> None:
    if not pid_file.is_file():
        return
    try:
        data = json.loads(pid_file.read_text())
    except Exception:
        pid_file.unlink(missing_ok=True)
        return
    for name in ("tunnel", "studio"):
        pid = data.get(name)
        if not isinstance(pid, int):
            continue
        try:
            os.kill(pid, 0)
        except OSError:
            continue
        log(f"Stopping previous {name} process (pid={pid})...")
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
                time.sleep(0.2)
            except OSError:
                break
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    pid_file.unlink(missing_ok=True)


def terminate_process(name: str, proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    log(f"Stopping {name} (pid={proc.pid})...")
    try:
        proc.terminate()
        proc.wait(timeout=6)
    except subprocess.TimeoutExpired:
        log(f"Force killing {name} (pid={proc.pid})...")
        proc.kill()
        proc.wait(timeout=3)
    except Exception as exc:
        log(f"Error while stopping {name}: {exc}")


def stream_pipe(
    proc: subprocess.Popen,
    prefix: str,
    log_path: Path,
    recent: deque[str],
    *,
    echo: bool = True,
    on_line=None,
) -> threading.Thread:
    def _reader() -> None:
        assert proc.stdout is not None
        with log_path.open("a", encoding="utf-8", buffering=1) as fh:
            for raw in proc.stdout:
                line = raw.rstrip("\r\n")
                fh.write(f"[{ts()}] {line}\n")
                recent.append(line)
                if on_line is not None:
                    on_line(line)
                if echo:
                    print(f"[{prefix} {ts()}] {line}", flush=True)

    thread = threading.Thread(target=_reader, daemon=True)
    thread.start()
    return thread


def probe_health(port: int) -> tuple[int | None, dict | None, str | None]:
    url = f"http://127.0.0.1:{port}/api/health"
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            if isinstance(payload, dict) and payload.get("success") is True and isinstance(payload.get("data"), dict):
                payload = payload["data"]
            return resp.status, payload, None
    except urllib.error.HTTPError as exc:
        return exc.code, None, str(exc)
    except Exception as exc:
        return None, None, str(exc)


def print_banner(
    public_url: str,
    port: int,
    auth_enabled: bool,
    hf_source: str,
    log_dir: Path,
) -> None:
    bar = "=" * 72
    print(f"\n{bar}", flush=True)
    print("  MiniMax-H3 Studio is LIVE!", flush=True)
    print(f"  Public URL      : {public_url}", flush=True)
    print(f"  Models Page     : {public_url.rstrip('/')}/models", flush=True)
    print(f"  Environment     : {public_url.rstrip('/')}/environment", flush=True)
    print(f"  Local Endpoint  : http://127.0.0.1:{port}", flush=True)
    print(
        f"  Password Auth   : {'ENABLED (login required)' if auth_enabled else 'DISABLED (public!)'}",
        flush=True,
    )
    print(f"  Default HF Src  : {hf_source}", flush=True)
    print(f"  Studio Log      : {log_dir / 'studio.log'}", flush=True)
    print(f"  Tunnel Log      : {log_dir / 'tunnel.log'}", flush=True)
    print(bar, flush=True)
    print(
        "  This cell is intentionally held open to keep the Colab runtime alive.\n"
        "  Click the Jupyter Stop button (■) to shut down Studio and the tunnel cleanly.",
        flush=True,
    )
    print(f"{bar}\n", flush=True)


def main() -> int:
    studio_python = Path(os.environ.get("H3_STUDIO_PYTHON", "/opt/studio-venv/bin/python"))
    comfyui_dir = Path(os.environ.get("H3_COMFYUI", "/opt/ComfyUI"))
    audio_cpp_dir = Path(os.environ.get("H3_AUDIOCPP_DIR", "/opt/audio-cpp"))
    audio_tools_dir = Path(os.environ.get("H3_AUDIO_TOOLS_DIR", "/opt/audio-tools"))
    data_dir = Path(os.environ.get("H3_DATA", "/content/h3-data"))
    log_dir = Path(os.environ.get("H3_LOG_DIR", "/content/h3-logs"))
    web_dist = Path(os.environ.get("H3_WEB_DIST", str(ROOT / "web_dist")))
    host = os.environ.get("H3_HOST", "127.0.0.1")
    port = int(os.environ.get("H3_PORT", "8190"))
    auth_password = (os.environ.get("H3_AUTH_PASSWORD") or "").strip()
    hf_source = (os.environ.get("H3_HF_SOURCE") or "huggingface").strip().lower()
    hf_token = (os.environ.get("HF_TOKEN") or "").strip()
    cf_token = (os.environ.get("CF_TUNNEL_TOKEN") or "").strip()
    startup_timeout = int(os.environ.get("H3_STARTUP_TIMEOUT", "180"))
    cloudflared = shutil.which("cloudflared")

    log_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    pid_file = log_dir / "colab.pids.json"
    studio_log = log_dir / "studio.log"
    tunnel_log = log_dir / "tunnel.log"

    log("=== Startup Diagnostics ===")
    log(f"Repo root       : {ROOT}")
    log(f"Studio Python   : {studio_python} (exists={studio_python.is_file()})")
    log(f"ComfyUI dir     : {comfyui_dir} (exists={comfyui_dir.is_dir()})")
    log(f"Frontend dist   : {web_dist} (index={ (web_dist / 'index.html').is_file() })")
    log(f"Data dir        : {data_dir}")
    log(f"Audio.cpp dir   : {audio_cpp_dir} (exists={audio_cpp_dir.is_dir()})")
    log(f"Audio tools dir : {audio_tools_dir} (exists={audio_tools_dir.is_dir()})")
    log(f"Listen address  : http://{host}:{port}")
    log(f"H3_AUTH_PASSWORD: {'*** (set)' if auth_password else '(NOT SET - UI will be public!)'}")
    log(f"H3_HF_SOURCE    : {hf_source}")
    log(f"HF_TOKEN        : {'*** (set)' if hf_token else '(not set)'}")
    log(f"CF_TUNNEL_TOKEN : {'*** (Named Tunnel)' if cf_token else '(not set -> Quick Tunnel)'}")
    log(f"cloudflared     : {cloudflared or '(NOT FOUND)'}")
    log(
        "GPU             : "
        + run_cmd_capture(
            [
                "nvidia-smi",
                "--query-gpu=name,driver_version,memory.total,compute_cap",
                "--format=csv,noheader",
            ]
        )
    )
    disk = shutil.disk_usage(str(data_dir))
    log(
        f"Disk ({data_dir}): "
        f"{disk.free / (1024**3):.1f} GiB free / {disk.total / (1024**3):.1f} GiB total"
    )

    if not studio_python.is_file():
        log(f"ERROR: {studio_python} not found. Run scripts/colab_setup.sh first.")
        return 1
    if not comfyui_dir.is_dir():
        log(f"ERROR: {comfyui_dir} not found. Run scripts/colab_setup.sh first.")
        return 1
    if not (web_dist / "index.html").is_file():
        log(f"ERROR: {web_dist / 'index.html'} not found. Run scripts/colab_setup.sh first.")
        return 1
    if not cloudflared:
        log("ERROR: cloudflared not found in PATH. Run scripts/colab_setup.sh first.")
        return 1

    if not auth_password:
        log(
            "WARNING: H3_AUTH_PASSWORD is empty! Anyone with the Cloudflare URL will be able "
            "to use your GPU and view generated files."
        )

    stop_previous(pid_file)

    studio_env = os.environ.copy()
    studio_env.update(
        {
            "PYTHONUNBUFFERED": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "MPLBACKEND": "Agg",
            "H3_COMFYUI": str(comfyui_dir),
            "H3_DATA": str(data_dir),
            "H3_WEB_DIST": str(web_dist),
            "H3_HOST": host,
            "H3_PORT": str(port),
            "H3_HF_SOURCE": hf_source,
        }
    )
    if audio_cpp_dir.is_dir():
        studio_env["H3_AUDIOCPP_DIR"] = str(audio_cpp_dir)
    else:
        studio_env.pop("H3_AUDIOCPP_DIR", None)
    if audio_tools_dir.is_dir():
        studio_env["H3_AUDIO_TOOLS_DIR"] = str(audio_tools_dir)
    else:
        studio_env.pop("H3_AUDIO_TOOLS_DIR", None)

    studio_env["PATH"] = f"{studio_python.parent}:{studio_env.get('PATH', '')}"

    # Truncate old logs for this launch so copied logs stay clean and focused.
    studio_log.write_text(f"=== Studio launch at {datetime.now().isoformat()} ===\n", encoding="utf-8")
    tunnel_log.write_text(f"=== Tunnel launch at {datetime.now().isoformat()} ===\n", encoding="utf-8")

    studio_recent: deque[str] = deque(maxlen=120)
    tunnel_recent: deque[str] = deque(maxlen=120)
    studio_proc: subprocess.Popen | None = None
    tunnel_proc: subprocess.Popen | None = None
    stop_event = threading.Event()

    def _handle_signal(signum, _frame) -> None:
        log(f"Received signal {signum}; shutting down...")
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_signal)

    try:
        log("Starting MiniMax-H3 Studio server...")
        studio_proc = subprocess.Popen(
            [str(studio_python), str(ROOT / "server" / "app.py")],
            cwd=str(ROOT),
            env=studio_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        pid_file.write_text(json.dumps({"studio": studio_proc.pid}), encoding="utf-8")
        stream_pipe(studio_proc, "studio", studio_log, studio_recent, echo=True)

        log(f"Waiting for Studio health check at http://127.0.0.1:{port}/api/health (timeout={startup_timeout}s)...")
        deadline = time.monotonic() + startup_timeout
        last_state = None
        ready = False
        while time.monotonic() < deadline and not stop_event.is_set():
            if studio_proc.poll() is not None:
                log(f"ERROR: Studio exited prematurely with code {studio_proc.returncode}.")
                log("--- Recent Studio output ---")
                for line in studio_recent:
                    print(f"  {line}", flush=True)
                return studio_proc.returncode or 1

            status_code, payload, err = probe_health(port)
            if status_code == 200 and isinstance(payload, dict):
                state = payload.get("state")
                if state != last_state:
                    log(f"Health probe: state={state!r} payload={payload}")
                    last_state = state
                if state == "ready":
                    ready = True
                    break
                if state == "error":
                    log(f"ERROR: Studio entered error state: {payload}")
                    return 1
            time.sleep(1.0)

        if stop_event.is_set():
            return 0
        if not ready:
            log(f"ERROR: Studio did not become ready within {startup_timeout}s.")
            log(f"Check full logs at {studio_log}")
            return 1

        log("Studio is ready! Starting Cloudflare Tunnel...")
        if cf_token:
            tunnel_cmd = [cloudflared, "tunnel", "--no-autoupdate", "run", "--token", cf_token]
            log("Tunnel command  : cloudflared tunnel --no-autoupdate run --token ***")
        else:
            tunnel_cmd = [
                cloudflared,
                "tunnel",
                "--no-autoupdate",
                "--url",
                f"http://127.0.0.1:{port}",
            ]
            log(f"Tunnel command  : {' '.join(tunnel_cmd)}")

        found_url: list[str] = []
        url_event = threading.Event()

        def _inspect_tunnel_line(line: str) -> None:
            match = TRY_CF_RE.search(line)
            if match and not found_url:
                found_url.append(match.group(0))
                url_event.set()

        tunnel_proc = subprocess.Popen(
            tunnel_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        pid_file.write_text(
            json.dumps({"studio": studio_proc.pid, "tunnel": tunnel_proc.pid}),
            encoding="utf-8",
        )
        stream_pipe(
            tunnel_proc,
            "tunnel",
            tunnel_log,
            tunnel_recent,
            echo=True,
            on_line=_inspect_tunnel_line,
        )

        if cf_token:
            log("Named Tunnel started. Open the hostname configured in your Cloudflare Zero Trust dashboard.")
            print_banner("(your configured Cloudflare Tunnel hostname)", port, bool(auth_password), hf_source, log_dir)
        else:
            log("Waiting for trycloudflare.com URL assignment (up to 45s)...")
            url_deadline = time.monotonic() + 45.0
            while time.monotonic() < url_deadline and not stop_event.is_set():
                if url_event.wait(timeout=0.5):
                    break
                if tunnel_proc.poll() is not None:
                    log(f"ERROR: cloudflared exited prematurely with code {tunnel_proc.returncode}.")
                    return tunnel_proc.returncode or 1

            if found_url:
                print_banner(found_url[0], port, bool(auth_password), hf_source, log_dir)
            else:
                log("WARNING: Timed out waiting for a trycloudflare.com URL. Inspect tunnel logs above.")

        # Hold the Jupyter cell open in the foreground until user stops it or a child dies.
        while not stop_event.is_set():
            if studio_proc.poll() is not None:
                log(f"ERROR: Studio process exited unexpectedly (code={studio_proc.returncode}).")
                log(f"Full Studio log: {studio_log}")
                return studio_proc.returncode or 1
            if tunnel_proc.poll() is not None:
                log(f"ERROR: cloudflared exited unexpectedly (code={tunnel_proc.returncode}).")
                log(f"Full Tunnel log: {tunnel_log}")
                return tunnel_proc.returncode or 1
            time.sleep(1.0)

        return 0
    except KeyboardInterrupt:
        log("Interrupt received (Stop button pressed). Shutting down Studio and Cloudflare Tunnel...")
        return 0
    finally:
        terminate_process("cloudflared", tunnel_proc)
        terminate_process("Studio", studio_proc)
        pid_file.unlink(missing_ok=True)
        log(f"Clean shutdown complete. Logs kept in {log_dir}")


if __name__ == "__main__":
    raise SystemExit(main())
