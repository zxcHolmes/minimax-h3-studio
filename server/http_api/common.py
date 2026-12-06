"""Shared HTTP error responses."""

from aiohttp import web
from model_provision import job_bundle


def bad_request(message):
    return web.json_response({"error": message}, status=400)


def check_models(request, **job):
    manager = request.app["models"]
    if manager is None:
        return
    if key := job_bundle(job):
        manager.require(key)
    if job.get("video_vae") == "sol":
        manager.require("video-sol-vae")


def model_required(exc):
    return web.json_response({"error": str(exc), "model_id": exc.key, "models_url": f"/models#{exc.key}"}, status=409)
