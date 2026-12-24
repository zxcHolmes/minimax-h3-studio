"""CPU export of finished videos to a standard Full HD MP4."""

import asyncio
import logging
import shutil
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from aiohttp import web

from .common import bad_request, respond_error

log = logging.getLogger(__name__)
EXPORT_LOCK = web.AppKey("video_export_lock", asyncio.Lock)
EXPORT_TIMEOUT = 180


def setup(app):
    app[EXPORT_LOCK] = asyncio.Lock()
    app.router.add_post("/api/jobs/{id}/export", export_video)


def video_filter(width, height, fps):
    out_width, out_height = (1080, 1920) if height >= width else (1920, 1080)
    # The native H3 canvases are aligned to 32 pixels. Crop their slight
    # aspect-ratio mismatch and letterbox sources with a different framing.
    ratio = (width * out_height) / (height * out_width)
    crop = 0.97 <= ratio <= 1.03
    fit = "increase" if crop else "decrease"
    filters = [
        f"scale={out_width}:{out_height}:force_original_aspect_ratio={fit}:force_divisible_by=2:flags=lanczos",
        f"crop={out_width}:{out_height}" if crop else f"pad={out_width}:{out_height}:(ow-iw)/2:(oh-ih)/2",
        "setsar=1",
    ]
    if fps == "30":
        filters.append("fps=30")
    return ",".join(filters)


async def encode(ffmpeg, source, output, filters):
    process = await asyncio.create_subprocess_exec(
        ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
        "-filter_threads", "2", "-threads", "4", "-i", str(source),
        "-map", "0:v:0", "-map", "0:a:0?", "-vf", filters, "-fps_mode", "passthrough",
        "-c:v", "libx264", "-threads:v", "4", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(output),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), EXPORT_TIMEOUT)
    except (asyncio.CancelledError, asyncio.TimeoutError):
        with suppress(ProcessLookupError):
            process.kill()
        await process.communicate()
        raise
    if process.returncode:
        raise RuntimeError(stderr.decode(errors="replace").strip())


async def export_video(request):
    job = request.app["store"].get(request.match_info["id"])
    if not job:
        return respond_error("job not found")
    if job["status"] != "done" or not job["video"] or min(job["width"] or 0, job["height"] or 0) <= 0:
        return bad_request("only finished videos can be exported")
    fps = (await request.post()).get("fps", "30")
    if fps not in ("source", "30"):
        return bad_request("fps must be source or 30")
    settings = request.app["settings"]
    source = settings.videos / job["video"]
    if not source.is_file():
        return respond_error("video file is missing")
    # Prefer the distribution's executable on the GPU machine, where PATH
    # can include older multimedia tools from a separate installation.
    system_ffmpeg = Path("/usr/bin/ffmpeg")
    ffmpeg = str(system_ffmpeg) if system_ffmpeg.is_file() else shutil.which("ffmpeg")
    if not ffmpeg:
        return respond_error("FFmpeg is required for video export")
    lock = request.app[EXPORT_LOCK]
    if lock.locked():
        return respond_error("Another video is exporting. Try again shortly.")
    filters = video_filter(job["width"], job["height"], fps)
    suffix = "_30fps" if fps == "30" else ""
    filename = f"h3_{job['id']}_1080p{suffix}.mp4"
    with TemporaryDirectory(prefix="video-export-", dir=settings.data) as directory:
        output = Path(directory) / filename
        try:
            async with lock:
                await encode(ffmpeg, source, output, filters)
        except asyncio.TimeoutError:
            return respond_error("Video export timed out")
        except (RuntimeError, OSError) as exc:
            log.error("Video export failed for %s: %s", job["id"], exc)
            return respond_error("Video export failed")
        response = web.StreamResponse(headers={
            "Content-Type": "video/mp4",
            "Content-Length": str(output.stat().st_size),
            "Content-Disposition": f'attachment; filename="{filename}"',
        })
        await response.prepare(request)
        with output.open("rb") as stream:
            while chunk := await asyncio.to_thread(stream.read, 1024 * 1024):
                await response.write(chunk)
        await response.write_eof()
        return response
